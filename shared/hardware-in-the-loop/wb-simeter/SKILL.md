---
name: wb-simeter
description: 什么时候用我：要调模拟电表（sim_meter，645/698 双协议从站）——查电表脑状态（wb simeter status）、无串口喂 645 请求帧看应答（wb simeter hex）、改表内数据/地址/时钟（wb simeter data/config/clock，自动备份回读）、配 698 采集 OAD 数据集（wb simeter oad）、查会话帧日志（wb simeter frames）、开表口对档联调（wb simeter open/close）。只讲模拟电表这一个服务：模拟集中器本体去 wb-simcon，串口会话与桥 preflight 去 wb-serial，烧录去 wb-flash，离线帧解析去 wb-appframe。
argument-hint: "[任务，如 喂一帧645读电能 / 对档联调改地址 / 配698 OAD数据集 / 查电表帧日志]"
metadata:
  author: reasonix
  version: 2.0.0
  applies-to: 本机工作台 8790（`/api/simeter/*`，三形态同路径）；独立版端口见部署表
  source: 拆自 ai-control-plane（2026-10-28）；2026-11-27 v2.0.0 执行层脚本化：状态/喂帧/表态/OAD 固化进 wb.py
---

# 模拟电表子技能（wb-simeter）

**只讲模拟电表 `sim_meter`（645/698 双协议从站）的调测**。执行层命令在 `../wb-base/scripts/wb.py`：
`wb simeter status|open|close|hex|frames|data|config|clock|oad`。写操作全走直连面 `/api/simeter/*`
（免 Bearer；v2 侧只有 `simeter_frames.read` 只读——**别走 v2 改表**）。
端点全集与错误语义以自描述小抄 `GET /api/simeter/_meta` 为准（响应内即契约）。

## 0. 命令选型

| 你要干什么 | 命令 | 看输出什么 |
| --- | --- | --- |
| 查电表脑/串口/会话状态 | `wb simeter status` | addr/version/baud/parity + 串口是否打开 |
| 验证表逻辑（不开串口，最快） | `wb simeter hex "<645请求帧>"` | `应答帧` 或三类无应答判定（§2） |
| 看链路是否在动 | `wb simeter frames [--dir rx\|tx\|event]` | entries 增量（**别看 rx/tx 累计计数**） |
| 改表内数据（如抄表值） | `wb simeter data set --di 00010000 --value '001234.56'` | verdict + backup（自动还原提示） |
| 对档联调改地址 | `wb simeter config set --addr <simcon档案地址>` | verdict + backup |
| 设表内时钟 | `wb simeter clock --time "YYYY-MM-DD HH:MM:SS"` | 成功确认 |
| 配 698 采集 OAD 数据集 | `wb simeter oad set --entries-file <json>`；实验后 `--reset` 回落 | 生效视图 |
| 开表口跑真实链路 | `wb simeter open --mapping <id>` / `close` | 串口状态 |

## 1. 固化进命令的红线（AI 无需操作，知道即可）

- **改表态前备份、改完回读**：`data set` / `config set` 内部自动 备份→改→回读 三步，
  输出 `backup` 与还原命令——红线由代码保证，不再靠 AI 记。
- **parity 恒 N**：open 一律按 N 开（WSL pts 不接受 PARENB，线参由 Windows 侧对端决定）。
- **工作台重启带走 simeter 会话与 frames**（重启后必须重新 open，否则 STA 698 WithList 全部无应答、
  冻结数据全缺）——status 输出里有提醒。
- **OAD effective 优先级**：API 运行时集 > 文件层（`data/oad_dataset.json`）；实验后
  `oad set --reset` 回落，否则后续冻结持续缺数。
- **改了 `libs/sim_meter` 代码必须重启工作台才生效**：进程内 Python 模块是旧代码
  （探帧无应答曾被误判为协议态问题，排查多次踩过）。

## 2. 输出判读

