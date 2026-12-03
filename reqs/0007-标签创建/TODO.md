# TODO.md — 交付/阶段状态（需求：0007 标签创建）

> 大需求按交付阶段推进，临时小需求单阶段即可。
> 细粒度实现步骤、文件改动和验证命令只在同目录 `PLAN.md` 中，由 writing-plans 维护；本文件不得复制这些步骤。
> 一个交付项的 PLAN.md 步骤及验证全部通过后，才勾 `- [x]`；全部完成后把结果追加到 DONE.md。

## 阶段 1：需求侧栏插件可用
- [x] 右栏「需求」tab + DS Bot 页贴边竖条，同一面板
- [x] 点需求切换目标 Bot 工作目录（自动/指定两档 + 需求绑定）
- [x] 工作目录落在需求目录时清单从上一级读并标当前条
- [x] 行尾 token 用量（DSH `tokenUsage` 投影）
- [x] 无 DS Bot / 无 Better Sidebar 的降级路径
- [x] 源码入库技能仓库 `ds_bot/dsh-req-switcher`、`npm pack` 通过、profile 软链单一副本
