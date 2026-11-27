---
name: wb-listener
description: 什么时候用我：要"把一份 7E 原始日志/问题归档 ZTTLOG.txt 建索引后查已解析帧"（wb listener index/frames）、"判定一轮并发抄表断在哪一跳 S1 发出→S2 ACK/响应→S3 接收"（wb listener trace）、"解释某个 STA 为什么入不了网/整站离网/冲突频发/信标消失"（§3 判读知识）、"帧查到了却没有协议明细字段"（解析档位判定）。驱动串口、烧录、模拟集中器/电表不归我；实时串口采集与观察任务未脚本化（§5）。
argument-hint: "[任务，例如 给这个 ZTTLOG.txt 建索引查 0003 / 这轮抄表断在哪一跳 / 解释 rslt=1 入不了网]"
metadata:
  author: reasonix
  version: 2.0.0
  applies-to: 任意工作区（<WORKBENCH_ROOT> 路径根解析见 wb-base）
  source: 拆自 ai-control-plane（2026-10-28）；2026-11-27 v2.0.0 执行层脚本化：建索引/帧查询/断跳追踪固化进 wb.py，curl 序列与坑故事下沉
---

# 侦听台 + 网络诊断（wb-listener）

本技能只讲**侦听台**（日志建索引、已解析帧查询、通信流断跳追踪）与**组网诊断判读**
（症状→查什么→判据）。执行层命令在 `../wb-base/scripts/wb.py`：
`wb listener index|indexes|frames|trace|stop`。入口路径、轮询、游标、互斥 409、报告解析已固化——
**跑命令、读报告**。判读知识（症状→根因映射、门限表）留在本文 §3——那是判断，不是取证。

## 0. 命令选型

| 你要回答的问题 | 命令 | 看输出什么 |
| --- | --- | --- |
| 给任意 7E 日志建索引（离线排查标准入口） | `wb listener index /path/ZTTLOG.txt` | 帧数/文本行数/可索引性判定 + index_id |
| 某时段有哪些已解析帧、某表地址的帧 | `wb listener frames --index <id> [--nid …] [--start 10:00 --end 10:10]` | 帧行列表 + 翻页游标 |
| 一轮业务断在哪一跳 | `wb listener trace --app-id 0003 --start … --end …` | 轮次/表计/无ACK/否认 计数 + 逐轮状态链 |
| 看现有索引 | `wb listener indexes` | id 与源路径 |
| 停串口采集（与建索引互斥的另一半） | `wb listener stop` | 释放确认 |

取证顺序恒为「先有索引 → 再取帧 → 再判读」；**不要在没有索引的情况下凭页面印象下结论**。

## 1. 固化进命令的红线（AI 无需操作，知道即可）

- **建索引入口只有网关路径** `POST /api/listener/logs/open`（`/api/logs/open` 是子应用内部裸路径，
  经 8790 必 404——CLI 只用对的那个，不用记）。任意可读路径直接建，无需拷贝进 `data/logs/侦听台/`。
- **与串口采集互斥**：采集中建索引 409（先 `wb listener stop`），索引中禁止起采集；409 是资源冲突不是故障。
- **可索引性**：只认"成对 7E"的帧行；`帧数=0 且 text_count>0` = 该文件不含 7E 帧，帧索引不适用
  （别怀疑数据坏了）。**CCO 模块文本日志必然建出 帧数≈0**——按关键字翻它用 grep/离线脚本。
  2 字节退化帧不入库。
- **游标协议由脚本维护**：翻页游标是响应的 `after_id`（=上一页最后一条 frame_id），limit 上限 500。
- **索引库只读**：`idx-*.sqlite3` 只允许 SELECT；不改/不删；`data/logs/` 之外的原始日志不拷贝不改名。
- **v1 业务端点即使本机也要 Bearer**（`WORKBENCH_AI_TOKEN`）；build/status 类直连面才免。
- **少拉数据**：limit 默认 50 量级，先 L1/L2 再 L3，避免整库灌上下文。

## 2. 输出判读

### listener index

- `帧数=N 非帧文本行=M 无时钟帧=K 解析错误帧=E`。帧+文本混排正常；帧数=0 且全是文本 → 不适用提示。
- 无时间戳帧（`[Error]7E…`）沿用上一行时间入索引，单独计数。

### listener frames

