#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""wb — 工作台执行层 CLI（wb-base 自带，烧录链 + 模拟集中器第一批）。

把 SKILL.md 里的判据固化进代码，AI 只跑命令 + 判读输出，不再手搓 curl：

  wb health                       8790 探活
  wb status                       8766 宿主控制面 + 8790 + 串口桥 一屏
  wb preflight <mapping_id>       开串口前过线判定（判据：usable / workbench_ready，
                                  in_use 不算失败；不用全局 ok 判单口）
  wb auth --scopes ...            签最小权限 grant（key 自动从 systemd 单元提取，本机零配置）
  wb session ensure <cco|sta>     确保模块串口会话，打印 session_id
  wb flash submit <iap_*.bin>     提交烧录 job（幂等键默认 md5 派生，防二次烧录）
  wb wait <job_id>                等终态；失败时自动按 ①steps.reason ②sent_hex
                                  ③L1 证据 ④operations.json 顺序归因
  wb evidence <job_id> [--level]  读证据

模拟集中器（wb-simcon 域，mapping_id 一律显式 --mapping simcon，绝不自动选口）：

  wb simcon lease                 查口占用（held=true 别提交，按 elapsed 估等待，不盲重试）
  wb simcon build                 语义构帧预览（0 帧 0 串口暴露缺参；afn/fn 记法本地先校验）
  wb simcon step                  单步下发 / 只等一帧（send 与 recv-only 二选一；
                                  pass_kind=send_only|matched 两种 pass 分开标注）
  wb simcon verify                验证任务：lease→build 预检→提交→等终态→归因 一条链
  wb simcon frames                会话帧日志（entries 信封、after_seq 游标）
  wb simcon store                 持久化库查询（events/snapshots/mclt）

红线已由代码保证：不重提 flash job（幂等键默认确定性）、wait 是唯一取结果入口、
不硬编码 COM 号（一律 mapping_id）、simcon 不自动选口、token 不进输出
（--json 除外，仍遮蔽 token 字段）。

本机零配置（2026-11-27 固化，"本机就是本人在用"）：WORKBENCH_AI_ADMIN_KEY 未设时自动从
zzt-workbench systemd 单元提取；v1 面 Bearer token 自动链＝环境变量 > ~/.cache/wb/ai_token 缓存 >
自动自签最小权限 grant（86400s）并落缓存；v1 请求 401 时清缓存重签重试一次。
本机自用不应再遇到"缺令牌"；只有非本机（无 systemd 单元）才需要人工给 key。
对话授权口径不变：自签仅在本机 127.0.0.1 + 服务端 admin key 校验通过时可能，审计照记。

退出码：0 成功；1 判定不过/任务失败；2 用法错误；3 连不上/环境缺配置。

