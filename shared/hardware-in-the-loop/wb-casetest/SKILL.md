---
name: wb-casetest
description: 什么时候用我：仅在用户**明确指派**「黑盒测试 / 跑用例 / 用例回归 / 搭回归链 / 用例库盘点」时用我——在 CCO/STA/ECU 台架上以「给入参 → 跑 → 出四态结论」的零参与方式执行用例，或按知识库用例库补用例、标可测性、跑长跑。**用户说「测个组网抄表」这类场景话时，直接 `case_run do <场景名>`，不要自己挑用例 id、不要拼参数。**用户没明确指派时不要加载；单帧下发/构帧调试走 wb-simcon / wb-appframe，烧录走 wb-flash。
argument-hint: "[任务，例如 测个组网抄表 / 跑 meter_daily / 把 CCO 03H-F1 做成用例 / 盘一下本环境能测哪些用例]"
metadata:
  author: reasonix
  version: "2.1.0"
  applies-to: 有工作台（8790）+ CCO/STA 台架、且仓库内有 libs/case_runner 的工程（ZZT_SELF 现状）
  source: 2026-12-03 加 §0 场景入口（`case_run do`，REQS-0046）；2026-11-04 首批沉淀；2026-11-24 对齐 REQS-0042/0043 真实执行载体；2026-11-25 按 REQS-0044 v3/v4 模型重建改述（Run→Suite→Procedure→Step→Block、判据归位），并并入 0043 真机结论（698 链三方一致、AA×6 教训、报表契约）
---

# 黑盒用例测试：Run→Suite→Procedure→Step→Block · 零参与 · 四态结论（wb-casetest）

**核心原则**：一条 Procedure 就是一次「给入参 → 跑 → 出结论」。从触发到出结论，**全程不需要人看屏、不需要 AI 判断、不需要补参数**。

## 0. 先看这里：你要跑的是「场景」，不是「用例 id」

用户说的话是「测一下组网抄表」「看看还能不能抄表」。**先用这一条**：

```bash
# 先确认台架（约 3 秒；红了会报是哪个阶段红的）
python3 <SKILLS>/shared/hardware-in-the-loop/wb-base/scripts/wb.py bench up

# 台架绿了直接跑场景（不用挑用例 id、不用拼参数）
python3 tools/scripts/case_run.py do 组网抄表
```

**台架那条命令已经把四件事做完了**：模拟电表/集中器起来（9600）→ 验 CCO 通信 →
验 STA 与表 → 转常驻。红在哪一步就照它那句提示处理，不要自己另起排查路线。

| 用户这么说 | 敲 | 实际跑什么 |
|---|---|---|
| 「测个组网抄表」 | `do 组网抄表` | 台架自检 → 组网判定 → 绑表 → 抄电能+电压 |
| 「第一次上电/换了板」 | `do 首次组网` | 复位 STA → 完整入网到抄表 |
| 「还能抄表吗」 | `do 日常抄表` | 台架自检 → 日常主线（不复位，≈10s） |
| 「是不是台架没起来」 | `do 台架自检` | 只确认设备口在位，不做业务判定 |

- 场景名也认英文 id：`join_meter` / `first_join` / `daily` / `bench_only`。
- **不用挑用例 id、不用拼参数、不用算超时**（场景自带预算）。要改表地址才用 `--params`。
- 场景名认不出来会直接报错并列可用项——**不会猜**（猜错会往台架发帧，部分用例会复位 STA）。
- 只有要做新东西（补用例、查块清单、单跑某条用例）才往下读 §1。

**台架口径已进配置**：`config/case_defaults.json` 的 `bench_sta_count` 表示「本台架有几块测试 STA」，组网门槛按它算，不再靠每条用例各自声明（2026-12-03 前 `meter_daily` 漏声明导致同台架换用例结论反过来）。

## 0.1 跑不动先看这句

