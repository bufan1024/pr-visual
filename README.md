# PR Visual

给编程 Agent 使用的可视化代码审查工具。从业务变更和场景对比开始，沿着调用关系查看风险，再回到对应版本的代码。

## 如何阅读报告

1. 先看「概览」里的行为对比。没有发现缺陷时，也能核对同一输入在两个版本的结果。
2. 选择场景，沿着改动前后的路径查看具体步骤。场景内只显示该输入关联的问题，切回「业务流程」的「全部路径」可查看其他风险。
3. 点击风险和行号核对代码。新增的 P0、P1 问题需要写清旧行为、新行为和反例检查。标记为已复现或 CI 证据时，需要提供与本次版本对应的验证记录。工具会核对引用和版本，具体结果仍需审查者确认。

「概览」中的建议始终依据整份报告，切换模块不改变建议。已核实的新增 P0/P1 优先提示修改。文件、行为或场景缺口、未结风险、验收未满足或缺少执行通过记录时，请人工确认。仅当已列验收全部满足、所有场景都有明确通过记录且无上述缺口时，才提示可考虑合并。建议不会批准、评论或合并 PR。

在「场景对比」或「业务流程」中选择「并排对比」，可按相同步骤对齐改动前后的路径。重试会逐次列出，首处分歧标为浅橙色，点击任一侧的步骤可核对对应版本的证据。缺少一侧路径时只展示已知步骤。

在流程图选择场景后，可用「只看场景路径」查看实际列出的步骤和分支。选择业务模块后可聚焦模块内的变更及直接相邻步骤。「折叠未变步骤」只隐藏没有证据关联的未变直线中间节点，保留分支、回环和路径端点。图上显示隐藏数量，隐藏处不补画连线。点击「还原全图」恢复当前版本的所有节点和边。

## 来源

