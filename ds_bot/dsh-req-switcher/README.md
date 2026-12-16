# dsh-req-switcher

DSH 右侧栏的「需求」tab（和文件 / 变更 / 任务并排，靠 Better Sidebar 的 `ctx.betterSidebar`）。列出项目的需求，点一条先把「切哪个 Bot、切到哪个目录」摆出来让你确认，确认后把目标 Bot 的工作目录切到该需求目录，DS Bot 随即 `followFolder`，下一条消息就在这个需求里开新 part——一个需求一次会话，上下文不串。

- 需求标题最多两行；第二行放状态、目标 Bot 和 `ctx NN%`（群聊时逐个列成员 Bot 的百分比）。token 用量、需求路径与交付进度都在悬停气泡里。
- 悬浮入口（DS Bot 页右缘）是一只鲸鱼娘小图标，两个姿势对应面板开关：收起时全身扒在窗口右缘探头（`wall`），展开时站在面板左缘挥手（`wave`）；点一下切换开/合。姿势图取自 MIT 协议的 [dsh-whale-musume](https://github.com/Sutera-Diffusus/dsh-whale-musume)，见 [assets/whale/NOTICE.md](assets/whale/NOTICE.md)。
- 目标 Bot 三档：需求自己的绑定 `⚭` → 指定模式选的 Bot → 自动模式跟随当前会话。
- 点需求先弹确认卡（目标 Bot / 新工作目录），确认才切；已在目标目录时不弹，直接提示未做改动。
- DSH 自带的会话面板（「环境」那张浮层）在 DS Bot 页没有自己的开关，会一直停靠在右缘压住需求栏；需求 tab 有像素在屏幕上时它自动让位，切走即回来。
- 走 DS Bot 自己的同源通道 `POST api/bot`（`state` 读团队、`update-bot` 写工作目录），不碰 Bot 的 state 文件。
- 使用说明与边界见 [docs/DETAIL.md](docs/DETAIL.md)。
- 宿主半（`index.js`）提供 `/api/req-switcher/api`（需求扫描、建骨架、绑定与工作路径持久化）；客户端半（`client.js`）注册侧栏 tab。
- 配置：`~/.dsh/req-switcher/state.json`；模式与指定 Bot 在浏览器 localStorage。

## 安装

三选一，都是把 profile 指向本目录，不需要构建步骤：

```bash
# 1) 本机开发：直接链接源码（改完 client.js 刷新页面即生效）
dsh plugin --profile web add link:/home/02-skill-fc/skills/ds_bot/dsh-req-switcher

# 2) 另一台机器：先 clone 技能仓库，再链接到 clone 出来的目录
git clone git@github.com:wyentrepot/skills.git ~/skills
dsh plugin --profile web add link:$HOME/skills/ds_bot/dsh-req-switcher

# 3) 当普通 npm 包分发
npm pack                                  # 出 dsh-req-switcher-0.4.1.tgz（9 个文件、约 25KB）
dsh plugin --profile web add file:./dsh-req-switcher-0.4.1.tgz
```

改完 `client.js` 刷新页面即生效；改 `index.js`（宿主半）需要重载插件或重启 `dsh web`。

## 依赖与通用性

| 依赖 | 必需 | 缺了会怎样 |
|---|---|---|
| DSH ≥ 0.2.2-rc.3 < 0.3.0（`engines.dsh`） | 必需 | 插件不加载。宿主半只用 DSH 的 `sessions` / `workingDirectory` 服务，客户端半只用 `slots` / `locale` / `sessions`。 |
| `dsh-better-sidebar`（`ctx.betterSidebar.registerTab`） | 可选 | 没有它就没有右栏「需求」tab，只剩贴着右缘的鲸鱼娘入口打开的自建面板，功能不减。 |
| DS Bot（同源 `POST api/bot` 的 `state` / `update-bot`） | 切目录必需 | 团队数据读不到时清单照常浏览，只是不能切 Bot 工作目录，点一条会提示没有可切目标。 |
| req-mgmt 目录约定（`reqs/NNNN-slug/` + `REQS-INDEX.md`） | 必需 | 认不出 `NNNN-` 开头的目录/文件就没有条目可列。工作目录本身落在某条需求目录里时，清单从上一级读。 |

因此它不是一个"装哪都能用"的通用插件：**列需求**这半是通用的（任何 req-mgmt 项目都能看），**切 Bot 工作目录**这半绑 DS Bot 的 `api/bot` 通道，**右栏 tab** 这半绑 Better Sidebar。三处都不碰 DS Bot 的 DOM、样式和 `bot/state.json`。

## 打包形态

纯 ESM，无需编译、无 `node_modules` 依赖、无构建脚本；`index.js` 是宿主半（`apply(ctx)` + `/api/req-switcher/api`），`client.js` 是浏览器半（`window.__ModuleLoader__.load` 注册，React 从浏览器模块表取）。
