# DONE.md — 完成日志（需求：0013 悬浮窗样式更改）

> 只追加，最新在上。记录做了什么、为什么、改了哪些文件（决策 #1）。

### 2026-12-16 ｜ dsh-req-switcher 0.6.1 ｜ 修复鲸鱼娘点击开合与姿势不同步
- **现象**: 第一次点击后弹出的侧边栏不会让鲸鱼娘变成挥手；第二次点击对话框预留变了，侧边栏没收回去还变透明。
- **原因**: 鲸鱼按钮的点击调的是 `summon()`：它先让 Better Sidebar / DSH 原生右栏打开，`expanded` 状态没变（姿势停在 wall），还会用 `layout.openRightbar(false,false)` 打开原生右栏；第二次点击只是重复打开原生右栏，与插件面板的开关无关。
- **改法**: 鲸鱼按钮只切换插件自己的 `.rsx-dock` 面板（`setExpanded(v => !v)`），不再从入口探测/打开 DSH 原生右栏；姿势严格按 `expanded` 映射：收起 wall（全身扒墙）、展开 wave（面板左缘挥手）。Better Sidebar 的「需求」tab 注册保留给经典 DSH 页面。
- **改了哪些文件**: ds_bot/dsh-req-switcher/client.js、package.json（0.6.1）、reqs/0013-悬浮窗样式更改/DONE.md。

### 2026-12-16 ｜ dsh-req-switcher 0.6.0 ｜ 入口改为鲸鱼娘桌宠贴图
- **做了什么**: 悬浮入口由竖条「需求」标签改为贴右缘的鲸鱼娘小图标；两个姿势对应侧边栏开关：收起时全身扒墙（wall，贴窗口右缘探头），展开时挥手（wave，停在面板左缘）；点一下切换开/合。
- **为什么**: 用户嫌原竖条入口难看，要求像鲸鱼娘桌宠那样趴在墙边，且用现成桌宠项目的图缩小复用；只保留全身扒墙与挥手两个动作，对应侧边栏开关。
- **素材**: MIT 协议项目 dsh-whale-musume（Sutera-Diffusus）的 settings-peek（镜像）与 meme-yes，裁透明边、缩到 192px 高、WebP，data URI 内嵌 client.js；来源与许可见 `assets/whale/NOTICE.md`。
- **改了哪些文件**: ds_bot/dsh-req-switcher/client.js、package.json（0.6.0）、assets/whale/*、README.md、docs/DETAIL.md、reqs/0013-悬浮窗样式更改/*。
