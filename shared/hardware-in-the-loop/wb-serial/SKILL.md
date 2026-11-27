---
name: wb-serial
description: 什么时候用我：要驱动工作台串口时——向 CCO/STA 模块控制台发命令并取回显（wb session send）、读模块日志增量（wb session log）、板身份识别不重启（wb session identify）、会话开关（wb session ensure/stop）、串口 Profile/端口映射，以及**任何开串口动作之前的 serial-bridge preflight**（wb preflight）。串口一律走 Python 串口桥（Windows COM ↔ TCP ↔ WSL PTY），需要工作台在线（默认 8790）。烧录判定归 wb-flash；帧解析/构帧离线的走 wb-appframe；侦听台查帧走 wb-listener；观察任务（建观察等命中）本批未脚本化，见 §5。
argument-hint: "[任务，如 发version认板 / 盯cco日志找XX / 开cco串口 / 烧录前自证口性]"
metadata:
  author: reasonix
  version: 2.0.0
  applies-to: 任意工作区（工作台默认 http://127.0.0.1:8790；<WORKBENCH_ROOT> 解析见 wb-base §1.1）
  source: 拆自 ai-control-plane（2026-10-28）；2026-11-27 v2.0.0 执行层脚本化：send/log/identify 固化进 wb.py，curl 序列与坑故事下沉
---

# 模块串口会话（wb-serial）

**边界**：只讲**在线驱动串口**这一段。执行层命令在 `../wb-base/scripts/wb.py`：
`wb preflight <口>` / `wb session send|log|identify|ensure|stop`。发命令、等回显、日志增量游标、
stop 409 处置已固化进命令——**跑命令、读 verdict、按判读表转述**。
烧录成/败判定唯一 owner 是 `wb-flash`；帧解析/构帧/离线数据源直查 → `wb-appframe`；
已解析帧查询 → `wb-listener`；v2 任务门面细节与授权 → `wb-base`。

## 0. 命令选型

| 你要干什么 | 命令 | 看输出什么 |
| --- | --- | --- |
| 开任何串口之前（血泪教训：桥不通别继续） | `wb preflight <mapping_id>` | "可过线/不可过线"；in_use=true 不算失败 |
| 发控制台命令取回显（version / fcversion / reboot / 自定义） | `wb session send <cco\|sta> "<命令>"` | `verdict=echo_ok` + `echo` 回显文本；`no_echo` 按提示排查 |
| 发 reboot 进 bootloader 自证（烧录前口性检查） | 同上，reboot 后狂发 `d` 见 wb-flash §3（手搓自证未脚本化） | — |
| 认板子身份（不重启） | `wb session identify --mapping <口>` | JSON `identity`：地区/硬件/sv/isv/固件分支 |
| 看模块日志尾部/过滤 | `wb session log --session-id <id> [--grep 正则]` | 尾部行 + 命中行 |
| 收尾释放口 | `wb session stop <ms-xxxx>`；409 时 `--force` | "以物理串口释放为准"提示 |

`sta show`（CCO 整网节点表）**暂未脚本化**：在网节点为空时不打印表格，解析器没有可验证的
实机样本——等有带节点的实机日志后再做（工具原型：`<WORKBENCH_ROOT>/tools/scripts/identify_board.py --sta-show`）。

## 1. 固化进命令的红线（AI 无需操作，知道即可）

- **认 mapping_id 不认 COM 号**：send/log/identify 全走 mapping_id（默认 cco→cco-main、sta→sta-main）；
  实际 COM 随接线变化。唯一真相源是 `<WORKBENCH_ROOT>/config/serial_ports.json`。
- **回显与发送分离**：send 响应只回字节数；命令内部按游标增量读会话日志抓回显
  （等 2~3s 是物理事实）。业务日志行（`N | info |` 源码定位特征）会被排除，不算命令回显
  ——实机教训：STA beacon 流曾把 echo 判成 ok（2026-11-27，详见踩坑档案 §1）。
- **日志增量协议由脚本维护**：`after=-1` 是尾部快照（≤5000 行）不是增量，真增量是回传上一轮
  `last_seq`——AI 不需要懂这个，命令内部管理并输出 `last_seq` 供连续观察时人读。
- **日志按口名筛**：identify 只认日志名含 `[<mapping_id>-` 的文件；全局取最新会读到别的板子
  （beacon 持续刷 mtime）。
- **ensure 幂等 / 409 是物理独占**：已存在则复用（`session_owned=false` 时是复用别人的会话，
  stop 前先确认归属）；409 等释放或换口，不硬抢。
- **先建观察再制造事件**（观察任务未脚本化，手工跑时守这条）：module_log 只盯创建之后的新日志。
- **stop 409**：活跃观察挡路先取消观察；历史残留观察挡路直接 force（多次先例，2026-11-18）。
  v2 stop job 可能停在 waiting/running——已知不收敛点，以物理串口释放为准。
- **PTY 侧 parity 恒 N**（真实 E 校验在 Windows 侧桥配置）；改桥配置不生效看 `config_stale`，
  重启两侧桥，不要 SIGHUP。

## 2. 输出判读

### session send（JSON）

| verdict | 含义 | 下一步 |
| --- | --- | --- |
| `echo_ok` | 命令有非业务日志回显，`echo` 字段是回显文本 | 按业务判读（认板/口性自证） |
| `no_echo` | 窗内只有业务日志或什么都没有 | 纯日志口（reboot 打进哑口）或板静默：先发空行自证 shell（有提示符回显再发 reboot），多次仍哑别急着定性（同口同件一败一成有先例）；先验电源 |
| `ensure_failed` | 口被占（409）或 ensure 失败 | 等释放或换口，不硬抢 |
| `send_failed` | 发送 job 失败 | 看 detail |