- 每行给 `log_time / frame_id / byte_length / summary 摘要`；深度字段（FrmType/NID/meter_addrs…）
  是否出现取决于解析档位（§4）。`parse_error` 非 None 的帧单独标注。
- 单帧详情（含 `feature_hint`）未脚本化：`GET /api/ai/v1/listener/indexes/<id>/frames/<frame_id>`；
  `feature_hint` 是可反推追踪特征的草稿。

### listener trace（断跳报告）

| 字段 | 判读 |
| --- | --- |
| `轮次/表计/全链` | 业务轮次数、涉及表数、三跳全通的轮次 |
| `无ACK / 无响应 / 否认 / 无确认` | 断跳定位：无ACK=发了没收到确认（链路/S1→S2）；无响应=收到确认没收到响应（S2→S3）；否认=对端拒绝（查否认码）；无确认=响应后确认缺失 |
| 逐轮 `flows` 状态链 | `sent→acked→responded→confirmed/denied/timeout`，每阶段挂 frame_id 可回帧详情钻取 |
| `表地址分类 ok/denied/missing` | missing 名单=漏抄对象 |
| **0 轮次（含坏帧计数）** | 窗内没有匹配特征的轮次：换特征/扩窗，或先用 frames 找帧再从 feature_hint 反推 |

**msg_seq 坑（固化在 --help 与 422 提示里）**：追踪匹配的 msg_seq 是业务头物化进 frames.msg_seq 列的
报文序号，与页面展示的 MAC 层 Msdu_seq 不同源、数值无关——照页面值查必 0 命中；取值用单帧详情的
`feature_hint` 反推，或留空聚合。scope=flow 必须给 msg_seq。

## 3. 网络诊断判读知识（症状→查什么→判据；取证按 §0 走 API）

> 先证据后判定：**没有帧证据不要给根因**。判级口径与 `libs/network_assert/rules/*.json` 同源
> （8 条断言声明，含出处）；事实来源：蒸馏库 CCO实现逻辑/07-NWK、08-MAC、06_测试用例（国网口径）。

### 3.1 分层取证（未脚本化，curl 兜底；8790）

1. **L1** `GET /api/listener/network/digest` ≤4KB：verdict 一句话 + level(alarm/watch/normal) + 异常清单 + 时间桶计数
2. **L2** `GET /api/listener/network/events?level=alarm,watch&limit≤1000`：事件流带 human 人话摘要
3. **L3** `GET /api/listener/network/events/{frame_id}/brief` ≤2KB：单帧分层中文摘要
4. **L4** `/network/beacons`（四时段重建）、`/network/assessment`（三级判级）、`/network/status`、`/network/overview`

### 3.2 组网状态机与关联结果码

```
UNASSOC ──关联确认成功──► ONNET ──第1个心跳周期无心跳──► OFFLINE
   ▲                                                      │连续4个心跳周期无心跳
   └──────────重新关联成功────────────────────────────── WAITON ◄─┘（发离网指示，10s 后删除）
```

| 码 | 枚举 | 含义 | 诊断指向 |
| --- | --- | --- | --- |
| 0 | SUCCESS | 关联成功 | — |
| 1 | OUTOFLIST | 不在白名单 | 档案 MAC 与 STA 实际不符 / 白名单池上电分批装载未完成；退避 40/60/600s 分档 |
| 2 | INBLACKLIST | 在黑名单 | 黑名单按分钟刷新，等待/移除 |
| 3 | STANUM_LIMIT | 站点超上限 | STA_NUM_MAX=1023 / TEI 空闲池耗尽（未回收） |
| 4 | WLIST_NOSET | 未设白名单 | 自上而下（有档案）模式必须先设白名单 |
| A | DUP_SUCCESS | 再次关联成功 | 重入网保号，**非故障** |
| B | TRY_SUB_SITE | 以自己的子站点为代理 | 拓扑异常 |
| C | LOOP_EXIST | 存在环路 | 拓扑/中继异常 |
| E | RFPCO_LIMIT | RF 代理超限 | rfProxyLimitEn 代理总数 / RF 跳数超限 |
| F | UNKNOWN | 其他 | 地址非法（全 00/99/FF 禁入网）或未分类 |

拒绝退避档位：上电 <121s 防洪泛档（40s）→ 121~1800s（60s）→ >1800s（600s）；开关关闭时按 MAC
指数退避 16×2^cnt 秒上限 6 次。

