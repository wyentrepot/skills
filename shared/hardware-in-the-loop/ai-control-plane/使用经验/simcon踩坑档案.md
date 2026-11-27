# simcon 踩坑档案（过程复盘与完整时间线）

> 2026-11-27 wb-simcon v2.0.0 脚本化时从 SKILL.md 正文迁出。坑的**活判据**已固化进
> `wb-base/scripts/wb.py` 的 simcon 命令组（mapping_id 显式、afn/fn 校验、build 预检、
> lease 闸门、两种 pass 区分、240s 拆窗提示、僵尸会话 close 兜底），本文只留背景、
> 时间线与代码定位，供命令行为与判读表矛盾时回溯。SKILL.md 正文不再复制本文内容。

## 1. 自动选口掉到 /dev/ttyS0（2026-10-28，T3 实机）

- **现象**：verify 不传 `mapping_id` 时服务端自选 `/dev/ttyS0`，报
  `Could not configure port: (5, 'Input/output error')`，并在 `data/logs/simcon/` 留下脏批
  `sc-20261028-114010--dev-ttyS0.jsonl`；显式 `"mapping_id":"simcon"` 后立刻成功
  （`port=/run/hplc/serial/simcon`，115200/N）。
- **来源**：ai-control-plane/references/simcon.md；validation-20261028/F2。
- **固化**：CLI 所有 simcon 命令默认 `--mapping simcon` 且永远写进请求体，无"不传"路径。

## 2. afn 写成 "10H" 曾伪装成"设备没响应"（2026-10-28 修复，8276bc8）

- **旧版**：`"10H"` 这类格式错 202 建 job → 后台构帧失败 → `result=fail`、`sent_hex=""`，
  与设备不应答无法区分。
- **现版**：提交即 422 `steps[0].send.afn 格式非法："10H"。合法写法：两位十六进制、不带后缀…`
  且不创建 job；整数越界（afn=300）同样 422，不再静默 `&0xFF` 截断。
- **CLI 加固**：本地先拦（退出码 2），连服务端 422 都不触发。注意 `expect.afn/fn` 服务端不校验，
  写 `"10H"` 不会 422，只会匹配不上超时——CLI 对 expect 同样本地校验。

## 3. verify 并发闸门统一（2026-10-28 90eead7）

- **旧版**：只有 verify 有闸，step/open/close 能在 verify 跑着时插进来。最严重后果不是失败而是
  **假通过**：verify 等应答时被别人的 step 帧喂到，把别人的应答当成自己的判 pass 写进结果表。
- **统一后**：verify/step/open/close 四入口共用一把闸门，v1/v2 一视同仁；
  409 报占用者原文：`已有模拟集中器任务在运行：actor=local:loopback，动作=verify，已运行 1.4s，
  operation=op-824182f2c7534422`。
- **两条已知边界**：闸门只盖 AI 面，GUI 页面走 `/api/simcon/*` 直连面仍可绕过——
  人点页面与 AI 跑 verify 同时进行时仍可能混流，混流批次两份证据一律作废。
- **固化**：CLI verify/step 提交前自动查 `/api/ai/v2/simcon/lease`，held=true 拒绝并输出占用者。

## 4. verify 240s 总超时硬闸与僵尸会话（2026-11-04 台架实测）

- **现象 1**：单 verify 任务 240s 总超时被底层线程强杀，报"验证总超时 240s…已废弃本次任务"。
  长等待步骤（wait_mclt_stored timeout_s>180、expect_timeout>180）必须拆成多轮短窗 job 客户端循环。
- **现象 2**：强杀后僵尸会话占口，再提交报"串口已被后端会话占用"，lease 仍显示空闲；
  处置 = `POST /api/simcon/close` 释放后重试（不要反复重提）。
- **现象 3**：F230 存数库只在本会话开启期间累积，06H-F230 上报落在无会话窗口即丢失，
  store/mclt 最新记录可能停在数小时前——存数类判据必须让会话覆盖上报窗口。
- **现象 4**：同日修复 10-F104 构帧（移出 `_NO_UNIT_DOWN`，并入 10-F21 家族"起始序号 2B 小端+
  数量 1B"；上行=总数量u16le+本次u8+地址6B+版本日期5B+厂商ASCII4B）。
- **现象 5**：STA 模块日志捕获可能停更，以 STA 日志为判据前先看 `data/logs/模块/sta/*.log` mtime。
- **固化**：verify timeout hint 提示拆窗；`wb simcon close` 作为僵尸会话兜底命令。

## 5. step 响应实机形状（2026-11-27 脚本化实测）

