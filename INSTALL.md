# 安装与升级 PR Visual

[返回首页](README.md) · [免安装体验](README.md#免安装体验) · [MCP 配置](mcp/README.md)

**Skill 负责指导当前 Agent 审查代码并生成报告。** 可选的本地 MCP 服务让客户端按 ID 打开报告。使用独立 HTML 就能看流程、查 Diff 和准备追问，支持地址栏深链、键盘快捷键与打印。

## 给安装者和 AI Agent

1. **先识别客户端和已有安装。** 只想看示例时，直接走[免安装体验](README.md#免安装体验)。安装时使用独立的工具目录，避免把插件文件放进待审项目。
2. **按需求选择安装方式。** 首次使用 Codex，默认[只装插件](#仅安装-codex-插件)。需要按 ID 打开报告或在支持 MCP Apps 的客户端里选中节点追问时，[一起安装插件和 MCP](#一起安装-codex-插件和-mcp)。其他客户端走[其他 Agent](#其他-agent)。
3. **已有安装按原方式[升级](#升级)。** 同一个版本号可能对应不同提交。若来源提交和缓存内容已匹配目标，直接验证即可。保留自定义启动参数、环境设置和报告目录。遇到同名但来源不明的插件或服务，不要覆盖。
4. **[验证安装](#验证安装)后交代结果。** 告诉用户安装位置、启用的功能、示例验证结果，以及新会话里的第一条审查指令。区分本地渲染成功、MCP 能读取报告和客户端实际显示报告。不要输出凭证或环境变量值。

| 使用方式 | 需要什么 |
| --- | --- |
| Codex 插件 | Git、Python 3.10+，支持 `codex plugin` 的 Codex CLI |
| Codex 插件 + MCP | 上述工具，另需 Node.js 22.16+、npm、tar 和 `codex mcp` |
| 其他支持 Agent Skills 的客户端 | Git、Python 3.10+，以及客户端自己的 Skill 加载方式 |
| 读取 GitHub PR | 额外需要已登录的 GitHub CLI，账号须有目标仓库读取权限 |

本文命令适用于 macOS / Linux 的 shell。安装前可用 `git --version`、`python3 --version`、`codex plugin --help` 检查环境。完整安装还要检查 `node --version`、`npm --version`、`tar --version` 和 `codex mcp --help`。审查本地改动无需登录 GitHub。

### 检查已有 Codex 配置

在克隆仓库或更改配置前，先检查插件来源、启用状态和同名 MCP 服务，避免漏掉以前安装的完整版本。

```sh
codex plugin marketplace list
codex plugin list --marketplace pr-visual-local
codex mcp get pr-visual
```

首次安装时，后两条可能提示找不到对应的来源或服务。已有 `pr-visual-local` 时核对其目录，已有 `pr-visual` 服务时记下启动路径和 `--reports-dir`。如果当前 CLI 不支持某个子命令，先确认所选安装方式是否需要它。

## 准备源码

在可信的工具目录里执行。已有本项目的检出目录时直接进入该目录。下文命令都从 **PR Visual 源码仓库根目录** 运行。插件缓存和 `~/.pr-visual/runtime` 下的目录仅用于运行。

```sh
git clone https://github.com/bufan1024/pr-visual.git
cd pr-visual
```

## 选择一种安装方式

### 仅安装 Codex 插件

```sh
codex plugin marketplace add .
codex plugin add pr-visual@pr-visual-local --json
```

第一条把当前目录注册为本地插件来源。已指向此目录时可跳过这条命令。请保留该目录，后续升级还会用到它。第二条返回的 `installedPath` 是实际插件缓存目录，记下它用于[验证](#验证安装)。`codex plugin list` 的 `SOURCE` 列显示的是来源目录。

### 一起安装 Codex 插件和 MCP

适用于新安装或使用默认 stdio 设置的 PR Visual。脚本会注册或切换 `pr-visual-local` 来源和 `pr-visual` 服务。若已有自定义启动参数、环境变量或同名的其他服务，请先看下方的手动接入步骤。

```sh
python3 scripts/install-local.py
```

脚本从当前 Git 提交打包到 `~/.pr-visual/runtime/<版本>-<短提交号>`。首次准备该版本时会安装 MCP 依赖并运行测试，再安装插件、校验缓存、注册服务。默认报告目录为 `~/.pr-visual/reports`。需要保留其他专用目录时，在命令后加 `--reports-dir /absolute/path/to/reports`。

**只把允许当前客户端读取的报告放进专用目录。** 能调用该服务的会话可以按 ID 读取完整报告。不要把源码目录、主目录或下载目录用作报告目录。

#### 手动接入已有客户端

下面的命令从当前 Git 提交准备运行目录并检查 MCP 依赖，不改 Codex 配置。它与完整安装一样，只打包已提交的内容。

```sh
python3 scripts/install-local.py --prepare-only
```

取输出最后一行作为运行目录。参考 [MCP 接入说明](mcp/README.md)，将服务入口指向该目录下的 `mcp/server.mjs`，保留原来的报告目录和自定义参数。服务已存在时只更新必要的路径。更换入口后重启对应服务。

如果只装了 Skill，想直接从可信源码目录运行 MCP，且 **尚未注册同名服务**，可以单独执行下面这组命令。

```sh
npm --prefix mcp ci --ignore-scripts
npm --prefix mcp test
mkdir -p -m 700 "$HOME/.pr-visual/reports"
codex mcp add pr-visual -- node "$PWD/mcp/server.mjs" \
  --reports-dir "$HOME/.pr-visual/reports"
```

### 其他 Agent

支持 Agent Skills 的客户端可以按其文档加载整个 [skills/pr-review](skills/pr-review) 目录，保留脚本、资源和参考文件。用客户端提供的方式选择该 Skill。需要 MCP 时按[手动接入说明](mcp/README.md)配置，内嵌展示与消息直发取决于客户端能力。

## 验证安装

**1. 验证插件。** 使用 Codex 时在终端运行下面的命令。确认 `pr-visual@pr-visual-local` 已安装且启用，版本与所选来源的 [plugin.json](plugin.json) 一致。

```sh
codex plugin list --marketplace pr-visual-local
```

**2. 用已安装的脚本验证报告。** 在 PR Visual 源码根目录执行。把 `installed` 换成上面记下的 `installedPath`。完整安装会校验插件缓存，也可以使用脚本最后打印的运行目录。其他客户端请把命令中的脚本路径改为已加载的 Skill 下的 `scripts/review.py`。

```sh
installed="/path/to/installed/plugin"
out=$(mktemp -d)
python3 -I "$installed/skills/pr-review/scripts/review.py" render \
  --input examples/refund.json --output "$out/refund.html"
```

打开生成的 HTML，应看到「退款通知去重与额度回收」，重试场景关联 P1 和 `billing/refund.go:19`。这一步只验证本地渲染。新开会话后还要确认能选择 PR Visual 的 `$pr-review`。

**3. 验证 MCP（可选）。** 用 `codex mcp get pr-visual` 核对服务已启用、启动路径和 `--reports-dir`。安装脚本不会自动放入示例。下面的命令为退款示例创建一个新 ID，使用自定义目录时先替换第一行。

```sh
reports="$HOME/.pr-visual/reports"
sample=$(mktemp "$reports/refund-XXXXXXXX") &&
  cp examples/refund.json "$sample" &&
  mv -n "$sample" "$sample.json" &&
  printf '用 PR Visual 打开 %s 审查报告。\n' "$(basename "$sample")"
```

把打印的指令发到新会话，确认 `show_review` 返回对应 ID 和退款报告。若客户端只显示摘要，仍可打开离线 HTML。每个报告文件须为普通 JSON，文件名和 16 MiB 限制见 [MCP 说明](mcp/README.md)。

回到待审仓库，在新会话输入「用 $pr-review 审查当前工作区，展示报告并保留离线 HTML」。更多例子见[开始审查](README.md#开始审查)。

要用 MCP 再次打开自己的报告，可以说「用 PR Visual 打开报告 `pr42`」。这里的 `pr42` 是专用目录下 `pr42.json` 的文件名去掉扩展名。请使用实际生成的 ID。如果报告太大，或客户端不支持内嵌视图，用浏览器打开同一轮的 HTML。

## 升级

先核对 `git remote -v`、`git status --short --branch` 和当前提交。在跟踪官方默认分支的干净源码目录中可用 `git pull --ff-only` 更新。遇到本地改动或分支分叉时请保留原目录，避免覆盖未提交的工作。

- **只安装了插件**时，确认来源仍指向该源码目录，再执行 `codex plugin add pr-visual@pr-visual-local --json`。
- **插件和 MCP** 一起安装时，重新运行 `python3 scripts/install-local.py`，继续传入已有的自定义 `--reports-dir`。脚本只打包已提交的文件，复用已有的同版本同提交运行目录时不会重装或测试依赖。旧运行目录和报告会保留。
- **手动配置**的用户按原安装方式更新 Skill 或服务入口，保留已有参数和环境设置。

新开会话，重复[安装验证](#验证安装)。如果版本号相同，仍应核对来源提交和运行目录。
