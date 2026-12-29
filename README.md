# <img src="skills/pr-review/assets/pr-visual.svg" width="32" height="32" alt=""> PR Visual

**从业务场景出发，找到改变结果的那行代码。** PR Visual 用你当前的编程 Agent 审查 GitHub PR、分支差异或未提交的改动，生成可离线查看的交互式报告。

[让 AI 安装](#让-ai-安装) · [免安装体验](#免安装体验) · [开始审查](#开始审查) · [进阶指南](docs/guide.md)　[`v1.1.0`](plugin.json) [`MIT`](LICENSE)

**退款重试返回成功，额度为什么没回收？** 跟着这份虚构的退款报告，从「失败后重试」一路查到 `refund.go` 第 19 行。

![从概览打开失败后重试，查看流程图，点击 P1 问题并定位到 refund.go 第 19 行](docs/assets/review.gif)

## 让 AI 安装

把下面这段话复制给能操作本机的编程 Agent。

```text
请按仓库里的 INSTALL.md 安装 PR Visual。
https://github.com/bufan1024/pr-visual
先检查客户端、依赖和已有安装。
首次只装 Skill，升级时保留原方式和配置。
用退款示例验证，告诉我是否要新开会话，
并给我第一条审查指令。
```

只装 **Skill** 就能审查代码、生成报告，并在浏览器中离线查看。客户端支持 MCP Apps 时，还可以安装本地 MCP 服务，在对话里打开报告、选中节点追问。

<details>
<summary>复制另一条指令，同时安装 Skill 和 MCP</summary>

```text
请按仓库里的 INSTALL.md 安装 PR Visual。
https://github.com/bufan1024/pr-visual
检查环境，安装 Skill 和本地 MCP。
保留已有的自定义参数和报告目录。
用退款示例验证 HTML 和 show_review。
告诉我如何在新会话里打开报告并追问。
```

</details>

[手动安装](INSTALL.md#仅安装-codex-插件) · [插件和 MCP](INSTALL.md#一起安装-codex-插件和-mcp) · [其他 Agent](INSTALL.md#其他-agent) · [升级](INSTALL.md#升级)

## 免安装体验

用 Git 和 Python 3.10+ 就能体验[退款示例](examples/refund.json)。示例已包含审查结论，渲染时无需插件、GitHub 登录或模型调用。已有源码时，在仓库根目录跳过前两行。

```sh
git clone https://github.com/bufan1024/pr-visual.git
cd pr-visual
out=$(mktemp -d)
python3 -I skills/pr-review/scripts/review.py render \
  --input examples/refund.json --output "$out/refund.html"
```

用浏览器打开终端打印的 HTML 路径，跟着动图试一遍。顶部是 **概览 / 行为 / 问题 / 代码对比** 四个视图，本地笔记在右上角 **笔记**。

1. 在「概览」点 **失败后重试**。同一事件首次回收失败，第二次本可以成功。旧版会再次回收，新版却直接确认成功。
2. 点 **查看流程**，在「并排对比」里找到新版多出的「检查去重标记」。切到 **差异对比**，沿重试分支可以看到，第二次检查命中标记后直接走向「确认成功」。
3. 点 **P1** 问题，打开 **完整 Diff**。第 19 行先写入去重标记，第 22 行才调用 `Revoke`。调用失败后标记仍在，同一进程收到重试时就会跳过回收。

这份示例的结论来自静态分析。查看自己的报告时，可以点开场景核对测试或 CI 记录。

### 报告里还能做什么

- **地址栏就是深链**：当前视图、选中的问题、场景、流程节点、代码文件和行号都会写进地址栏。复制链接发给同事，或在刷新、后退后回到原位置。
- **键盘操作**：`1`–`4` 切换顶部视图，`j` / `k` 或 `↑` / `↓` 切换问题，`?` 查看快捷键，`Esc` 关闭弹窗。
- **阅读设置**：点右上角 **Aa** 切换纸白 / 素白 / 夜读，调整正文字号和标题字体；宽屏下可进入 **专注阅读**。
- **打印或导出 PDF**：自动隐藏顶栏、工具按钮和追问操作，解除代码块高度限制，保留增删行底色。

## 开始审查

安装后，在目标仓库新开一个编程 Agent 会话（如 Codex、Claude Code），选择 PR Visual 的 `$pr-review`。其他客户端按各自的方式启用 Skill。审查默认只读，不会自动评论、批准或合并 PR。

**审查工作区**　默认包括已跟踪文件的暂存和未暂存改动。需要审查新建的未跟踪文件时，请明确说明。

```text
用 $pr-review 审查当前未提交的改动。
哪些原本正常的流程可能受影响？
请展示报告，保留 HTML 和复审用的 JSON。
```

**审查 GitHub PR**　可直接试用下面的[公开样本](eval/README.md)，或换成你的 PR 链接。需要已登录且能读取目标仓库的 GitHub CLI。

```text
用 $pr-review 审查这个 PR。
https://github.com/bufan1024/pr-visual/pull/14
对照作者的目标，找出本次引入的问题。
说明触发条件、代码位置和验证状态。
```

**比较分支**　把 `main` 换成你的目标分支。

```text
用 $pr-review 比较当前分支与 main。
从共同祖先开始，哪些输入的结果变了？
还有哪些没改动的调用方依赖旧行为？
```

**复审更新后的 PR**　在原对话中继续，或附上同一个 PR 的链接和上轮 JSON 路径。

```text
用 $pr-review 复审刚才的 PR。
对照上轮报告 /path/to/review.json，
列出已验证修复、仍待核实和新增的问题。
```

## 怎样核对审查结论

### 同一个输入，从哪一步开始不同？

在「行为 → 场景对比」里从「重复投递」切换到「失败后重试」。两种情况都收到了同一事件，区别在于第一次有没有成功。看完事件时序，点「查看流程」，再选改动后的第 6 步「检查去重标记」，展开「改后代码」。

![在深色模式下切换退款场景，查看改动前后对比和差异对比模式](docs/assets/compare.gif)

### 怎么让 AI 接着查这一步？

在流程图中选中「检查去重标记」，点 **准备追问**。离线 HTML 会把节点、场景、版本和代码位置附在问题后面。点「预览完整问题」核对，再点「复制问题」粘贴回原对话。支持直发的 [MCP App](mcp/README.md#选中与追问) 可以把问题发送到当前聊天。

```text
为什么重试返回成功，额度却没回收？
请指出代码依据，给出最小回归测试。
```

![选中去重节点，输入问题，预览自动附带的场景和源码行号，再复制到剪贴板](docs/assets/follow-up.gif)

### 合并前还要检查什么？

- **实现符合 PR 描述吗？** 在[意图与验收](docs/guide.md#核对-pr-目标)中对照作者描述、关联 Issue 和 AI 的判断，查看每条验收标准对应的场景。
- **哪些调用方会受影响？** 「代码对比 → 影响范围」可查看 Go、TypeScript 和 JavaScript 的直接调用与两跳调用，详见[调用分析](docs/guide.md#调用分析与语言支持)。Python、Java、Vue 和 Svelte 提供待核实线索。
- **哪些场景还没测？** 展开概览中的[审查范围](docs/guide.md#审查覆盖)，查看未检查的文件和缺少执行记录的场景。有执行记录的测试也可能失败。
- **旧问题真的修好了吗？** [增量复审](docs/guide.md#增量复审)按问题追踪多轮结果。上次的问题这次没出现，仍需验证修复是否生效。

可以在离线报告里[标记已读、记录笔记](docs/guide.md#大型报告与个人笔记)，笔记入口在顶栏右侧的 **笔记**。**分享 HTML 或 JSON 前请检查敏感信息**，文件可能包含完整补丁、源码片段和 PR 描述。审查时的数据处理取决于你使用的 Agent。

## 文档与开发

[安装与升级](INSTALL.md) · [进阶指南](docs/guide.md) · [MCP 接入](mcp/README.md) · [审查规则](skills/pr-review/SKILL.md) · [报告格式](skills/pr-review/references/review-schema.md) · [真实 PR 回归集与评测](eval/README.md)

<details>
<summary>在源码仓库运行测试</summary>

```sh
python3 -B -m unittest discover -s tests
npm --prefix mcp ci --ignore-scripts
npm --prefix mcp test
```

安装 agent-browser 和 Chromium 后可运行 `PR_VISUAL_BROWSER=1 python3 -B -m unittest discover -s tests`，额外验证场景切换、追问与代码定位。各语言工具版本见 [CI 配置](.github/workflows/checks.yml)。

</details>

## 来源与许可

PR Visual 基于 Stefan Schimanski 的 [Visual Review](https://github.com/sttts/skills/tree/d8ffe2aa082efc694a9512d0a7c79db2235cd8f0/plugins/visual-review) 二次开发，采用 [MIT 许可](LICENSE)。来源和第三方许可见 [NOTICE](NOTICE.md)。