### hex（无串口调测，三判定）

| 输出 | 判读 |
| --- | --- |
| `✅ 应答帧 + DI/func/value` | 表逻辑正常；645 帧要素见下 |
| `非本表地址，不应答` | **最易误诊**：请求地址 ≠ 当前 addr（出厂 000000000001 与 simcon 档案不一致时读数静默无应答）。先 `wb simeter config set --addr` 对档，不是链路故障 |
| `CS 校验失败，从站丢弃` | 构帧错：CS=Σ(第一个 68 起…CS 前) mod 256；**数据域要 +33H 传输、DI 低位在前**（显示序 00010000 → 线上 33 33 34 33） |
| `读数据(无此DI)` | 寄存器表没有该 DI（全量见 `data get`：00010000=正向有功总电能、02010100=A相电压…） |

645 记法：地址 12 位 BCD；DI 用显示序；协议版本 07/97 可切；13H 读地址支持 FE×6/99×6/AA×6 三种广播
（对齐 STA 绑表扫掠）；17H 波特率热切换未脚本化（`POST /baud`）。

### data / config set

`verdict=set_ok` 带 backup 与还原命令；`verify_failed` = 写后回读不一致（人工核对）。**只改本次用例要改的项**——
动的是表内真实状态，会污染后续用例与别人的对档。

### oad get / set

`effective` 是生效视图；条目 `missing→不应答`（STA 读层按任务配置长度补 FF；要显式回 FF 就把
data_hex 配成 FF×N）。数据 OAD 注册表 4 项（A相电压/电流及其分相组）值实时取 645 寄存器，
**仅 jzjc=698 态应答**；`data set` 改寄存器后 698 应答同帧跟变，`config set` 改地址后探帧 SA 跟变。

### jzjc（重庆即装即采，未脚本化）

`GET/POST /api/simeter/jzjc` 配置（protocol_type 00H 透明/02H 645-2007/03H 698.45；**写后经 GET /config
回读确认，别只信写返回 ok**）；`POST /jzjc/report {"style":"sta"|"afn06f7"}` 生成上送报文。
协议一致闸：645 态（02H）下 698 探帧与数据 OAD 一律不应答——防 STA 误绑 698 的闸，勿回退。
探帧应答 SA=`05`+本表 6B 线序真实地址（SA 回显 AA×6 曾导致 CCO 白名单 OUTOFLIST 入网被拒，已修）。

### 85 05 分块/分帧应答（未脚本化）

走 `<WORKBENCH_ROOT>/tools/scripts/minute_collect/` 构造器 + send_hex 注入流程，不要重新造脚本
（build_8505_block.py / build_link_frames.py / inject_8505_blocks.py，索引见其 README）。
simeter 本体没有分块配置模式，OAD 数据集只覆盖 85 02 一次性应答。

## 3. 事件上报（未脚本化）

`GET/POST /event/config`（target_addr 必须是 **STA 模块地址**不是表地址）、`POST /event/report`
（send=true 发出，未开口 409）、`GET/POST /event/record`（645 DI 04001501 主动上报状态字内容，
DD DD 之间 ≥12B；**全 0 会被 STA 判无事件**——STA 的 ORDINARY_EVT 会先 645 读这条）。

## 4. 历史坑档案

坑的活判据已固化进命令（§1–§2）；对档联调 6 条口径（出厂地址/设地址/记法/波特率/广播/parity）
已内嵌在 hex 判读与 config 提示里。命令行为与本文矛盾时：先跑 `python3 ../wb-base/scripts/test_wb.py`
对照 mock 判定路径，改命令并补 mock 测试，再更新本文——不往正文追加条例。

> 事实库：`ai-control-plane/references/simeter.md`（端点全集）、`api-contract.md` §5.1；
> 旧门面归档 `_归档-门面v2.9.md` 仅当新文档查不到时参考。铁律：事实库改动只改一处，子技能不复制。