契约原文与兜底 curl 序列：wb-base/SKILL.md（§1–§7）；本脚本只是执行层，契约以文档为准。
"""
import argparse
import glob
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

BASE = os.environ.get("WORKBENCH_BASE", "http://127.0.0.1:8790")
TERMINAL = ("succeeded", "failed", "error", "stopped", "cancelled", "interrupted")
FLASH_HOSTS = ("cco", "sta")
# 本机自用零配置（2026-11-27 固化）："本机就是本人在用，自己拦自己不合理"——
# WORKBENCH_AI_ADMIN_KEY / WORKBENCH_AI_TOKEN 不设时自动兜底：
#   admin key ← systemd 单元（本机 root 直读；非 root 或无单元才要求环境变量）
#   token     ← 磁盘缓存（~/.cache/wb/ai_token）失效则自动重签（对话授权已给过，自签最小权限）
# 原则：环境变量显式设置 > 自动提取；两处都没有且不在本机 → 报错并说清"为什么非本机才需要"。
_ADMIN_CACHE = os.environ.get("WB_TOKEN_CACHE", os.path.expanduser("~/.cache/wb/ai_token"))
_TOKEN_STATE = {"loaded": False, "value": ""}


def _systemd_env(name):
    """从 zzt-workbench systemd 单元提取环境变量值（本机 root 免密）；拿不到返回 None。"""
    try:
        r = subprocess.run(["systemctl", "show", "zzt-workbench", "-p", "Environment"],
                           capture_output=True, text=True, timeout=8)
        for tok in r.stdout.split():
            if tok.startswith(name + "="):
                return tok.split("=", 1)[1]
    except Exception:
        pass
    return None


def _admin_key():
    """admin key：环境变量优先，无则从 systemd 单元提取（本机自用零配置）。"""
    env = os.environ.get("WORKBENCH_AI_ADMIN_KEY")
    if env:
        return env
    return _systemd_env("WORKBENCH_AI_ADMIN_KEY") or ""


def _sign_token(reason, scopes):
    """本机自签最小权限 grant（签发权在对话授权，用户明确授权过自签模式）。"""
    key = _admin_key()
    if not key:
        return None
    body = json.dumps({"scopes": scopes, "resources": ["*"], "ttl_seconds": 86400,
                       "reason": reason}).encode()
    r = urllib.request.Request(BASE + "/api/ai/v1/admin/grants", data=body, method="POST",
                               headers={"Content-Type": "application/json",
                                        "X-Workbench-Admin-Key": key})
    try:
        with urllib.request.urlopen(r, timeout=15) as resp:
            j = json.loads(resp.read().decode())
    except Exception:
        return None
    tok = j.get("token")
    if tok:
        try:
            os.makedirs(os.path.dirname(_ADMIN_CACHE), exist_ok=True)
            open(_ADMIN_CACHE, "w").write(tok)
            os.chmod(_ADMIN_CACHE, 0o600)
        except Exception:
            pass
    return tok


def _token(scopes=None):
    """Bearer token：环境变量 > 磁盘缓存 > 自动重签（v1 面 401 自愈的入口）。"""
    env = os.environ.get("WORKBENCH_AI_TOKEN")
    if env:
        return env
    if not _TOKEN_STATE["loaded"]:
        _TOKEN_STATE["loaded"] = True
        if os.path.isfile(_ADMIN_CACHE):
            try:
                _TOKEN_STATE["value"] = open(_ADMIN_CACHE).read().strip()
            except Exception:
                pass
    if _TOKEN_STATE["value"]:
        return _TOKEN_STATE["value"]
    if scopes:
        tok = _sign_token("wb.py 自动重签（v1 查询）", scopes)
        if tok:
            _TOKEN_STATE["value"] = tok
            return tok
    return ""


def _v1_get(path, read_scopes, timeout=30):
    """v1 业务 GET：带当前 token；401 时清缓存自动重签重试一次（本机自愈，非本机报错并指路）。"""
    tok = _token(read_scopes)
    r = urllib.request.Request(BASE + path, headers={"Authorization": "Bearer " + tok} if tok else {})
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        if e.code == 401:
            # token 失效：清缓存重签一次（非本机：admin key 也拿不到 → 明确报错）
            _TOKEN_STATE["value"] = ""
            try:
                os.remove(_ADMIN_CACHE)
            except OSError:
                pass
            tok2 = _token(read_scopes)
            if tok2:
                r2 = urllib.request.Request(BASE + path, headers={"Authorization": "Bearer " + tok2})
                try:
                    with urllib.request.urlopen(r2, timeout=timeout) as resp:
                        return json.loads(resp.read().decode())
                except urllib.error.HTTPError as e2:
                    payload = _read_http_error(e2)
                    payload["http_error"] = e2.code
                    return payload
                except Exception as ex:
                    raise WbError("conn", "工作台不在线（%s）：%s" % (BASE, ex), 3)
            payload = _read_http_error(e)
            payload["http_error"] = 401
            payload["hint"] = ("本机自动重签失败：通常是 admin key 拿不到（非本机/无 systemd 单元）。"
                               "本机自用见 wb.py 头注；确实要人工给就 export WORKBENCH_AI_ADMIN_KEY 后重跑")
            return payload
        payload = _read_http_error(e)
        payload["http_error"] = e.code
        return payload
    except Exception as ex:
        raise WbError("conn", "工作台不在线（%s 连接失败：%s）。启动见 wb-base §1.2。" % (BASE, ex), 3)


def _read_http_error(e):
    try:
        return json.loads(e.read().decode())
    except Exception:
        return {"detail": str(e)}
# wb-simcon §2.3：afn 两位十六进制（按字节取值）或 0~255 整数；fn 十进制语义 F1/F230 或整数。
# 带后缀（"10H"）、越界（300）、fn 负数一律本地拒绝——2026-10-28 8276bc8 起服务端也 422，但本地先拦省一轮。
_AFN_RE = re.compile(r"^[0-9a-fA-F]{2}$")
_FN_RE = re.compile(r"^F(\d{1,3})$")


def _validate_afn_fn(afn, fn, where=""):
    """返回 (afn, fn) 规范化值；记法非法直接 WbError（不触串口）。where 用于报错定位。"""
    tag = ("%s: " % where) if where else ""
    if afn is not None:
        if isinstance(afn, int):
            if not 0 <= afn <= 255:
                raise WbError("usage", "%safn=%d 越界（合法 0~255，两位十六进制或整数）" % (tag, afn), 2)
        else:
            s = str(afn).strip()
            if s.upper().endswith("H") or not _AFN_RE.match(s):
                raise WbError("usage",
                              "%safn=%r 格式非法。合法写法：两位十六进制字符串不带后缀（如 \"10\"，按字节取值），"
                              "或整数 0~255。\"10H\" 是协议库口语记法，不能填进 API。" % (tag, afn), 2)
            afn = s.lower()
    if fn is not None:
        if isinstance(fn, int):
            if not 0 <= fn <= 255:
                raise WbError("usage", "%sfn=%d 越界（合法 0~255，如 F230 写 230 或 \"F230\"）" % (tag, fn), 2)
        else:
            s = str(fn).strip()
            m = _FN_RE.match(s.upper())
            if m:
                fn = int(m.group(1))
            elif s.isdigit():
                fn = int(s)
            else:
                raise WbError("usage",
                              "%sfn=%r 格式非法。合法写法：\"F1\"/\"F230\"（十进制语义）或整数 0~255。" % (tag, fn), 2)
            if not 0 <= fn <= 255:
                raise WbError("usage", "%sfn=%d 越界（合法 0~255）" % (tag, fn), 2)
    return afn, fn


class WbError(Exception):
    def __init__(self, code, message, exit_code=1):
        super().__init__(message)
        self.code = code
        self.exit_code = exit_code


# ---------------------------------------------------------------- HTTP

def req(method, path, body=None, timeout=60):
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json"}
    tok = _token()
    if tok:
        headers["Authorization"] = "Bearer " + tok
    r = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        try:
            payload = json.loads(e.read().decode())
        except Exception:
            payload = {"detail": str(e)}
        payload.setdefault("http_error", e.code)
        return payload
    except Exception as e:
        raise WbError("conn", "工作台不在线（%s 连接失败：%s）。启动见 wb-base §1.2。" % (BASE, e), 3)


def get(path, timeout=60):
    return req("GET", path, timeout=timeout)


def post(path, body=None, timeout=60):
    return req("POST", path, body, timeout)


def out(ctx, text):
    ctx["lines"].append(text)


def flush(ctx):
    text = "\n".join(ctx["lines"])
    if ctx.get("json"):
        return text
    print(text)
    return None


def mask(obj):
    """--json 输出前遮蔽 token 字段（token 只返回一次、不进日志/提交）。"""
    if isinstance(obj, dict):
        return {k: ("***" if "token" in k.lower() and isinstance(v, str) else mask(v))
                for k, v in obj.items()}
    if isinstance(obj, list):
        return [mask(x) for x in obj]
    return obj


# ---------------------------------------------------------------- WORKBENCH_ROOT（wb-base §1.1 同序）

def workbench_root():
    env = os.environ.get("WORKBENCH_ROOT")
    if env and os.path.isdir(env):
        return env
    cfg = os.path.expanduser("~/.config/workbench/repo-root")
    if os.path.isfile(cfg):
        p = open(cfg).read().strip()
        if p and os.path.isdir(p):
            return p
    d = os.getcwd()
    for cand in (d, os.path.join(d, ".."), os.path.join(d, "../.."),
                 os.path.join(d, "../../..")):
        if os.path.isdir(os.path.join(cand, "apps", "workbench")):
            return cand
    return None


# ---------------------------------------------------------------- 8766 宿主控制面（wb-base §1.4）

def host_8766():
    host = None
    try:
        route = subprocess.run(["ip", "route", "show", "default"], capture_output=True,
                               text=True, timeout=5).stdout
        host = route.split()[2] if len(route.split()) > 2 else None
    except Exception:
        pass
    if not host:
        host = os.environ.get("WB_HOST_IP", "")
    tok = ""
    for pat in ("/mnt/c/Users/*/.wsl-control/token", "/mnt/c/Users/Public/.wsl-control/token"):
        hits = sorted(glob.glob(pat))
        if hits:
            tok = open(hits[0]).read().strip().replace("\r", "").replace("\n", "")
            break
    return host, tok


def host_ports():
    host, tok = host_8766()
    if not host:
        return {"unavailable": "找不到宿主 IP（ip route 无默认路由，也无 WB_HOST_IP）"}
    url = "http://%s:8766/api/v1/ports" % host
    r = urllib.request.Request(url, headers={"X-Host-Token": tok} if tok else {})
    try:
        with urllib.request.urlopen(r, timeout=8) as resp:
            j = json.loads(resp.read().decode())
            # v2.0.0 响应包一层 data；v1 直接是顶层
            if isinstance(j, dict) and "data" in j and isinstance(j["data"], dict):
                return j["data"]
            return j
    except Exception as e:
        return {"unavailable": "8766 不可达（%s）。看板 http://127.0.0.1:8766/；接入见 wb-base §1.4。" % e}


def port_summary(hp, mapping_id):
    for p in hp.get("ports", []):
        if p.get("id") == mapping_id:
            return p
    return None


# ---------------------------------------------------------------- 命令实现

def cmd_health(ctx, args):
    j = get("/api/health", timeout=10)
    ok = j.get("status") == "ok"
    out(ctx, "%s 8790 /api/health: %s" % ("✅" if ok else "❌", json.dumps(j, ensure_ascii=False)))
    if not ok:
        ctx["exit"] = 1


def cmd_status(ctx, args):
    hp = host_ports()
    if "unavailable" in hp:
        out(ctx, "⚠️ 8766 宿主控制面: %s" % hp["unavailable"])
    else:
        out(ctx, "✅ 8766 宿主控制面（owner / conflict / bridge）:")
        for p in hp.get("ports", []):
            out(ctx, "   %-12s owner=%-13s conflict=%-5s bridge.client_connected=%s"
                % (p.get("id"), p.get("owner"), p.get("conflict"),
                   (p.get("bridge") or {}).get("client_connected")))
    j = get("/api/health", timeout=10)
    out(ctx, "%s 8790 workbench: %s" % ("✅" if j.get("status") == "ok" else "❌", j.get("status")))
    bs = get("/api/serial-bridge/status", timeout=15)
    out(ctx, "桥 all_enabled_ready=%s  ready=%s  unusable=%s"
        % (bs.get("all_enabled_ready"), bs.get("ready_ports"), bs.get("unusable_ports")))
    if bs.get("config_stale"):
        out(ctx, "⚠️ config_stale=true（桥还在用旧配置，重启两侧桥；不要用 SIGHUP）")


def cmd_preflight(ctx, args):
    ok, port, verify = _preflight_port(args.mapping_id, no_open=args.no_open)
    if ok:
        checks = (port or {}).get("checks") or {}
        note = ""
        if checks.get("in_use") and checks.get("open_ok") is None:
            note = "（口被已有会话占用，in_use=true 不阻塞；ensure 时会 409 则等待）"
        out(ctx, "✅ preflight %s: 可过线，可以 ensure/open。%s" % (args.mapping_id, note))
    else:
        out(ctx, "❌ preflight %s: 不可过线，errors=%s（按层级报，别动这个口）" % (args.mapping_id, (port or {}).get("errors")))
        out(ctx, "   原始: %s" % json.dumps(port, ensure_ascii=False))
        ctx["exit"] = 1
    hp = host_ports()
    hp_port = port_summary(hp, args.mapping_id)
    if hp_port:
        out(ctx, "   8766: owner=%s conflict=%s" % (hp_port.get("owner"), hp_port.get("conflict")))
    elif "unavailable" in hp:
        out(ctx, "   8766: %s" % hp["unavailable"])


def _preflight_port(mid, no_open=False):
    """过线判定：只验目标口；usable=enabled+workbench_ready+本口 errors 空；in_use 不算失败。"""
    verify = post("/api/serial-bridge/verify",
                  {"ports": [mid], "open": not no_open}, timeout=30)
    port = None
    for p in verify.get("ports", []):
        if p.get("id") == mid:
            port = p
    if port is None:
        return False, {"id": mid, "errors": ["verify 响应无该口"]}, verify
    errors = port.get("errors") or []
    usable = port.get("usable")
    if usable is None:  # 旧版桥没有 usable 字段，按判据手算
        usable = (port.get("enabled", True) and port.get("workbench_ready") is True and not errors)
    return bool(usable), port, verify


def cmd_auth(ctx, args):
    if not _admin_key():
        raise WbError("cfg", "缺 WORKBENCH_AI_ADMIN_KEY：环境变量未设，且本机没有 zzt-workbench systemd 单元"
                             "可提取（非本机场景才需要人工给 key；本机自用见 wb.py 头注自动提取）", 3)
    body = {
        "scopes": [s.strip() for s in args.scopes.split(",") if s.strip()],
        "resources": [r.strip() for r in args.resources.split(",")] if args.resources else ["*"],
        "ttl_seconds": args.ttl,
        "reason": args.reason,
    }
    if args.firmware_root:
        body["firmware_roots"] = [os.path.abspath(os.path.expanduser(p)) for p in args.firmware_root]
    r = urllib.request.Request(BASE + "/api/ai/v1/admin/grants",
                               data=json.dumps(body).encode(), method="POST",
                               headers={"Content-Type": "application/json",
                                        "X-Workbench-Admin-Key": _admin_key()})
    try:
        with urllib.request.urlopen(r, timeout=15) as resp:
            j = json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        j = {"http_error": e.code, "detail": e.read().decode()[:300]}
    except Exception as e:
        raise WbError("conn", str(e), 3)
    if "token" not in j:
        out(ctx, "❌ 签发失败: %s" % json.dumps(mask(j), ensure_ascii=False))
        ctx["exit"] = 1
        return
    g = j.get("grant") or {}
    out(ctx, "✅ grant 已签发: grant_id=%s scopes=%s resources=%s firmware_roots=%s ttl=%ss"
        % (g.get("grant_id"), g.get("scopes"), g.get("resources"),
           g.get("firmware_roots"), g.get("expires_at") or body["ttl_seconds"]))
    out(ctx, "TOKEN(只显示这一次，别写进日志/提交；export WORKBENCH_AI_TOKEN=<token> 后本 CLI 自动携带):")
    if ctx.get("json"):
        out(ctx, "TOKEN: ***")  # --json 模式绝不输出裸 token
        ctx["reveal_token"] = j["token"]
    else:
        out(ctx, j["token"])


def _find_session_id(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == "session_id" and isinstance(v, str) and v.startswith("ms-"):
                return v
            got = _find_session_id(v)
            if got:
                return got
    elif isinstance(obj, list):
        for x in obj:
            got = _find_session_id(x)
            if got:
                return got
    return None


def cmd_session(ctx, args):
    if args.saction == "stop":
        body = {"action": "stop", "session_id": args.session_id, "force": args.force,
                "client_request_id": args.client_request_id or ("stop-%d" % int(time.time() * 1000))}
        j = post("/api/ai/v2/module-actions", body, timeout=60)
        if j.get("job_state") in ("succeeded", "running", "queued"):
            out(ctx, "✅ 会话已停止%s: %s" % ("（force）" if args.force else "", args.session_id))
            return
        out(ctx, "❌ stop 失败: %s" % json.dumps(mask(j), ensure_ascii=False)[:300])
        if j.get("code") == "409" and not args.force:
            out(ctx, "   409「会话仍有活动观察任务」：先取消观察任务，或加 --force（有先例：force stop 成功）")
        ctx["exit"] = 1
        return
    body = {"action": "ensure", "module": args.module, "mapping_id": args.mapping,
            "client_request_id": args.client_request_id or ("ensure-%s-%d" % (args.mapping, int(time.time() * 1000)))}
    j = post("/api/ai/v2/module-actions", body, timeout=60)
    sid = _find_session_id(j)
    if sid:
        out(ctx, "✅ 会话已确保: session_id=%s（module=%s mapping=%s）" % (sid, args.module, args.mapping))
        out(ctx, "   %s" % json.dumps(mask(j), ensure_ascii=False)[:200])
        return
    if j.get("http_error") == 409:
        out(ctx, "❌ 409 串口占用（物理独占，非 bug）：等待或换口，不硬抢、不并发重试。%s" % json.dumps(j, ensure_ascii=False)[:200])
    else:
        out(ctx, "❌ ensure 失败（响应里没有 session_id）: %s" % json.dumps(mask(j), ensure_ascii=False)[:400])
    ctx["exit"] = 1


def cmd_flash(ctx, args):
    bin_path = os.path.abspath(os.path.expanduser(args.bin))
    name = os.path.basename(bin_path)
    if not os.path.isfile(bin_path):
        raise WbError("usage", "固件不存在: %s" % bin_path, 2)
    if not name.startswith("iap_") and not args.allow_any:
        raise WbError("usage", "只认 iap_*.bin（flash_*.bin 是生产整片，bootloader 不认；upgrade_*.dat 是另一条格式）。"
                               "确认要烧非 iap 件用 --allow-any（仍不推荐）。", 2)
    md5 = hashlib.md5(open(bin_path, "rb").read()).hexdigest()
    size = os.path.getsize(bin_path)
    key = args.client_request_id or ("flash-%s-%s" % (name, md5[:8]))
    if args.new_key:
        key = "flash-%s-%d" % (name, int(time.time() * 1000))
    session_id = args.session
    if not session_id:
        ensure = post("/api/ai/v2/module-actions",
                      {"action": "ensure", "module": args.module, "mapping_id": args.mapping,
                       "client_request_id": "ensure-" + key}, timeout=60)
        session_id = _find_session_id(ensure)
        if not session_id:
            out(ctx, "❌ 先取会话失败（409=串口占用，别硬抢）: %s" % json.dumps(mask(ensure), ensure_ascii=False)[:300])
            ctx["exit"] = 1
            return
    out(ctx, "件: %s" % bin_path)
    out(ctx, "   md5=%s  bytes=%d  slot=%s  client_request_id=%s" % (md5, size, args.slot, key))
    out(ctx, "   session_id=%s" % session_id)
    j = post("/api/ai/v2/flash-jobs",
             {"session_id": session_id, "bin_path": bin_path, "slot": args.slot,
              "client_request_id": key}, timeout=300)
    job_id = j.get("job_id")
    if not job_id:
        if j.get("http_error") == 403:
            out(ctx, "❌ 403 授权白名单：签发时带 firmware_roots（wb auth --firmware-root <目录>），"
                     "或启动时配 WORKBENCH_AI_FIRMWARE_ROOTS。这是授权来源问题，不是缺陷；"
                     "禁止重启工作台塞 env 绕过。%s" % json.dumps(j, ensure_ascii=False)[:300])
        else:
            out(ctx, "❌ 提交失败: %s" % json.dumps(mask(j), ensure_ascii=False)[:400])
        ctx["exit"] = 1
        return
    out(ctx, "✅ 已受理（异步，0.13s 量级返回）: job_id=%s job_state=%s" % (job_id, j.get("job_state")))
    out(ctx, "   等结果: python3 %s wait %s   （不要重提催结果；verdict 恒 null，烧成没成看 wait 的归因与横幅）"
        % (os.path.abspath(__file__), job_id))


def _attribution(ctx, job):
    """失败归因，按 wb-base §3.4 口径：①steps.reason ②sent_hex ③L1 ④operations.json。"""
    out(ctx, "—— 失败归因（按 §3.4 顺序）——")
    res = ((job.get("result") or {}).get("result") or {})
    steps = res.get("steps") or []
    shown = False
    for s in steps:
        if s.get("result") in ("fail", "error", None) and (s.get("reason") or s.get("sent_hex") is not None or True):
            sent = s.get("sent_hex")
            if s.get("result") not in ("pass",):
                shown = True
                out(ctx, "① step[%s] result=%s reason=%s" % (s.get("name") or s.get("index"), s.get("result"), s.get("reason")))
                if sent == "" or sent is None:
                    out(ctx, "   sent_hex 为空 = 根本没发出去，不是「没收到回应」")
    if not shown:
        out(ctx, "① result.steps 无失败步信息")
    try:
        ev = get("/api/ai/v2/jobs/%s/evidence?level=L1" % job.get("job_id"), timeout=30)
        items = ev.get("items") or []
        if items:
            out(ctx, "③ L1 证据 %d 条，首条: %s" % (len(items), json.dumps(items[0], ensure_ascii=False)[:300]))
        else:
            out(ctx, "③ L1 证据 items:[]（证据全空 ≠ 没原因，看 ④）")
    except Exception as e:
        out(ctx, "③ L1 读取失败: %s" % e)
    op_id = None
    refs = job.get("underlying_refs") or []
    if refs:
        op_id = refs[0] if isinstance(refs[0], str) else (refs[0] or {}).get("operation_id")
    op_id = op_id or (job.get("result") or {}).get("underlying_operation_id")
    root = workbench_root()
    if op_id and root:
        ops_path = os.path.join(root, "apps", "workbench", "runtime", "ai-control", "operations.json")
        if os.path.isfile(ops_path):
            try:
                data = json.load(open(ops_path))
                entries = data if isinstance(data, list) else data.get("operations") or []
                for e in entries:
                    if e.get("operation_id") == op_id or e.get("id") == op_id:
                        out(ctx, "④ operations.json op=%s error=%s" % (op_id, e.get("error")))
                        break
                else:
                    out(ctx, "④ operations.json 里没找到 op=%s（文件: %s）" % (op_id, ops_path))
            except Exception as e:
                out(ctx, "④ operations.json 解析失败: %s" % e)
        else:
            out(ctx, "④ operations.json 不存在: %s" % ops_path)
    else:
        out(ctx, "④ 无 underlying op id%s，跳过 operations.json" % ("" if root else "、无 WORKBENCH_ROOT"))


def cmd_wait(ctx, args):
    deadline = time.time() + args.timeout
    last = None
    while True:
        remain = max(1, min(30, int(deadline - time.time())))
        j = get("/api/ai/v2/jobs/%s?wait_seconds=%d" % (args.job_id, remain), timeout=remain + 20)
        state = j.get("job_state")
        if state != last:
            out(ctx, "[%s] job_state=%s" % (time.strftime("%H:%M:%S"), state))
            last = state
        if state in TERMINAL:
            break
        if time.time() >= deadline:
            out(ctx, "⏱ 等待超过 %ds 仍未终态（job_state=%s）。烧录不可取消、不可重试——继续用本命令等，"
                     "或看会话日志；别重提、别断电。" % (args.timeout, state))
            ctx["exit"] = 1
            return
    summary = j.get("summary") or ""
    if j.get("job_state") == "succeeded":
        out(ctx, "✅ 终态 succeeded。summary=%s" % summary)
        out(ctx, "   注意：succeeded 只代表任务跑完。烧录是否真成：看会话日志 [EVENT] 烧录完成：BURN SUCCESS "
                 "+ 包数全等 + 烧后六行横幅（判据表见 wb-flash §5）；verification_run 的 summary 带 pass/fail 才是业务判定。")
    else:
        out(ctx, "❌ 终态 %s。summary=%s" % (j.get("job_state"), summary))
        _attribution(ctx, j)
        ctx["exit"] = 1


def cmd_evidence(ctx, args):
    j = get("/api/ai/v2/jobs/%s/evidence?level=%s" % (args.job_id, args.level), timeout=30)
    if ctx.get("json"):
        out(ctx, json.dumps(mask(j), ensure_ascii=False))
        return
    items = j.get("items") or []
    out(ctx, "level=%s  %d 条" % (args.level, len(items)))
    for it in items[:args.limit]:
        out(ctx, "  %s" % json.dumps(it, ensure_ascii=False)[:400])


# ---------------------------------------------------------------- wb session send / log（模块串口会话域，wb-serial 固化）
#
# 判据来源（wb-serial/SKILL.md，脚本化前原文小节）：
#   §2.1 ensure 幂等：已存在则复用，不存在则创建并打开；409=物理独占不是 bug。
#   §2.2 send：响应只回"发了 N 字节"，命令回显落在会话日志——必须等 2~3s 再读。
#   §2.3 stop：有活跃观察任务时普通 stop 409；历史残留观察挡路时 force:true 有多次先例。
#   §3 日志增量：after=-1 不是增量（倒 5000 行环形缓冲）；真增量是回传上一轮的 last_seq。
#   §2.5 板身份：version/fcversion 两端都有；temperature 行只在 v7 分支编译（固件分支代理判据）；
#        日志必须按 mapping_id 筛（STA beacon 持续刷新 mtime，全局取最新会读到别的板子）。

def _module_action(ctx, action, session_id=None, module=None, mapping=None, text=None,
                   force=False, timeout=60):
    body = {"action": action, "client_request_id": "%s-%d" % (action, int(time.time() * 1000))}
    if session_id:
        body["session_id"] = session_id
    if module:
        body["module"] = module
    if mapping:
        body["mapping_id"] = mapping
    if text is not None:
        body["text"] = text
        body["append_newline"] = True
    if force:
        body["force"] = True
    j = post("/api/ai/v2/module-actions", body, timeout=timeout)
    if not ctx.get("json"):
        pass
    return j


def _module_wait_job(job_id, tries=30):
    for _ in range(tries):
        j = get("/api/ai/v2/jobs/%s" % job_id, timeout=30)
        if j.get("job_state") in ("succeeded", "error", "failed", "cancelled", "interrupted"):
            return j
        time.sleep(1)
    return j


def _module_session_ensure(ctx, module, mapping):
    """ensure 幂等：返回 (session_id, owned)。409 输出占用提示后返回 (None, None)。"""
    j = _module_action(ctx, "ensure", module=module, mapping=mapping)
    env = _module_wait_job(j.get("job_id")) if j.get("job_id") else j
    payload = (env.get("result") or {}).get("result") or env.get("result") or {}
    sid = _find_session_id(payload) or _find_session_id(env)
    owned = bool(payload.get("owned", True))
    if not sid:
        return None, None, mask(env)
    return sid, owned, None


def _session_logs_tail(session_id, after=-1, timeout=30):
    """读会话日志。返回 (lines, last_seq, raw)。after=-1 是当前缓冲尾部（≤5000 行），
    真增量必须回传上一轮的 last_seq（wb-serial §3）。
    实机（2026-11-27）行是 dict {seq, ts, dir, text}（dir=TX/RX/EVENT），
    旧版是字符串——统一成字符串渲染（[seq][ts][DIR] text）。"""
    j = get("/api/module-serial/sessions/%s/logs?after=%d" % (session_id, after), timeout=timeout)
    lines = j.get("lines") or []
    norm = []
    for l in lines:
        if isinstance(l, dict):
            norm.append("[%s][%s][%s] %s" % (l.get("seq"), l.get("ts"), l.get("dir"),
                                             str(l.get("text") or "").replace("\r", "")))
        else:
            norm.append(str(l))
    return norm, j.get("last_seq"), j


def _strip_ansi(text):
    return re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", text)


def _rx_lines(lines):
    """从日志行里抽 [RX] 回显（命令输出与业务日志混排，后续按关键字再筛）。"""
    out_lines = []
    for raw in lines:
        if "[RX]" not in raw:
            continue
        out_lines.append(_strip_ansi(raw.split("[RX]", 1)[1]).replace("\r", "").strip())
    return out_lines


def cmd_session_send(ctx, args):
    t0 = time.time()
    module = args.module
    mapping = args.mapping or ("cco-main" if module == "cco" else "sta-main")
    res = {"verdict": None, "mapping_id": mapping, "command": args.text}
    sid, owned, err = _module_session_ensure(ctx, module, mapping)
    if not sid:
        res["verdict"] = "ensure_failed"
        res["detail"] = err
        res["hint"] = "409=串口占用（物理独占非 bug），等释放或换口；不硬抢"
        print(json.dumps(res, ensure_ascii=False, indent=2))
        ctx["exit"] = 1
        return
    res["session_id"] = sid
    res["session_owned"] = owned

    # 记发送前的日志游标（增量读回显的起点；after=-1 是尾部快照不是增量）
    _, last_seq, _ = _session_logs_tail(sid, after=-1)
    mark = last_seq if isinstance(last_seq, int) else -1

    j = _module_action(ctx, "send", session_id=sid, text=args.text, timeout=60)
    env = _module_wait_job(j.get("job_id")) if j.get("job_id") else j
    payload = (env.get("result") or {}).get("result") or env.get("result") or {}
    sent_bytes = (payload.get("result") or {}).get("sent") if isinstance(payload.get("result"), dict) else payload.get("sent")
    res["sent_bytes"] = sent_bytes
    if env.get("job_state") not in ("succeeded", "running"):
        res["verdict"] = "send_failed"
        res["detail"] = mask(env)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        ctx["exit"] = 1
        return

    # 等回显：轮询增量日志直到出现新 RX 行或超时（send 响应只有字节数，回显在日志里）。
    # 回显判定要认"非业务日志行"——持续打印的模块日志（mac_recv_task/aps_mclt…）也是 [RX]，
    # 全算回显会把业务日志误当命令应答（实机 2026-11-27 教训：STA beacon 流把 echo 判成 ok）。
    # 模块业务日志的统一特征：行内有 " | info |" / " | warn |" 源码定位（seq | level | file.c (line)| …）。
    _NOISE = re.compile(r"\d{4,} \| (info|warn|error|debug) \||\.c \(\d+\)|\.h \(\d+\)")
    echo_lines = []
    raw_new_lines = []
    deadline = time.time() + args.wait_echo
    time.sleep(min(1.0, args.wait_echo))
    quiet_rounds = 0
    while time.time() < deadline:
        lines, seq, _ = _session_logs_tail(sid, after=mark)
        if isinstance(seq, int) and seq > mark:
            fresh = [l for l in lines if "[RX]" in l]
            raw_new_lines.extend(_rx_lines(fresh))
            mark = seq
            new_echo = [l for l in _rx_lines(fresh) if not _NOISE.search(l)]
            if new_echo:
                echo_lines.extend(new_echo)
                quiet_rounds = 0
            else:
                quiet_rounds += 1
            # 回显齐全（有新应答行且随后两轮无新应答）→ 提前收口
            if echo_lines and quiet_rounds >= 2:
                break
        else:
            time.sleep(0.8)
    res["last_seq"] = mark
    res["echo_lines"] = echo_lines
    res["echo"] = "\n".join(echo_lines)
    if not echo_lines:
        res["verdict"] = "no_echo"
        res["hint"] = ("等 %ds 无命令回显（窗内 %d 行业务日志已排除）：send 只回字节数、"
                       "回显在会话日志里；无回显可能是纯日志口（reboot 打进哑口）或板子静默"
                       "（先验电源/空行自证 shell，见 wb-flash 坑4）"
                       % (args.wait_echo, len(raw_new_lines)))
    else:
        res["verdict"] = "echo_ok"
    if not args.keep_session and owned:
        st = _module_action(ctx, "stop", session_id=sid)
        env2 = _module_wait_job(st.get("job_id")) if st.get("job_id") else st
        if env2.get("job_state") not in ("succeeded", "running", "queued"):
            st2 = _module_action(ctx, "stop", session_id=sid, force=True)
            env2 = _module_wait_job(st2.get("job_id")) if st2.get("job_id") else st2
        res["session_stop"] = "ok" if env2.get("job_state") in ("succeeded", "running", "queued") else "check-manually"
    print(json.dumps(res, ensure_ascii=False, indent=2))
    ctx["exit"] = 0 if res["verdict"] == "echo_ok" else 1


def cmd_session_log(ctx, args):
    sid = args.session_id
    if not sid:
        module = args.module
        mapping = args.mapping or ("cco-main" if module == "cco" else "sta-main")
        sid, owned, err = _module_session_ensure(ctx, module, mapping)
        if not sid:
            print("❌ ensure 失败: %s" % json.dumps(err, ensure_ascii=False)[:300], file=sys.stderr)
            ctx["exit"] = 1
            return
    lines, seq, raw = _session_logs_tail(sid, after=-1)
    out(ctx, "session=%s last_seq=%s 本轮返回 %d 行（after=-1 是尾部快照；增量请回传该 last_seq）"
        % (sid, seq, len(lines)))
    shown = lines[-args.tail:] if args.tail else lines
    for l in shown:
        out(ctx, "  %s" % l[:400])
    if args.grep:
        out(ctx, "—— grep 过滤（本地再筛，不另发请求）——")
        pat = re.compile(args.grep, re.IGNORECASE)
        hits = [l for l in lines if pat.search(l)]
        out(ctx, "命中 %d 行" % len(hits))
        for l in hits[-args.tail:]:
            out(ctx, "  %s" % l[:400])


# 板身份识别（wb-serial §2.5，判据表固化）：version/fcversion 两端都有；
# temperature 行只在 v7 分支编译 → 固件分支代理判据（v2/v7 不能互升）。
_FIELD_PATTERNS = {
    "software": re.compile(r"Software\s*:\s*(\S+)"),
    "build_time": re.compile(r"Build time\s*:\s*(.+?)\s*$", re.MULTILINE),
    "hardware": re.compile(r"Hardware\s*:\s*(\S+)"),
    "hversion": re.compile(r"hversion\s*:\s*([0-9a-fA-F]+)"),
    "sversion": re.compile(r"(?<!fc )sversion\s*:\s*([0-9a-fA-F]+)"),
    "ver_date": re.compile(r"(?<!fc )ver_date\s*:\s*((?:\d{2}|\d{4})-\d{1,2}-\d{1,2})"),
    "diqu_mode": re.compile(r"diqu mode\s*:\s*([0-9a-fA-F]+)"),
    "diqu_name": re.compile(r"diqu name\s*:\s*(\S+)"),
    "fc_sversion": re.compile(r"fc sversion\s*:\s*([0-9a-fA-F]+)"),
    "fc_ver_date": re.compile(r"fc ver[\s_]*date\s*:\s*(\d{4}-\d{1,2}-\d{1,2})"),
    "temperature": re.compile(r"temperature\s*:\s*(-?\d+)"),
}


def _normalise_date(value):
    y, m, d = value.split("-")
    if len(y) == 2:
        y = "20" + y
    return "%s-%d-%d" % (y, int(m), int(d))


def _parse_identity(lines):
    joined = "\n".join(lines)
    result = {}
    for name, pat in _FIELD_PATTERNS.items():
        m = pat.search(joined)
        if not m:
            continue
        v = m.group(1).strip()
        if name in ("ver_date", "fc_ver_date"):
            try:
                v = _normalise_date(v)
            except ValueError:
                pass
        result[name] = v
    result["firmware_branch"] = "v7" if "temperature" in result else "v2"
    result["hardware_generation_inferred"] = result["firmware_branch"]
    result["inference_basis"] = (
        "fcversion 输出了 temperature 行（该行仅存在于 #if defined(VENUS_V7) 分支）"
        if "temperature" in result
        else "fcversion 未输出 temperature 行（v2 分支不编入该行）"
    ) + "；v2/v7 固件不能互升，固件分支可作硬件代次的代理判据"
    return result


def _find_session_log_file(root, mapping):
    """按 mapping_id 筛本模块自己的会话日志（全局取最新会读到别的板子——beacon 刷 mtime）。"""
    d = os.path.join(root, "data", "logs", "模块")
    best = None
    for dirpath, _dirs, files in os.walk(d):
        for f in files:
            if f.endswith(".log") and ("[%s-" % mapping) in f:
                p = os.path.join(dirpath, f)
                if best is None or os.path.getmtime(p) > os.path.getmtime(best):
                    best = p
    return best


def cmd_session_identify(ctx, args):
    res = {"verdict": None, "mapping_id": args.mapping}
    ok, port, verify = _preflight_port(args.mapping, no_open=True)
    if not ok:
        res["verdict"] = "port_unusable"
        res["errors"] = (port or {}).get("errors")
        res["hint"] = "目标口不可过线，先修桥别硬开"
        print(json.dumps(res, ensure_ascii=False, indent=2))
        ctx["exit"] = 1
        return
    module = "cco" if args.mapping.startswith("cco") else "sta"
    sid, owned, err = _module_session_ensure(ctx, module, args.mapping)
    if not sid:
        res["verdict"] = "ensure_failed"
        res["detail"] = err
        print(json.dumps(res, ensure_ascii=False, indent=2))
        ctx["exit"] = 1
        return
    res["session_id"] = sid
    res["session_owned"] = owned
    try:
        for cmd_txt in ("version", "fcversion"):
            _module_action(ctx, "send", session_id=sid, text=cmd_txt)
            time.sleep(3.0)  # 回显落在会话日志；实测 1s 内多半回，3s 稳妥
        root = workbench_root()
        log_path = _find_session_log_file(root, args.mapping) if root else None
        if not log_path:
            res["verdict"] = "no_log"
            res["hint"] = "找不到 %s 的会话日志（WORKBENCH_ROOT 未解析？）" % args.mapping
            print(json.dumps(res, ensure_ascii=False, indent=2))
            ctx["exit"] = 1
            return
        res["log"] = log_path
        lines, _seq, _raw = _session_logs_tail(sid, after=-1)
        identity = _parse_identity(_rx_lines(lines))
        identity["mapping_id"] = args.mapping
        identity["session_id"] = sid
        identity["log"] = log_path
        res["identity"] = identity
        if not identity.get("software") and not identity.get("sversion"):
            res["verdict"] = "no_echo"
            res["hint"] = ("没抓到 version 回显：控制台可能不可交互（纯日志口）。"
                           "先发空行自证 shell（有提示符回显）再重试；多次仍哑 → 别急着定性，"
                           "同口同件一败一成有先例（wb-flash 坑4）")
        else:
            res["verdict"] = "identified"
        print(json.dumps(res, ensure_ascii=False, indent=2))
        ctx["exit"] = 0 if res["verdict"] == "identified" else 1
    finally:
        if owned and not args.keep_session:
            st = _module_action(ctx, "stop", session_id=sid)
            env2 = _module_wait_job(st.get("job_id")) if st.get("job_id") else st
            if env2.get("job_state") not in ("succeeded", "running", "queued"):
                _module_action(ctx, "stop", session_id=sid, force=True)


def cmd_session_stop(ctx, args):
    st = _module_action(ctx, "stop", session_id=args.session_id, force=False)
    env = _module_wait_job(st.get("job_id")) if st.get("job_id") else st
    ok_state = env.get("job_state") in ("succeeded", "running", "queued")
    if ctx.get("json"):
        out(ctx, json.dumps(mask({"verdict": "ok" if ok_state else "need_force",
                                  "job_state": env.get("job_state")}), ensure_ascii=False))
        ctx["exit"] = 0 if ok_state else 1
        return
    if ok_state:
        out(ctx, "✅ stop 已受理（v2 stop job 可能停在 waiting/running——已知不收敛点，"
                 "以物理串口是否释放为准：verify 里该口 in_use=false + open_ok=true）")
        ctx["exit"] = 0
        return
    out(ctx, "❌ 普通 stop 未过（%s）：%s" % (env.get("job_state"),
                                             json.dumps(mask(env), ensure_ascii=False)[:200]))
    out(ctx, "   409「会话仍有活动观察任务」：先查活动观察；历史残留观察挡路时直接 --force（多次先例）")
    ctx["exit"] = 1


# ---------------------------------------------------------------- wb listener（侦听台域，wb-listener 固化）
#
# 判据来源（wb-listener/SKILL.md，脚本化前原文小节）：
#   §2 建索引：入口是 /api/listener/logs/open（8790 网关路径）；/api/logs/open 是子应用内部裸路径，
#      经网关 404——CLI 只用对的那个。202 异步 → 轮询 logs/status 到完成。
#   §2.1 可索引性：帧数=0 且 text_count>0 → 该文件不含 7E 帧，帧索引不适用（别怀疑数据）；
#      CCO 模块文本日志建出来必然 帧数≈0。
#   §3.1 帧分页：limit 1–500；游标 after_id=上一页最后一条 frame_id（不是 offset 累加）。
#   §0/§6 互斥与红线：串口采集中建索引 409（先 listener/stop）；索引库只读；用完即停。
#   §3.2 断跳追踪：202 → 轮询 → result.report；msg_seq 匹配的是业务头物化值，
#      与页面展示的 MAC 层 Msdu_seq 不同源——照页面值查必 0 命中，默认留空聚合。

LISTENER_V1 = "/api/ai/v1/listener"


def listener_req(method, path, body=None, timeout=60):
    """v1 listener 面：GET 走 _v1_get（401 自愈重签）；POST 带 token，401 一次性重签重试。"""
    data = json.dumps(body).encode() if body is not None else None
    if method == "GET":
        return _v1_get(path, ["listener:ensure", "listener:stop", "listener:trace", "evidence:read"],
                       timeout=timeout)
    tok = _token(["listener:ensure", "listener:stop", "listener:trace", "evidence:read"])
    r = urllib.request.Request(BASE + path, data=data, method=method,
                               headers={"Content-Type": "application/json",
                                        "Authorization": "Bearer " + tok} if tok else {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        if e.code == 401:
            _TOKEN_STATE["value"] = ""
            try:
                os.remove(_ADMIN_CACHE)
            except OSError:
                pass
            tok2 = _token(["listener:ensure", "listener:stop", "listener:trace", "evidence:read"])
            r2 = urllib.request.Request(BASE + path, data=data, method=method,
                                        headers={"Content-Type": "application/json",
                                                 "Authorization": "Bearer " + tok2} if tok2 else {"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(r2, timeout=timeout) as resp:
                    return json.loads(resp.read().decode())
            except Exception:
                pass  # 落到下面的原样返回 401 分支（由调用方按 hint 解释）
        try:
            payload = json.loads(e.read().decode())
        except Exception:
            payload = {"detail": str(e)}
        payload.setdefault("http_error", e.code)
        return payload
    except Exception as ex:
        raise WbError("conn", "工作台不在线（%s 连接失败：%s）。启动见 wb-base §1.2。" % (BASE, ex), 3)


def cmd_listener_index(ctx, args):
    """对任意可读路径建索引（离线排查标准入口），轮询到完成并给可索引性判定。"""
    path = os.path.abspath(os.path.expanduser(args.path))
    if not os.path.isfile(path):
        raise WbError("usage", "日志文件不存在: %s" % path, 2)
    j = post("/api/listener/logs/open", {"path": path}, timeout=60)  # 网关路径；裸路径经 8790 会 404
    if j.get("http_error"):
        out(ctx, "❌ 建索引受理失败（%s）: %s" % (j.get("http_error"), json.dumps(j, ensure_ascii=False)[:300]))
        if j.get("http_error") == 409:
            out(ctx, "   409 串口采集中互斥：先 wb listener stop（或 POST /api/ai/v1/listener/stop）再建索引")
        ctx["exit"] = 1
        return
    if not ctx.get("json"):
        out(ctx, "⏳ 已受理，轮询到完成…")
    deadline = time.time() + args.timeout
    while True:
        st = get("/api/listener/logs/status", timeout=30)
        state = st.get("state")
        # 实机状态机：idle(未开始) → completed(完成) / error；completed 即终态
        if state in ("idle", "completed", "error") or time.time() >= deadline:
            break
        time.sleep(1.0)
    idx = st.get("index_id")
    res = {"index_id": idx, "state": state,
           "frames": st.get("frame_count"), "lines": st.get("line_count"),
           "text_lines": st.get("text_count"), "untimed_frames": st.get("untimed_count"),
           "error_count": st.get("error_count"), "source_path": st.get("source_path"),
           "progress": st.get("progress")}
    if ctx.get("json"):
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        out(ctx, "✅ 索引完成 index_id=%s state=%s" % (idx, state))
        out(ctx, "   帧数=%s 总行数=%s 非帧文本行=%s 无时钟帧=%s 解析错误帧=%s"
            % (st.get("frame_count"), st.get("line_count"), st.get("text_count"),
               st.get("untimed_count"), st.get("error_count")))
        frames = st.get("frame_count") or 0
        text = st.get("text_count") or 0
        if frames == 0 and text > 0:
            out(ctx, "   ⚠️ 帧数=0 且全是文本行：该文件不含成对 7E 帧，帧索引不适用（别怀疑数据坏了；"
                     "CCO 模块文本日志就是这种，按关键字翻用 grep/离线脚本）")
        elif frames == 0:
            out(ctx, "   ⚠️ 帧数=0：检查文件是不是空采集")
        elif text:
            out(ctx, "   注：另有 %d 条非帧文本行未入索引（正常，不影响帧查询）" % text)
        out(ctx, "   下一步: wb listener frames --index %s [--nid …] [--start 10:00 --end 10:10]" % idx)
    if state == "error":
        ctx["exit"] = 1
    return res


def cmd_listener_indexes(ctx, args):
    j = listener_req("GET", LISTENER_V1 + "/indexes", timeout=30)
    if ctx.get("json"):
        print(json.dumps(mask(j), ensure_ascii=False, indent=2))
        return
    if j.get("http_error"):
        out(ctx, "❌ %s: %s" % (j.get("http_error"), json.dumps(j, ensure_ascii=False)[:300]))
        if j.get("http_error") == 401:
            out(ctx, "   v1 业务端点即使 local_full 也要 Bearer；token 已自动重签仍 401 → admin key 拿不到"
                     "（非本机？）：export WORKBENCH_AI_ADMIN_KEY 后重跑")
        ctx["exit"] = 1
        return
    idxs = j.get("indexes") or j.get("items") or j if isinstance(j, list) else j.get("indexes") or []
    if isinstance(j, dict) and j.get("indexes"):
        idxs = j["indexes"]
    out(ctx, "%d 个索引" % len(idxs))
    for i in idxs[:args.limit]:
        if isinstance(i, dict):
            out(ctx, "  %s  frames=%s  %s" % (i.get("index_id") or i.get("id"),
                                              i.get("frame_count"), i.get("source_path") or i.get("path") or ""))
        else:
            out(ctx, "  %s" % i)


def cmd_listener_frames(ctx, args):
    if not args.index:
        raise WbError("usage", "缺 --index（不知道 index_id 时先 wb listener indexes 列出）", 2)
    qs = ["limit=%d" % min(500, max(1, args.limit))]
    if args.offset is not None:
        qs.append("offset=%d" % args.offset)
    for k, v in (("nid", args.nid), ("query", args.query), ("after_id", args.after_id)):
        if v:
            qs.append("%s=%s" % (k, v))
    if args.start:
        qs.append("start_time=%s" % args.start)
    if args.end:
        qs.append("end_time=%s" % args.end)
    if getattr(args, "fields", None):
        qs.append("fields=%s" % args.fields)
    j = listener_req("GET", "%s/indexes/%s/frames?%s" % (LISTENER_V1, args.index, "&".join(qs)), timeout=60)
    if ctx.get("json"):
        print(json.dumps(mask(j), ensure_ascii=False, indent=2))
        return
    if j.get("http_error"):
        out(ctx, "❌ 帧查询失败（%s）: %s" % (j.get("http_error"), json.dumps(j, ensure_ascii=False)[:300]))
        if j.get("http_error") == 401:
            out(ctx, "   v1 业务端点即使 local_full 也要 Bearer（wb-base §2.3）")
        ctx["exit"] = 1
        return
    items = j.get("frames") or j.get("items") or j.get("entries") or []
    total = j.get("total") or len(items)
    out(ctx, "✅ %d 条（命中合计 %s）" % (len(items), total))
    if getattr(args, "fields", None):
        # 投影模式：响应是平铺列，不套 summary；一行一帧，列间用 | 分隔
        cols = [c.strip() for c in args.fields.split(",") if c.strip()]
        for f in items:
            if not isinstance(f, dict):
                out(ctx, "  %s" % str(f)[:300])
                continue
            cells = ["%s=%s" % (c, f.get(c)) for c in cols]
            out(ctx, "  id=%s %s" % (f.get("frame_id"), " | ".join(cells)))
        return
    for f in items:
        if not isinstance(f, dict):
            out(ctx, "  %s" % str(f)[:300])
            continue
        # 实机行形状：frame_id/sequence/log_time/byte_length/summary(+深度解析字段随 parse_backend)
        out(ctx, "  [%s] id=%s len=%s%s"
            % (f.get("log_time"), f.get("frame_id"), f.get("byte_length"),
               (" nid=%s" % (f.get("NID") or f.get("nid"))) if (f.get("NID") or f.get("nid")) else ""))
        sm = str(f.get("summary") or "")[:220]
        if sm:
            out(ctx, "      %s" % sm)
        if f.get("parse_error") and f.get("parse_error") not in ("None", "none", ""):
            out(ctx, "      ⚠️ parse_error=%s" % str(f.get("parse_error"))[:120])
    hint = None
    if items and isinstance(items[-1], dict):
        hint = items[-1].get("frame_id")
    cursor = j.get("after_id") or hint
    if (j.get("has_more") or (total and len(items) < total and items)) and cursor:
        out(ctx, "   翻页: --after-id %s（游标=响应 after_id 或上一页最后一条 frame_id；limit 上限 500）" % cursor)


def cmd_listener_trace(ctx, args):
    """断跳追踪：一轮业务（如并发抄表 0003）从发出→ACK/响应→接收，断在哪一跳。
    实机（2026-11-27）：受理回 operation 信封（operation_id/state），结果在其 result.report；
    轮询用 GET /api/ai/v1/operations/{id}（wait 端点回空 result，用快照端点）。"""
    feature = {"app_id": args.app_id}
    if args.msg_seq:
        feature["msg_seq"] = args.msg_seq
    if args.nid:
        feature["nid"] = args.nid
    if args.dst_tei:
        feature["dst_tei"] = args.dst_tei
    if args.frm_type:
        feature["frm_type"] = args.frm_type
    if args.raw_contains:
        feature["app_raw_contains"] = args.raw_contains
    body = {"scope": args.scope, "feature": feature}
    if args.live:
        body["window"] = {"mode": "live"}
    else:
        if not (args.start and args.end):
            raise WbError("usage", "回放模式要 --start/--end（HH:MM:SS）；只盯新帧用 --live", 2)
        body["window"] = {"mode": "time_range", "start_time": args.start, "end_time": args.end}
    j = listener_req("POST", LISTENER_V1 + "/traces", body, timeout=60)
    if j.get("http_error"):
        out(ctx, "❌ 追踪受理失败（%s）: %s" % (j.get("http_error"), json.dumps(j, ensure_ascii=False)[:300]))
        if j.get("http_error") == 422:
            out(ctx, "   422：scope=flow 必须给 --msg-seq（且取值来自单帧详情 feature_hint，"
                     "不是页面展示的 MAC 层 Msdu_seq——照页面值查必 0 命中）")
        ctx["exit"] = 1
        return
    op_id = j.get("operation_id") or j.get("trace_id")
    trace_id = j.get("trace_id")
    if not ctx.get("json"):
        out(ctx, "⏳ operation=%s 已受理（state=%s），轮询到终态…" % (op_id, j.get("state")))
    deadline = time.time() + args.timeout
    report = None
    while time.time() < deadline:
        t = get("/api/ai/v1/operations/%s" % op_id, timeout=30) if op_id else {}
        state = t.get("state")
        res = t.get("result") or {}
        rep = None
        if isinstance(res, dict):
            rep = res.get("report")
            if not rep and isinstance(res.get("result"), dict):
                rep = res["result"].get("report")
        if rep:
            report = rep
            trace_id = trace_id or rep.get("trace_id")
            break
        if state in ("error", "failed"):
            out(ctx, "❌ 追踪失败: %s" % json.dumps(mask(t), ensure_ascii=False)[:400])
            ctx["exit"] = 1
            return
        time.sleep(1.5)
    if report is None:
        out(ctx, "⏱ 等待超时仍未出报告（live 模式等新帧可能超窗）：再等或缩小时间窗；"
                 "句柄 id=%s 可手工查" % (trace_id or op_id))
        ctx["exit"] = 1
        return
    summary = report.get("summary") or {}
    rounds = report.get("rounds") or []
    if ctx.get("json"):
        print(json.dumps(mask({"trace_id": trace_id, "summary": summary, "report": report}),
                         ensure_ascii=False, indent=2))
        ctx["exit"] = 0
        return
    out(ctx, "✅ 断跳报告（app_id=%s scope=%s trace_id=%s）" % (args.app_id, args.scope, trace_id))
    out(ctx, "  轮次=%s 表计=%s 全链=%s 无ACK=%s 无响应=%s 否认=%s 无确认=%s 坏帧=%s"
        % (summary.get("rounds"), summary.get("meters"), summary.get("full_chain"),
           summary.get("no_ack"), summary.get("no_response"), summary.get("denied"),
           summary.get("no_confirm"), summary.get("bad_frames")))
    if not rounds:
        out(ctx, "  时间窗内没有匹配该特征的轮次（0 轮次）：换特征/扩窗，或先用 frames --query 找帧"
                 "再从单帧详情 feature_hint 反推特征")
    for r in rounds[:args.max_rounds]:
        for fl in r.get("flows") or []:
            chain = fl.get("chain") or fl.get("states") or fl
            out(ctx, "  %s flow=%s → %s" % (r.get("cluster") or r.get("start_time") or "",
                                            fl.get("key") or fl.get("nid") or "?",
                                            json.dumps(chain, ensure_ascii=False)[:200]))
        mt = r.get("meter_table") or {}
        if mt:
            out(ctx, "  表地址分类: ok=%s denied=%s missing=%s"
                % (len(mt.get("ok") or []), len(mt.get("denied") or []), len(mt.get("missing") or [])))
    out(ctx, "  完整报告 JSON: 加 --json 重跑；坏帧只计数不参与判定")


def cmd_listener_stop(ctx, args):
    j = listener_req("POST", LISTENER_V1 + "/stop", {"force": args.force}, timeout=60)
    if ctx.get("json"):
        print(json.dumps(mask(j), ensure_ascii=False, indent=2))
        ctx["exit"] = 0 if not j.get("http_error") else 1
        return
    if j.get("http_error"):
        out(ctx, "❌ stop 失败（%s）: %s" % (j.get("http_error"), json.dumps(j, ensure_ascii=False)[:300]))
        ctx["exit"] = 1
        return
    out(ctx, "✅ 侦听台已停，串口释放（离线时 resource 回退 listener-main，窄授权两者都要有）")


# ---------------------------------------------------------------- wb simcon（模拟集中器域，wb-simcon 固化）
#
# 判据来源（wb-simcon/SKILL.md，脚本化前原文小节）：
#   §1 红线：mapping_id 必显式，绝不自动选口（不传自选 /dev/ttyS0 报 EIO）——本组命令 --mapping 默认 simcon，
#      永远把显式 mapping_id 放进请求体，代码保证红线。
#   §2.2/§9 红线 5：先 build 预检再 step/verify——verify 链内置 build 步骤（0 帧 0 串口暴露缺参）。
#   §2.4：pass 两种含义（无 expect=仅下发；有 expect=匹配成功）——输出 pass_kind 字段区分。
#   §8：提交前查 lease（held=true 别提，no_queue_reject 无人排队）——verify 链内置；409 输出占用者。
#   §8.1：verify 240s 总超时硬闸、强杀后僵尸会话（lease 空闲但口被占 → close 释放）。

SIMCON_V1 = "/api/ai/v1/simcon"  # AI 面（带 token；local_full 下 v1 仍要 Bearer，见 wb-base §2.3）
SIMCON_DIRECT = "/api/simcon"    # 直连面（无 Bearer：build/responders/status）


SIMCON_SCOPES = ["simcon:verify", "simcon:send", "simcon:read", "evidence:read"]


def simcon_req(method, path, body=None, timeout=60):
    """simcon AI 面请求：v1 即使本机也要 Bearer（local_full 免 token 只对 v2 生效）。
    token 走自动链（环境变量>缓存>自签），401 清缓存重签重试一次（本机自愈）。"""
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json"}
    tok = _token(SIMCON_SCOPES)
    if tok:
        headers["Authorization"] = "Bearer " + tok

    def _go(t):
        r = urllib.request.Request(BASE + path, data=data, method=method, headers=dict(t))
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return json.loads(resp.read().decode())

    try:
        return _go(headers)
    except urllib.error.HTTPError as e:
        if e.code == 401:
            _TOKEN_STATE["value"] = ""
            try:
                os.remove(_ADMIN_CACHE)
            except OSError:
                pass
            tok2 = _token(SIMCON_SCOPES)
            if tok2 and tok2 != tok:
                h2 = dict(headers)
                h2["Authorization"] = "Bearer " + tok2
                try:
                    return _go(h2)
                except urllib.error.HTTPError as e2:
                    e = e2
                except Exception as ex:
                    raise WbError("conn", "工作台不在线：%s" % ex, 3)
        try:
            payload = json.loads(e.read().decode())
        except Exception:
            payload = {"detail": str(e)}
        payload.setdefault("http_error", e.code)
        return payload
    except Exception as ex:
        raise WbError("conn", "工作台不在线（%s 连接失败：%s）。启动见 wb-base §1.2。" % (BASE, ex), 3)


def _simcon_lease():
    """查 simcon 口占用（只读不阻塞）。v2 lease；404/无路由回退直连面 status。"""
    j = get("/api/ai/v2/simcon/lease", timeout=15)
    if j.get("http_error") in (404, 401):
        st = get(SIMCON_DIRECT + "/status", timeout=15)
        if st.get("http_error"):
            return j  # 保持 lease 原样（401 提示补 token）
        return {"held": bool(st.get("open")), "holder": {"kind": "direct_session"} if st.get("open") else None,
                "policy": "no_queue_reject", "fallback": "direct_status", "status": st}
    return j


def _simcon_lease_block(ctx, force=False):
    """提交前闸门：held=true 时输出占用者并拒绝（no_queue_reject：被拒就等，不排队不盲重试）。
    force=True 跳过闸门（人工确认要排队撞时用，不推荐）。"""
    lease = _simcon_lease()
    if lease.get("held") and not force:
        h = lease.get("holder") or {}
        out(ctx, "❌ simcon 口被占（policy=%s）：kind=%s actor=%s operation=%s started=%s elapsed=%ss"
            % (lease.get("policy"), h.get("kind"), h.get("actor"), h.get("operation_id"),
               h.get("started_at"), h.get("elapsed_seconds")))
        out(ctx, "   没有人替你排队：等 elapsed 量级结束后再提交；§8.1 僵尸会话（lease 空闲但提交报口占用）"
                 "用 wb simcon close 释放")
        ctx["verdict"] = "port_busy"
        return False
    return True


def cmd_simcon_lease(ctx, args):
    lease = _simcon_lease()
    if ctx.get("json"):
        out(ctx, json.dumps(mask(lease), ensure_ascii=False))
        ctx["exit"] = 1 if lease.get("held") else 0
        return
    if lease.get("http_error"):
        out(ctx, "❌ lease 查询失败: %s" % json.dumps(mask(lease), ensure_ascii=False)[:300])
        if lease.get("http_error") == 401:
            out(ctx, "   v1/v2 simcon 面 401：token 已自动重签仍 401 → admin key 拿不到（非本机？）；"
                     "本机自用不应出现，见 wb.py 头注")
        ctx["exit"] = 1
        return
    if lease.get("held"):
        h = lease.get("holder") or {}
        out(ctx, "⛔ simcon 口占用中（policy=%s）" % lease.get("policy"))
        out(ctx, "   kind=%s actor=%s operation=%s elapsed=%ss"
            % (h.get("kind"), h.get("actor"), h.get("operation_id"), h.get("elapsed_seconds")))
        out(ctx, "   被拒就等或改时段，不并发重试（no_queue_reject：没人替你排队）")
        ctx["exit"] = 1
    else:
        out(ctx, "✅ simcon 口空闲（policy=%s），可提交" % lease.get("policy"))


def cmd_simcon_build(ctx, args):
    afn, fn = _validate_afn_fn(args.afn, args.fn, "build")
    params = json.loads(args.params) if args.params else {}
    body = {"afn": afn, "fn": fn, "params": params, "direction": args.direction,
            "profile": args.profile, "seq": args.seq}
    j = post(SIMCON_DIRECT + "/build", body, timeout=30)  # 直连面无 Bearer
    if ctx.get("json"):
        out(ctx, json.dumps(mask(j), ensure_ascii=False))
        ctx["exit"] = 0 if not j.get("http_error") else 1
        return
    if j.get("http_error"):
        out(ctx, "❌ 构帧失败（%s）: %s" % (j.get("http_error"), json.dumps(j, ensure_ascii=False)[:400]))
        if j.get("http_error") == 422:
            out(ctx, "   「缺少参数 X」= params 键不全（键集合由 afn/fn 构帧契约决定）。"
                     "在这一步暴露代价是 0 帧 0 串口；参数语义见知识库该 afn/fn 帧卡。")
        ctx["exit"] = 1
        return
    out(ctx, "✅ 构帧预览 OK（只算字节，未触串口）: length=%s" % j.get("length"))
    out(ctx, "   hex: %s" % j.get("hex"))
    out(ctx, "   下一步: wb simcon step --afn %s --fn %s（单步）或 verify --steps-file（任务）" % (afn, fn))


def _simcon_step_result(ctx, j):
    """step 同步结果判读：pairing/deny/bystanders、两种 pass（wb-simcon §2.4）。
    v1 实机响应把业务数据包在 result 层（{result:{run_id,step,...}, operation_id}），先解包。
    实机实测（2026-11-27）：step 键只有 index/name/sent_hex/matched/parsed/reason/result；
    「两种 pass」的机器判据 = matched 是否非空（非空=匹配成功，null=仅下发）；
    pairing/deny/bystanders 仅在 auto_expect/否认/插播场景出现，出现就透出。"""
    inner = j.get("result") if isinstance(j.get("result"), dict) else {}
    st = inner.get("step") or j.get("step") or {}
    result = j.get("result") if isinstance(j.get("result"), str) else None
    result = result or st.get("result")
    res = {"result": result}
    if st.get("matched") or st.get("pairing"):
        res["pass_kind"] = "matched"
        res["pairing"] = st.get("pairing")
        res["matched"] = st.get("matched")
    else:
        res["pass_kind"] = "send_only"
    if st.get("deny"):
        res["deny"] = st["deny"]
    if st.get("bystanders"):
        res["bystanders"] = st["bystanders"]
    res["_step"] = st
    return res


def cmd_simcon_step(ctx, args):
    if not _simcon_lease_block(ctx):
        ctx["exit"] = 1
        return
    body = {"mapping_id": args.mapping, "client_request_id": args.client_request_id
            or ("step-%d" % int(time.time() * 1000))}
    if args.profile:
        body["profile"] = args.profile
    if args.recv_only:
        if args.send:
            raise WbError("usage", "send 与 --recv-only 二选一（等一帧时不发送）", 2)
        afn, fn = _validate_afn_fn(args.expect_afn, args.expect_fn, "expect")
        if afn is None or fn is None:
            raise WbError("usage", "--recv-only 必给 --expect-afn/--expect-fn（等错目标会白等）", 2)
        body["recv_only"] = True
        body["expect"] = {"afn": afn, "fn": fn}
        body["expect_timeout"] = args.expect_timeout
    else:
        if not args.send:
            raise WbError("usage", "缺 send：用 --send \"<afn> <fn> [json参数]\"（如 --send \"10 F230 {}\"）"
                                   "或 --recv-only 只等一帧", 2)
        parts = args.send.split(None, 2)
        if len(parts) < 2:
            raise WbError("usage", "--send 格式：<afn> <fn> [params JSON]，如 \"10 F230 {\\\"task_id\\\":1}\"", 2)
        afn, fn = _validate_afn_fn(parts[0], parts[1], "send")
        params = json.loads(parts[2]) if len(parts) > 2 else {}
        if not args.no_build_first:
            _self_build_check(ctx, afn, fn, params, args.profile)
        body["send"] = {"afn": afn, "fn": fn, "params": params}  # ADR-5：只收 afn/fn+params，raw 直接报错
        if args.expect_afn or args.expect_fn:  # send 也能带 expect：判「对端有没有反应」（§2.4）
            e_afn, e_fn = _validate_afn_fn(args.expect_afn, args.expect_fn, "expect")
            body["expect"] = {"afn": e_afn, "fn": e_fn}
        if args.expect_timeout:
            body["expect_timeout"] = args.expect_timeout
    j = simcon_req("POST", SIMCON_V1 + "/step", body, timeout=(args.expect_timeout or 30) + 60)
    res = _simcon_step_result(ctx, j)
    if ctx.get("json"):
        out(ctx, json.dumps(mask({"request": mask(body), "response": mask(j), "judged":
                                  {k: v for k, v in res.items() if k != "_step"}}), ensure_ascii=False))
        ctx["exit"] = 0 if res.get("result") == "pass" else 1
        return
    if j.get("http_error"):
        out(ctx, "❌ step 失败（%s）: %s" % (j.get("http_error"), json.dumps(mask(j), ensure_ascii=False)[:400]))
        if j.get("http_error") == 422:
            out(ctx, "   422 构帧缺参：先 wb simcon build 预检（0 帧代价），补齐 params 再来")
        elif j.get("http_error") == 409:
            out(ctx, "   409 口占用/幂等冲突：等对方释放，不硬抢不并发重试")
        ctx["exit"] = 1
        return
    st = res.get("_step") or {}
    if res.get("result") == "pass":
        if res.get("pass_kind") == "matched":
            out(ctx, "✅ pass（pass_kind=matched，对端应答已匹配）")
            out(ctx, "   matched: %s" % res.get("matched"))
        else:
            out(ctx, "⚠️ pass（pass_kind=send_only，仅下发无接收断言）——只证明帧发出去了，"
                     "不证明对端反应；要判对端必须带 expect")
        for b in res.get("bystanders") or []:
            out(ctx, "   插播帧: %s" % json.dumps(b, ensure_ascii=False)[:200])
        ctx["exit"] = 0
    else:
        reason = st.get("reason") or ""
        out(ctx, "❌ %s: %s" % (res.get("result") or "fail", reason or
                                json.dumps(mask(st or j), ensure_ascii=False)[:400]))
        if res.get("deny"):
            out(ctx, "   否认帧: %s" % json.dumps(res["deny"], ensure_ascii=False)[:200])
        if "未收到期望帧" in str(reason):
            unmatched = st.get("received_hex") or []
            out(ctx, "   超时未匹配是业务事实不是故障：窗内收到 %d 帧但特征不符"
                     "（如「AFN 不匹配: 期望0x06, 实际0x14」）；无差异=窗内没帧，查链路/上报周期" % len(unmatched))
            for h in unmatched[:3]:
                out(ctx, "   窗内帧: %s" % h)
        ctx["exit"] = 1


def _self_build_check(ctx, afn, fn, params, profile):
    """verify 链内置的 build 预检：缺参在 0 帧 0 串口阶段暴露（wb-simcon §2.2）。"""
    body = {"afn": afn, "fn": fn, "params": params, "direction": "down"}
    if profile:
        body["profile"] = profile
    j = post(SIMCON_DIRECT + "/build", body, timeout=30)
    if j.get("http_error"):
        raise WbError("build", "build 预检失败（未触串口）：%s。先补齐 params（缺参措辞见响应）再提交。"
                      % json.dumps(j, ensure_ascii=False)[:300], 1)
    return j


def _simcon_steps_from_args(args):
    """从 --steps-file / --step 收集 steps[]；顺便对每个 send 做 build 预检。"""
    steps = []
    if args.steps_file:
        raw = json.load(open(os.path.abspath(os.path.expanduser(args.steps_file))))
        steps = raw.get("steps") if isinstance(raw, dict) else raw
        if not isinstance(steps, list) or not steps:
            raise WbError("usage", "steps 文件要给非空 steps[] 数组（每项含 name + send/wait_mclt_stored/read_mclt_11e3）", 2)
    if args.step:
        for one in (args.step if isinstance(args.step, list) else [args.step]):
            parts = one.split(None, 2)
            if len(parts) < 2:
                raise WbError("usage", '--step 格式："<afn> <fn> [params JSON]" 或 "<afn> <fn>"（无参），'
                                       '如 --step "10 F230 {\\"task_id\\\":1}"', 2)
            afn, fn = _validate_afn_fn(parts[0], parts[1], "--step")
            params = json.loads(parts[2]) if len(parts) > 2 else {}
            steps.append({"name": args.name or ("s%d" % (len(steps) + 1)), "send": {"afn": afn, "fn": fn, "params": params}})
    for i, s in enumerate(steps):
        send = s.get("send") or {}
        if send:
            afn, fn = _validate_afn_fn(send.get("afn"), send.get("fn"), "steps[%d].send" % i)
            send["afn"], send["fn"] = afn, fn
    return steps


def cmd_simcon_verify(ctx, args):
    t0 = time.time()
    res = {"verdict": None, "mapping_id": args.mapping}
    ctx["verdict"] = res["verdict"]

    # ① lease 闸门（held=true 拒提；no_queue_reject）
    if not _simcon_lease_block(ctx, force=args.force):
        res["verdict"] = "port_busy"
        res["hint"] = "等占用者到终态再提交；僵尸会话（提交报口占用但 lease 空闲）用 wb simcon close"
        print(json.dumps(res, ensure_ascii=False, indent=2))
        ctx["exit"] = 1
        return

    # ② steps 收集 + 逐 send 规范化
    steps = _simcon_steps_from_args(args)
    if not steps:
        raise WbError("usage", "需要 --step 或 --steps-file（steps 非空，逐项含 send）", 2)

    # ③ build 预检每个 send（缺参 0 帧暴露；服务端 422「构帧失败:缺少参数 X」就不会死在链路上）
    builds = []
    for s in steps:
        send = s.get("send")
        if send:
            try:
                builds.append({"step": s.get("name"), "ok": True,
                               **_self_build_check(ctx, send["afn"], send["fn"], send.get("params") or {}, args.profile)})
            except WbError as e:
                res["verdict"] = "build_failed"
                res["step"] = s.get("name")
                res["error"] = str(e)
                res["hint"] = "参数不全死在预检（0 帧 0 串口）是正确姿势；补齐 params 再提交"
                print(json.dumps(res, ensure_ascii=False, indent=2))
                ctx["exit"] = 1
                return
    res["build_preview"] = [{"step": b.get("step"), "length": b.get("length")} for b in builds]

    # ④ 提交（v2 verification-runs：{"task":{…}} 形状是硬要求，平铺 422）
    key = args.client_request_id or ("simcon-verify-%d" % int(time.time() * 1000))
    task = {"mapping_id": args.mapping, "steps": steps, "client_request_id": key}
    if args.profile:
        task["profile"] = args.profile
    if args.fail_fast is not None:
        task["fail_fast"] = args.fail_fast
    if args.enable_responder is not None:
        task["enable_responder"] = args.enable_responder
    job = post("/api/ai/v2/verification-runs",
               {"task": task, "client_request_id": key + "-vr"}, timeout=60)
    job_id = job.get("job_id")
    if not job_id:
        res["verdict"] = "submit_failed"
        res["detail"] = mask(job)
        if job.get("http_error") == 422 and "Extra inputs" in str(job.get("message", "")):
            res["hint"] = "v1 平铺字段带上了顶层（422 Extra inputs）：脚本已包 task 还报错说明旧版服务，走 v1 simcon/verify"
        elif job.get("http_error") == 409:
            res["hint"] = "409 口占用/verify 运行守卫：等对方终态，不并发重试（不可取消的任务只能等）"
        print(json.dumps(res, ensure_ascii=False, indent=2))
        ctx["exit"] = 1
        return
    res["job_id"] = job_id

    # ⑤ 等终态（verify 不可取消；240s 硬闸由服务端执行，客户端只到 deadline）
    deadline = time.time() + args.timeout
    while True:
        remain = max(1, min(30, int(deadline - time.time())))
        job = get("/api/ai/v2/jobs/%s?wait_seconds=%d" % (job_id, remain), timeout=remain + 20)
        state = job.get("job_state")
        if state in TERMINAL or time.time() >= deadline:
            break
    res["job_state"] = state
    res["duration_seconds"] = round(time.time() - t0, 1)
    if state not in TERMINAL:
        res["verdict"] = "timeout"
        res["hint"] = ("等待超时仍未终态：verify 不可取消、不并发重提；继续 wb wait %s 等。"
                       "服务端 240s 总闸会强杀落 error；长等待步骤（wait_mclt_stored>180s、"
                       "expect_timeout>180s）拆成多轮短窗 job 在客户端循环" % job_id)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        ctx["exit"] = 1
        return

    # ⑥ 判定：succeeded 只代表跑完，业务结论看 summary/steps；两种 pass 分开标注
    rres = ((job.get("result") or {}).get("result") or {})
    jsteps = rres.get("steps") or []
    summary = job.get("summary") or ""
    passed = fails = 0
    kinds = []
    for s in jsteps:
        if s.get("result") == "pass":
            passed += 1
            has_expect = bool(s.get("expect") or (s.get("pairing")))
            kinds.append({"step": s.get("name"), "pass_kind": "matched" if has_expect else "send_only",
                          "note": None if has_expect else "仅下发，无接收断言（不证明对端反应）"})
        elif s.get("result") in ("fail", "error"):
            fails += 1
    res["steps_judged"] = {"pass": passed, "fail": fails, "pass_kinds": kinds}
    mm = re.search(r"(pass|fail)\s*\((\d+)\s*pass/(\d+)\s*fail\)", summary)
    res["business_verdict"] = mm.group(1) if mm else ("pass" if fails == 0 and passed > 0 else None)
    res["run_id"] = rres.get("run_id") or (job.get("result") or {}).get("run_id")
    if state != "succeeded":
        res["verdict"] = "failed"
        attr_ctx = {"lines": []}
        _attribution(attr_ctx, job)
        res["attribution"] = attr_ctx["lines"]
        res["hint"] = "任务没跑完（强杀/错误）：按 attribution 归因；强杀后僵尸会话占口用 wb simcon close 释放再重试"
    elif res["business_verdict"] == "pass":
        res["verdict"] = "verify_pass"
    else:
        res["verdict"] = "verify_fail"
        res["summary"] = summary
        res["hint"] = "任务跑完但业务判定 fail：看 steps_judged 里失败步 reason；succeeded≠验证通过"
    print(json.dumps(res, ensure_ascii=False, indent=2))
    ctx["exit"] = 0 if res["verdict"] == "verify_pass" else 1


def cmd_simcon_frames(ctx, args):
    qs = ["limit=%d" % args.limit]
    for k, v in (("run_id", args.run_id), ("session_id", args.session_id),
                 ("direction", args.direction), ("updown", args.updown),
                 ("afn", args.afn), ("fn", args.fn), ("kind", args.kind)):
        if v:
            qs.append("%s=%s" % (k, v))
    if args.after_seq:
        qs.append("after_seq=%d" % args.after_seq)
    j = simcon_req("GET", SIMCON_V1 + "/frames?" + "&".join(qs), timeout=30)
    if ctx.get("json"):
        out(ctx, json.dumps(mask(j), ensure_ascii=False))
        return
    if j.get("http_error"):
        out(ctx, "❌ frames 失败（%s）: %s" % (j.get("http_error"), json.dumps(mask(j), ensure_ascii=False)[:300]))
        if j.get("http_error") == 404:
            out(ctx, "   404 无会话：先跑一次 step/verify 建会话")
        ctx["exit"] = 1
        return
    entries = j.get("entries") or []
    counts = j.get("counts") or {}
    out(ctx, "✅ %d 条（信封键是 entries 不是 frames）counts=%s has_more=%s next_after_seq=%s"
        % (len(entries), json.dumps(counts, ensure_ascii=False), j.get("has_more"), j.get("next_after_seq")))
    for e in entries[:args.limit]:
        parsed = e.get("parsed")
        out(ctx, "  seq=%s %s %s%s"
            % (e.get("seq"), e.get("frame_hex"), e.get("kind") or e.get("direction") or "",
               (" parsed=" + json.dumps(parsed, ensure_ascii=False)[:160]) if parsed else ""))
    if j.get("has_more"):
        out(ctx, "   翻页: --after-seq %s（游标取 next_after_seq）" % j.get("next_after_seq"))


def cmd_simcon_store(ctx, args):
    what = args.what
    qs = ["limit=%d" % args.limit]
    for k in ("afn", "fn", "task_no"):
        v = getattr(args, k)
        if v:
            qs.append("%s=%s" % (k, v))
    path = {"events": "/store/events", "snapshots": "/store/snapshots",
            "mclt": "/store/mclt"}[what]
    if args.snapshot_id:
        path = "/store/snapshots/%s" % args.snapshot_id
        qs = []
    j = simcon_req("GET", SIMCON_V1 + path + ("?" + "&".join(qs) if qs else ""), timeout=30)
    if ctx.get("json"):
        out(ctx, json.dumps(mask(j), ensure_ascii=False))
        return
    if j.get("http_error"):
        out(ctx, "❌ store/%s 失败（%s）: %s" % (what, j.get("http_error"), json.dumps(mask(j), ensure_ascii=False)[:300]))
        ctx["exit"] = 1
        return
    items = j.get("items") or j.get("entries") or []
    out(ctx, "✅ store/%s %d 条（持久化库，跨会话保留、按天滚动 5 天；查「刚才那批」用 frames）"
        % (what, len(items)))
    for it in items[:args.limit]:
        out(ctx, "  %s" % json.dumps(it, ensure_ascii=False)[:300])


def cmd_simcon_close(ctx, args):
    j = simcon_req("POST", SIMCON_V1 + "/close", {}, timeout=30)
    if ctx.get("json"):
        out(ctx, json.dumps(mask(j), ensure_ascii=False))
        ctx["exit"] = 0 if not j.get("http_error") else 1
        return
    if j.get("http_error"):
        out(ctx, "❌ close 失败（%s）: %s" % (j.get("http_error"), json.dumps(mask(j), ensure_ascii=False)[:300]))
        ctx["exit"] = 1
        return
    out(ctx, "✅ simcon 会话已关闭，串口释放（日志保留可查）。§8.1 僵尸会话（提交报口占用、lease 显示空闲）"
             "用它释放后重试，不要反复重提 verify")


# ---------------------------------------------------------------- wb simeter（模拟电表域，wb-simeter 固化）
#
# 判据来源（wb-simeter/SKILL.md，脚本化前原文小节）：
#   §1 定位：写操作全走直连面 /api/simeter/*（免 Bearer）；v2 只有 simeter_frames.read 只读——别走 v2 改表。
#   §4.2/§6 红线：改表态前先备份、改完回读核对、实验后恢复——backup→set→verify 由 set_data/set_config 代码保证。
#   §5 对档联调：出厂地址 000000000001 与档案不一致时读数静默无应答（最易误诊链路）——handle_hex 判读
#      直接区分"非本表地址"与"无此 DI"与"CS 错"。
#   §4.1 OAD：缺项 missing=true 不应答；effective=API 运行时集 > 文件层；实验后 reset=true 回落。
#   §4.2：工作台重启带走 simeter 会话（重开后才恢复）；链路是否在动看 /frames 增量别看 rx/tx 累计。

SIMETER_DIRECT = "/api/simeter"  # 直连面（免 Bearer；写操作只走这里）


# --------------------------------------------------------------------------- #
# wb bench up —— 台架开工一条命令（2026-12-04，用户口径）
# --------------------------------------------------------------------------- #
#
# 用户要的语义（原话）：「ai 从头到尾只有 2 件事要做，下发一个命令查询台架状态，
# 下发跑测试用例，不需要经过任何的思考，直白的指导 ai 做这 2 件事。」
#
# 所以这条命令自己跑完四个阶段，每阶段给红绿，红了报阶段号；AI 不做判断：
#   【1】环境整备   模拟电表/集中器起来（9600），口被关过就补开
#   【2】验 CCO↔集中器  下发 10H-F2；收到任意 1376.2 帧（确认/否认都算）即通；
#                      没响应判 CCO 状态不对 → 发 01H-F1 复位 CCO →
#                      等主动上报 03H-F10 或 14H-F2，任一帧即成功
#   【3】验 STA↔模拟电表  STA 复位 → 看模拟电表是否收到查地址帧（645 0x13）
#   【4】转常驻     只保持模拟电表与集中器常驻
#
# 判据出处：用户 2026-12-04 定稿（"任意一个13762帧，只要cco回复了，不管回复确认
# 还是否认，解析出来是13762帧就算通信成功，这个你随便挑，10F2就行"）。

#: 阶段 2 的探测帧：10H-F2（查档案第 1 页）。用户拍板的默认选择。
BENCH_PROBE_AFN, BENCH_PROBE_FN = "10", "F2"

#: 阶段 2 没响应时复位 CCO 用的帧：01H-F1（初始化/硬件初始化）。
#: 出处：协议层 69_1376.2集中器本地模块接口_帧格式.md（01H 初始化：F1 硬件初始化）。
BENCH_CCO_RESET_AFN, BENCH_CCO_RESET_FN = "01", "F1"

#: 阶段 2 复位后等 CCO 主动上报的帧：03H-F10（运行模式）或 14H-F2（时钟请求）。
BENCH_WAKE_UP_FRAMES = (("03", "F10"), ("14", "F2"))


def _bench_stage(ctx, no, name):
    out(ctx, "")
    out(ctx, "【%d】%s" % (no, name))


def _bench_ok(ctx, msg, detail=""):
    out(ctx, "  ✅ %s%s" % (msg, ("：" + detail) if detail else ""))


def _bench_bad(ctx, msg, detail=""):
    out(ctx, "  ❌ %s%s" % (msg, ("：" + detail) if detail else ""))


def _bench_simeter_up(ctx, args):
    """阶段 1a：模拟电表服务起来并开口（9600）。"""
    st = get(SIMETER_DIRECT + "/status", timeout=15)
    if st.get("http_error"):
        _bench_bad(ctx, "模拟电表服务不可达", "HTTP %s" % st.get("http_error"))
        return False
    ser = st.get("serial") or {}
    if ser.get("open"):
        _bench_ok(ctx, "模拟电表已就绪", "%s @%s" % (ser.get("port"), ser.get("baudrate")))
        return True
    j = post(SIMETER_DIRECT + "/open", {"mapping_id": args.simeter_mapping, "parity": "N"}, timeout=30)
    if j.get("http_error"):
        _bench_bad(ctx, "表口打不开", "HTTP %s（%s）" % (j.get("http_error"),
                    json.dumps(mask(j), ensure_ascii=False)[:160]))
        return False
    _bench_ok(ctx, "模拟电表已打开", "mapping=%s" % args.simeter_mapping)
    return True


def _bench_simcon_up(ctx, args):
    """阶段 1b：模拟集中器服务起来并开口（9600），口假死就重建。"""
    st = get(SIMCON_DIRECT + "/status", timeout=15)
    if st.get("http_error"):
        _bench_bad(ctx, "模拟集中器服务不可达", "HTTP %s" % st.get("http_error"))
        return False
    handle = st.get("handle") if isinstance(st.get("handle"), dict) else {}
    # 已开着的口是不是**我要的那个**：不能因为「有口开着」就当作「我要的口开着」。
    # 2026-12-04 实测踩到：传 --simcon-mapping nosuch-port 仍判通过，因为默认口
    # 正开着、代码提前返回，参数根本没生效过。
    opened_mid = str(((st.get("port_identity") or {}).get("mapping_id")) or "")
    want_mid = str(args.simcon_mapping or "")
    if st.get("open") and str(handle.get("state") or "") != "stale":
        if opened_mid and want_mid and opened_mid != want_mid:
            _bench_bad(ctx, "开着的不是你要的口",
                       "现在是 %s，你要 %s —— 先用 --simcon-mapping %s 或换回 %s"
                       % (opened_mid, want_mid, opened_mid, opened_mid))
            return False
        _bench_ok(ctx, "模拟集中器已就绪", "%s（%s）" % (st.get("port"), opened_mid or "?"))
        return True
    if str(handle.get("state") or "") == "stale":
        _bench_ok(ctx, "检测到模拟集中器通道假死，正在重建", str(handle.get("detail") or "")[:120])
        post(SIMCON_DIRECT + "/close", {}, timeout=30)
    j = post(SIMCON_DIRECT + "/open", {"mapping_id": args.simcon_mapping}, timeout=30)
    if j.get("http_error"):
        _bench_bad(ctx, "模拟集中器口打不开", "HTTP %s（%s）" % (j.get("http_error"),
                    json.dumps(mask(j), ensure_ascii=False)[:160]))
        return False
    _bench_ok(ctx, "模拟集中器已打开", "mapping=%s" % args.simcon_mapping)
    return True


def _bench_probe_cco(ctx, args):
    """阶段 2a：集中器下发 10H-F2，收到**任意** 1376.2 帧即算通信成功。

    用户口径：确认、否认都算；只要是能解析出的 1376.2 帧就算通。
    """
    body = {"mapping_id": args.simcon_mapping,
            "client_request_id": "bench-up-%d" % int(time.time() * 1000),
            "send": {"afn": BENCH_PROBE_AFN, "fn": BENCH_PROBE_FN, "params": {}},
            "expect_timeout": args.probe_timeout}
    j = simcon_req("POST", SIMCON_V1 + "/step", body,
                   timeout=(args.probe_timeout or 5) + 60)
    if j.get("http_error"):
        _bench_bad(ctx, "10H-F2 下发失败", "HTTP %s" % j.get("http_error"))
        return False, ""
    res = _simcon_step_result(ctx, j)
    step = res.get("_step") or {}
    # 用户口径：任意 1376.2 帧回来就算通，确认/否认不论。
    # 判据落在「对端确实回了帧」上——matched 非空即 CCO 回了能解析的 1376.2 帧；
    # received_hex 是有帧来源的实况（两者任一成立都算通）。
    matched = step.get("matched")          # 实机为 hex 字符串（命中帧原文）
    got = step.get("received_hex") or []
    if matched:
        hexs = matched.get("frame_hex") if isinstance(matched, dict) else matched
        hexs = str(hexs or "")
        # 只认「能解析出的 1376.2 帧」——用户口径：确认/否认都算，解析不出不算
        if hexs.startswith("68"):
            _bench_ok(ctx, "CCO 有回复，通信成功", "回帧 %s" % hexs[:40])
            return True, hexs
        _bench_bad(ctx, "回了帧但不是 1376.2", hexs[:40])
        return False, ""
    if got:
        _bench_ok(ctx, "CCO 有回复，通信成功", "收到 %d 帧，首帧 %s" % (len(got), got[0][:40]))
        return True, got[0]
    # 只有「帧发出去了但没收到任何回帧」才算 CCO 不响应——
    # 不能因为 result=pass 就判通，那只是 send_only，证明不了对端活着。
    reason = str(step.get("reason") or "窗内没有收到任何 1376.2 帧")
    _bench_bad(ctx, "CCO 无响应", reason[:300])
    # 给可操作提示：CCO 忙/正在上报时窗口内可能等不到，重试一次通常就过
    if "超时" in reason or "未收到" in reason:
        out(ctx, "     提示：CCO 可能正在处理其它上报；再跑一次 wb bench up 通常即可")
    return False, ""


def _bench_wake_cco(ctx, args):
    """阶段 2b：CCO 不理人时，发 01H-F1 复位，再等它主动上报。

    复位成功判据：等到 03H-F10 或 14H-F2 任一帧。
    """
    _bench_ok(ctx, "给 CCO 发复位（01H-F1）", "初始化/硬件初始化帧")
    body = {"mapping_id": args.simcon_mapping,
            "client_request_id": "bench-reset-%d" % int(time.time() * 1000),
            "send": {"afn": BENCH_CCO_RESET_AFN, "fn": BENCH_CCO_RESET_FN, "params": {}},
            "expect_timeout": args.probe_timeout}
    j = simcon_req("POST", SIMCON_V1 + "/step", body, timeout=(args.probe_timeout or 5) + 60)
    if j.get("http_error"):
        _bench_bad(ctx, "复位帧下发失败", "HTTP %s" % j.get("http_error"))
        return False
    res = _simcon_step_result(ctx, j)
    step = res.get("_step") or {}
    if step.get("received_hex"):
        _bench_ok(ctx, "复位后 CCO 已应答", str(step["received_hex"][0])[:40])
        return True

    # 等主动上报：03H-F10（运行模式）或 14H-F2（时钟请求）
    out(ctx, "  … 等 CCO 主动上报（03H-F10 或 14H-F2），最多 %ss" % int(args.wake_timeout))
    for afn, fn in BENCH_WAKE_UP_FRAMES:
        body = {"mapping_id": args.simcon_mapping,
                "client_request_id": "bench-wake-%s%s-%d" % (afn, fn, int(time.time() * 1000)),
                "recv_only": True,
                "expect": {"afn": afn, "fn": fn},
                "expect_timeout": args.wake_timeout}
        w = simcon_req("POST", SIMCON_V1 + "/step", body, timeout=(args.wake_timeout or 30) + 30)
        wres = _simcon_step_result(ctx, w)
        wstep = wres.get("_step") or {}
        if wstep.get("received_hex") or wres.get("result") == "pass":
            _bench_ok(ctx, "CCO 已主动上报，判定成功", "%sH-%s" % (afn, fn))
            return True
    _bench_bad(ctx, "复位后 CCO 仍无上报", "03H-F10 与 14H-F2 都没等到")
    return False


def _bench_read_meter(ctx, args):
    """阶段 3b：直接向模拟电表要一次「正向有功总电能」，确认读表通路真的通。

    这一项是 2026-12-04 补的：台架自检全绿、组网也过，最后读表却挂
    （DI 回显 false / 等不到 02H-F1），说明「台架就绪」不能只看口开没开。
    用离线喂帧的方式直接问电表（不经 CCO/STA），最快确认表侧本身是否活着。
    """
    req_hex = "68123456789012681104333334336816"   # 645 读 (当前)正向有功总电能
    try:
        j = post(SIMETER_DIRECT + "/handle_hex", {"hex": req_hex, "port": args.simeter_mapping},
                 timeout=20)
        if j.get("http_error"):
            j = post(SIMETER_DIRECT + "/hex", {"hex": req_hex, "mapping_id": args.simeter_mapping},
                     timeout=20)
    except Exception as exc:  # noqa: BLE001
        _bench_bad(ctx, "读表探测失败", str(exc)[:160])
        return False
    reply = str(j.get("reply_hex") or j.get("reply") or "")
    if not reply:
        for k in ("rx_hex", "response_hex", "hex"):
            v = j.get(k)
            if isinstance(v, str) and v.startswith("68"):
                reply = v
                break
    # 645 应答帧：[0]68 [1-6]地址(6B) [7]68 [8]控制码 → 字符位 16:18
    # 实测踩到：写成 12:16 会切到地址尾巴，永远判不过。
    ctrl = reply[16:18].upper() if len(reply) >= 18 else ""
    if reply and reply.startswith("68") and ctrl == "91":
        _bench_ok(ctx, "能读到表（应答正常）", reply[:40])
        return True
    _bench_bad(ctx, "读表无正常应答", reply[:60] or json.dumps(mask(j), ensure_ascii=False)[:160])
    return False

def _bench_reset_sta_and_watch_meter(ctx, args):
    """阶段 3：STA 复位，看模拟电表是否收到查地址帧（645 0x13）。"""
    before = get(SIMETER_DIRECT + "/frames", timeout=15)
    base_seq = 0
    if not before.get("http_error"):
        base_seq = int(before.get("last_seq") or 0)

    _bench_ok(ctx, "复位 STA", "经 %s 会话发 reboot" % args.sta_mapping)
    body = {"action": "ensure", "module": "sta", "mapping_id": args.sta_mapping,
            "client_request_id": "bench-sta-%d" % int(time.time() * 1000)}
    j = post("/api/ai/v2/module-actions", body, timeout=60)
    sid = _find_session_id(j)
    if not sid:
        _bench_bad(ctx, "STA 会话建不起来", json.dumps(mask(j), ensure_ascii=False)[:200])
        return False
    send = {"action": "send", "session_id": sid, "text": "reboot",
            "append_newline": True,
            "client_request_id": "bench-reboot-%d" % int(time.time() * 1000)}
    r = post("/api/ai/v2/module-actions", send, timeout=60)
    if r.get("http_error"):
        _bench_bad(ctx, "reboot 没发出去", "HTTP %s" % r.get("http_error"))
        return False

    out(ctx, "  … 等模拟电表收到查地址帧（645 0x13），最多 %ss" % int(args.meter_wait))
    deadline = time.time() + float(args.meter_wait)
    while time.time() < deadline:
        time.sleep(2)
        fr = get(SIMETER_DIRECT + "/frames?after_seq=%d&limit=200" % base_seq, timeout=15)
        if fr.get("http_error"):
            continue
        for e in fr.get("entries") or []:
            hexs = str(e.get("frame_hex") or "")
            # 645 读通信地址：控制码 0x13/0x93，帧以 68 开头 16 结尾
            if hexs.startswith("68") and ("13" in hexs[14:18] or "93" in hexs[14:18]):
                _bench_ok(ctx, "模拟电表收到查地址帧，STA↔表通路正常", hexs[:48])
                return True
    _bench_bad(ctx, "模拟电表没收到查地址帧", "STA 复位的 %ss 内无 645 0x13/0x93" % int(args.meter_wait))
    return False


def cmd_bench(ctx, args):
    """``wb bench up``：台架开工一条命令（四阶段，红了报阶段号）。"""
    if args.baction != "up":
        raise WbError("usage", "bench 目前只有 up（查台架并转入常驻）", 2)

    t0 = time.time()
    results = {}

    _bench_stage(ctx, 1, "环境整备（模拟电表 / 模拟集中器）")
    results["meter"] = _bench_simeter_up(ctx, args)
    results["simcon"] = _bench_simcon_up(ctx, args)

    _bench_stage(ctx, 2, "验证 CCO ↔ 模拟集中器")
    if not results["simcon"]:
        _bench_bad(ctx, "跳过", "模拟集中器没起来，无从验证")
        results["cco"] = None
    else:
        ok, _ = _bench_probe_cco(ctx, args)
        if not ok:
            # 偶发：CCO 正在处理其它上报时，首个窗口可能等不到应答。
            # 实测（2026-12-04）三连跑里前两轮就这样红了一次。先重试一次再判死。
            out(ctx, "  … CCO 没回，隔 2 秒再探一次（偶发忙时首探不中）")
            time.sleep(2)
            ok, _ = _bench_probe_cco(ctx, args)
        if not ok:
            ok = _bench_wake_cco(ctx, args)
        results["cco"] = ok

    _bench_stage(ctx, 3, "验证 STA ↔ 模拟电表")
    results["sta"] = _bench_reset_sta_and_watch_meter(ctx, args)
    # 只看到「表收到查地址帧」还不够：实测（2026-12-04）三连跑里，台架全绿之后
    # case_run 仍在最后一步读表挂掉（DI 回显 false / 等不到 02H-F1 应答）。
    # 台架「就绪」必须包含「真能读到表」，否则绿的结论是骗人的。
    if results.get("sta"):
        results["meter_read"] = _bench_read_meter(ctx, args)
    else:
        results["meter_read"] = None

    _bench_stage(ctx, 4, "转入常驻（只保持模拟电表与集中器）")
    # 等租约释放：阶段 2/3 发的 step 是同步的，但租约登记有微小滞后。
    # 不等的话紧接着跑 case_run 会撞「已有模拟集中器任务在运行」——
    # 实测（2026-12-04）：bench up 刚绿，case_run 立刻报 blocked。
    try:
        for _ in range(30):
            lease = _simcon_lease()
            if not lease.get("held"):
                break
            time.sleep(0.2)
    except Exception:  # noqa: BLE001 - 租约查不到不影响结论
        pass
    ka = get("/api/bench-keepalive", timeout=15)
    if ka.get("http_error"):
        _bench_bad(ctx, "常驻状态读不到", "HTTP %s" % ka.get("http_error"))
        results["keepalive"] = False
    else:
        ports = {p.get("port"): p.get("opened") for p in ka.get("ports") or []}
        if ports.get("simeter") and ports.get("simcon"):
            _bench_ok(ctx, "两个口已常驻，被关会自动补开",
                      "补开轮次=%s" % ka.get("reopened_rounds"))
            results["keepalive"] = True
        else:
            _bench_bad(ctx, "常驻口不齐", json.dumps(ports, ensure_ascii=False))
            results["keepalive"] = False

    # ---- 结论 ----
    elapsed = time.time() - t0
    out(ctx, "")
    failed = [k for k, v in results.items() if v is False]
    if not failed:
        out(ctx, "═══ 台架就绪（%.1fs）═══ 可以跑用例：case_run do 组网抄表" % elapsed)
        ctx["exit"] = 0
    else:
        name = {"meter": "模拟电表", "simcon": "模拟集中器", "cco": "CCO 通信",
                "sta": "STA 与表", "meter_read": "读表", "keepalive": "常驻"}[failed[0]]
        out(ctx, "═══ 台架不通（%.1fs）：%s ═══" % (elapsed, " / ".join(
            {"meter": "模拟电表", "simcon": "模拟集中器", "cco": "CCO 通信",
             "sta": "STA 与表", "meter_read": "读表", "keepalive": "常驻"}[k] for k in failed)))
        ctx["exit"] = 1
    if ctx.get("json"):
        print(json.dumps(mask({"exit": ctx["exit"], "results": results,
                               "lines": ctx["lines"]}), ensure_ascii=False))
        return


def cmd_simeter_status(ctx, args):
    j = get(SIMETER_DIRECT + "/status", timeout=15)
    if ctx.get("json"):
        print(json.dumps(mask(j), ensure_ascii=False, indent=2))
        return
    brain = j.get("brain") or {}
    ser = j.get("serial")
    out(ctx, "电表脑: addr=%s version=%s baud=%s parity=%s (rx=%s tx=%s 累计值，链路是否在动看 frames 增量)"
        % (brain.get("addr"), brain.get("version"), brain.get("baudrate"), brain.get("parity"),
           brain.get("rx_count"), brain.get("tx_count")))
    if ser:
        out(ctx, "串口: %s @%s %s 已打开" % (ser.get("port") or ser.get("mapping_id"),
                                            ser.get("baudrate"), ser.get("parity")))
    else:
        out(ctx, "串口: 未打开（wb simeter open）")
    out(ctx, "会话: %s（工作台重启会带走会话与 frames——重开后必须重新 open）"
        % ("活动 " + str((j.get("session") or {}).get("session_id")) if j.get("session") else "无"))
    out(ctx, "下一步: wb simeter hex '<645请求帧>'（无串口调测）或 open 后 send_hex/frames")


def cmd_simeter_open(ctx, args):
    body = {}
    if args.mapping:
        body["mapping_id"] = args.mapping
    if args.port:
        body["port"] = args.port
    if args.baudrate:
        body["baudrate"] = args.baudrate
    # WSL pts 不接受 PARENB：经桥/虚拟串口一律 parity=N（线参由对端决定，wb-simeter §5-6）
    body["parity"] = "N"
    j = post(SIMETER_DIRECT + "/open", body, timeout=30)
    if ctx.get("json"):
        print(json.dumps(mask(j), ensure_ascii=False, indent=2))
        ctx["exit"] = 0 if not j.get("http_error") else 1
        return
    if j.get("http_error"):
        out(ctx, "❌ open 失败（%s）: %s" % (j.get("http_error"), json.dumps(j, ensure_ascii=False)[:300]))
        if j.get("http_error") == 409:
            out(ctx, "   409 已打开/资源被占：物理独占非 bug；先 wb simeter close 或让占用方释放")
        ctx["exit"] = 1
        return
    out(ctx, "✅ 表口已开（parity 恒 N，WSL pts 不吃 PARENB）。调完 wb simeter close 释放")


def cmd_simeter_close(ctx, args):
    j = post(SIMETER_DIRECT + "/close", {}, timeout=30)
    ok = not j.get("http_error")
    if ctx.get("json"):
        print(json.dumps(mask(j), ensure_ascii=False, indent=2))
        ctx["exit"] = 0 if ok else 1
        return
    out(ctx, "✅ 表口已关、资源注册解除" if ok else "❌ close 失败: %s" % json.dumps(j, ensure_ascii=False)[:200])
    ctx["exit"] = 0 if ok else 1


def _simeter_post(ctx, path, body, timeout=30):
    j = post(SIMETER_DIRECT + path, body, timeout=timeout)
    if j.get("http_error"):
        raise WbError("api", "%s 失败（%s）: %s" % (path, j.get("http_error"),
                      json.dumps(j, ensure_ascii=False)[:300]), 1)
    return j


def cmd_simeter_hex(ctx, args):
    """无串口调测：喂 645/698 请求帧 → 应答帧（不开串口，验证表逻辑最快路径）。"""
    hexstr = "".join(args.hexstr.replace(" ", "").replace("-", "").split())
    if not re.fullmatch(r"[0-9a-fA-F]+", hexstr) or len(hexstr) < 14:
        raise WbError("usage", "hex 非法（偶数位十六进制，如 6899…6811043333…4816）", 2)
    j = post(SIMETER_DIRECT + "/handle_hex", {"hex": hexstr.upper()}, timeout=30)
    note = j.get("note") or {}
    if ctx.get("json"):
        print(json.dumps(mask(j), ensure_ascii=False, indent=2))
        ctx["exit"] = 0 if j.get("reply_hex") else 1
        return
    if j.get("http_error"):
        out(ctx, "❌ %s" % json.dumps(j, ensure_ascii=False)[:300])
        ctx["exit"] = 1
        return
    if j.get("reply_hex"):
        out(ctx, "✅ 应答帧: %s" % j["reply_hex"])
        if j.get("reply_wire_hex") and j["reply_wire_hex"] != j["reply_hex"]:
            out(ctx, "   线上形态: %s" % j["reply_wire_hex"])
        if note.get("value"):
            out(ctx, "   DI=%s func=%s value=%s" % (note.get("di"), note.get("func"), note.get("value")))
        else:
            out(ctx, "   func=%s%s" % (note.get("func"), (" DI=%s" % note.get("di")) if note.get("di") else ""))
    else:
        out(ctx, "❌ 无应答（这是业务判定不是服务故障）: %s" % json.dumps(note, ensure_ascii=False)[:300])
        if note.get("mine") is False or "非本表" in str(note.get("func", "")):
            out(ctx, "   表地址不是本表当前地址（当前 addr 见 wb simeter status）：对档先 POST /config 设地址"
                     "——出厂 000000000001 与档案不一致时读数静默无应答，最易误诊成链路故障")
        elif "CS" in str(note.get("error", "")) + str(note.get("func", "")):
            out(ctx, "   CS 校验失败从站丢弃：CS=Σ(第一个 68 起…CS 前) mod 256，数据域要 +33H 传输、"
                     "DI 低位在前（显示序 00010000 → 线上 33 33 34 33）")
        elif "无此DI" in str(note.get("func", "")):
            out(ctx, "   表内没有这个 DI：wb simeter status/config 看寄存器表（00010000=正向有功总电能…）")
    ctx["exit"] = 0 if j.get("reply_hex") else 1


def cmd_simeter_frames(ctx, args):
    qs = ["limit=%d" % max(1, args.limit)]
    if args.dir:
        qs.append("dir=%s" % args.dir)
    if args.after_seq:
        qs.append("after_seq=%d" % args.after_seq)
    j = get(SIMETER_DIRECT + "/frames?" + "&".join(qs), timeout=30)
    if ctx.get("json"):
        print(json.dumps(mask(j), ensure_ascii=False, indent=2))
        return
    if j.get("http_error"):
        out(ctx, "❌ %s" % json.dumps(j, ensure_ascii=False)[:300])
        ctx["exit"] = 1
        return
    entries = j.get("entries") or []
    sess = j.get("session")
    out(ctx, "session=%s %d 条（dir=%s）——链路是否在动看这里增量，别看 rx/tx 累计计数"
        % (sess, len(entries), args.dir or "all"))
    for e in entries:
        out(ctx, "  %s" % json.dumps(e, ensure_ascii=False)[:300])
    nxt = (entries[-1].get("seq") if entries and isinstance(entries[-1], dict) else None)
    if nxt:
        out(ctx, "   翻页/增量: --after-seq %s" % nxt)


def cmd_simeter_data(ctx, args):
    """读/设数据标识项。set 走 备份→改→回读 三步（红线 1 由代码保证）。"""
    if args.action == "get":
        j = get(SIMETER_DIRECT + "/data", timeout=15)
        regs = (j.get("registers") or {})
        if args.di:
            item = regs.get(args.di)
            out(ctx, "DI=%s %s" % (args.di, json.dumps(item, ensure_ascii=False) if item else "不存在（寄存器键见全量）"))
            if not item:
                out(ctx, "   现有键: %s" % ", ".join(list(regs.keys())[:12]))
        else:
            for k, v in list(regs.items())[:20]:
                out(ctx, "  %s = %s" % (k, json.dumps(v, ensure_ascii=False)[:120]))
        return
    if not args.value:
        raise WbError("usage", "set 需要 --value（改表态动真实状态，三步自动走）", 2)
    cur = get(SIMETER_DIRECT + "/data", timeout=15)
    item = (cur.get("registers") or {}).get(args.di)
    if not item:
        raise WbError("usage", "DI=%s 不存在（先 get 看寄存器键）" % args.di, 2)
    backup = {"di": args.di, "old": item}
    _simeter_post(ctx, "/data", {"di": args.di, "value": args.value,
                                 "scale": item.get("scale"), "length": item.get("length")})
    after = get(SIMETER_DIRECT + "/data", timeout=15)
    now = (after.get("registers") or {}).get(args.di) or {}
    ok = str(now.get("value")) == str(args.value)
    res = {"verdict": "set_ok" if ok else "verify_failed",
           "di": args.di, "backup": backup, "now": now}
    if ok:
        res["hint"] = "联调结束按 backup.old 还原（wb simeter data set --di %s --value '%s'）" % (args.di, item.get("value"))
    else:
        res["hint"] = "写后回读值不一致（写失败或格式被归一化），人工核对"
    print(json.dumps({k: v for k, v in res.items() if v is not None}, ensure_ascii=False, indent=2))
    ctx["exit"] = 0 if ok else 1


def cmd_simeter_config(ctx, args):
    """读/改表配置（addr/version/baudrate/parity）。set 同样 备份→改→回读。"""
    if args.action == "get":
        j = get(SIMETER_DIRECT + "/config", timeout=15)
        print(json.dumps(mask(j), ensure_ascii=False, indent=2))
        return
    cur = get(SIMETER_DIRECT + "/config", timeout=15)
    backup = {k: cur.get(k) for k in ("addr", "version", "baudrate", "parity")}
    body = {k: v for k, v in (("addr", args.addr), ("version", args.version)) if v}
    if not body:
        raise WbError("usage", "set 需要 --addr 或 --version（07|97）", 2)
    _simeter_post(ctx, "/config", body)
    after = get(SIMETER_DIRECT + "/config", timeout=15)
    changed = {k: {"backup": backup[k], "now": after.get(k)} for k in body
               if str(after.get(k)) != str(body[k])}
    res = {"verdict": "set_ok" if not changed else "verify_failed",
           "backup": backup, "set": body, "mismatch": changed or None,
           "hint": "对档联调：addr 要与 simcon 档案地址一致；联调结束按 backup 还原（--addr %s）" % backup.get("addr")}
    print(json.dumps({k: v for k, v in res.items() if v is not None}, ensure_ascii=False, indent=2))
    ctx["exit"] = 0 if res["verdict"] == "set_ok" else 1


def cmd_simeter_clock(ctx, args):
    _simeter_post(ctx, "/clock", {"time": args.time})
    out(ctx, "✅ 表内时钟已设 %s（动真实状态，用例后留意还原需求）" % args.time)


def cmd_simeter_oad(ctx, args):
    """698 采集 OAD 数据集：查看三层视图 / 设运行时集（缺项 missing 不应答）/ 回落文件层。"""
    if args.action == "get":
        j = get(SIMETER_DIRECT + "/oad", timeout=15)
        eff = j.get("effective") or {}  # 实机形状：effective/runtime 都是 {oad: entry} 字典
        out(ctx, "effective（生效视图，API 运行时集 > 文件层）%d 项:" % len(eff))
        for oad, e in list(eff.items())[:20]:
            miss = " missing→不应答" if e.get("missing") else ""
            out(ctx, "  %s = %s (len=%s)%s%s"
                % (oad, e.get("data_hex"), e.get("length"), miss,
                   (" # " + e.get("note")) if e.get("note") else ""))
        rt = j.get("runtime")
        out(ctx, "runtime: %s%s"
            % ("已设 %d 项" % len(rt or {}), "" if rt else "（未设置，生效=文件层）"))
        if j.get("file_path"):
            out(ctx, "file 载体: %s%s" % (j.get("file_path"),
                 ("（读取失败：%s）" % j.get("file_error")) if j.get("file_error") else ""))
        return
    if args.reset:
        _simeter_post(ctx, "/oad", {"reset": True})
        out(ctx, "✅ 运行时 OAD 集已回落到文件层（实验后恢复口径）")
        return
    if not args.entries_file:
        raise WbError("usage", "set 需要 --entries-file（JSON: entries:[{oad,data_hex|missing,length}]）"
                               "或 --reset 回落", 2)
    entries = json.load(open(os.path.abspath(os.path.expanduser(args.entries_file))))
    entries = entries.get("entries") if isinstance(entries, dict) else entries
    _simeter_post(ctx, "/oad", {"entries": entries})
    out(ctx, "✅ 运行时 OAD 集 %d 项已设（missing:true 项不应答；实验后 wb simeter oad set --reset 回落）"
        % len(entries))




def _latest_bin(repo):
    """读工程根 latest_flash.json（build_variants.sh 打包后生成），取最新产物。"""
    p = os.path.join(repo, "latest_flash.json")
    if not os.path.isfile(p):
        raise WbError("usage", "未找到 %s（由 build_variants.sh 编译后生成）；请先编译或改用 --bin 指定。" % p, 2)
    j = json.load(open(p))
    art = j.get("latest") or (j.get("artifacts") or [None])[-1]
    if not art or not os.path.isfile(art.get("bin_path", "")):
        raise WbError("usage", "latest_flash.json 里的产物不存在: %s" % art, 2)
    return art["bin_path"], art


def _find_session_log(root, module, mapping, since_ts):
    d = os.path.join(root, "data", "logs", "模块", module)
    best = None
    for f in glob.glob(os.path.join(d, "*.log")):
        st = os.stat(f)
        if st.st_mtime >= since_ts - 5 and mapping in os.path.basename(f):
            if best is None or st.st_mtime > os.stat(best).st_mtime:
                best = f
    return best


def _judge_burn(log_path, bin_path):
    """wb-flash §5 判定表固化：BURN SUCCESS / 包数全等 / 烧后横幅 / 件名比对。"""
    text = open(log_path, encoding="utf-8", errors="replace").read()
    res = {"burn_success": "BURN SUCCESS" in text}
    ms = re.findall(r"packet=(\d+)/(\d+) bytes=(\d+)/(\d+) pct=(\d+)", text)
    if ms:
        m = ms[-1]  # 取最后一次 progress（终值），不是首条
        res["packet"] = {"sent": int(m[0]), "total": int(m[1]),
                         "bytes_sent": int(m[2]), "bytes_total": int(m[3]),
                         "pct": int(m[4]),
                         "全等": int(m[0]) == int(m[1]) and int(m[2]) == int(m[3])}
    banner = {}
    idx = text.rfind("boot_ver")  # 烧后自动重启的横幅在日志最后
    if idx >= 0:
        seg = text[idx:idx + 900]
        for key, pat in (("boot_ver", r"boot_ver\s*[:：]\s*(\S+)"),
                         ("sdk_ver", r"sdk_ver\s*[:：]\s*(\S+)"),
                         ("hver", r"hver\s*[:：]?\s*([0-9a-fA-F]{4,6})"),
                         ("sver", r"sver\s*[:：]?\s*([0-9a-fA-F]{4,6})"),
                         ("isv_date", r"isv date\s*[:：]\s*([0-9]{4}-[0-9]{2}-[0-9]{2})")):
            mm = re.search(pat, seg)
            if mm:
                banner[key] = mm.group(1).rstrip(",")
        mm = re.search(r"\bisv\s*[:：]\s*([0-9a-fA-F]{6})\b", seg)  # 不会误吃 "isv date:"
        if mm:
            banner["isv"] = mm.group(1)
    res["banner"] = banner
    # 件名 ↔ 横幅比对
    name = os.path.basename(bin_path)
    checks, unmatched = [], []
    for field, namepat, norm in (
            ("hver", r"hv(\d{4})", None),
            ("sver", r"sv(\d{4,6})", None),
            ("isv", r"isv(\d{6})", None),
            ("isv_date", r"idate(\d{6})", lambda v: "20%s-%s-%s" % (v[:2], v[2:4], v[4:6]))):
        nm = re.search(namepat, name)
        if not nm:
            continue
        name_val = nm.group(1)
        ban_val = banner.get(field)
        if ban_val is None:
            unmatched.append({"件名字段": name_val, "字段": field, "原因": "横幅无对应项"})
            continue
        a = norm(name_val) if norm else name_val
        checks.append({"字段": field, "件名": a, "横幅": ban_val, "命中": a == ban_val})
    dm = re.search(r"(?<!i)date(\d{6})", name)  # 大版本日期（排除 idate）
    if dm:
        unmatched.append({"件名字段": dm.group(1), "字段": "date", "原因": "横幅无对应字段"})
    fm = re.search(r"FC_([0-9A-Za-z]+)", name)
    if fm:
        unmatched.append({"件名字段": "FC_" + fm.group(1), "字段": "FC", "原因": "横幅无对应字段"})
    res["件名比对"] = {"checks": checks,
                     "命中数": sum(1 for c in checks if c["命中"]),
                     "可比数": len(checks),
                     "横幅无对应字段": unmatched}
    return res


def _audit_flash_authorization(bin_path):
    key = _admin_key()
    if not key:
        return {"skipped": "本机拿不到 admin key（无 systemd 单元且未设环境变量），跳过审计核验（放行本身已有服务端审计）"}
    body = json.dumps({"scopes": ["status:read"], "resources": ["*"],
                       "ttl_seconds": 600, "reason": "wb flash run 审计核验"}).encode()
    r = urllib.request.Request(BASE + "/api/ai/v1/admin/grants", data=body, method="POST",
                               headers={"Content-Type": "application/json",
                                        "X-Workbench-Admin-Key": key})
    try:
        with urllib.request.urlopen(r, timeout=15) as resp:
            tok = json.loads(resp.read().decode()).get("token")
    except Exception as e:
        return {"skipped": "签发审计查询用 grant 失败: %s" % e}
    r2 = urllib.request.Request(BASE + "/api/ai/v1/audit?limit=500",
                                headers={"Authorization": "Bearer " + (tok or "")})
    try:
        with urllib.request.urlopen(r2, timeout=20) as resp:
            entries = json.loads(resp.read().decode()).get("entries") or []
    except Exception as e:
        return {"skipped": "audit 查询失败: %s" % e}
    hit = None
    for e in entries:
        if e.get("action") != "flash.authorization":
            continue
        d = e.get("details") or {}
        r = e.get("result")
        if isinstance(r, str):  # 实测 result 是 JSON 字符串
            try:
                r = json.loads(r)
            except Exception:
                r = {}
        r = r or {}
        bp = d.get("bin_path") or r.get("bin_path")
        if bp == bin_path:
            hit = e  # 同件多次烧录时取最后一条（entries 按时间正序）
    if hit:
        d = hit.get("details") or {}
        r = hit.get("result")
        if isinstance(r, str):
            try:
                r = json.loads(r)
            except Exception:
                r = {}
        r = r or {}
        return {"found": True,
                "authorization_source": d.get("authorization_source") or r.get("authorization_source"),
                "operation_id": hit.get("operation_id")}
    return {"found": False, "note": "近 %d 条审计里未找到本次放行记录" % len(entries)}


def cmd_flash_run(ctx, args):
    t0 = time.time()
    started = time.strftime("%Y%m%d-%H%M")
    res = {"verdict": None, "target": {"mapping_id": args.mapping, "module": args.module}}
    steps = res["steps"] = []

    # ① 选件
    if args.bin:
        bin_path = os.path.abspath(os.path.expanduser(args.bin))
        latest_meta = None
    elif args.latest:
        bin_path, latest_meta = _latest_bin(os.path.abspath(os.path.expanduser(args.latest)))
    else:
        raise WbError("usage", "需要 --bin <iap 路径> 或 --latest <工程根>", 2)
    if not os.path.isfile(bin_path):
        raise WbError("usage", "固件不存在: %s" % bin_path, 2)
    name = os.path.basename(bin_path)
    if not name.startswith("iap_"):
        res["verdict"], res["error"] = "rejected", "只认 iap_*.bin（flash_*.bin bootloader 不认，upgrade_*.dat 是另一格式）"
        print(json.dumps(res, ensure_ascii=False, indent=2))
        ctx["exit"] = 1
        return
    md5 = hashlib.md5(open(bin_path, "rb").read()).hexdigest()
    total = os.path.getsize(bin_path)
    res["bin"] = {"path": bin_path, "md5": md5, "bytes": total, "name": name}
    if latest_meta:
        res["bin"]["from_latest_json"] = {k: latest_meta.get(k) for k in ("variant", "sversion", "fc_version_l")}

    # ② preflight
    ok, port, verify = _preflight_port(args.mapping)
    steps.append({"step": "preflight", "ok": ok, "detail": port})
    if not ok:
        res["verdict"] = "preflight_failed"
        res["hint"] = "目标口不可过线（errors 见 steps），等待/换口，别硬抢"
        print(json.dumps(res, ensure_ascii=False, indent=2))
        ctx["exit"] = 1
        return

    # ③ ensure 会话（键用时间戳保证唯一；md5 派生键只属于 flash 提交，回放旧会话会引发 409）
    ens = post("/api/ai/v2/module-actions",
               {"action": "ensure", "module": args.module, "mapping_id": args.mapping,
                "client_request_id": "ensure-%s-%d" % (args.mapping, int(time.time() * 1000))}, timeout=60)
    sid = _find_session_id(ens)
    steps.append({"step": "ensure", "ok": bool(sid), "session_id": sid})
    if not sid:
        res["verdict"] = "ensure_failed"
        res["detail"] = mask(ens)
        res["hint"] = "409=串口占用（物理独占），等待或换口；不硬抢"
        print(json.dumps(res, ensure_ascii=False, indent=2))
        ctx["exit"] = 1
        return
    res["session_id"] = sid

    # ④ 提交（幂等键 md5 派生；同件重提复用原 job，防二次烧录）
    # ④ 提交（幂等键 md5 派生；同件重提复用原 job，防二次烧录；--new-key 仅在明确要重烧同件时用）
    key = ("flash-%s-%d" % (name, int(time.time() * 1000))) if args.new_key else ("flash-%s-%s" % (name, md5[:8]))
    job = post("/api/ai/v2/flash-jobs",
               {"session_id": sid, "bin_path": bin_path, "slot": args.slot,
                "client_request_id": key}, timeout=300)
    job_id = job.get("job_id")
    idempotent_replay = False
    if not job_id and job.get("http_error") == 409 and "幂等键" in str(job.get("message", "")):
        # 同键已有历史提交（同件此前烧过、会话不同）：找回既有 job 走判定回放，不重烧
        lst = get("/api/ai/v2/jobs?kind=flash_job&limit=100", timeout=30)
        found = None
        for j in lst.get("jobs", []):
            if j.get("client_request_id") == key:
                found = j
                break
        if found:
            job_id = found.get("job_id")
            job = get("/api/ai/v2/jobs/%s?wait_seconds=1" % job_id, timeout=30)
            idempotent_replay = True
            steps.append({"step": "submit", "ok": True, "job_id": job_id, "note": "409 幂等键冲突 → 回放既有 job，未重新烧录"})
    steps.append({"step": "submit", "ok": bool(job_id), "job_id": job_id, "http": job.get("http_error")})
    if not job_id:
        res["verdict"] = "submit_failed"
        res["detail"] = mask(job)
        if job.get("http_error") == 403:
            res["hint"] = "403 授权白名单：签发带 firmware_roots 的 grant 或启动配 WORKBENCH_AI_FIRMWARE_ROOTS；禁止重启工作台塞 env 绕过"
        elif job.get("http_error") == 409:
            res["hint"] = "409 幂等键冲突且列表未找到既有 job（limit=100 窗口外）：确认要重烧用 --new-key 提交"
        print(json.dumps(res, ensure_ascii=False, indent=2))
        ctx["exit"] = 1
        return
    res["job_id"] = job_id
    if not idempotent_replay and job.get("job_state") in TERMINAL:
        idempotent_replay = True  # 服务端同键直接回放既有终态 job（秒回，不可能是新烧）

    # ⑤ 等终态
    deadline = time.time() + args.timeout
    while True:
        remain = max(1, min(30, int(deadline - time.time())))
        job = get("/api/ai/v2/jobs/%s?wait_seconds=%d" % (job_id, remain), timeout=remain + 20)
        state = job.get("job_state")
        if state in TERMINAL or time.time() >= deadline:
            break
    res["job_state"] = state
    res["duration_seconds"] = round(time.time() - t0, 1)
    if time.time() < deadline and state not in TERMINAL:
        res["verdict"], res["hint"] = "timeout", "等待超时仍未终态：继续用 wb wait 等，别重提别断电"
        print(json.dumps(res, ensure_ascii=False, indent=2))
        ctx["exit"] = 1
        return

    # ⑥ 判定（wb-flash §5 固化）
    root = workbench_root()
    log_path = _find_session_log(root, args.module, args.mapping, t0) if root else None
    res["session_log"] = log_path
    if idempotent_replay:
        res["idempotent_replay"] = True
        res["verdict"] = "flash_ok" if state == "succeeded" else "flash_" + state
        res["note"] = "幂等键命中历史 job（%s），本次未重新烧录；判定基于该 job 历史终态" % job_id
    elif state == "succeeded":
        if log_path:
            res.update(_judge_burn(log_path, bin_path))
            # 横幅滞后：设备重启打横幅可能晚于 BURN SUCCESS 落日志，先安静等
            waited = 0
            while not res.get("banner") and waited < args.banner_wait:
                time.sleep(2)
                waited += 2
                res.update(_judge_burn(log_path, bin_path))
            # 仍缺 → 自动补采：同会话空行自证 shell 后 reboot，等横幅（复测先例：空行→提示符→reboot→六行横幅）
            if not res.get("banner") and not args.keep_session:
                steps.append({"step": "banner_reboot", "note": "BURN SUCCESS 后会话日志未见横幅，自动补采（空行自证→reboot）"})
                post("/api/ai/v2/module-actions",
                     {"action": "send", "session_id": sid, "text": "", "append_newline": True,
                      "client_request_id": "banner-empty-%d" % int(time.time() * 1000)}, timeout=30)
                time.sleep(1.5)
                post("/api/ai/v2/module-actions",
                     {"action": "send", "session_id": sid, "text": "reboot", "append_newline": True,
                      "client_request_id": "banner-reboot-%d" % int(time.time() * 1000)}, timeout=30)
                waited = 0
                while not res.get("banner") and waited < args.banner_wait * 2:
                    time.sleep(2)
                    waited += 2
                    res.update(_judge_burn(log_path, bin_path))
            cmpj = res.get("件名比对", {})
            all_ok = (res.get("burn_success") and (res.get("packet") or {}).get("全等")
                      and cmpj.get("可比数") and cmpj.get("命中数") == cmpj.get("可比数"))
            res["verdict"] = "flash_ok" if all_ok else "flash_unverified"
            if res["verdict"] == "flash_unverified":
                res["hint"] = "任务 succeeded 但判定项不全（缺 BURN SUCCESS / 包数不全等 / 横幅或件名比对未全中），人工核对 session_log；已自动尝试等待与 reboot 补采"
        else:
            res["verdict"] = "flash_unverified"
            res["hint"] = "succeeded 但找不到会话日志（WORKBENCH_ROOT 未解析？），人工判定"
    else:
        res["verdict"] = "flash_failed"
        res["summary"] = job.get("summary")
        attr_ctx = {"lines": []}
        _attribution(attr_ctx, job)
        res["attribution"] = attr_ctx["lines"]
        if "Bootloader prompt was not detected" in str(res.get("summary", "")):
            res["hint"] = "先空行自证 shell（有提示符回显）再重试；同口同件一败一成有先例（wb-flash 坑4），别急着定性纯日志口"

    # ⑦ 证据落盘（wb-flash §6 清单）
    ev_dir = None
    if root:
        ev_dir = os.path.join(root, "evidence", "run", "flash-%s-%s" % (args.module, started))
        try:
            os.makedirs(ev_dir, exist_ok=True)
            open(os.path.join(ev_dir, "01-firmware-md5.txt"), "w").write("%s  %s  %d bytes\n" % (md5, bin_path, total))
            json.dump(steps, open(os.path.join(ev_dir, "02-steps.json"), "w"), ensure_ascii=False, indent=2)
            open(os.path.join(ev_dir, "03-job-final.json"), "w").write(json.dumps(mask(job), ensure_ascii=False, indent=2))
            if log_path:
                open(os.path.join(ev_dir, "04-session-log-orig.log"), "wb").write(open(log_path, "rb").read())
            open(os.path.join(ev_dir, "README.md"), "w").write(
                "# 烧录判定（wb flash run 自动生成）\n\n- verdict: **%s**\n- 件: %s (md5 %s, %d B)\n- 口: %s (mapping %s)\n"
                "- job: %s  终态: %s  耗时: %ss\n- 判定: %s\n- 会话日志: %s\n"
                % (res["verdict"], name, md5, total, args.mapping, args.mapping, job_id, state,
                   res["duration_seconds"], json.dumps({k: v for k, v in res.items() if k in ("burn_success", "packet", "banner", "件名比对")}, ensure_ascii=False),
                   log_path or "未找到"))
            res["evidence_dir"] = ev_dir
        except Exception as e:
            res["evidence_error"] = str(e)

    # ⑧ 审计核验（尽力而为）
    if state == "succeeded":
        res["audit"] = _audit_flash_authorization(bin_path)

    # ⑨ 释放串口（409 时 force 兜底）
    if not args.keep_session:
        st = post("/api/ai/v2/module-actions",
                  {"action": "stop", "session_id": sid, "force": False,
                   "client_request_id": "stop-" + key}, timeout=60)
        if st.get("job_state") not in ("succeeded", "running", "queued"):
            st = post("/api/ai/v2/module-actions",
                      {"action": "stop", "session_id": sid, "force": True,
                       "client_request_id": "stop-force-" + key}, timeout=60)
        res["session_stop"] = "ok" if st.get("job_state") in ("succeeded", "running", "queued") else mask(st)

    print(json.dumps(res, ensure_ascii=False, indent=2))
    ctx["exit"] = 0 if res["verdict"] == "flash_ok" else 1




def build_parser():
    p = argparse.ArgumentParser(prog="wb", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--json", action="store_true", help="输出 JSON（token 字段仍遮蔽），不打印人读结论")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("health", help="8790 探活")
    s.set_defaults(cmd_fn=cmd_health)

    s = sub.add_parser("status", help="8766 + 8790 + 串口桥一屏")
    s.set_defaults(cmd_fn=cmd_status)

    s = sub.add_parser("bench", help="台架开工一条命令：四阶段体检 + 转常驻")
    bsub = s.add_subparsers(dest="baction", required=True)
    bu = bsub.add_parser("up", help="环境整备 → 验 CCO → 验 STA/表 → 转常驻，红了报阶段号")
    bu.add_argument("--simcon-mapping", default="simcon", help="模拟集中器 mapping_id（默认 simcon）")
    bu.add_argument("--simeter-mapping", default="simeter", help="模拟电表 mapping_id（默认 simeter）")
    bu.add_argument("--sta-mapping", default="sta-main", help="STA 控制台口（默认 sta-main）")
    bu.add_argument("--probe-timeout", type=float, default=8.0, help="单次探测等应答秒数（默认 8）")
    bu.add_argument("--wake-timeout", type=float, default=20.0, help="复位后等主动上报秒数（默认 20）")
    bu.add_argument("--meter-wait", type=float, default=40.0, help="STA 复位后等查地址帧秒数（默认 40）")
    bu.set_defaults(cmd_fn=cmd_bench)

    s = sub.add_parser("preflight", help="开串口前过线判定（只验目标口）")
    s.add_argument("mapping_id")
    s.add_argument("--no-open", action="store_true", help="跳过打开检查")
    s.set_defaults(cmd_fn=cmd_preflight)

    s = sub.add_parser("auth", help="签最小权限 grant")
    s.add_argument("--scopes", required=True, help="逗号分隔，如 module_flash:execute,module_session:ensure,evidence:read")
    s.add_argument("--reason", required=True)
    s.add_argument("--resources", default="*", help="逗号分隔；默认 *（谨慎）")
    s.add_argument("--firmware-root", nargs="*", help="烧录必给：允许烧录目录白名单")
    s.add_argument("--ttl", type=int, default=3600)
    s.set_defaults(cmd_fn=cmd_auth)

    s = sub.add_parser("session", help="模块串口会话")
    ssub = s.add_subparsers(dest="saction", required=True)
    e = ssub.add_parser("ensure")
    e.add_argument("module", choices=FLASH_HOSTS)
    e.add_argument("--mapping", required=True, help="mapping_id，不硬编码 COM 号")
    e.add_argument("--client-request-id")
    e.set_defaults(cmd_fn=cmd_session)
    st = ssub.add_parser("stop")
    st.add_argument("session_id", help="ms-xxxx")
    st.add_argument("--force", action="store_true",
                    help="409「会话仍有活动观察任务」时用（先例：force stop 成功）")
    st.add_argument("--client-request-id")
    st.set_defaults(cmd_fn=cmd_session)

    ss = ssub.add_parser("send", help="发控制台命令并等回显（回显在会话日志，send 只回字节数）")
    ss.add_argument("module", choices=FLASH_HOSTS)
    ss.add_argument("text", help="命令文本，如 version / fcversion / reboot")
    ss.add_argument("--mapping", help="mapping_id（默认 cco→cco-main / sta→sta-main）")
    ss.add_argument("--wait-echo", type=float, default=4.0,
                    help="等回显秒数（默认 4s；回显落后于发送 2~3s）")
    ss.add_argument("--keep-session", action="store_true", help="不释放会话（默认发完即停）")
    ss.set_defaults(cmd_fn=cmd_session_send)

    sl = ssub.add_parser("log", help="读模块会话日志（尾部快照/本地过滤；增量协议由脚本维护）")
    sl.add_argument("--session-id", help="ms-xxxx；不给则 ensure 一个新会话")
    sl.add_argument("--module", choices=FLASH_HOSTS, default="cco")
    sl.add_argument("--mapping", help="mapping_id（配合 --module 自动 ensure）")
    sl.add_argument("--grep", help="本地正则过滤命中行")
    sl.add_argument("--tail", type=int, default=50)
    sl.set_defaults(cmd_fn=cmd_session_log)

    si = ssub.add_parser("identify", help="板身份识别（version/fcversion，不 reboot；固件分支代理判据）")
    si.add_argument("--mapping", required=True, help="如 sta-main / cco-main")
    si.add_argument("--keep-session", action="store_true", help="不释放会话")
    si.set_defaults(cmd_fn=cmd_session_identify)

    s = sub.add_parser("flash", help="烧录")
    ssub = s.add_subparsers(dest="faction", required=True)
    f = ssub.add_parser("submit")
    f.add_argument("bin")
    f.add_argument("--module", choices=FLASH_HOSTS, default="sta")
    f.add_argument("--mapping", help="不给则按 module 默认 cco-main/sta-main")
    f.add_argument("--session", help="已有 ms-xxxx；不给则自动 ensure")
    f.add_argument("--slot", type=int, default=0)
    f.add_argument("--client-request-id")
    f.add_argument("--new-key", action="store_true", help="强制新幂等键（仅在确认要重烧时用）")
    f.add_argument("--allow-any", action="store_true", help="允许非 iap_ 件名（不推荐）")
    f.set_defaults(cmd_fn=cmd_flash)

    r = ssub.add_parser("run", help="一条命令编排整条烧录链，输出单个 JSON 判定（主路径）")
    r.add_argument("--bin", help="iap 固件路径")
    r.add_argument("--latest", help="工程根：读其 latest_flash.json（build_variants.sh 生成）取最新件")
    r.add_argument("--module", choices=FLASH_HOSTS, default="sta")
    r.add_argument("--mapping", help="不给则按 module 默认 cco-main/sta-main")
    r.add_argument("--slot", type=int, default=0)
    r.add_argument("--timeout", type=int, default=420, help="等终态总时长（秒）")
    r.add_argument("--new-key", action="store_true",
                   help="同件真重烧（默认同件重提=回放既有 job，不重烧；重烧需人明确要求）")
    r.add_argument("--banner-wait", type=int, default=25,
                   help="BURN SUCCESS 后等横幅的秒数；仍缺则同会话自动 reboot 补采")
    r.add_argument("--keep-session", action="store_true", help="烧完不释放会话（默认释放）")
    r.set_defaults(cmd_fn=cmd_flash_run)

    s = sub.add_parser("wait", help="等 job 终态，失败自动归因")
    s.add_argument("job_id")
    s.add_argument("--timeout", type=int, default=600)
    s.set_defaults(cmd_fn=cmd_wait)

    s = sub.add_parser("evidence", help="读证据")
    s.add_argument("job_id")
    s.add_argument("--level", choices=["L1", "L2", "L3"], default="L1")
    s.add_argument("--limit", type=int, default=5)
    s.set_defaults(cmd_fn=cmd_evidence)

    s = sub.add_parser("simcon", help="模拟集中器（mapping_id 一律显式，默认 simcon，不自动选口）")
    ssub = s.add_subparsers(dest="simcon_action", required=True)

    sc = ssub.add_parser("lease", help="查 simcon 口占用（held=true 别提交，no_queue_reject 没人排队）")
    sc.set_defaults(cmd_fn=cmd_simcon_lease)

    sc = ssub.add_parser("build", help="语义构帧预览（只算字节不触串口；缺参 0 帧暴露）")
    sc.add_argument("--afn", required=True, help="两位十六进制（\"10\"，不带 H 后缀）或整数")
    sc.add_argument("--fn", required=True, help="\"F1\"/\"F230\"（十进制语义）或整数")
    sc.add_argument("--params", default="{}", help="JSON 字符串，键集合由 afn/fn 构帧契约决定")
    sc.add_argument("--direction", default="down")
    sc.add_argument("--profile", default=None)
    sc.add_argument("--seq", type=int, default=1)
    sc.set_defaults(cmd_fn=cmd_simcon_build)

    sc = ssub.add_parser("step", help="单步下发 / 只等一帧（send 与 recv-only 二选一；同步）")
    sc.add_argument("--send", help='"<afn> <fn> [params JSON]"，如 "10 F230 {\\"task_id\\":1}"')
    sc.add_argument("--recv-only", action="store_true", help="只等一帧 CCO 主动上报（不发送）")
    sc.add_argument("--expect-afn", help="预期 afn（06 等；send 模式带它=判对端应答，recv-only 模式=等待目标）")
    sc.add_argument("--expect-fn", help="预期 fn（F230 等；与 --expect-afn 配对）")
    sc.add_argument("--expect-timeout", type=int, default=None,
                    help="等待档位（不给走 expect_rules per-Fn 默认：5s/单抄59s/并抄99s）")
    sc.add_argument("--no-build-first", action="store_true",
                    help="跳过内置 build 预检（默认预检：缺参 0 帧暴露，别轻易跳）")
    sc.add_argument("--mapping", default="simcon", help="红线：显式 mapping_id，绝不自动选口")
    sc.add_argument("--profile", default=None)
    sc.add_argument("--client-request-id")
    sc.set_defaults(cmd_fn=cmd_simcon_step)

    sc = ssub.add_parser("verify", help="验证任务一条链：lease→build 预检→提交→等终态→判定归因（JSON）")
    sc.add_argument("--step", action="append", default=None,
                    help='单步骤 "<afn> <fn> [params JSON]"，可重复多次组成 steps')
    sc.add_argument("--steps-file", help="JSON 文件：steps[] 数组（或 {\"steps\":[...]}），支持语义步骤 wait_mclt_stored/read_mclt_11e3")
    sc.add_argument("--name", default=None, help="--step 时的步骤名（默认 s1）")
    sc.add_argument("--profile", default=None, help="全局信息（地址/协议类型）来自 profile，别塞进 params")
    sc.add_argument("--mapping", default="simcon", help="红线：显式 mapping_id")
    sc.add_argument("--timeout", type=int, default=300,
                    help="等终态总秒数（服务端 240s 硬闸；>240 的等待步骤要拆窗在客户端循环）")
    sc.add_argument("--fail-fast", type=int, default=None, choices=[0, 1])
    sc.add_argument("--enable-responder", type=int, default=None, choices=[0, 1])
    sc.add_argument("--client-request-id")
    sc.add_argument("--force", action="store_true", help="跳过 lease 闸门（不推荐；no_queue_reject 被拒就等）")
    sc.set_defaults(cmd_fn=cmd_simcon_verify)

    sc = ssub.add_parser("frames", help="会话帧日志（信封键 entries；游标 after_seq=next_after_seq）")
    sc.add_argument("--run-id", default=None, help="本次运行（verify/step 响应里的 run_id）")
    sc.add_argument("--session-id", default=None)
    sc.add_argument("--direction", choices=["tx", "rx"], default=None)
    sc.add_argument("--updown", choices=["up", "down"], default=None, help="up=上行帧（CCO 主动上报）")
    sc.add_argument("--afn", default=None)
    sc.add_argument("--fn", default=None)
    sc.add_argument("--kind", default=None, help="step_send/manual_send/auto_reply")
    sc.add_argument("--after-seq", type=int, default=None)
    sc.add_argument("--limit", type=int, default=50)
    sc.set_defaults(cmd_fn=cmd_simcon_frames)

    sc = ssub.add_parser("store", help="持久化库查询（跨会话保留；查「刚才那批」用 frames）")
    sc.add_argument("what", choices=["events", "snapshots", "mclt"],
                    help="events=06H 上报历史 / snapshots=下发查询快照 / mclt=F230 存数")
    sc.add_argument("--snapshot-id", default=None, help="snapshots 明细行（给快照 id）")
    sc.add_argument("--afn", default=None)
    sc.add_argument("--fn", default=None)
    sc.add_argument("--task-no", type=int, default=None)
    sc.add_argument("--limit", type=int, default=20)
    sc.set_defaults(cmd_fn=cmd_simcon_store)

    sc = ssub.add_parser("close", help="关 simcon 会话释放串口（僵尸会话兜底）")
    sc.set_defaults(cmd_fn=cmd_simcon_close)

    s = sub.add_parser("listener", help="侦听台（建索引/查帧/断跳追踪；索引库只读）")
    lsub = s.add_subparsers(dest="listener_action", required=True)

    ls = lsub.add_parser("index", help="对任意可读 7E 日志建索引并轮询到完成（离线排查标准入口）")
    ls.add_argument("path", help="日志绝对路径（无需拷贝进 data/logs/侦听台/）")
    ls.add_argument("--timeout", type=int, default=300, help="轮询上限秒数")
    ls.set_defaults(cmd_fn=cmd_listener_index)

    ls = lsub.add_parser("indexes", help="列出现有索引")
    ls.add_argument("--limit", type=int, default=20)
    ls.set_defaults(cmd_fn=cmd_listener_indexes)

    ls = lsub.add_parser("frames", help="查已解析帧（分页/按 nid/时间窗/关键字；游标 after_id）")
    ls.add_argument("--index", required=True, help="index_id（wb listener indexes 可列）")
    ls.add_argument("--nid", help="节点地址过滤")
    ls.add_argument("--query", help="关键字过滤")
    ls.add_argument("--start", help="开始时间 HH:MM:SS 或 HH:MM:SS.mmm")
    ls.add_argument("--end", help="结束时间")
    ls.add_argument("--offset", type=int, default=None)
    ls.add_argument("--after-id", dest="after_id", help="游标翻页（上一页最后一条 frame_id）")
    ls.add_argument("--limit", type=int, default=50)
    ls.add_argument(
        "--fields",
        help="字段投影（逗号分隔）：raw_hex,ack_peer,sta_tei,ori_tei,msg_seq,app_id,frm_type,"
             "meter_addrs,flow_dir,nid,sequence,byte_length,parse_error,assess_detail。"
             "判据列一次取齐，免逐帧拉详情或直接开库",
    )
    ls.set_defaults(cmd_fn=cmd_listener_frames)

    ls = lsub.add_parser("trace", help="断跳追踪：一轮业务 S1 发出→S2 ACK/响应→S3 接收，断在哪一跳")
    ls.add_argument("--app-id", required=True, help="业务特征必填：0003 并发抄表 / 0001 单表 / 00A1 / 0020 / 0008")
    ls.add_argument("--start", help="回放时间窗起 HH:MM:SS")
    ls.add_argument("--end", help="回放时间窗止")
    ls.add_argument("--live", action="store_true", help="只盯注册之后的新帧（不给 --start/--end 时用）")
    ls.add_argument("--scope", choices=["flow", "round", "campaign"], default="round")
    ls.add_argument("--msg-seq", dest="msg_seq", help="业务头报文序号（scope=flow 必给；取值来自单帧详情 feature_hint，不是页面 MAC 层 Msdu_seq）")
    ls.add_argument("--nid", help="节点地址")
    ls.add_argument("--dst-tei", dest="dst_tei")
    ls.add_argument("--frm-type", dest="frm_type")
    ls.add_argument("--raw-contains", dest="raw_contains")
    ls.add_argument("--timeout", type=int, default=60)
    ls.add_argument("--max-rounds", type=int, default=10)
    ls.set_defaults(cmd_fn=cmd_listener_trace)

    ls = lsub.add_parser("stop", help="停止串口采集释放 listener 口（与建索引互斥）")
    ls.add_argument("--force", action="store_true")
    ls.set_defaults(cmd_fn=cmd_listener_stop)

    s = sub.add_parser("simeter", help="模拟电表 645/698 从站（写操作走直连面免 Bearer；改表态自动备份回读）")
    msub = s.add_subparsers(dest="simeter_action", required=True)

    sm = msub.add_parser("status", help="电表脑+串口+会话状态")
    sm.set_defaults(cmd_fn=cmd_simeter_status)

    sm = msub.add_parser("open", help="开表口（mapping_id 或显式 port；parity 恒 N）")
    sm.add_argument("--mapping", default=None, help="工作台模式 mapping_id（如 listener/simeter）")
    sm.add_argument("--port", help="显式端口（/dev/pts/N）")
    sm.add_argument("--baudrate", type=int, default=None)
    sm.set_defaults(cmd_fn=cmd_simeter_open)

    sm = msub.add_parser("close", help="关表口释放资源注册")
    sm.set_defaults(cmd_fn=cmd_simeter_close)

    sm = msub.add_parser("hex", help="无串口调测：喂 645/698 请求帧 → 应答帧（最快验证表逻辑）")
    sm.add_argument("hexstr", help='645 请求帧 hex，如 "68123456789012681104333334336816"')
    sm.set_defaults(cmd_fn=cmd_simeter_hex)

    sm = msub.add_parser("frames", help="会话帧日志（链路是否在动看增量，别看 rx/tx 累计）")
    sm.add_argument("--dir", choices=["rx", "tx", "event"], default=None)
    sm.add_argument("--after-seq", type=int, default=None)
    sm.add_argument("--limit", type=int, default=50)
    sm.set_defaults(cmd_fn=cmd_simeter_frames)

    sm = msub.add_parser("data", help="读/设数据标识项（set 自动 备份→改→回读，红线由代码保证）")
    sm.add_argument("action", choices=["get", "set"])
    sm.add_argument("--di", default="00010000", help="显示序，如 00010000=正向有功总电能")
    sm.add_argument("--value", help="新值，如 '001234.56'")
    sm.set_defaults(cmd_fn=cmd_simeter_data)

    sm = msub.add_parser("config", help="读/改表配置 addr/version（set 自动 备份→改→回读）")
    sm.add_argument("action", choices=["get", "set"])
    sm.add_argument("--addr", help="12 位 BCD 表地址（对档联调设成 simcon 档案地址）")
    sm.add_argument("--version", choices=["07", "97"], default=None, help="645 协议版本")
    sm.set_defaults(cmd_fn=cmd_simeter_config)

    sm = msub.add_parser("clock", help="设表内时钟")
    sm.add_argument("--time", required=True, help="YYYY-MM-DD HH:MM:SS")
    sm.set_defaults(cmd_fn=cmd_simeter_clock)

    sm = msub.add_parser("oad", help="698 采集 OAD 数据集（三层视图/设运行时集/回落文件层）")
    sm.add_argument("action", choices=["get", "set"])
    sm.add_argument("--entries-file", help='JSON: entries:[{"oad":"20000201","data_hex":"1101","length":2}]'
                                           '（缺项 {"oad":"…","missing":true,"length":2}）')
    sm.add_argument("--reset", action="store_true", help="运行时集回落到文件层（实验后恢复口径）")
    sm.set_defaults(cmd_fn=cmd_simeter_oad)
    return p


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    json_flag = False
    while "--json" in argv:  # --json 任意位置可用（全局选项，避免 argparse 子命令作用域坑）
        json_flag = True
        argv.remove("--json")
    args = build_parser().parse_args(argv)
    if getattr(args, "mapping", None) is None and args.cmd == "flash":
        args.mapping = "cco-main" if args.module == "cco" else "sta-main"
    ctx = {"lines": [], "exit": 0, "json": json_flag}
    try:
        args.cmd_fn(ctx, args)
    except WbError as e:
        print("❌ %s" % e, file=sys.stderr)
        return e.exit_code
    if json_flag:
        print(json.dumps({"exit": ctx["exit"], "lines": ctx["lines"]}, ensure_ascii=False))
    elif ctx["lines"]:
        flush(ctx)
    return ctx["exit"]


if __name__ == "__main__":
    sys.exit(main())