结论里出现 **「通道假死」**（如「simcon 通道假死 …… 请重建该口」）→ 不是用例坏了，是工作台握着端口重建前的旧句柄：重开那个口（关掉再打开），再跑一次。桥报 `streaming` 不代表通道活着。

## 0.2 执行载体与模型（先认清是哪一套）

| 层 | 东西 | 位置 |
|---|---|---|
| 声明 | 块 / 事实 / Procedure（用例）/ 方案 JSON | `libs/case_runner/data/{blocks,facts,cases,case_suites}/` |
| 引擎 | 五层模型 Run→Suite→Procedure→Step→Block | `libs/case_runner/` |
| 入口 | CLI | `tools/scripts/case_run.py`（list/show/run/**do**/probe/check） |
| 服务 | API + UI | `/api/cases/*`（`apps/workbench/cases_api.py`） |
| 证据 | 每轮落盘 | `data/case_runs/<run_id>/result.json` |

**模型与判据归属（REQS-0044 v3/v4，当前为准；旧入口名「Case」已按 ISTQB 正名 Procedure；事实链 needs/provides 仍用于顺序约束）**：

```
Run（一次执行）
  └─ Suite（方案/批次）        ← 回归批次，stop_on_fail
       └─ Procedure（编排层）  ← 用例与场景都是它（旧名 Case 已按 ISTQB 正名 Procedure）
            └─ Step（步骤）    ← 引用一个块 + 该步的期望 + 失败策略 + 等待预算
                 └─ Block（原子块） ← 一次交互的观测单元
```

- **判据归位（最重要的一条）**：块只返回**观测**（看到了什么 / 没看到 + 原因），不输出通过/失败；**期望写在 Step**（引用哪块 + 期望观测长什么样）；Procedure 做跨步判据与四态聚合。同一查询块因此能同时服务「期望含」与「期望不含」两种用例（样板：`archive_ready` / `archive_absent`）。
- **无判据不入库**：`case_run check`（loader 门禁）拒绝没有期望的 Procedure；等待型步骤（组网/绑表/抄表）没有显式等待预算的同样拒。
- **Procedure.kind 三态**：`setup`（台架准备，如 bench_ready，**不计入产品通过率**）/ `regression`（常驻回归，可进方案）/ `scenario`（一次性方案验证，跟需求走、不进回归方案，验证完归档）——**场景 = Procedure 的第二生命周期**，不是独立实体。
- 块带三字段元数据（`kind` / `side_effect` / `version`）；等待预算挂 `wait_param` 声明、Procedure 显式给，块默认值只作兜底。
- 期望值口径：只验「**有值且可解**」（CS 合法、控制码正常、DI/OAD 回显、数值可解），不比数值真值；显式给期望值时才比对。

本技能 `scripts/`（runner.py + wbclient.py + template_case.py）是 2026-11-04 的**外部兜底框架**：仅当工程里没有 `libs/case_runner` 时才用它（见 §11）。

## 1. 三步上手

```bash
python3 tools/scripts/case_run.py list --json                 # 计数：块/事实/用例/方案，一切以 list 输出为准
python3 tools/scripts/case_run.py show meter_daily            # 步骤 + 块清单 + needs
python3 tools/scripts/case_run.py run --case meter_daily --json
python3 tools/scripts/case_run.py run --suite meter_smoke_min --timeout 600 --json
python3 tools/scripts/case_run.py probe --all --readonly --json   # 只读自检，不动台架
python3 tools/scripts/case_run.py check                       # 声明校验，problems 必须为空
```

| 层 | 东西 | 位置 |
|---|---|---|
| 声明 | 块 / 事实 / Procedure（用例）/ 方案 JSON | `libs/case_runner/data/{blocks,facts,cases,case_suites}/` |
| 引擎 | 五层模型 Run→Suite→Procedure→Step→Block | `libs/case_runner/` |
| 入口 | CLI | `tools/scripts/case_run.py`（list/show/run/probe/check） |
| 服务 | API + UI | `/api/cases/*`（`apps/workbench/cases_api.py`） |
| 证据 | 每轮落盘 | `data/case_runs/<run_id>/result.json` |

