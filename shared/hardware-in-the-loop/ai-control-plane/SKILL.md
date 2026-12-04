---
name: ai-control-plane
description: 工作台技能入口：按需加载子技能。覆盖接入/授权/证据/错误码、固件烧录、侦听台、模拟电表、模拟集中器、离线帧工具、串口桥与用例回归；本文件只做目录与路由，不装内容——单域任务只加载一个 wb-* 子技能，跨域任务按 §2 任务旅程链按序加载。
argument-hint: "[task, e.g. 解析这帧报文 / 烧录固件 / 查已解析帧 / 调测模拟电表 / 跑验证用例 / 排查采集漏点]"
metadata:
  author: reasonix
  version: "4.2.0"
  applies-to: 任意工作区（<WORKBENCH_ROOT> 按序单点解析见 wb-base §1.1）
  source: 本文件只是入口，细节在各 wb-* 子技能（技能名即索引名，索引根见 wb-base §1.1）；红线与硬前提唯一来源是 wb-base，本文件不复制
---

# AI 控制面（ai-control-plane）· 技能入口

## §0 跑台架测试：只有两条命令，不要读后面的东西

用户说「测个组网抄表」「看看台架通不通」「跑个用例」——**照这两个动作做，不做判断**：

```bash
# ① 查台架（约 3 秒）：环境整备 → 验 CCO → 验 STA/表 → 转常驻
python3 <SKILLS>/shared/hardware-in-the-loop/wb-base/scripts/wb.py bench up

# ② 跑用例（一次到位）：场景名直接给，不用挑用例 id / 不用拼参数
python3 tools/scripts/case_run.py do 组网抄表
```

规则就这三条：

1. **① 绿了才跑 ②**。①红了会写清是哪个阶段红的（模拟电表 / 模拟集中器 / CCO 通信 / STA 与表 / 常驻），照着那句提示处理，**不要自己另想排查路线**。
2. **不做的事**：不挑用例 id、不算超时、不拼表地址、不判断台架在不在、不决定要不要复位 STA —— ① 已经把这些做完了。
3. **只有 ① 反复红**才往下读 `wb-base`（接入/授权/错误码）或 `wb-simcon` / `wb-simeter`（单域细节）。② 的结论本身已经是四态（pass / fail / inconclusive / blocked），直接转述。

后台常驻口被用例关掉会**自动补开**（15 秒内），无需人工重开；用户手动关掉的口不会被抢回来。

## §0.5 其它任务：先判定在线还是离线（只判一次，判完直接进子技能）

1. **离线**：手头只有帧/日志/文件，且不需要驱动工作台 → 解析/构帧/回验进 `wb-appframe`；分钟采集漏点/11E4/11E3/时钟偏移走 `mclt-collect-analysis` 专项技能。
2. **在线**：要驱动工作台（串口、烧录、观察取证、验证、模拟表、用例回归）→ 单域任务按 §1 表选一个子技能；跨域任务按 §2 链按序加载。
3. **拿不准后端有什么**：先让工作台报一次能力清单与源健康（做法见 wb-base §3.1），再回到第 2 步选路。

## §1 子技能目录（8 个，技能名即索引名，一一对应；校验见 tools/scripts/verify_skills.py）


| 子技能 | 一句话能力 | 何时加载（判定条件） |
| --- | --- | --- |
| wb-base | 共享基座：接入·授权·证据·错误码·执行层 CLI `wb.py` | 任何在线任务开始前；或遇到 401/403/404/409/422/503、要授权凭据、要定证据口径 |
| wb-flash | 固件烧录与结果判定 | 要烧固件、查烧录结果、判断 `succeeded` 是否等于验证通过 |
| wb-listener | 侦听台建索引/查帧/断跳追踪（wb listener 命令组）+ 组网诊断判读 | 要给 7E 日志建索引、查已解析帧、判定一轮业务断在哪跳、解释入网/离网/冲突症状 |
| wb-simeter | 模拟电表 645/698 从站：`wb simeter status/hex/data/config/clock/oad` | 要调测模拟电表、无串口喂帧验表逻辑、改表态对档联调、配 698 OAD 数据集 |
| wb-simcon | 模拟集中器：`wb simcon verify/step/build/frames/store` 一条链 | 要跑验证任务、单步下发、感知主动上报、并发抄表或查档案 |
| wb-appframe | 应用层帧解析/构帧/回验（离线） | 手头只有一帧报文或一组语义参数，且明确不启工作台 |
| wb-serial | 串口会话发命令取回显/日志增量/板身份识别（wb session 命令组）+ preflight | 要向模块控制台发命令、认板、开任何串口前的过线判定 |
| wb-casetest | 黑盒用例执行：case_run.py · 四态结论 · Procedure 判据归位 | 用户**明确指派**黑盒测试/跑用例/回归时，才跑用例、补用例、标可测性（未明确指派不加载） |

## §1.5 前置设施：Windows 宿主控制面（8766，不是子技能）

串口桥 / 解析网关 8700 / 海思诊断服务 8765 的**看板与开关**都在 Windows 侧常驻服务 8766 上
（`tools/win_host/`，计划任务 `FC-Wsl-Control`）。所有"在线"任务开工前先看它一眼：

```bash
HOST=$(ip route show default | awk '{print $3}'); TOKEN=$(cat /mnt/c/Users/*/.wsl-control/token | tr -d '\r\n')
curl -s -H "X-Host-Token: $TOKEN" http://$HOST:8766/api/v1/status   # 或直接开 http://127.0.0.1:8766/
```

- 看板：`http://127.0.0.1:8766/`（Windows 本机自动带令牌；WSL 打开需粘贴令牌）
- 接口与语义：`wb-base §1.4`；**usbipd 已移除**（`/api/usbipd/*` → 410），不要再 attach/detach
- 让口/接管、服务启停、自检：`/api/v1/ports/{id}/disable|enable`、`/api/v1/services/*`、`/api/v1/doctor`

## §2 任务旅程组合链（跨域任务按链按序加载，每步用完即止）

单域任务不进链；链内每一步仍是"读那个子技能 → 做完该步 → 停"，不展开任务外动作。

| 链 | 触发（用户话语特征） | 步骤（按序） |
| --- | --- | --- |
| 烧录验证链 | "烧一版固件"、"烧完确认入网/真烧成" | wb-base → wb-serial（preflight+会话）→ wb-flash（烧录判定）→ wb-listener（入网/帧证据） |
| 采集排障链 | "漏点/不入网/这轮抄表断在哪跳"、"解释某帧" | wb-base → wb-listener（查帧定位）→ wb-simcon/wb-simeter（复现或注入）→ wb-appframe 或 mclt-collect-analysis（离线深解析） |
| 用例回归链 | "黑盒测试"、"测个组网抄表"、"跑一遍用例"、"搭回归" | wb-casetest（**场景话直接 `case_run do 组网抄表`**，不用挑用例 id / 拼参数 → 拿四态结论）→ 仅在结论要帧证据时才补 wb-simcon/wb-listener |

## §3 硬前提与红线（唯一来源：wb-base，此处不复制）

- 路径根解析 → wb-base §1.1；授权（对话授权后可自签 grant）→ wb-base §2；开串口前 preflight → wb-serial。
- 行为红线 8 条完整表述 → wb-base §6.2；契约检查清单 → wb-base §6.3。
- 本文件如与 wb-base 冲突，以 wb-base 为准；一致性由 `tools/scripts/verify_skills.py` 把关。
