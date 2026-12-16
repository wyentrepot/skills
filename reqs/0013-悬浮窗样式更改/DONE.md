# DONE.md — 完成日志（需求：0013 悬浮窗样式更改）

> 只追加，最新在上。记录做了什么、为什么、改了哪些文件（决策 #1）。

### 2026-12-16 ｜ dsh-req-switcher 0.6.0 ｜ 入口改为鲸鱼娘桌宠贴图
- **做了什么**: 悬浮入口由竖条「需求」标签改为贴右缘的鲸鱼娘小图标；两个姿势对应侧边栏开关：收起时全身扒墙（wall，贴窗口右缘探头），展开时挥手（wave，停在面板左缘）；点一下切换开/合。
- **为什么**: 用户嫌原竖条入口难看，要求像鲸鱼娘桌宠那样趴在墙边，且用现成桌宠项目的图缩小复用；只保留全身扒墙与挥手两个动作，对应侧边栏开关。
- **素材**: MIT 协议项目 dsh-whale-musume（Sutera-Diffusus）的 settings-peek（镜像）与 meme-yes，裁透明边、缩到 192px 高、WebP，data URI 内嵌 client.js；来源与许可见 `assets/whale/NOTICE.md`。
- **改了哪些文件**: ds_bot/dsh-req-switcher/client.js、package.json（0.6.0）、assets/whale/*、README.md、docs/DETAIL.md、reqs/0013-悬浮窗样式更改/*。