**模型与判据归属（REQS-0044 v3/v4，当前为准；旧入口名「Case」已按 ISTQB 正名 Procedure；事实链 needs/provides 仍用于顺序约束）**：

```
Run（一次执行）
  └─ Suite（方案/批次）        ← 回归批次，stop_on_fail
       └─ Procedure（编排层）  ← 用例与场景都是它（旧名 Case 已按 ISTQB 正名 Procedure）
            └─ Step（步骤）    ← 引用一个块 + 该步的期望 + 失败策略 + 等待预算
                 └─ Block（原子块） ← 一次交互的观测单元
```

- **判据归位（最重要的一条）**：块只返回**观测**（看到了什么 / 没看到 + 原因），不输出通过/失败；**期望写在 Step**（引用哪块 + 期望观测长什么样）；Procedure 做跨步判据与四态聚合。同一查询块因此能同时服务「期望含」与「期望不含」两种用例（样板：`archive_ready` / `archive_absent`）。
- **无判据不入库**：`case_run check`（loader 门禁）拒绝没有期望的 Procedure；等待型步骤（组网/绑表/抄表）没有显式等待预算的同样拒。
- **Procedure.kind 三态**：`setup`（台架准备，如 bench_ready，**不计入产品通过率**）/ `regression`（常驻回归，可进方案）/ `scenario`（一次性方案验证，跟需求走、不进回归方案，验证完归档）——**场景 = Procedure 的第二生命周期**，不是独立实体。
- 块带三字段元数据（`kind` / `side_effect` / `version`）；等待预算挂 `wait_param` 声明、Procedure 显式给，块默认值只作兜底。
- 期望值口径：只验「**有值且可解**」（CS 合法、控制码正常、DI/OAD 回显、数值可解），不比数值真值；显式给期望值时才比对。

本技能 `scripts/`（runner.py + wbclient.py + template_case.py）是 2026-11-04 的**外部兜底框架**：仅当工程里没有 `libs/case_runner` 时才用它（见 §11）。

## 2. 现状清单与用例地图（指索引，别抄数字）

两个「用例库」不是一回事，别混：

| | 是什么 | 去哪查 |
|---|---|---|
| 知识库用例库 | 自家送检/厂验原始用例，按设备分（`STA/`、`CCO/`，各含 `台账/` + `能力域/`） | `/01-workfile-ai/04-obsidian/obsidian/用例库/00_总览.md` 进门 |
| 已实例化 Procedure | 引擎里真能跑的 | `case_run list --json`（当前参考：块 23 / 事实 11 / 用例 13 / 方案 3——**以 list 输出为准**，本行数字会随批次漂移） |

**规则：先查知识库，再落地成用例。** 不许凭记忆编判据；查不到出处的场景不写进用例库（标「库中未找到」）。
能力清单、补块缺口与不可测性标注在 `reqs/0043-case-library-expansion-and-soak/CASE-BACKLOG.md`——**每次补用例前先读它，别重复盘**。

**用例地图**（id + 一句话用途；步骤明细用 `case_run show <id>` 看，不在此抄）：