- v1 step 响应业务数据包在 `result` 层：`{"result": {"run_id", "step": {...}}, "operation_id", ...}`。
- `step` 键实测只有 `index/name/sent_hex/matched/parsed/reason/result`；
  **「两种 pass」的机器判据 = matched 是否非空**（非空=匹配成功；null=仅下发）。
  pairing/deny/bystanders 仅在 auto_expect/否认/插播场景出现。
- **教训**：wb-base SKILL.md §2.4 与老 simcon.md 写的 pairing 字段形状与实机不符（实机 14-F2
  显式 expect 命中时 pairing 仍为 null）。CLI 判据以 matched 为准；契约文档如需修正走事实库单点。

## 6. 11E3 注入不可达（2026-11-03 台架×2 实测，REQS-0037）

- 11E3 由 CCO 在冻结后约 9min 自主发起，simcon 交互口 raw 注入 11E3 实测不可达。
  正确姿势：配任务 → 等 F230 存数（判据）→ CCO 自主补抄 → 工作台/断言库核帧。
- 内层 698 分块是 85 05（读块），`minute_assert.parse_inner_698` 只认 85 02，勿混。
- 脚本索引：`tools/scripts/minute_collect/`（mclt_list_query.py / build_8505_block.py /
  build_link_frames.py / inject_8505_blocks.py）；场景 `apps/workbench/scenarios/chongqing_mclt_recheck_0037.json`。

## 7. 搜表 DT1 编码错（2026-10-28 实机，库卡勘误）

- DT2=0 时 DT1 逐位对应 F8..F1 ⇒ F2=0x02、F5=0x10。库卡「12H-F2 暂停路由」示例帧写 `12 04 00`（=F3）
  **是错的**，照抄会发错命令；以映射表与 `libs/sim_concentrator/frame_codec.fn_to_dt` 为准
  （已记入库 `经验索引.md`）。
- 06H 帧别手工切字节：simcon 帧日志 `parsed.items` 已把「从节点N地址/协议类型/设备类型/下接从节点」
  解码好，直接取用。
- 搜表期间 CCO 关白名单过滤（库卡 94）：现场看到 `ASSOC_RSLT_OUTOFLIST`（reason=1）时，
  要么先下发档案要么先跑一轮主动注册——这是业务态，不是故障。

---

# 串口会话与侦听台脚本化实测差异（2026-11-27 第二批）

> wb-serial v2.0.0 / wb-listener v2.0.0 脚本化（session send/log/identify、listener index/frames/trace）
> 真机冒烟发现的实机响应形状与文档差异。活判据已进 wb.py 与两技能判读表，此处留过程。

## 8. 会话日志行是 dict 不是字符串

- **文档口径**：`/api/module-serial/sessions/{id}/logs` 的 `lines` 是字符串行（含 `[RX]` 前缀）。
- **实机**：每行是 dict `{seq, ts, dir, text}`（dir=TX/RX/EVENT），`[RX]` 判定要在渲染后做。
- **固化**：`_session_logs_tail` 统一渲染成 `[seq][ts][DIR] text`，两种形状都兼容。

## 9. 业务日志流把命令回显判定冲成假阳性

- **现象**：STA beacon/工厂日志持续打印且也是 `[RX]` 行，send 后按"有新 RX 行"判回显，
  `version` 还没应答就判 echo_ok，echo 里全是业务日志——STA 实测踩中。
- **固化**：回显判定排除业务日志行（统一特征：行内有 `N | info|warn|error |` 源码定位，
  正则 `\d{4,} \| (info|warn|error|debug) \|` 与 `.c (\d+)`）；窗内只有业务日志 = no_echo。

## 10. 建索引轮询状态值是 completed 不是 idle

- **文档口径**（隐含）：轮询到"idle"当完成。
- **实机**：状态机 idle(未开始)→completed/error；completed 才是完成终态。轮询判 completed 后退出。

## 11. 帧列表行形状与断跳追踪受理形状

- **帧列表**：信封是 `{items, total, after_id, limit, offset}`（键是 items），行字段
  `frame_id/sequence/log_time/byte_length/summary/parse_error`——深度解析字段（FrmType/NID…）
  在 summary 字符串里，是否可用取决于 parse_backend 档位。游标用响应 `after_id`。
- **断跳追踪**：受理回 operation 信封 `{operation_id, kind:listener_trace, state:waiting}`，
  结果轮询 `GET /api/ai/v1/operations/{id}`（快照端点；`/wait` 端点回空 result），报告在
  `result.report`（含 trace_id/summary/rounds/proxy_graph）。
- **0 轮次是正常业务事实**：GW 层日志无 0001/0003 业务帧时 rounds=[]、bad_frames=8——
  CLI 空报告给"换特征/扩窗/先找帧再反推"提示，不引导怀疑服务故障。