### 3.3 门限速查（判据；与 libs/network_assert 同口径）

| 门限 | 值 | 规则 id |
| --- | --- | --- |
| 关联拒绝退避分档 | 40/60/600s，边界 121s/1800s | `nwk.assoc_reject.backoff_tiers` |
| 心跳缺失离网 | 第 1 周期 OFFLINE；连续 4 周期 WAITON+离网指示；10s 后删除 | `nwk.heartbeat.offline_4cycles` |
| 心跳周期 | 路由周期×2（≤20 站）/×4（>20 站） | `nwk.heartbeat.period_ratio` |
| 信标周期合法域 | 协议 1~10s；评估口径 500ms~120s | `nwk.beacon.period_domain` |
| 路由周期 | <20 站 60s；否则 ceil(n/20)×50s，钳位 [50,720]s | `nwk.route.period_adaptive` |
| CSMA 时隙占用 | >60% 降级、>80% 故障 | `nwk.csma.occupancy_two_tier` |
| 通信成功率三级 | ≥98% 健康 / 90~98 亚健康 / <90 故障；离线率 ≤2/2~10/>10% | `nwk.comm_success_rate.three_tier` |
| 冲突仲裁 | NID 307ms/30min；RF 20.7s/30min；t2=5min 解除；切换 100s+确认 102s | `nwk.conflict.arbitration_timing` |

### 3.4 故障特征 → 根因映射（20 条速查；括号内为可复核规则 id）

| # | 症状 | 先查（证据） | 根因方向 |
| --- | --- | --- | --- |
| 1 | 无法入网·rslt=1 | assoc_cnf.rslt、retry_time_ms | 档案地址与实际 MAC 不符；白名单分批装载未完（`backoff_tiers`） |
| 2 | 无法入网·rslt=4 | 白名单标志/档案下发 | 自上而下模式未设白名单 |
| 3 | 无法入网·rslt=3 | 在网计数、TEI 池 | 1023 上限或 TEI 未回收 |
| 4 | 无法入网·rslt=2 | 黑名单事件 | 曾被拉黑，按分钟刷新等待/移除 |
| 5 | 无法入网·rslt=E | RF 代理计数/跳数 | 代理总数或级联超限 |
| 6 | 无法入网·rslt=B/C | 拓扑/中继事件 | 子站点代理或环路，选代理被拒 |
| 7 | 反复重关联（周期性掉） | leave_ind、心跳计数 | 心跳 4 周期判离网；台区心跳转发缺失（`offline_4cycles`） |
| 8 | 反复重关联·成批 | 信标 NWKFormNo | 组网序列号变化 → STA 集体重入 |
| 9 | 整站离网·伴 NID/信道事件 | conflict 组事件 | NID/信道仲裁切换期间全网迁移（`arbitration_timing`） |
| 10 | 整站离网·信标消失 | beacons 到达间隔 | CCO 停发信标（掉电/守护重启） |
| 11 | 部分离网·链路劣化 | 成功率上报 | 连续 4 路由周期成功率 0 主动离线（`three_tier`） |
| 12 | 部分离网·信标收不到 | 信标/发现列表老化 | 两路由周期无信标主动离线；RF 接收率老化 5 周期 |
| 13 | 代理震荡 | 代理变更帧占比 >8% | 信道劣化触发重选；确认在位图式/TEI 式交替 |
| 14 | 冲突频发 | rf/nid_conflict、SACK 失败率 | 邻网仲裁避让；VCS 前导误检（工程 EIFS/12、/8） |
| 15 | 心跳丢失但表在位 | 心跳位图、路由周期 | 心跳档位误判（>20 站 ×4）；PCO 位图 OR 汇聚缺失（`period_ratio`） |
| 16 | CSMA 拥塞 | table50 四时段占比 | >60%/80% 两级判级；洪峰或时隙规划失衡（`occupancy_two_tier`） |
| 17 | 通信成功率低 | 评估三级 | SNR/RSSI 劣化；重传 NB/BE 封顶（maxBE=8）仍失败 |
| 18 | 疑似广播风暴 | 重传帧计数 | 代理广播判重四要素未命中（缓存 128 项，重启次数不同视为新帧） |
| 19 | 升级/并发互扰 | 升级窗口、并发队列 | 升级期间并发上限压到 5；F1H 队列条目 5 分钟自消亡 |
| 20 | 层级超限离网 | 代理信标条目 47 层级 | 层级>15 主动离线；多级代理规划失衡 |