| id | 用途 |
|---|---|
| `bench_ready` | 台架就绪自检（simcon/表口会话在位）；kind=setup，方案层前置，不进产品通过率 |
| `meter_daily` | 日常回归主线（不复位，6 步）：档案→查档→组网→绑表→点抄 |
| `meter_first_join` | 首次组网/换板（含复位，7 步）；复位后链路恢复预算见 §6-③ |
| `meter_di_multi_item` | 单表 5 项逐项点抄（9 步），验证多 DI 连续采集 |
| `meter_batch_single` | 并发抄表单表变体（F1H-F1 每表一帧）：成功回装 ≥1 且无意外否认 |
| `gate_multi_frame_6e` | 单帧条数闸门（14 条 > 13）：否认 6E，否定式判据样板 |
| `gate_concurrent_6d` | 并发帧数闸门（21 帧 > 20）：否认 6D；单表台架复刻不了（§6-④） |
| `meter_698_smoke` | 698 协议切换冒烟（kind=scenario，重用例不进日常回归；9 步；整轮 `--timeout 2400`） |
| `archive_ready` | 档案就绪：下发 + 查档确认**在档**（期望「含」） |
| `archive_absent` | 档案清空反证：同一查询块、期望**不含**——判据归位样板 |
| `archive_multi` | 多档下发（同一建档块实例化两次；仅用于单测） |
| `nwk_join` | 组网（建档→查档→拓扑判定入网） |
| `sta_reset` | 复位 STA（首次组网前必做，之后按需） |

筛选三问：① 被测设备本台架能替代吗？② 前置要几台设备（第二 STA / II 采 / 真实电表 → 不可测）？③ 判据要目视或破坏性（灯语 / 升级 / 掉电 / 复位）？

## 3. 四态结论（唯一判据）

| verdict | 含义 | 退出码 |
|---|---|---|
| `pass` | 全部步骤期望成立（Procedure 聚合） | 0 |
| `fail` | **被测对象真失败**（有应答但期望不成立） | 1 |
| `inconclusive` | **说不清**（超时无应答 / 解析不出 / 等满仍学习态 / 观测不完整） | 2 |
| `blocked` | **台架不具备**（预检不过 / 端口被占 / 缺参） | 5 |

用法/参数错误 3、声明加载失败 4。多步混合按 `fail > blocked > inconclusive > pass` 取最严重者。
**无应答绝不判 pass；`blocked` 绝不折算成 `fail`；`inconclusive` 也绝不冒充通过。**

## 4. 报表契约（用户层零块名）

每轮结果的**新字段契约**（`result.json` 与 `GET /api/cases/runs/{run_id}` 读模型，语义只加不改）：

```json
run.report.rows[] = {
  "group": "测试大类（category.scene；kind=setup 时为 null，渲染 —）",
  "subgroup": "测试子类（category.domain；kind=setup 时为 null）",
  "name": "Procedure 标题",
  "kind": "setup|regression|scenario",
  "steps_text": "1.xxx；2.xxx（业务动作文本，零块名）",
  "verdict": "pass|fail|blocked|inconclusive",
  "reason": "一句话人话原因（pass 为 null；结构「<环节>：<原因>」；禁块名、禁帧 hex、禁堆栈）",
  "evidence_paths": ["result.json 等证据（宿主机绝对路径，只复制不跳转）"],
  "counts_as_product": "setup=false，其余 true"
}
run.report.summary = {"total","pass","fail","blocked","inconclusive","product_pass_rate"}  // 分母不含 setup 行
```

**零块名纪律**：界面与 CLI 人读输出不得出现 `archive.add` / `nwk.topology` 等块名，一律翻译成业务动作（档案下发 / 组网 / 绑表 / 抄表）；块名只进 `--json` 或「开发者详情」折叠区。

常见借口 → 现实：

| 借口 | 现实 |
|---|---|
| 「就缺一个参数，我补上」 | 缺参 = `blocked` / 退出码 3。补参就是人工参与，零参与破功 |
| 「等了 N 秒没应答，先算过吧」 | 无应答 = `inconclusive`；判 pass 就是假 PASS |
| 「blocked 就按失败报」 | 台架不具备 ≠ 被测失败，混了没法追责 |
| 「我盯一下日志再下结论」 | 结论只能来自 `result.json` 的四态 |
| 「顺手改个地址/超时试试」 | 违反零扰动铁律（§8-8），可能毁台架状态 |

## 5. 协议切换业务规则（645↔698，用户拍板口径，重点）