### session identify（JSON）

`identity` 字段判读：`diqu_name`/`diqu_mode`=地区；`hardware`/`hversion`=硬件代次（VENUS2M…=STA 系、
VENUS8M…=CCO 系）；`sversion`+`ver_date`=大版本；`fc_sversion`+`fc_ver_date`=小版本；
**`firmware_branch`=v2/v7 由 temperature 行有无推断**（该行只在 V7 编译分支存在）——
这是固件分支的代理判据不是硬件自报，但 v2/v7 固件不能互升，所以可当硬件代次用。
**红线：v2 与 v7 固件不能互升**（同一硬件代次必须配套同一分支的件）。
`verdict=no_echo` 时按 send 的 no_echo 排查。

### CCO 日志判读要点（发送侧真相；手工 grep 判读，未脚本化）

位置 `data/logs/模块/cco/*.log`。行格式 `[时间] [RX] <帧hex 或 文本>`；`[RX]` 是日志口读取方向不是帧方向。

| 帧 | 识别正则（整行 grep，小写化） | 含义 |
| --- | --- | --- |
| 06F230 采集上报 | `06201c01`（或 `683300c3`） | CCO→集中器，被侦听台 minute_reports 统计 |
| 11E4 主动上报 | `11e4` | 每周期稳定，冻结 = 上报 − 2 分钟 |
| 11E3 补采指令 | `(^|[^0-9a-f])11e3`（词边界锚定） | CCO 下发补采（弱信号节点） |

- **11e3 误报坑**：会作为子串出现在别的 hex 里（如 `b11e3472`），必须词边界锚定。
- **冻结字段**：11E4 帧内 `0102 00XX` 的 `00XX`=冻结分钟；06F230 的 `0200 44/46/48…` 每周期 +2 是
  **周期序号**，`120109261400` 是恒定帧生成时间戳，别误当冻结时刻。
- **双通道分开**：查分钟缺报只看 06F230，别拿 11E4 的稳定当 06F230 不缺。
- **链路在线判定**：`grep -aE "串口会话打开|串口会话关闭"`；时段内无帧且前后有关闭/打开 → 断线不是漏。
- 交叉验证：CCO 有 06F230=发了 → 侦听台无=接收侧丢；CCO 无 06F230 但有 11e3=弱信号补采；
  无帧无补采且链路在线=发送侧未发出。

## 3. 串口 Profile 与端口映射（未脚本化，curl 兜底）

`GET/PUT /api/serial-profile`（四槽，只保存不碰硬件）、`POST /api/serial-profile/apply`、
`GET /api/serial-profile/status`（只读快照 ADR-35）、`GET/PUT /api/serial-tags`。
**唯一真相源 `config/serial_ports.json`**，运行时以 `/api/serial-bridge/status` 的 `ports[].mapping` 为准；
禁止在文档里再抄一份映射表（旧表把 COM/baud 记错被实机推翻过）。
映射 baud 必须与业务/CCO 当前落点一致，不要用桥默认 115200 覆盖业务 baud；CCO 口上电跑
bpsCheck（9600E/115200N/115200E 三档轮换）；应用改波特率时切换瞬间有几十毫秒中断，协议侧要能重试。

## 4. 已弃用做法（见到就换掉）

| 旧做法 | 现状 |
| --- | --- |
| usbipd attach 映射 COM 进 WSL 再找 /dev/ttyACM* | 已弃用并整体移除（/api/usbipd/* → 410）；走 Python 串口桥 |
| PTY 侧写 parity:"E" | 已弃用；映射 parity 恒 N，真实 E/O 在 Windows 侧 config/serial_bridge.json |
| 会话里硬编码 COM 号 | 已弃用；用 mapping_id |
| 手动 `wsl stop`、自己找 COM、直接杀进程 | 走宿主控制面 8766（wb status / wb-base §1.4） |
| `pkill -f "workbench.run"` 停工作台 | 会命中执行命令的 shell 自身误杀；systemctl 或先 pgrep 取 PID |

## 5. 观察任务（module_log）——本批未脚本化，手工契约

最小链：`POST /api/ai/v1/observations`（source=module_log、target.session_id、window.mode=live、
match.kind=literal/regex/sequence/not_seen 必填）→ `GET /operations/{id}/wait?timeout_seconds=30` →
`GET /artifacts/{artifact_id}/content`。**红线：先建观察，再制造目标事件**——事后补观察等于没观察。
完整 match 矩阵 → `wb-base/references/observations.md`（下一批脚本化为 `wb watch`）。

## 6. 历史坑档案

坑的**活判据**已固化进命令（§1–§2）；过程复盘、实测时间线在 `../ai-control-plane/使用经验/simcon踩坑档案.md`
与串口相关段（`使用经验/工作台使用不便记录.md` #3 pkill 自杀、#1/#2 启动坑）。
命令行为与本文矛盾时：先跑 `python3 ../wb-base/scripts/test_wb.py` 对照 mock 判定路径，
改命令并补 mock 测试，再更新本文——不往正文追加条例。

> 事实库：`ai-control-plane/references/module-serial.md`（会话与烧录接口）、`serial-bridge.md`
> （preflight 与映射）、`cco-log.md`（日志判读）、`api-contract.md` §4/§9/§13；
> 串口桥部署全量在项目技能 `skills/share/serial-bridge/SKILL.md`（相对 <WORKBENCH_ROOT>）。