**判读易踩的文档-代码差异**：并发抄表超时文档 60s 实现 99s；报文过滤缓存文档 8 帧实现 128 项哈希环；
VCS 前导忙协议 EIFS 20/70ms、实现 /12 ≈1.67ms 与 /8；minBE=4（注释"由 2 改为 4"）maxBE=8；
掉电第一阶段文案 80s 实现 70000ms；上电波特率探测只轮换 9600E/115200N/115200E；
定界符类型 0=信标帧而 table38_stuff_type 填 2 表示"中央信标"（两个"类型"不是一回事）；
RouteError 仅解析不联动删路由；LinkConfirmRequest 构帧未发送。

### 3.5 信标/时隙速查

中央信标：table38 头（type=2、允许关联、NWKFormNo、CCO MAC）→ 条目顺序 47 站点能力 → 48 路由参数 →
54 无线路由 → 万年历 → 50 时隙分配 → 49 频段变更 → 55 频道变更；载荷尾 BPCS 32bit CRC。
四时段（table50）：CSMA 时段提前 2ms 结束，TDMA 时隙提前 400us，信标发送延迟 1200us；
`CSMAStartNTB=(信标+TDMA 时长)×25000`。NTB 单位 0.04us（25MHz）；CIFS 载波 400us/无线 800us；
RIFS 2300us；网间协调帧 1900ms 一个序号；频段/频道变更剩余 >100ms 才在信标宣告，全网同步切换。
编址：TEI 12bit（0 非法、1=CCO、2..1023 站点、4095 广播）；层级上限 15；每站路由表 4 个下一跳；
NID 展示 24bit 小端（如 947F69），查询同时匹配字节序反转（697F94）。

## 4. 解析档位（local / remote / none）

`GET :8765/api/version` → `parse_backend`。`none` 时帧照常采集入库可查，**深度解析字段不可用**
——帧缺协议明细先看档位，none → 起解析网关（**仅 Windows 侧由人执行**：桌面 `wsl环境部署.bat` [4]，
或 `powershell -File tools/scripts/uart-map.ps1 -Action start-gateway`），别怀疑数据/链路。
`none` 档仍有四列兜底（flow_dir/app_id/meter_addrs/sta_tei，纯 Python 解码）——trace 回放与
方向/表地址/任务号聚合可用；缺的只有 FrmType/Detail/ack_peer。
**判读红线**：none 下 assessment 可能 `overall_health=healthy` 而 `avg_success_rate=null`、
`scan_method=undetected`——先看 null 再看评级。旧索引不自动补列：改档位后重建索引或只读 SQL 复核。

## 5. 实时串口采集与观察（未脚本化，手工契约）

起停采集：`POST /api/ai/v1/listener/ensure {"mapping_id":"listener"}` / `…/stop`（窄授权 resources
要同时含 `listener` 与 `listener-main`）；串口级参数走 `/api/serial/start|stop`。
分钟采集缺报判定走 `minute-periods` 接口或 v2 `minute_periods` 语义查询——**业务归属以
freeze_time 为准**（冻结时刻），页面按上报时刻分桶，迟报/补采会造"假缺报"；完整口径见
`mclt-collect-analysis` 技能与事实库。下一批脚本化候选：`wb watch`（观察任务）、采集起停。

## 6. 历史坑档案

坑的**活判据**已固化进命令与本文判读表；过程复盘在 `../ai-control-plane/使用经验/工作台使用不便记录.md`
（#5 索引入口文档缺口、#7 离线判定红线由来）。
命令行为与本文矛盾时：先跑 `python3 ../wb-base/scripts/test_wb.py` 对照 mock 判定路径，
改命令并补 mock 测试，再更新本文——不往正文追加条例。

> 事实库：`ai-control-plane/references/listener.md`（端点与索引/帧查询细节）、
> `network-diagnostics.md`（判据全表）、`api-contract.md` §3、`offline-analysis.md`（数据源表口径）。
> 解析依据：`libs/parser_lib/adapters/adapter_dualmac/`（GW 剥离 + 4-2 表 + NWK 管理帧）。