1. **必须复位**：645↔698 切换必须复位 STA；STA 运行期禁止直接改通信协议。唯一例外 = 专用协议切换用例本身（被测对象就是切换动作）。同一 STA 的 645/698 用例**不得同轮无复位连续执行**；双向验证拆两条各带复位前置。
2. **三方一致**：CCO 档案 protocol（11H-F1 协议字节）/ 模拟电表 jzjc.protocol_type / STA 表口探帧结论三者必须同态。不一致是台架缺陷——不拦 NWK 入网（准入只看白名单），但会让 698 抄读/采集后半段不成立。
3. **698 用例预算**：组网步 900s 写死（复位+清参后真实入网抖动带实测 62s~11 分钟）；绑表/抄读各 600s；整轮 `--timeout 2400`（静态最坏 ≈2150s，默认 600s 不够）。scenario 用例预算单列，**不进长跑主线**（主线用 `meter_daily` 不复位）。
4. **30 分钟红线**：复位后 30 分钟仍不入网 → 停手上报，不再等待/不复位第二次。
5. 698 抄读期望同样只验「有值且可解」（HCS/FCS 合法 + GET-Response + OAD 回显 + 数值可解），OAD 缺省 20000201（A 相电压）。

## 6. 经验教训（真机踩过，勿回退）

1. **探帧应答 SA 必须真实表地址**：simeter 698 探帧（OAD 40010200）应答若 SA=通配回显（AA×6），STA 698 绑表按帧 SA 取址 → MAC=AA×6 → CCO 白名单查无 → `ASSOC_RSLT_OUTOFLIST(0x1)` 入网被拒。已修（应答 SA=05+6B 真实地址 + jzjc 协议一致闸），黄金帧单测钉死——**勿回退**。排查全过程详见 ai-control-plane 技能包使用经验条目《698 态 STA 入网被拒（AA×6 SA 回显）》。
2. **档案地址口径 = reverse6(电表 645 人读)**：11H-F1 档案 6B 地址 = 电表 645 地址整体反转（人读 123456789012 ↔ 档案展示 129078563412，同串 BCD 仅展示口径差）；645 链与 698 链同口径，STA 绑表 MAC / 白名单 / 档案三者必须同一串。用例只给 `meter_addr` 一种人读口径，别手拼线序。
3. **meter_daily 300s 组网预算 vs 复位恢复期实测 594s 的衔接缺口**：meter_daily 声明口径「不复位」，但「恢复链（含复位）→ 紧跟 meter_daily」组合下 300s 预算窗口可能落在恢复期内 → 预算型假 FAIL（已有 fail@s2 如实留档样本）。复位后先等 STA 日志 `nwk assoc ok` 再跑日常链；遇 s2 组网 fail 先查是不是预算窗口抽到恢复慢端，别急着定产品失败。
4. **109 闸门单表台架不可复刻**：KB 原口径要 100 个不同地址档案让并发队列真堆满；单表同表去重使队列堆不起来 → `gate_concurrent_6d` 实测说不清（unknown 不判结论，符合规范）。6E 闸门（帧内条数，与队列无关）单表可复刻。

## 7. 证据与长跑

- 每轮落 `data/case_runs/<run_id>/result.json`；`--keep-runs N` 默认只留最近 30 轮（当前这一轮永不删）。
- 长跑：≥20 轮连跑 + ≥2 小时持续，汇总轮次/结论/耗时/RSS；连续 3 轮 `blocked` 即停并报告。
- 长跑主线用 `meter_daily`（不复位）；`meter_first_join` / `meter_698_smoke` 会复位，复位后链路恢复见 §6-③，别串进日常回路。

## 8. 硬约束与坑

