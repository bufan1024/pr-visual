# PR Visual

给编程 Agent 使用的可视化代码审查工具。目标是从业务变更进入，沿着调用关系查看风险，再回到对应版本的代码。

## 开发进度

功能以[独立的草稿 PR](https://github.com/bufan1024/pr-visual/pulls)交付。相邻 PR 按依赖顺序叠加，合并前可从对应阶段的分支获取完整版本。

| 阶段 | 目标 | 集成分支 |
| --- | --- | --- |
| 0.1 | 固定审查范围、中文交互报告、场景对比与流程图 | `codex/change-map` |
| 0.2 | 本地审查进度、Go / TypeScript 调用方、增量复核 | `codex/incremental` |
| 0.3 | MCP App、基于选区追问、请求修复与确认后发布 | `codex/publish-review` |

## 来源

基于 [Visual Review](https://github.com/sttts/skills/tree/d8ffe2aa082efc694a9512d0a7c79db2235cd8f0/plugins/visual-review) 二次开发。来源与许可见 [NOTICE](NOTICE.md)。
