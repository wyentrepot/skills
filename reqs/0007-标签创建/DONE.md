# DONE.md — 完成日志（需求：0007 标签创建）

> 只追加，最新在上。记录做了什么、为什么、改了哪些文件（决策 #1）。

## 2026-12-03 ｜ 需求侧栏插件 dsh-req-switcher 收口

- **做了什么**: 把原来的右侧浮窗改成 DSH 右栏「需求」tab，并补一条 DS Bot 页可用贴边竖条召唤同一面板；点需求经 DS Bot 同源 `api/bot` 的 `update-bot` 切目标 Bot 的 `workDir`；加自动/指定两档与需求↔Bot 绑定；工作目录落在需求目录时清单从上一级读；行尾显示该目录累计 token；无 DS Bot 时降级为只读。
- **为什么**: 一个需求一次会话、人工把握上下文；DS Bot 页没有 DSH 右栏，必须自带召唤入口。
- **改了哪些文件**: `ds_bot/dsh-req-switcher/{index.js,client.js,package.json,cordis.patch.yml,locale/*,icon.svg,README.md,docs/DETAIL.md}`（新增入库，0.4.1）；profile `plugins/dsh-req-switcher` 改为指向该目录的软链。
- **验证**: 两端 `node --check` 通过；`npm pack --dry-run` 出 9 文件 25.4KB；宿主路由 `api/req-switcher/api` health 正常；浏览器侧 bundle 由该目录现生成。
- **遗留**: 插件的「新建需求」把索引写到 `reqs/REQS-INDEX.md`，与项目级 `skills/REQS-INDEX.md` 分成两份，待并。