1. **整轮预算 `--timeout` 默认 600s**：超时按 `inconclusive` 收尾并写明卡在哪步。`meter_698_smoke` 用 2400 档；长等待拆成多轮短窗在用例层循环，别把一个 900s 等待塞进单轮默认预算。
2. **端口被占**（`已被后端会话"模拟集中器"占用`）：`POST /api/simcon/close` 释放后重试；并发走 lease，`409 no_queue_reject` 不硬抢。
3. **工作台重启会带走 simeter 串口会话**：重开 `POST /api/simeter/open {"mapping_id":"simeter"}`。改了 `libs/` 代码后**必须重启工作台才生效**（进程内模块是旧代码的坑踩过多次）。
4. **串口物理独占**：同口严格串行，不同口（simcon / cco-main / sta-main）可并行。
5. **串口桥必须先起**（Windows 侧 `serial_bridge.py windows`），否则全口不可用 → 一律 `blocked`，不要当 fail 报。
6. **台架拓扑**：`simcon(COM4) → CCO(COM12) → HPLC → STA(COM18) → 表口 → 模拟电表(COM20)`；侦听台 COM27 本环境不接。
7. **地址口径**：见 §6-②（对外只用 `meter_addr` 人读口径；档案/白名单侧是 reverse6）。
8. **设置类零扰动铁律**：只允许「读原值 → 写同值 → 回读」；绝不写不同配置（改地址/超时/时钟/档案都可能毁台架状态）。
9. **协议时序类坑先查知识库**：如 F230 存数库只在会话在线期累积、11E3 自主补抄约 9 分钟后才发生。排等待预算前先查证，别套记忆。
10. **1376.2 帧头 13B**（68+L2+C1+R6+AFN1+DT2）、尾 CS 1B+16：手写解析别套 698 的 HCS/FCS 2B 口径。
11. **token**：v2 门面（`/api/ai/v2/*`）本机 loopback + `WORKBENCH_LOCAL_FULL_ACCESS=1` 免 token；`/api/cases/*` 与直连面（`/api/simcon/*`、`/api/simeter/*`）本机免 token。

## 9. 红线

- 不 push 任何项目仓库；不重启工作台（除非任务明确要求）。
- 不改模型边界与判据归属（Block 只观测 / 期望在 Step / Procedure 聚合）：缺能力就加块，**不把判据塞回块里**；四态语义与「绝不假 PASS」红线不动。
- 判据不许硬编码送检台价值（厂商码、地址等以台架实值为准：先读参照量再比对）。
- AI 不参与执行：不在用例跑到一半时改参数、改判据、手工补一步。
- 协议切换按 §5 口径执行：不复位不切协议；30 分钟不入网停手。

## 10. API 面（`/api/cases/*` 增量；契约细节见 ai-control-plane/references/api-contract.md §7.1）

| 端点 | 用途 |
|---|---|
| `GET /api/cases` | 清单读模型（含 `kind` / `category{usage,domain,scene,region}` / `protocols`，可按维度筛选排序） |
| `GET/PUT /api/cases/defaults` | 默认参数白名单读写（改默认表地址等）：键白名单 = 配置文件已存在键（`meter_addr`、`simeter.addr`、`simeter.version`、`mapping_id.*` 等，`_` 开头说明键不进白名单）；未知键 422；表地址类键 12 位十进制校验；PUT 落覆盖文件并留备份 |
| `GET /api/cases/runs?limit=N` | 历史运行索引（最近 N 轮新的在前；limit 缺省 10、上限 50、超界夹取；坏 result.json 的轮次跳过）；完整读回走 `GET /api/cases/runs/{run_id}` |
| `POST /api/cases/run` → `GET /api/cases/jobs/{job_id}` | 异步执行与 job 轮询；历史结果走 runs 读回（同一条载入路径） |
| `GET/POST/DELETE /api/cases/suites` | 方案 CRUD |

## 11. 兜底：`scripts/` 老框架

工程里没有 `libs/case_runner` 时，可把 `scripts/` 复制成 `<PROJECT>/autotest/`，走 v2 verify 任务（`result:"pass"` 字符串判据、每项一份 `docs/<id>.md` 三段式标题、支持与否三档）。
**两套语义不要混用**：v2 verify 的 `pass` 只证明「帧发出去了」，≠ 四态里的 `pass`。
