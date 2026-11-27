#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_wb — wb.py 冒烟测试：起一个模拟工作台，验证命令、判据与退出码。

不依赖真实工作台。契约语义以 wb-base/SKILL.md 为准（usable 判定、in_use 不阻塞、
409 非缺陷、失败归因四步、幂等键 md5 派生）。
"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

WB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "wb.py")

GOOD_PORT = {
    "id": "sta-main", "enabled": True, "workbench_ready": True, "errors": [],
    "checks": {"open_ok": True, "in_use": False}, "usable": True,
}
BAD_PORT = {
    "id": "bad-port", "enabled": True, "workbench_ready": False,
    "errors": ["windows 双通道断开"], "checks": {"open_ok": False, "in_use": False},
    "usable": False,
}
BUSY_PORT = {
    "id": "busy-port", "enabled": True, "workbench_ready": True, "errors": [],
    "checks": {"open_ok": None, "in_use": True}, "usable": True,
}

FLASH_BODIES = []  # 记录 flash-jobs 提交体，验证幂等键
STOPS = []         # 记录 stop 请求体（验证 force 兜底）
JOB_POLLS = {}     # job_id -> GET 次数（模拟异步）
FLASH_JOBS = {}    # client_request_id -> {job_id, session_id}（模拟服务端幂等注册表）

# ---- simcon mock 状态 ----
SIMCON_LEASE_HELD = False       # True=口被占（verify 提交被拒）
SIMCON_VERIFY_POLLS = {}        # job_id -> GET 次数（模拟异步）
VR_BODIES = []                  # 记录 verification-runs 提交体（验证 task 包裹 + mapping_id）


