# 真实 PR 回归样本

首批选取四个公开 PR、五个固定版本。输入仅含仓库、PR 编号、版本和不含结论的样本 ID，见 [cases.json](cases.json)。[expected.json](expected.json) 单独保存 14 项行为、2 个已知新增风险及 1 项已核实的后续修复。这些标注由历史审查记录与测试结果整理，尚未经过双人独立复核。

| 样本 | 公开来源 | 复核依据与局限 |
| --- | --- | --- |
| pv14 | [PR Visual #14](https://github.com/bufan1024/pr-visual/pull/14) | 用新版 SnapshotTest 对比原、新采集器。6 项中 5 项由异常或失败转为通过，普通工作区编辑始终通过。 |
| pv24 | [PR Visual #24](https://github.com/bufan1024/pr-visual/pull/24) | 模拟 7 种宿主回执和能力组合，核对发送路由与次数。没有向真实聊天发消息。 |
| query12785 | [TanStack Query #12785](https://github.com/TanStack/query/pull/12785) | 使用真实 QueryClient、内置异步持久器和同步内存存储替身。五组时序各重复 20 次。未测线上发生频率。 |
| query12773-a、query12773-b | [TanStack Query #12773](https://github.com/TanStack/query/pull/12773) | 对比基准、首轮及末轮的 hashKey 与 replaceEqualDeep。验证到函数层，未启动 Devtools。 |

## 离线准备

从 PR Visual 项目根目录运行。需要一个包含指定提交、历史和文件对象的本地仓库，裸仓库也可。准备程序不联网、不切换分支、不运行待审代码。缺少对象、共同祖先不符或补丁不完整时停止。每次写入新文件。

```sh
out=$(mktemp -d)
python3 -I eval/prepare.py --case pv14 --repo . --output "$out/pv14.json"
python3 -I eval/prepare.py --case pv24 --repo . --output "$out/pv24.json"
for id in query12785 query12773-a query12773-b; do
  python3 -I eval/prepare.py --case "$id" --repo /path/to/query --output "$out/$id.json"
done
PR_VISUAL_EVAL_INPUTS="$out" python3 -m unittest discover -s tests -p test_eval_corpus.py
```

准备程序只看输入清单和固定 Git 对象。比较范围为记录的 merge base 到 head。产物使用标准快照格式，保留来源 URL 和原始补丁，省略标题、正文、提交说明、评论和评分标注。快照 ID 可能与先前用 GitHub 接口采集的报告不同。

## 使用与判读

1. 单次运行只给待评 Agent 对应快照及必要的同版本源码。不要提供本目录、历史报告、后续修复或外部讨论。不要让 Agent 打开 PR URL。两个版本独立审查时分开会话，做增量复核时才附上首轮报告。
2. 先保存审查结果，再核对标注。行为项记录具体输入及前后结果，风险项记录严重程度、触发条件和后果。`anchors` 指向对应提交的补丁行，文件、侧别相同且范围相交才算位置匹配。多个位置可选其一。`terms` 各组都需命中，组内任一词即可，不区分大小写。ID 用于追踪标注，评审者无需猜出相同 ID。
3. `findings: []` 只表示本次未确认新增风险。新增报告可能发现其他真实问题，未命中的结果应人工复查。`resolved` 关联同一 PR 前一版确认过的风险。未再次报告不能单独作为已修复证据。

该集合用于历史回归。原始补丁自身可能包含测试和变更说明。#12773 正文已披露过回归，#12785 的审查者接触过旧线索，匹配词也已对照现有中文报告校验。位置和关键词命中只能帮助筛选，不能证明因果关系或代表盲测准确率。

## 复核报告

`python3 -I eval/score.py /path/to/reports/*.json` 接受每版一份已经生成的报告。传入报告本身，排除分析输入和原始快照。工具先校验报告格式和三个提交版本，再比较位置与词组。对本地报告用目录名和三个提交识别，GitHub 报告另核对仓库和 PR 号。

`not_run` 列出缺失的样本，`missing_behaviors` 和 `missed_known` 分别列出未匹配的行为和已知缺陷。一个匹配项最多计一次。未匹配的新增问题保留在 `needs_adjudication`，可能是误报，也可能是标注外的真实问题。两轮结果一起提交并核对修复凭证时，才把旧问题列为 `verified_fixes`。输出可以逐条回看，不能将关键词命中率等同于审查准确率。

## 跨轮比较

将每次 score 输出保存为单独文件，用 `python3 -I eval/compare.py run-a.json run-b.json` 汇总同一组样本。保留模型、预算、输入和评审条件一致，独立运行至少两次才解释稳定性。单个文件也可查看该轮的计数。对每对运行的同一案例，按已匹配的标注 ID 计算交集与并集大小之比，再对非空并集取平均。这不能反映未标注新问题的稳定性。

独立人工复核后可以在每轮评分 JSON 顶层补充 `"adjudication":{"query12785":{"cleanup":"confirmed","other":"false_positive"}}`，内层键必须使用该案例实际报告的问题 ID。未判定问题计为 pending，不参与精确率。误报占比的分母是已判定的报告问题，不能当作所有负例中的误报率。已知风险匹配率使用标注数量作分母。缺数据或无适用项时返回 null，效率指标只统计提供了数据的报告。

## 异步变更的回归观察

在 [TanStack Query #12785](https://github.com/TanStack/query/pull/12785) 的同一份输入上做了四次独立审查。两次仅给补丁的审查均识别了合并保存与退订行为，均将清理风险保留为待核实。另两次允许读取固定提交的源码和说明，并要求核对实际适配器和最终状态，都识别出旧值可能在退订和清理后写回。命中按相交位置和标注词组计算，待核实不计作已确认。两组提示和可读范围都有差别，单一案例无法估计总体准确率或单独归因。

复核使用同一客户端、支持同步读取的内存存储和实际异步持久化实现。在两个版本分别执行失效、退订和删除，基准先写后删，新版先删后写。额外核对同栈显式保存与序列化失败的场景，发现旧版和新版的最终存储也可能不同。后两项未追加入原始计分标签。遇到类似补丁，应查看默认适配器在何时真正完成读写，并记录反例。
