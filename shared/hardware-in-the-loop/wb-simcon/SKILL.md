---
name: wb-simcon
description: 什么时候用我：要让模拟集中器（simcon）在 CCO 本地总线上发一帧并判定对端反应——跑验证任务（verify）、单步下发/等一帧（step）、构帧预检（build）、翻收发帧日志（frames）、查 06H 上报与查询快照库（store）、跑并发抄表/档案/recipe。执行层是 `wb simcon *` 命令组（wb-base/scripts/wb.py），AI 跑命令 + 读输出即可；本文件只讲命令怎么选与输出怎么判。模拟电表（simeter）不归我。
argument-hint: "[任务，例如 跑一遍 anhui 验证任务 / 只等 06H-F230 上报 30 秒 / 预检 10H-F230 构帧 / 查本次运行发了哪些帧]"
metadata:
  author: reasonix
  version: "2.0.0"
  applies-to: 任意工作区（<WORKBENCH_ROOT> 路径根解析见 wb-base）
  source: 拆自 ai-control-plane（2026-10-28）；2026-11-27 v2.0.0 执行层脚本化：curl 序列与坑故事下沉，正文只留命令选型与判读
---

# 模拟集中器（wb-simcon）

本技能只讲**模拟集中器**这一条路。执行层命令在 `../wb-base/scripts/wb.py`（Python 3 标准库无依赖）：
`wb simcon lease / build / step / verify / frames / store / close`。参数红线、顺序、409 处置、
afn/fn 记法校验、失败归因已固化进命令，AI 不需要记——**跑命令、读输出、按 verdict 转述**。

归别的子技能的事：桥 preflight 与映射判读 → `wb-serial`；模拟电表 → `wb-simeter`；
离线构帧/回验 → `wb-appframe`；侦听台取证 → `wb-listener`；授权签发 → `wb-base`。

## 0. 命令选型（先选动作，再跑命令）

| 你要的结论 | 命令 | 同步性 | 看输出哪个字段 |
| --- | --- | --- | --- |
| 一组步骤整体过不过（回归/验收） | `wb simcon verify --step "afn fn params" …` 或 `--steps-file` | 异步，命令内部等到终态 | JSON 的 `verdict` / `business_verdict` / `steps_judged` |
| 一发一收是否符合预期（调单点） | `wb simcon step --send "afn fn params" [--expect-afn 00 --expect-fn F1]` | 同步 | `pass_kind=matched\|send_only` |
| CCO 会不会自己上报（等事件） | `wb simcon step --recv-only --expect-afn 06 --expect-fn F230 --expect-timeout 30` | 同步（受超时约束） | 同上；超时输出窗内收到帧 |
| 这帧长什么样（下发前预检） | `wb simcon build --afn 10 --fn F230 --params '{}'` | 同步，不触串口 | `hex` / `length`；422 缺参提示 |
| 刚才那批发了什么 | `wb simcon frames --run-id <run_id>` | 只读 | `entries[]` |
| 前天那批上报落库没有 | `wb simcon store events\|snapshots\|mclt` | 只读（持久化库） | `items[]` |
| 口被占着谁在用 | `wb simcon lease` | 只读 | `held` + holder |
| 提交报口占用但 lease 空闲（僵尸会话） | `wb simcon close` | 写 | 关闭后重试 |

选型原则不变：verify 出回归结论、step 调单点、build 只做下发前预检（0 帧 0 串口暴露缺参）。
**verify 与 step 都不用先手工查 lease**——命令内置闸门，held=true 时自动拒绝并告知占用者。

## 1. 固化进命令的红线（AI 无需操作，知道即可）

- **mapping_id 显式**：所有命令默认 `--mapping simcon`，永远带显式 mapping_id 提交；绝不自动选口
  （历史上自动选口掉到 `/dev/ttyS0` 报 EIO，见 `使用经验/`）。
- **afn/fn 记法本地校验**：`10H` 带后缀、`afn=300` 越界、`fn` 非 F 记法/整数，命令直接拒（退出码 2），
  不触服务端。合法：afn 两位十六进制 `"10"`（按字节取值）或 0~255 整数；fn `"F230"`（十进制语义）或整数。
- **先 build 再下发**：`verify` 对每个 send 自动 build 预检，`step` 默认预检（`--no-build-first` 跳过）。
  缺参死在预检（0 帧 0 串口）是正确姿势；`expect.afn/fn` 服务端不校验格式，写错只会匹配不上超时。
- **lease 闸门**：verify/step 提交前自动查占用（no_queue_reject，没人替你排队）；`held=true` 输出占用者
  kind/actor/elapsed 后退出。不并发重试、不硬抢。
- **幂等**：verify 自动带 `client_request_id`；重复提交复用原任务。
- **token**：v1 simcon 面即使本机也要 Bearer（`WORKBENCH_AI_TOKEN`，签发见 `wb auth`）；
  build/status/responders 直连面无鉴权。

## 2. 输出判读（AI 转述时按这张表）

### verify（JSON，verdict 五态）

| verdict | 含义 | 下一步 |
| --- | --- | --- |
| `verify_pass` | 任务 succeeded 且业务 pass（summary 里 `N pass/0 fail`） | 取 `run_id` → `wb simcon frames --run-id` 翻帧证据 |
| `verify_fail` | 任务跑完但业务 fail | 看 `steps_judged.pass_kinds` 里 send_only 的步——它只证明帧发出去了 |
| `build_failed` | 预检 422 缺参（未触串口） | 按响应补 params 再提交，这正是预检的价值 |
| `port_busy` | lease 闸门拦截 | 等占用者结束；提交报占用但 lease 空闲 = 僵尸会话，`wb simcon close` |
| `failed` / `timeout` | 强杀/错误/等待超时 | 按 `attribution` 归因（①steps.reason ③L1 ④operations.json 同 wb-base §3.4） |