class MockWorkbench(BaseHTTPRequestHandler):
    def log_message(self, *a):  # 静默
        pass

    def _json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/api/health"):
            return self._json(200, {"status": "ok", "app": "workbench"})
        # 8766 v2.0.0：响应包一层 data（wb.py 需解包）
        if self.path.startswith("/host8766/api/v1/ports"):  # 占位：真机由宿主直连，CLI 单测不覆盖
            return self._json(200, {"ok": True, "data": {"ports": []}})
        if self.path.startswith("/api/ai/v1/audit"):
            if not self.headers.get("Authorization"):
                return self._json(401, {"detail": "缺少 Bearer token"})
            last_bin = FLASH_BODIES[-1]["bin_path"] if FLASH_BODIES else ""
            return self._json(200, {"entries": [
                {"action": "flash.authorization", "operation_id": "op-audit1",
                 "result": json.dumps({"bin_path": last_bin, "authorization_source": "local_full_env"})}]})
        if self.path.startswith("/api/ai/v2/jobs?"):
            return self._json(200, {"jobs": [
                {"job_id": v["job_id"], "kind": "flash_job", "client_request_id": k,
                 "state": "succeeded" if v["job_id"] == "job-run" else "failed"}
                for k, v in FLASH_JOBS.items()], "count": len(FLASH_JOBS)})
        if self.path.startswith("/api/ai/v2/jobs/job-run"):
            JOB_POLLS["job-run"] = JOB_POLLS.get("job-run", 0) + 1
            if JOB_POLLS["job-run"] >= 3:
                return self._json(200, {"job_id": "job-run", "job_state": "succeeded",
                                        "summary": "flash_job succeeded"})
            return self._json(200, {"job_id": "job-run", "job_state": "running"})
        if self.path.startswith("/api/ai/v2/jobs/job-failrun"):
            return self._json(200, {
                "job_id": "job-failrun", "job_state": "failed",
                "summary": "烧录失败：Bootloader prompt was not detected.",
                "result": {"error": "Bootloader prompt was not detected."},
                "underlying_refs": ["op-xyz"]})
        if self.path.startswith("/api/ai/v2/jobs/job-ok"):
            return self._json(200, {"job_id": "job-ok", "job_state": "succeeded",
                                    "summary": "flash_job succeeded"})
        if self.path.startswith("/api/ai/v2/jobs/job-fail"):
            return self._json(200, {
                "job_id": "job-fail", "job_state": "failed",
                "summary": "flash_job error",
                "result": {"result": {"steps": [
                    {"name": "s1", "result": "fail",
                     "reason": "Bootloader prompt was not detected", "sent_hex": ""}]}},
                "underlying_refs": ["op-xyz"]})
        # ---- simcon ----
        if self.path.startswith("/api/ai/v2/simcon/lease"):
            if SIMCON_LEASE_HELD:
                return self._json(200, {"held": True, "policy": "no_queue_reject",
                                        "holder": {"actor": "local:loopback", "kind": "verify",
                                                   "operation_id": "op-sim-1", "elapsed_seconds": 1.4}})
            return self._json(200, {"held": False, "holder": None, "policy": "no_queue_reject"})
        if self.path.startswith("/api/ai/v1/simcon/frames"):
            return self._json(200, {"session_id": "sc-s", "entries": [
                {"seq": 12, "frame_hex": "68 33 00 43", "kind": "step_send", "direction": "tx",
                 "parsed": {"items": [{"name": "从节点地址", "value": "066110000066"}]}},
                {"seq": 13, "frame_hex": "68 22 06 43", "kind": "auto_reply", "direction": "rx"}],
                "next_after_seq": 13, "matched_total": 2, "has_more": False,
                "counts": {"tx": 1, "rx": 1, "uplink": 1}})
        if self.path.startswith("/api/ai/v1/simcon/store/mclt"):
            return self._json(200, {"items": [{"frame_id": "f-1", "task_id": 1, "freeze_time": "2026-11-27 11:00:00"}]})
        if self.path.startswith("/api/ai/v1/simcon/store/events"):
            return self._json(200, {"items": [{"event": "06H", "count": 42}]})
        if self.path.startswith("/api/ai/v1/simcon/store/snapshots/"):
            return self._json(200, {"items": [{"item": 1, "addr": "066110000066"}]})
        if self.path.startswith("/api/ai/v1/simcon/store/snapshots"):
            return self._json(200, {"items": [{"snapshot_id": 1, "afn": "10", "fn": "F2"}]})
        if self.path.startswith("/api/ai/v2/jobs/sim-vr-run"):
            SIMCON_VERIFY_POLLS["sim-vr-run"] = SIMCON_VERIFY_POLLS.get("sim-vr-run", 0) + 1
            if SIMCON_VERIFY_POLLS["sim-vr-run"] >= 2:
                return self._json(200, {"job_id": "sim-vr-run", "job_state": "succeeded",
                                        "summary": "verification_run succeeded: pass (2 pass/0 fail)",
                                        "result": {"result": {"run_id": "run-sim-1", "steps": [
                                            {"name": "s1", "result": "pass", "reason": "仅下发，无接收断言"},
                                            {"name": "s2", "result": "pass", "reason": "匹配成功",
                                             "pairing": {"rule_id": "r1", "expect": "00 41"}},
                                        ]}}})
            return self._json(200, {"job_id": "sim-vr-run", "job_state": "running"})
        if self.path.startswith("/api/ai/v2/jobs/sim-vr-fail"):
            return self._json(200, {"job_id": "sim-vr-fail", "job_state": "succeeded",
                                    "summary": "verification_run succeeded: fail (0 pass/1 fail)",
                                    "result": {"result": {"run_id": "run-sim-2", "steps": [
                                        {"name": "s1", "result": "fail",
                                         "reason": "构帧失败:缺少参数 duration", "sent_hex": ""}]}}})
        if "/evidence" in self.path:
            return self._json(200, {"level": "L1", "items": []})
        return self._json(404, {"detail": "no route " + self.path})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        if self.path.startswith("/api/serial-bridge/verify"):
            ports = []
            for pid in body.get("ports", []):
                m = {"sta-main": GOOD_PORT, "bad-port": BAD_PORT, "busy-port": BUSY_PORT}
                ports.append(m.get(pid, {"id": pid, "errors": ["unknown port"], "usable": False}))
            return self._json(200, {"ports": ports})
        if self.path.startswith("/api/ai/v2/module-actions"):
            if body.get("action") == "stop":
                if body.get("force"):
                    return self._json(200, {"job_state": "succeeded"})
                return self._json(409, {"code": "409", "message": "会话仍有活动观察任务，不能停止"})
            if body.get("mapping_id") == "bad-port":
                return self._json(409, {"code": 409, "message": "串口占用"})
            return self._json(200, {"job_state": "succeeded",
                                    "result": {"result": {"session_id": "ms-test123"}}})
        if self.path.startswith("/api/ai/v2/flash-jobs"):
            FLASH_BODIES.append(body)
            k = body.get("client_request_id")
            stored = FLASH_JOBS.get(k)
            if stored and stored.get("session_id") != body.get("session_id"):
                return self._json(409, {"code": "409", "message": "幂等键与既有请求不一致"})
            jid = "job-failrun" if "fail" in body.get("bin_path", "") else "job-run"
            FLASH_JOBS.setdefault(k, {"job_id": jid, "session_id": body.get("session_id")})
            return self._json(202, {"job_state": "running", "job_id": jid, "verdict": None})
        if self.path.startswith("/api/ai/v1/admin/grants"):
            if self.headers.get("X-Workbench-Admin-Key") != "test-key":
                return self._json(403, {"detail": "admin key 错"})
            return self._json(200, {"grant": {"grant_id": "g1", "scopes": body.get("scopes"),
                                              "firmware_roots": body.get("firmware_roots")},
                                    "token": "tok-secret-once"})
        # ---- simcon ----
        if self.path.startswith("/api/simcon/build"):  # 直连面，无 Bearer
            afn, fn = body.get("afn"), body.get("fn")
            params = body.get("params") or {}
            # (afn=10,fn=2) 且无参 → 缺参 422（verify build 预检演示）；(afn=10,fn=230) 带无参 → 缺 nid
            if (afn, fn) == ("10", 2):
                return self._json(422, {"detail": "构帧失败:缺少参数 duration"})
            if afn == "10" and fn == 230 and not params:
                return self._json(422, {"detail": "构帧失败:缺少参数 nid"})
            return self._json(200, {"hex": "68 0F 00 43", "length": 15})
        if self.path.startswith("/api/ai/v1/simcon/step"):
            if body.get("recv_only"):
                et = body.get("expect") or {}
                if (et.get("afn"), et.get("fn")) == ("06", 230):
                    return self._json(200, {"result": "pass", "step": {
                        "pairing": {"rule_id": "r230", "desc": "06H-F230 上报", "timeout": 30}}})
                return self._json(200, {"result": "fail", "step": {
                    "reason": "等待超时：AFN 不匹配: 期望0x06, 实际0x10"}})
            send = body.get("send") or {}
            if send.get("afn") == "10" and send.get("fn") == 230 and not send.get("params"):
                return self._json(422, {"detail": "steps[0].send.afn 格式非法或缺少参数 nid"})
            if send.get("fn") == 2:  # 14-F2 语义：应答匹配（实机形状：result 包 result 层，matched=hex）
                return self._json(200, {"result": {"run_id": "run-x", "step": {
                    "name": "单步", "result": "pass", "reason": "匹配成功",
                    "matched": "68 15 00 83 00 00 40", "pairing": None, "deny": None}}})
            return self._json(200, {"result": "pass", "step": {"reason": "仅下发，无接收断言", "matched": None}})
        if self.path.startswith("/api/ai/v2/verification-runs"):
            VR_BODIES.append(body)
            task = body.get("task") or {}
            if not isinstance(task, dict) or "steps" not in task:
                return self._json(422, {"message": "Extra inputs are not permitted: id/profile/steps"})
            if task.get("mapping_id") != "simcon":
                return self._json(202, {"job_state": "running", "job_id": "sim-wrongport"})
            if "fail" in json.dumps(task.get("steps", []), ensure_ascii=False):
                return self._json(202, {"job_state": "running", "job_id": "sim-vr-fail"})
            return self._json(202, {"job_state": "running", "job_id": "sim-vr-run"})
        if self.path.startswith("/api/ai/v1/simcon/close"):
            return self._json(200, {"closed": True})
        return self._json(404, {"detail": "no route " + self.path})


