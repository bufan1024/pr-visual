# PR Visual MCP App

本地 stdio 服务展示已经生成的 v2 报告。宿主只需要传报告 ID，不能指定 HTML、脚本或任意路径。页面与离线版共用同一套审查视图。

## 启用

使用 Node.js 22.16+、npm 和 Python 3.10+。先在本目录执行 `npm ci --ignore-scripts` 和 `npm test`。创建一个专用的本地报告目录，把已审查的 `refund.json` 放在该目录下。可以用仓库的 `examples/refund.json` 试用。

在宿主里注册以下 stdio 服务，替换两个绝对路径。

```json
{
  "mcpServers": {
    "pr-visual": {
      "command": "node",
      "args": ["/absolute/pr-visual/mcp/server.mjs", "--reports-dir", "/absolute/reports"]
    }
  }
}
```

在对话里说「用 PR Visual 打开 refund 审查报告」。工具 `show_review` 接受 `{"report_id":"refund"}`。文件名为 ID 加 `.json`，ID 限 1–80 个 ASCII 字母、数字、连字符或下划线，首位为字母或数字。使用普通文件，输入与校验后数据各限 16 MiB。

## 数据边界

- 只放入允许该宿主读取的报告。任何能调用此工具的会话都可以按 ID 读取目录中的报告。不要将源码目录或下载目录直接授权给宿主。
- 服务器调用本项目的 Python 校验器，把完整报告放在工具返回的 `_meta.review` 中。常规文本与结构化摘要省略源码行。宿主仍能访问完整内容，使用前确认宿主的数据处理策略。
- [MCP Apps](https://modelcontextprotocol.io/extensions/apps/overview) 宿主可展示内嵌界面。只支持文本或丢弃工具元数据的宿主可查看摘要，然后使用离线 HTML 报告。
- 静态资源来自安装目录，首次读取时在内存中打包官方 App SDK。报告文件不会作为 HTML 执行。修改页面或桥接代码后重启服务。

## 选中与追问

在 Codex 聊天中打开报告，默认工具 `show_review` 请求内嵌展示，需要展开时可指定 `show_review_expanded`。两种视图使用相同的页面和发送逻辑，实际展示方式由宿主决定。报告与离线 HTML 默认从「概览」开始；离线 HTML 的地址栏支持深链，可直接打开指定视图、问题、场景、流程节点或代码行，并可用键盘快捷键切换视图与问题（见[进阶指南](../docs/guide.md#导航与快捷操作)）。从场景进入流程图时，节点追问只附上该场景涉及的问题。在支持直发的宿主里选中节点会就地展开输入框。也可以在场景、问题或代码旁点「追问 Agent」。选择常用问题或输入自己的问题。点「预览完整问题」可以核对随附的定位信息。支持直发时点「发送到当前聊天」，否则点「复制问题」后粘贴到对话。用 ⌘/Ctrl + Enter 执行当前操作，Esc 收起。切换节点、选择常用问题都不会发送消息。

出现「已关联当前对话」后，可以直接在当前对话问“这一步什么时候执行？”。T3 Code 优先使用原生 MCP App。离线 HTML 无法自动传递选区，可在原对话中直接用名称或编号提问，也可以点「准备追问」。N4 指报告原始节点列表的第 4 项，S2 指原始场景列表的第 2 项，切换视图或过滤不会改变编号。已注册的报告使用简短引用，包含报告 ID、快照、版本、选区和可用代码位置。未注册的离线报告还会附上选中场景的输入、前后结果及路径摘要，每侧最多 12 步，最多取前 3 项变更的代码位置。场景没有关联问题时也能追问。

点击问题时，支持 `ui/update-model-context` 的宿主会收到报告 ID、版本、选区 ID 和对应文件行号。选中不会自动发消息。主动追问时才使用 `ui/message` 发起只读复核，消息附带相同的定位数据。宿主声明 [OpenAI 消息扩展](https://github.com/openai/mcp-extensions/blob/main/docs/spec.md#prompt-target-and-send-behavior) 时，追问会显式指定 `target: "active"` 和 `send: true`。仅当宿主没有声明 MCP 消息能力且提供了 `window.openai.sendFollowUpMessage` 时，追问才走这个兼容接口。一次确认只走一种方式。宿主接受消息后在同一聊天查看回答。若未收到回执，请先检查对话，组件不会自动重发。更新页面后请换新的 UI resource URI，以免宿主缓存旧桥接代码。

追问时，Agent 可用只读工具 `get_review_evidence` 查询一个问题。把选区里的 `reportId`、`snapshot`、`findingId` 分别传给 `report_id`、`snapshot`、`finding_id`。工具会重新校验报告，快照不匹配或问题不存在时拒绝返回。结果包含优先级、来源、验证状态、关联的测试或 CI 记录、位置、摘要及最多 8 条证据，每条最多 500 个字符。`truncated` 表示有内容省略。旧报告缺少对应记录时，工具会将已复现或 CI 声明按未验证处理，不能据此发布评论。工具不读取补丁行作为证据，分析文字仍可能含有敏感信息。

## 请求修复

选择单个问题并请求修复时，界面将复核条件、报告版本、问题和行号作为消息传给宿主。宿主负责核对源码、处理权限、修改文件和运行测试。MCP 服务不接收补丁、不执行报告里的修复命令，也不写入 Git 仓库。已排除的问题无法发起修复。

## 在 GitHub 发布一条行内评论

「准备评论」只向 Agent 索取草稿。MCP 工具不发布。发布入口单独运行，正文固定取自校验通过的报告（优先级、标题、摘要、修复建议、验证方式），不自动使用对话草稿。请以终端显示的完整正文为准。

1. 使用通过 `--pr` 生成的 GitHub 报告。仅限本次引入、有验证证据且首行定位到新增或删除代码的问题。跨行证据以首行为评论位置。
2. 在本目录运行以下本地预览，将目录、报告和问题 ID 替换为真实值。

```sh
node publish.mjs --reports-dir /absolute/reports --report-id pr123 --finding-id F1
```

3. 确认目标和正文后，由本人在交互式终端重复上述命令并附加 `--publish`。核对当前 `gh` 登录账号并手动输入提示短语。不可让 Agent 代输。

确认后会复核账号、仓库、PR 编号、打开状态、base 和 head。任何不一致都会停止。随后仅向 github.com [创建一条评论](https://docs.github.com/en/rest/pulls/comments#create-a-review-comment-for-a-pull-request)，不会批准或合并 PR。复核和发布是两次请求，期间若又有推送，评论仍指向已审查的提交。网络中断时请先在 GitHub 检查，避免重复发布。
