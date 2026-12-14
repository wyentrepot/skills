# DONE.md — 完成日志（需求：0010 插件更新）

> 只追加，最新在上。记录做了什么、为什么、改了哪些文件（决策 #1）。

## 2026-12-14 · 0.4.9 切 Bot 后需求列表不跟随
- 症状：在 DS Bot 页切到「南网量测-创耀」Bot，需求列表没换。
- 原因：面板按「最近更新的会话」认当前会话，刚离开的 Bot 时间戳更新，于是停在旧 Bot 上；DS Bot 页一个壳子承载所有 Bot，切 Bot 不会重开面板，冻结的作用域也不会更新。
- 改法：改用 DSH 的主视图保留标记（`retainedBy.mainView`）认当前会话；宿主只回记忆目录（saved/default/process）时取该 Bot 自己的 workDir；加载顺序改为先团队快照再解析目录。
- 文件：`ds_bot/dsh-req-switcher/client.js`、`docs/DETAIL.md`、`package.json`（0.4.9）