class TestWb(unittest.TestCase):
    proc = None

    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), MockWorkbench)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.tmp = tempfile.mkdtemp()
        ops_dir = os.path.join(cls.tmp, "apps", "workbench", "runtime", "ai-control")
        os.makedirs(ops_dir)
        with open(os.path.join(ops_dir, "operations.json"), "w") as f:
            json.dump([{"operation_id": "op-xyz", "error": "serial open failed: device absent"}], f)
        cls.bin = os.path.join(cls.tmp, "iap_sta_venus2m_hv0101_sv001401_date260509_FC_F8_isv090007_idate261111.bin")
        open(cls.bin, "wb").write(os.urandom(1024))
        cls.failbin = os.path.join(cls.tmp, "iap_sta_fail_idate261111.bin")
        open(cls.failbin, "wb").write(os.urandom(1024))
        # 会话日志（含 BURN SUCCESS + 包数 + 烧后横幅），供 run 判定
        logdir = os.path.join(cls.tmp, "data", "logs", "模块", "sta")
        os.makedirs(logdir, exist_ok=True)
        cls.log = os.path.join(logdir, "20261118-103504_[sta]_[sta-main-COM18--run-hplc-serial-sta-main].log")
        open(cls.log, "w", encoding="utf-8").write(
            "[EVENT] 串口会话打开 session_id=ms-x mapping_id=sta-main\n"
            "[EVENT] XMODEM progress packet=1/2 bytes=1024/2048 pct=50\n"
            "[EVENT] XMODEM progress packet=2/2 bytes=2048/2048 pct=100\n"
            "[EVENT] 烧录完成：BURN SUCCESS\n"
            "[EVENT] RX text: 'Unicorn Bootloader\r\n boot_ver:ver_02-00-57\r\n sdk_ver:ver_03-00-03-11\r\n"
            " hver:0101, sver:001401\r\n isv :090007\r\n isv date:2026-11-11'\n")
        cls.latest = os.path.join(cls.tmp, "latest_flash.json")
        json.dump({"repo": cls.tmp, "target": "sta_venus2m",
                   "artifacts": [{"variant": "baseline", "bin_path": cls.bin}],
                   "latest": {"variant": "baseline", "bin_path": cls.bin}}, open(cls.latest, "w"))

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def setUp(self):
        FLASH_JOBS.clear()
        JOB_POLLS.clear()
        FLASH_BODIES.clear()
        VR_BODIES.clear()
        SIMCON_VERIFY_POLLS.clear()
        global SIMCON_LEASE_HELD
        SIMCON_LEASE_HELD = False

    def run_wb(self, *args, root=None, env_extra=None):
        env = dict(os.environ, WORKBENCH_BASE="http://127.0.0.1:%d" % self.port)
        if env_extra:
            env.update(env_extra)
        if root:
            env["WORKBENCH_ROOT"] = root
        p = subprocess.run([sys.executable, WB] + list(args), capture_output=True, text=True, env=env, timeout=60)
        return p

    def test_health(self):
        p = self.run_wb("health")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("✅", p.stdout)

    def test_preflight_good(self):
        p = self.run_wb("preflight", "sta-main")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("可过线", p.stdout)

    def test_preflight_bad(self):
        p = self.run_wb("preflight", "bad-port")
        self.assertEqual(p.returncode, 1)
        self.assertIn("不可过线", p.stdout)
        self.assertIn("windows 双通道断开", p.stdout)

    def test_preflight_busy_not_blocking(self):
        p = self.run_wb("preflight", "busy-port")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("in_use=true 不阻塞", p.stdout)

    def test_session_ensure(self):
        p = self.run_wb("session", "ensure", "sta", "--mapping", "sta-main")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("ms-test123", p.stdout)

    def test_session_409(self):
        p = self.run_wb("session", "ensure", "sta", "--mapping", "bad-port")
        self.assertEqual(p.returncode, 1)
        self.assertIn("409", p.stdout)

    def test_flash_run_success_e2e(self):
        p = self.run_wb("flash", "run", "--bin", self.bin, "--module", "sta",
                        "--mapping", "sta-main", "--timeout", "60", root=self.tmp,
                        env_extra={"WORKBENCH_AI_ADMIN_KEY": "test-key"})
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        j = json.loads(p.stdout.strip())
        self.assertEqual(j["verdict"], "flash_ok")
        self.assertEqual(j["banner"]["isv"], "090007")
        self.assertEqual(j["banner"]["isv_date"], "2026-11-11")
        cmpj = j["件名比对"]
        self.assertEqual(cmpj["可比数"], 4)
        self.assertEqual(cmpj["命中数"], 4)
        self.assertEqual([x["件名字段"] for x in cmpj["横幅无对应字段"]], ["260509", "FC_F8"])
        self.assertTrue(j["packet"]["全等"])
        self.assertEqual(j["audit"]["authorization_source"], "local_full_env")
        self.assertIn("README.md", os.listdir(j["evidence_dir"]))
        self.assertEqual(j["session_stop"], "ok")

    def test_flash_run_latest(self):
        p = self.run_wb("flash", "run", "--latest", self.tmp, "--module", "sta",
                        "--mapping", "sta-main", "--timeout", "60", root=self.tmp)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        j = json.loads(p.stdout.strip())
        self.assertEqual(j["bin"]["path"], self.bin)
        self.assertEqual(j["verdict"], "flash_ok")

    def test_flash_run_failure_attribution(self):
        p = self.run_wb("flash", "run", "--bin", self.failbin, "--module", "sta",
                        "--mapping", "sta-main", "--timeout", "60", root=self.tmp)
        self.assertEqual(p.returncode, 1)
        j = json.loads(p.stdout.strip())
        self.assertEqual(j["verdict"], "flash_failed")
        self.assertIn("attribution", j)
        self.assertIn("空行自证", j["hint"])

    def test_flash_run_rejects_non_iap(self):
        fake = os.path.join(self.tmp, "flash_prod.bin")
        open(fake, "wb").write(b"x" * 64)
        p = self.run_wb("flash", "run", "--bin", fake, root=self.tmp)
        self.assertEqual(p.returncode, 1)
        self.assertIn("rejected", json.loads(p.stdout.strip())["verdict"])

    def test_flash_run_replay_on_key_conflict(self):
        import hashlib
        key = "flash-%s-%s" % (os.path.basename(self.bin),
                               hashlib.md5(open(self.bin, "rb").read()).hexdigest()[:8])
        # 模拟此前已用另一会话烧过同件：同键绑定不同会话
        FLASH_JOBS[key] = {"job_id": "job-run", "session_id": "ms-other"}
        p = self.run_wb("flash", "run", "--bin", self.bin, "--module", "sta",
                        "--mapping", "sta-main", "--timeout", "60", root=self.tmp)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        j = json.loads(p.stdout.strip())
        self.assertEqual(j["verdict"], "flash_ok")
        self.assertTrue(j.get("idempotent_replay") or any(
            "回放" in s.get("note", "") for s in j.get("steps", [])))

    def test_session_stop_needs_force_on_409(self):
        p = self.run_wb("session", "stop", "ms-test123")
        self.assertEqual(p.returncode, 1)
        self.assertIn("--force", p.stdout)
        p2 = self.run_wb("session", "stop", "ms-test123", "--force")
        self.assertEqual(p2.returncode, 0, p2.stdout + p2.stderr)

    def test_flash_submit_idempotent_key(self):
        p1 = self.run_wb("flash", "submit", self.bin, "--session", "ms-test123")
        self.assertEqual(p1.returncode, 0, p1.stdout + p1.stderr)
        self.assertIn("job_id=job-run", p1.stdout)
        p2 = self.run_wb("flash", "submit", self.bin, "--session", "ms-test123")
        self.assertEqual(p2.returncode, 0)
        self.assertEqual(FLASH_BODIES[-2]["client_request_id"], FLASH_BODIES[-1]["client_request_id"],
                         "同件重提必须复用同一幂等键")
        self.assertIn("md5=", p1.stdout)

    def test_flash_rejects_non_iap(self):
        fake = os.path.join(self.tmp, "flash_prod.bin")
        open(fake, "wb").write(b"x" * 64)
        p = self.run_wb("flash", "submit", fake, "--session", "ms-test123")
        self.assertEqual(p.returncode, 2)
        self.assertIn("iap_", p.stderr)

    def test_wait_success(self):
        p = self.run_wb("wait", "job-ok")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("succeeded", p.stdout)
        self.assertIn("BURN SUCCESS", p.stdout)  # 成功也要提醒 verdict≠业务判定

    def test_wait_failure_attribution(self):
        p = self.run_wb("wait", "job-fail", root=self.tmp)
        self.assertEqual(p.returncode, 1)
        self.assertIn("① step[s1]", p.stdout)
        self.assertIn("根本没发出去", p.stdout)
        self.assertIn("④ operations.json", p.stdout)
        self.assertIn("serial open failed: device absent", p.stdout)
        self.assertIn("L1 证据 items:[]", p.stdout)

    def test_auth_token_masked_in_json(self):
        env = dict(os.environ, WORKBENCH_AI_ADMIN_KEY="test-key",
                   WORKBENCH_BASE="http://127.0.0.1:%d" % self.port)
        p = subprocess.run([sys.executable, WB, "auth", "--scopes", "module_flash:execute",
                            "--reason", "测试", "--json"],
                           capture_output=True, text=True, env=env, timeout=30)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertNotIn("tok-secret-once", p.stdout, "--json 也要遮蔽 token")

    def test_conn_refused(self):
        env = dict(os.environ, WORKBENCH_BASE="http://127.0.0.1:1")
        p = subprocess.run([sys.executable, WB, "health"], capture_output=True, text=True, env=env, timeout=30)
        self.assertEqual(p.returncode, 3, p.stdout + p.stderr)
        self.assertIn("工作台不在线", p.stderr)