**两种 pass 必须区分**（`steps_judged.pass_kinds[].pass_kind`）：
`matched`=匹配成功（prove 对端应答）；`send_only`=仅下发无接收断言（只 prove 帧发出去了）。
判「对端有没有反应」必须带 expect（step 加 `--expect-afn/--expect-fn`），别拿 send_only 的 pass 当成功。

**240s 硬闸**：服务端单 verify 任务 240s 总超时，超时强杀落 error 并留僵尸会话（占口、lease 显示空闲）。
长等待步骤（`wait_mclt_stored` timeout_s>180、expect_timeout>180）拆成多轮短窗 job 在客户端循环。

### step（人读输出）

- `pass_kind=matched`：透出 `matched` 帧 hex（实机 step 键只有 index/name/sent_hex/matched/parsed/reason/result；
  pairing/deny/bystanders 场景性出现，出现即透出）。
- `pass_kind=send_only`：明确告知"不证明对端反应"。
- 超时未匹配：输出窗内收到帧（`received_hex`）与逐帧差异——**超时未匹配是业务事实不是故障**；
  窗内 0 帧=查链路/上报周期，有帧不匹配=按差异自纠 expect。

### frames / store

- frames 信封键是 `entries`（不是 frames），翻页传 `--after-seq <next_after_seq>`；`counts{tx,rx,uplink}` 概览。
- 定位顺序：`run_id`（本次运行）→ `session_id`（这一路会话）→ 全量 + `--updown up --afn 06`（找上行）。
- store 是持久化库（跨会话、按天滚动 5 天）；frames 是本会话实时。查"刚才那批"用 frames。
- `store mclt` 是 F230 存数判据：**存数库只在本会话开启期间累积**，06H-F230 上报落在无会话窗口即丢失——
  存数类判据必须让会话覆盖上报窗口，别把历史记录当"刚存数"。

## 3. 分钟采集语义步骤（--steps-file）

steps 文件支持两个语义步骤（与 send 平级）：`wait_mclt_stored`（轮询 F230 入库，默认 900s 封顶 5s 一询，
>180s 要拆窗）、`read_mclt_11e3`（构 11E3 校验，freeze_time `"auto"` 取 wait 步骤上下文）。
组合：配任务 → 等存数 → 等补抄核帧。

**11E3 注入不可达**（两次台架实测）：11E3 由 CCO 冻结后约 9min 自主发起，simcon 交互口 raw 注入 11E3 不可达。
正确姿势：配任务 → 等 F230 存数（判据）→ CCO 自主补抄 → 核帧。
脚本/场景复用索引（不要重新造轮子）：`<WORKBENCH_ROOT>/tools/scripts/minute_collect/`（README 有索引）、
`apps/workbench/scenarios/chongqing_mclt_recheck_0037.json`；断言库 `libs/minute_assert`（只 import 不复制）。

## 4. 并发抄表/档案/recipe（直连面，curl 兜底）

`POST /api/simcon/batch_read`（`meters[]` 12 位表地址、`max_concurrent=5`、`mode=single|batch`）、
`GET /api/simcon/recipes`、`POST /api/simcon/recipes/{id}/run`、`GET /api/simcon/archive/query`、
`GET /api/simcon/report_buckets`（F230 桶 by_task/by_proto）、`GET /api/simcon/online`——
这组未进 CLI，契约原文见 `ai-control-plane/references/api-contract.md` §5。档案区工具：
`python3 <WORKBENCH_ROOT>/tools/scripts/archive_pool.py list|add|export`、`search_meter.py --minutes 15`。

**搜表 DT 编码**：DT2=0 时 DT1 逐位对应 F8..F1 ⇒ F2=0x02、F5=0x10（库卡 12H-F2 示例帧是错的，
以 `libs/sim_concentrator/frame_codec.fn_to_dt` 为准）。06H 帧别手工切字节，帧日志 `parsed.items` 已解码好。

## 5. 红线（命令没覆盖的人际边界）

1. **不可取消的不重试**：verify 提交即跑完；卡住就 `wb wait <job_id>` 到终态，不并发重提。
2. **409 不抢口**：等对方释放或改口；不偷偷 open 抢。
3. **只读取帧**：frames/store/session 只读；不写库、不改 `sc-*.jsonl`、不动 profile 文件。
4. **不复用别人的批次**：只交本批 `run_id` 的证据；两名执行者混流过的批次两份证据一律作废重跑。
5. **`raw` 别塞**：send 只接受 afn/fn+params（ADR-5）；要塞字节去 `wb-appframe` 离线构帧。

## 6. 历史坑档案（背景与完整时间线）

坑的**活判据**已固化进命令（本文 §1–§4）；过程复盘、实测时间线与代码定位在
`使用经验/simcon踩坑档案.md`，仅当命令输出与本文判读表对不上时翻。
遇到新坑：先判是不是命令 bug（跑 `python3 ../wb-base/scripts/test_wb.py` 对照 mock 判定路径），
命令行为与本文矛盾时**改命令并补 mock 测试**，再更新本文判读表——不往正文追加条例。

> 事实库：字段级契约在 `ai-control-plane/references/simcon.md`、`api-contract.md` §5、`operation-guide.md` §9；
> 旧门面归档 `_归档-门面v2.9.md` 仅当新文档查不到时参考。铁律不变：事实库改动只改一处，子技能不复制。