基于 [Visual Review](https://github.com/sttts/skills/tree/d8ffe2aa082efc694a9512d0a7c79db2235cd8f0/plugins/visual-review) 二次开发。来源与许可见 [NOTICE](NOTICE.md)。

## 本地使用

需要 Python 3.10+ 和 Git。读取 GitHub PR 时需要已登录且能读取目标仓库的 GitHub CLI。AI 审查使用当前 Agent 的推理能力，离线查看 HTML 不需要调用模型。

从默认分支安装。已有检出目录时跳过前两条命令。

```sh
git clone https://github.com/bufan1024/pr-visual.git
cd pr-visual
codex plugin marketplace add .
codex plugin add pr-visual@pr-visual-local
```

在新会话中选择 PR Visual 的 `$pr-review`，附上 PR 链接、目标分支或“只看当前工作区”。支持 Agent Skills 的其他工具也可以直接加载 [skills/pr-review](skills/pr-review)。审查默认只读。未提交模式不含未跟踪文件，除非主动选择。

### 核对 PR 目标

概览中的「PR 意图与验收」分开展示作者描述、提交摘要、关联 Issue 和 AI 的判断。点击对应场景可核对判断依据。来源文字按采集时的内容保存，Issue 后续更新不会改写报告。

GitHub 快照最多保留 4,096 字符正文、10 条提交摘要，以及正文中用 Fixes、Closes、Resolves 或 Related to 明确关联的 3 个同仓 Issue。报告不会自动打开正文中的链接或继续查询 Issue 中的引用。采集器会隐藏常见凭证格式，分享前仍需检查源码和说明文字。

### 试用虚构的退款案例

```sh
python3 -I skills/pr-review/scripts/review.py render --input examples/refund.json --output /tmp/pr-visual-example.html
```

打开新生成的 HTML。文件含完整补丁和分析内容，请保存在受信任的位置。重新生成需使用新路径。若宿主不支持预览，可使用本地浏览器。

### 开发验证

```sh
python3 -m unittest discover -s tests
```

本机已有 agent-browser 和 Chromium 时，设置 `PR_VISUAL_BROWSER=1` 再运行上述命令，会额外验证退款报告的场景切换、追问内容和代码跳转。

[审查规则](skills/pr-review/SKILL.md)说明如何采集快照、使用当前 Agent 审查，再按[数据格式](skills/pr-review/references/review-schema.md)生成报告。输入和输出默认留在本地，审查代码仍受所选 Agent 的数据处理设置约束。

### 查看审查覆盖

展开「概览」中的「审查覆盖」，可直接打开跳过的文件、缺少行为定位的文件、未关联场景的变更和缺少执行记录的场景。四项分母分别是当前模块范围内的全部文件、已检查且有增删行的文件、已列出的行为变更和已列出的场景。每个对象最多计一次。执行记录只统计关联有效测试或 CI 记录的场景，静态分析单独标明。没有适用项显示「—」。即使所有条目都有记录，也可能存在尚未识别的行为。

### 自己的审查记录

可在代码页按文件标记已读、添加笔记。个人进度与 AI 的审查覆盖分开记录。浏览器存储按快照隔离，被禁用时仅保留本次会话。换浏览器、移动报告或关闭受限的内嵌视图前，先在「本地笔记」导出 JSON。导入时仅接受同一快照，保留本地已有笔记。笔记不会写入报告或发送给 Agent。

### 拆分大型审查

`python3 -I skills/pr-review/scripts/batches.py --snapshot snapshot.json --output-dir parts --rows 1200` 按目录和补丁行数切分，输出到新目录。先读 manifest.json，再逐个查看分组文件。保留新旧行号和未覆盖原因。最后按原快照汇总，检查跨模块调用，并核实长文件全部分段。行数限制不等于模型的 Token 上限。

### 查找未改动的调用方

审查跨模块改动时，可以先检查受影响的函数及其直接调用方。预分析对纯删除片段读取合并基点的旧代码，对新增和替换片段读取新版代码。输入使用采集到的快照，输出供 Agent 在撰写结论前核对。缺失补丁和不支持的语言需要另行检查。

```sh
python3 -I skills/pr-review/scripts/review.py impact --snapshot snapshot.json --impact-repo /path/to/repo --output callers.json
```

生成报告时可加 `--impact-repo /path/to/repo`，需要本地有对应的 head 提交或刚采集的工作区。Go 1.20+ 使用标准库的语法和类型信息查直接调用。AI 提供的证据位置决定分析哪些函数。调用行和所在函数是否改动，按实际补丁判定。相同文件、行和被调符号合并显示，按常见测试目录和文件名分组。未知状态不计入未改动筛选。静态推断可能遗漏接口派发、构建标签和外部依赖。可在「影响范围」查看未覆盖原因。

同一项变更的同一个文件优先采用改后证据。删除函数时单列变更并提供改前行号，本地有合并基点即可查旧调用。可在「影响范围」按版本筛选。改前记录只说明旧版存在调用，仍需核对新版是否保留。

Go 和 TS/JS 默认展示直接调用。在「调用层级」选择「间接调用 · 两跳」可展开上游函数、中间函数和目标函数，核对两处调用位置。只有两步都能静态解析才会列出，实际运行条件仍需复核。每种语言每个版本最多保留 1,000 条间接关联。「仅待核实候选」包含部分接口派发、未知接收者和联合类型的推断，候选不会继续展开。

每个版本的每种分析最多读取 3,000 个文件、总计 24 MiB，单文件不超过 1 MiB。跳过 vendor、node_modules 和符号链接。缺少工具时仍可生成其余报告。工作区快照记录是否包含未跟踪文件及仓库根路径的摘要，分析前后会核对快照。

TypeScript、JavaScript 项目还需要 Node.js 和工具目录中的 TypeScript 编译器。默认寻找全局 `tsc`，也可以将 `PR_REVIEW_TYPESCRIPT` 指向受信任的绝对路径 `/path/to/typescript/lib/typescript.js`。静态读取快照内的 package.json，按唯一包名和可用源码入口查找跨包调用。不加载待审项目的编译器、插件、别名配置或第三方依赖。多个可用入口、子路径、动态调用和 .svelte 文件仍需人工确认。

### 核对补丁以外的源码

审查依赖未改动的调用方或实现时，Agent 可以给行为变更附上 `source_refs`。在问题、场景或流程节点中查看「补丁外源码」。GitHub 报告会链接到固定提交的行号，提供 `--impact-repo` 时还可嵌入短片段。无法读取时报告会显示原因。工作区新侧不会读取补丁外文件。报告可能含有额外源码，分享前请核对敏感信息。

### 复审更新后的 PR

`python3 -I skills/pr-review/scripts/reuse.py --snapshot snapshot.json --previous previous.json --output candidates.json` 可生成待复核的行为说明。仅复用同一审查来源中，关联补丁与行号均未变化且没有外部源码依赖的说明。调用方、业务意图等仍可能变化，需要重新核对。不会继承旧问题结论和测试状态。

在请求中附上上次报告的 JSON 路径和本次 PR。Agent 读取旧问题，核对新版本并在构建时加 `--previous /path/to/review.json`。「增量复核」按稳定 ID 比较两轮问题，单列等级、来源或验证状态有变化的问题。未再报告的问题会保留最后一次报告的版本和位置，连续多轮跳过仍待复核。再次发现时沿用原 ID，明确排除后停止跟踪。只有关联了本轮修复验证记录才标为已验证修复。

加上 `--impact-repo` 并提供两轮提交所在的仓库，可直接查看上轮到本轮的补丁。只包含审查范围内补丁有变化的文件。超过 512 KiB 或 8,000 行、缺少提交或比较工作区时会提示原因。完整 PR 差异单独打开。

GitHub 仅比较同仓库同编号 PR。本地要求同一根目录、相同审查模式和未跟踪文件范围，需使用带目录摘要的新版快照。补丁比较忽略纯行号平移。若远端没有提供补丁，元数据相同的二进制变更可能无法区分。

### 在 Agent 中打开报告

需要接入 MCP 时，请先在可信的 PR Visual 检出目录按以下方式配置。使用 Node.js 22.16+、npm 及 Python 3.10+。这是独立于 Skill 的可选步骤。载入可信的代码后再开启服务，避免在作为审查目标的项目中运行命令。

```sh
npm --prefix mcp ci --ignore-scripts
mkdir -p -m 700 "$HOME/.pr-visual/reports"
cp -n examples/refund.json "$HOME/.pr-visual/reports/refund.json"
codex mcp add pr-visual -- node "$PWD/mcp/server.mjs" --reports-dir "$HOME/.pr-visual/reports"
```

在新会话中输入「用 PR Visual 打开 refund 审查报告」。支持 MCP Apps 的宿主可内嵌交互图。不支持内嵌的客户端会收到摘要，可继续用 HTML。

生成新报告时，可说「用 $pr-review 审查这个 PR，报告保存为 ~/.pr-visual/reports/pr42.json，完成后用 show_review 打开 pr42」。只把允许当前宿主读取的报告放进专用目录。报告超过 16 MiB 时先尝试紧凑保存，仍超限时请打开离线 HTML。文件名、大小限制和其他客户端的配置见 [MCP 接入说明](mcp/README.md)。

```sh
npm --prefix mcp test
```

### 追问后补充证据

可以让 Agent「把刚核实的调用方和测试结果补进这个问题，另存一份报告」。`review.py supplement` 校验选区快照和问题 ID，只向原问题的证据列表附加一条说明，写入新的 JSON 和 HTML。原始报告保留。代码、问题结论或风险等级有变化时重新审查。

### 处理选中的问题

- **追问 Agent** 选中流程节点后核对问题，点击「发送到当前聊天」。支持消息的宿主会在原对话中发起追问。独立 HTML 支持复制请求。
- **请求修复** 由当前 Agent 复核对应版本、修改工作区、运行测试。请求不包含推送或发布授权。
- **准备评论** 仅对 GitHub PR 中本次引入的问题显示。MCP 工具保持只读。实际发布单条评论需要用户在交互式终端核对报告生成的正文、账号、PR 和提交，详见[发布步骤](mcp/README.md#在-github-发布一条行内评论)。

### 一起安装或升级 Codex 插件和 MCP

在可信的本地 Git 仓库运行 `python3 scripts/install-local.py --prepare-only`，将当前 HEAD 打包到用户目录并安装、测试 MCP 依赖。确认使用该版本时运行 `python3 scripts/install-local.py`，这会将 Codex 中的 pr-visual-local 来源和 pr-visual 服务切换到这个版本。只打包已提交的内容。原有版本目录和报告保留，新会话加载更新。

默认使用 `~/.pr-visual/reports`，已有自定义目录时通过 `--reports-dir` 指定。该命令适用于默认 stdio 配置，使用自定义环境变量或不同宿主的用户可只准备运行目录，按上面的步骤手动接入。