class TestSimcon(unittest.TestCase):
    """wb-simcon 判定路径：mapping_id 红线、afn/fn 记法、lease 闸门、两种 pass、task 包裹、游标。"""

    proc = None

    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), MockWorkbench)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def setUp(self):
        VR_BODIES.clear()
        SIMCON_VERIFY_POLLS.clear()
        global SIMCON_LEASE_HELD
        SIMCON_LEASE_HELD = False

    def run_wb(self, *args):
        env = dict(os.environ, WORKBENCH_BASE="http://127.0.0.1:%d" % self.port)
        return subprocess.run([sys.executable, WB] + list(args), capture_output=True, text=True, env=env, timeout=60)

    def test_build_rejects_h_suffix(self):
        p = self.run_wb("simcon", "build", "--afn", "10H", "--fn", "F1")
        self.assertEqual(p.returncode, 2)
        self.assertIn("10H", p.stderr)
        self.assertIn("口语记法", p.stderr)

    def test_build_rejects_fn_overflow(self):
        p = self.run_wb("simcon", "build", "--afn", "10", "--fn", "F300")
        self.assertEqual(p.returncode, 2)
        self.assertIn("越界", p.stderr)

    def test_build_ok(self):
        # 10-F230 无参在 mock 构帧是缺参 422；给上 params 才走通（顺带验证 params 透传）
        p = self.run_wb("simcon", "build", "--afn", "10", "--fn", "F230", "--params", '{"task_id":1}')
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("构帧预览 OK", p.stdout)
        self.assertIn("68 0F 00 43", p.stdout)

    def test_build_422_lacks_param_hint(self):
        p = self.run_wb("simcon", "build", "--afn", "10", "--fn", "F2", "--params", '{"x":1}')
        self.assertEqual(p.returncode, 1)
        self.assertIn("缺少参数", p.stdout)
        self.assertIn("0 帧 0 串口", p.stdout)

    def test_lease_busy_blocks(self):
        global SIMCON_LEASE_HELD
        SIMCON_LEASE_HELD = True
        p = self.run_wb("simcon", "lease")
        self.assertEqual(p.returncode, 1)
        self.assertIn("占用中", p.stdout)
        self.assertIn("no_queue_reject", p.stdout)
        # verify 提交被闸门拦截：不产生 verification-runs 请求
        p2 = self.run_wb("simcon", "verify", "--step", "10 F1 {}")
        self.assertEqual(p2.returncode, 1)
        self.assertEqual(VR_BODIES, [], "held=true 时 verify 必须在闸门被拒，不发提交")
        self.assertIn("port_busy", p2.stdout)

    def test_lease_free(self):
        p = self.run_wb("simcon", "lease")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("空闲", p.stdout)

    def test_step_send_only_pass_labeled(self):
        p = self.run_wb("simcon", "step", "--send", "12 F1 {}")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("send_only", p.stdout)
        self.assertIn("不证明对端反应", p.stdout)

    def test_step_matched_pass(self):
        p = self.run_wb("simcon", "step", "--send", "14 F2 {}", "--no-build-first")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("pass_kind=matched", p.stdout)
        self.assertIn("68 15 00 83", p.stdout)  # matched 帧透出

    def test_step_recv_only_wait_frame(self):
        p = self.run_wb("simcon", "step", "--recv-only", "--expect-afn", "06", "--expect-fn", "F230",
                        "--expect-timeout", "30")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("pass_kind=matched", p.stdout)

    def test_step_recv_only_timeout_diff(self):
        # 等错目标（mock 无 0A-F1 匹配）→ 超时失败，原因带逐帧差异
        p = self.run_wb("simcon", "step", "--recv-only", "--expect-afn", "0A", "--expect-fn", "F1",
                        "--expect-timeout", "2")
        self.assertEqual(p.returncode, 1)
        self.assertIn("AFN 不匹配", p.stdout)
        self.assertIn("期望0x06, 实际0x10", p.stdout)

    def test_step_rejects_send_with_recv_only(self):
        p = self.run_wb("simcon", "step", "--send", "10 F1", "--recv-only")
        self.assertEqual(p.returncode, 2)

    def test_step_build_first_blocks_missing_param(self):
        # 10 F230 无参走 build 预检：mock 构帧 (10,230) 无参 → 422 缺 nid（预检先死，未触 simcon/step）
        # WbError 走 stderr（rc=1），所以断言对象是 stderr
        p = self.run_wb("simcon", "step", "--send", "10 F230 {}")
        self.assertEqual(p.returncode, 1)
        self.assertIn("build 预检失败", p.stderr)
        self.assertIn("未触串口", p.stderr)
        # 关闭预检后放行到 step（mock step 对 (10,230) 无参给 422 缺参）
        p2 = self.run_wb("simcon", "step", "--send", "10 F230 {}", "--no-build-first")
        self.assertEqual(p2.returncode, 1)
        # 带参后正常（matched pass，fn=2 走 14-F2 语义）
        p3 = self.run_wb("simcon", "step", "--send", "14 F2 {\"x\":1}", "--no-build-first")
        self.assertEqual(p3.returncode, 0, p3.stdout + p3.stderr)
        self.assertIn("pass_kind=matched", p3.stdout)

    def test_verify_task_wrapped_and_mapping_forced(self):
        p = self.run_wb("simcon", "verify", "--step", "10 F1 {}", "--step", "14 F2 {}",
                        "--profile", "anhui", "--timeout", "60")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(len(VR_BODIES), 1)
        body = VR_BODIES[0]
        self.assertIn("task", body, "v2 body 必须是 {\"task\":{…}} 形状")
        task = body["task"]
        self.assertEqual(task["mapping_id"], "simcon", "mapping_id 必须显式进 task")
        self.assertEqual(task["profile"], "anhui")
        self.assertEqual(len(task["steps"]), 2)
        self.assertEqual(task["steps"][0]["send"]["fn"], 1, "F1 规范化为整数")
        j = json.loads(p.stdout.strip())
        self.assertEqual(j["verdict"], "verify_pass")
        self.assertEqual(j["business_verdict"], "pass")
        kinds = {s["step"]: s["pass_kind"] for s in j["steps_judged"]["pass_kinds"]}
        self.assertEqual(kinds["s1"], "send_only")
        self.assertEqual(kinds["s2"], "matched")

    def test_verify_business_fail_despite_succeeded(self):
        # (10,2) 构帧 mock 422「缺少参数 duration」→ build 预检失败？不：verify 里 send.afn="10" fn=2
        # 走 mock build 422 → verdict=build_failed。这里要业务 fail，改用 step 文件里带 "fail" 标记的 step
        steps_file = os.path.join(self.tmpdir(), "steps_fail.json")
        json.dump({"steps": [{"name": "s1", "send": {"afn": "10", "fn": "F230", "params": {"fail": True}}}]},
                  open(steps_file, "w"))
        p = self.run_wb("simcon", "verify", "--steps-file", steps_file, "--timeout", "30")
        self.assertEqual(p.returncode, 1)
        j = json.loads(p.stdout.strip())
        self.assertEqual(j["verdict"], "verify_fail")
        self.assertEqual(j["business_verdict"], "fail")
        self.assertIn("succeeded≠验证通过", j["hint"])
        self.assertEqual(j["steps_judged"]["fail"], 1)

    def tmpdir(self):
        import tempfile
        d = tempfile.mkdtemp(prefix="wb-steps-")
        self.addCleanup(lambda: None)
        return d

    def test_verify_flat_body_would_422(self):
        # 服务端形状校验存在性：平铺 body（无 task 包裹）→ mock 422（脚本已保证包裹，此测守服务端契约）
        from urllib import request as _ur, error as _ue
        req = _ur.Request("http://127.0.0.1:%d/api/ai/v2/verification-runs" % self.port,
                                     data=json.dumps({"id": "t1", "steps": []}).encode(),
                                     method="POST", headers={"Content-Type": "application/json"})
        try:
            _ur.urlopen(req)
            self.fail("平铺 body 应被 422 拒绝")
        except _ue.HTTPError as e:
            self.assertEqual(e.code, 422)

    def test_frames_entries_envelope(self):
        p = self.run_wb("simcon", "frames", "--updown", "up", "--limit", "10")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("entries", p.stdout)
        self.assertIn("next_after_seq=13", p.stdout)

    def test_store_mclt(self):
        p = self.run_wb("simcon", "store", "mclt", "--limit", "5")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("freeze_time", p.stdout)

    def test_close(self):
        p = self.run_wb("simcon", "close")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("串口释放", p.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
