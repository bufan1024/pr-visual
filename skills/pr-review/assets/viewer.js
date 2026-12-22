// PR Visual. Treat all report data, including model output and filenames, as inert text.
(() => {
  "use strict";
  const names = new Map(Object.entries({
    added: "新增", deleted: "删除", modified: "修改", renamed: "重命名",
    binary: "二进制", mode: "权限", untracked: "未跟踪",
    introduced: "本次引入", existing: "历史问题", uncertain: "待核实", dismissed: "已排除",
    static: "静态分析", reproduced: "已复现", ci: "CI 证据", unverified: "未验证"
  }));
  const label = key => names.get(key) || key;
  const list = items => Array.isArray(items) ? items : [];
  const sum = (files, key) => files.reduce((n, file) => n + (file[key] || 0), 0);
  const short = hash => hash ? hash.slice(0, 9) : "—";
  function el(tag, cls, ...content) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    for (const child of content.flat()) {
      if (child == null || child === false) continue;
      node.append(child instanceof Node ? child : String(child));
    }
    return node;
  }
  const box = (cls, ...content) => el("div", cls, ...content);
  const span = (cls, ...content) => el("span", cls, ...content);
  const heading = (name, count) => el("h2", "", name, count != null && span("count", count));
  const empty = text => box("empty", text);
  function button(name, click, cls = "btn", title) {
    const control = el("button", cls, name);
    control.type = "button";
    control.onclick = click;
    if (title) {
      control.title = title;
      control.setAttribute("aria-label", title);
    }
    return control;
  }
  function choice(name, active, click, cls) {
    const node = button(name, click, cls);
    node.setAttribute("aria-pressed", String(active));
    return node;
  }
  function select(name, options, value, onChange) {
    const menu = el("select", "");
    menu.setAttribute("aria-label", name);
    for (const [key, title] of options) menu.add(new Option(title, key));
    menu.value = value;
    menu.onchange = () => onChange(menu.value);
    return menu;
  }
  function external(url, title, cls = "btn") {
    if (!url || !/^https:\/\//i.test(url)) return null;
    const link = el("a", cls, title, " ↗");
    link.href = url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    return link;
  }
  // PR and issue bodies are untrusted. Build only known elements from Markdown
  // tokens. Never insert author HTML or fetch images from a report.
  function markdown(source) {
    function render(token) {
      const children = token.tokens?.map(render);
      switch (token.type) {
        case "space": case "def": return null;
        case "heading": return el("h" + token.depth, "", children);
        case "paragraph": return el("p", "", children);
        case "strong": case "em": case "del": case "blockquote": case "br": case "hr":
          return el(token.type, "", children);
        case "codespan": {
          // Prefer path and identifier boundaries over splitting a long word on narrow screens.
          if (token.text.length < 28) return el("code", "", token.text);
          const code = el("code", "");
          for (const part of token.text.split(/(?<=[/_])|(?<=[a-z0-9])(?=[A-Z])/)) {
            if (code.hasChildNodes()) code.append(el("wbr"));
            code.append(part);
          }
          return code;
        }
        case "code": return el("pre", "", el("code", "", token.text));
        case "text": return children ? span("", children) : token.text;
        case "link": return external(token.href, children, "") || span("", children);
        case "image": return token.text || "图片";
        case "list": {
          const items = el(token.ordered ? "ol" : "ul", "", token.items.map(item =>
            el("li", item.task ? "task" : "", item.tokens.map(render))));
          if (token.ordered) items.start = token.start;
          return items;
        }
        case "checkbox": {
          const check = el("input", "");
          check.type = "checkbox";
          check.disabled = true;
          check.checked = token.checked;
          return check;
        }
        case "table": {
          const row = cells => el("tr", "", cells.map(cell =>
            el(cell.header ? "th" : "td", "", cell.tokens.map(render))));
          return box("md-table", el("table", "", el("thead", "", row(token.header)),
            el("tbody", "", token.rows.map(row))));
        }
        default: return token.text ?? token.raw;
      }
    }
    try {
      return box("markdown", window.marked.lexer(source, { gfm:true, breaks:true }).map(render));
    } catch {
      return el("p", "secondary", source);
    }
  }
  const counts = files => span("counts", span("green", "+" + sum(files, "additions")),
    span("red", "−" + sum(files, "deletions")));
  let unmount;
  window.renderReview = (data, reportId) => {
    unmount?.();
    const root = document.getElementById("app");
    const { revision = {}, coverage = {} } = data;
    const files = list(data.files);
    const modules = list(data.modules);
    const findings = list(data.findings).slice().sort((a,b) => a.severity.localeCompare(b.severity));
    const changes = list(data.changes);
    const skipped = new Map(list(coverage.skipped).map(x => [x.file, x.reason]));
    const reviewed = new Set(list(coverage.reviewed));
    const checks = new Map(list(coverage.checks).map(c => [c.id, c]));
    const needsCheck = item => ["ci", "reproduced"].includes(item.verification) && !checks.has(item.check_id);
    const verification = item => needsCheck(item) ? "报告声明 · 缺少凭据" : label(item.verification);
    function checkDetail(item) {
      const check = checks.get(item.check_id);
      if (!check) return needsCheck(item) && box("notice",
        "原报告标记为“" + label(item.verification) + "”，未附对应版本的验证记录。");
      return box("check", box("row", span("eyebrow", check.test ? "测试" : "CI 运行"),
        span("path", check.test || check.run_id), span("secondary mono", short(check.revision))),
        el("p", "", check.result));
    }
    const paths = new Map(files.map(f => [f.path, f]));
    const countsFor = m => list(m.files).map(path => paths.get(path)).filter(Boolean);
    const tabs = new Map([
      ["overview", ["概览", overview]],
      ["scenarios", ["场景对比", scenarioView]],
      ["graph", ["业务流程", graphView]],
      ["findings", ["审查问题", findingsView]],
      ["diff", ["代码 Diff", diffView]],
      ["impact", ["影响范围", impactView]],
      ["notes", ["本地笔记", notesView]]
    ]);
    if (data.incremental) tabs.set("updates", ["增量复核", updatesView]);
    let tab = "overview";
    let group;
    let cleanup;
    let afterDraw;
    let dark = matchMedia("(prefers-color-scheme: dark)").matches;
    unmount = () => cleanup?.();

    // Slice before constructing DOM nodes. Keep page positions across evidence
    // round trips, but reset them when changing the module scope.
    const pages = new Map();
    function paged(name, items, render, selected, compact = false) {
      const size = 60;
      if (items.length <= size) return render(items);
      const count = Math.ceil(items.length / size);
      const ranges = Array.from({length:count}, (_, i) =>
        [String(i), (i * size + 1) + "–" + Math.min(items.length, (i + 1) * size) + " / " + items.length]);
      const current = items.indexOf(selected);
      const start = current >= 0 ? Math.floor(current / size) : Math.min(pages.get(name) || 0, count - 1);
      const body = box("batch");
      const menu = select(name + "范围", ranges, String(start), value => show(Number(value)));
      const previous = button("上一页", () => show(Number(menu.value) - 1), "btn", name + "上一页");
      const next = button("下一页", () => show(Number(menu.value) + 1), "btn", name + "下一页");
      const controls = compact ? menu : box("row pager", previous, menu, next);
      const panel = box(compact ? "row" : "paged", controls, body);
      function show(page) {
        pages.set(name, page);
        menu.value = String(page);
        previous.disabled = !page;
        next.disabled = page + 1 === count;
        const children = render(items.slice(page * size, (page + 1) * size));
        body.replaceChildren(...[children].flat());
        if (body.isConnected && !compact) {
          if (document.activeElement === document.body) menu.focus({ preventScroll:true });
          if (panel.getBoundingClientRect().top < controls.getBoundingClientRect().top) {
            panel.scrollIntoView({block:"start"});
          }
        }
      }
      show(start);
      panel.reveal = item => {
        const i = items.indexOf(item);
        if (i >= 0 && Math.floor(i / size) !== Number(menu.value)) show(Math.floor(i / size));
      };
      return panel;
    }
    function groupedSelect(name, options, value, change) {
      const fixed = options[0]?.[0] === "" ? [options[0]] : [];
      const items = options.slice(fixed.length);
      const selected = items.find(([id]) => id === value);
      return paged(name, items, part => {
        const keep = selected && !part.includes(selected) ? [selected] : [];
        return select(name, [...fixed, ...keep, ...part], value, change);
      }, selected, true);
    }
    function subset(items, field) {
      if (!group) return items;
      const ids = new Set(changes.filter(c => c.module === group.id).map(c => c.id));
      return items.filter(x => [x[field]].flat().some(id => ids.has(id)));
    }
    const risks = () => subset(findings, "change");
    const active = () => risks().filter(f => f.origin !== "dismissed");
    const shownFiles = () => group ? countsFor(group) : files;
    function go(next = tab) {
      if (next !== "diff") returnPoint = null;
      tab = next;
      draw();
      root.scrollTop = 0;
      window.scrollTo(0, 0);
    }
    function changeModule(id) {
      pages.clear();
      inspectors.clear();
      group = modules.find(item => item.id === id);
      returnPoint = null;
      share({ moduleId:group?.id });
      impactChange = "";
      impactSide = "";
      impactDepth = "direct";
      selectedScenario = null;
      currentNode = null;
      selectedRisk = null;
      selectedPath = null;
      anchor = null;
      go();
    }
    function draw() {
      cleanup?.();
      cleanup = null;
      const frame = el("main", "");
      root.dataset.theme = dark ? "dark" : "light";
      const bar = box("top row",
        box("wordmark", span("mark"), "PR Visual"),
        span("repo mono", revision.repo),
        span("spacer"),
        external(data.source_url, "原始 PR"),
        button(dark ? "☀" : "☾", () => { dark = !dark; draw(); }, "btn theme", "切换明暗主题"));
      const title = box("title",
        el("h1", "", data.title || "代码审查"),
        box("row meta", span("mono", short(revision.merge_base || revision.base) + " → " +
          (revision.worktree ? "工作区" : short(revision.head))),
          span("", files.length + " 个文件"), counts(files), progressText()));
      const nav = el("nav", "row", [...tabs].map(([id, [name]]) =>
        choice(name, tab === id, () => go(id), "tab")));
      nav.setAttribute("aria-label", "审查视图");
      const filter = modules.length && tab !== "updates" ? groupedSelect("业务模块",
        [["", "全部模块"], ...modules.map(m => [m.id, m.title])], group?.id || "", changeModule) : null;
      root.replaceChildren(bar, box("page", title, box("nav", nav, filter), frame));
      frame.append(tabs.get(tab)[1]());
      afterDraw?.();
      afterDraw = null;
    }

    function moduleList() {
      return box("panel", heading("业务模块", modules.length),
        paged("模块清单", modules, part => part.map(m => choice([
          box("row", el("strong", "", m.title), span("spacer"), counts(countsFor(m))),
          box("secondary", m.summary),
          span("file-count", list(m.files).length + " 个文件")
        ], group === m, () => changeModule(group === m ? "" : m.id), "module")), group));
    }
    function coverageDetail(batch, cases) {
      const reviewedText = batch.filter(f => reviewed.has(f.path) && (f.additions || f.deletions));
      const anchored = new Set(changes.flatMap(c => c.anchors.map(a => a.file)));
      const scoped = changes.filter(c => !group || c.module === group.id);
      const linked = new Set(cases.flatMap(s => s.changes));
      const metrics = span("metrics");
      const gaps = [];
      function metric(name, items, covered, reason, locate) {
        const missing = items.filter(item => !covered(item));
        const count = items.length ? (items.length - missing.length) + "/" + items.length : "—";
        metrics.append(span("measure", name, " ", el("strong", missing.length ? "amber" : "", count)));
        if (missing.length) gaps.push(box("file", el("strong", "", reason + " · " + missing.length),
          paged(name, missing, part => box("row", part.map(locate)))));
      }
      metric("文件已审", batch, f => reviewed.has(f.path), "未检查的文件",
        f => button(f.path + " · " + skipped.get(f.path), () => openFile(f.path), "link path"));
      metric("关联行为", reviewedText, f => anchored.has(f.path), "已审文本文件未关联行为",
        f => button(f.path, () => openFile(f.path), "link path"));
      metric("关联场景", scoped, c => linked.has(c.id), "行为变更没有场景",
        c => button(c.title, () => openFile(c.anchors[0].file, c.anchors[0]), "link"));
      metric("执行记录", cases, s => checks.has(s.check_id), "场景没有测试或 CI 记录",
        s => button(s.title + " · " + verification(s), () => showScenario(s), "link"));
      return el("details", "panel review-coverage", el("summary", "", "审查覆盖", metrics),
        box("file secondary", "四项分别按当前范围的文件、已审且有增删行的文件、行为变更、场景计数。"
          + "只统计报告列出的内容，同一场景计一次。静态分析不计入执行记录，— 表示没有适用项。"),
        gaps);
    }
    function fileRow(file) {
      const reason = skipped.get(file.path);
      const status = reason || !reviewed.has(file.path) ? "未覆盖" : "AI 已审";
      return box("file",
        box("row", readToggle(file.path), span("kind", label(file.status)), button(file.path, () => openFile(file.path), "path link"),
          span("spacer"), counts([file]), span(status === "未覆盖" ? "amber" : "secondary", status)),
        file.old_path && file.old_path !== file.path && box("secondary path", "原路径 " + file.old_path),
        reason && box("secondary", reason));
    }
    function intentPanel() {
      const context = data.pr_context, criteria = list(data.acceptance);
      if (!context && !criteria.length) return null;
      const statuses = { met:"已满足", partial:"部分满足", unmet:"未满足", unknown:"待核实" };
      const repo = "https://github.com/" + revision.repo;
      return el("details", "panel change", el("summary", "", context ? "PR 意图与验收" : "AI 验收判断",
        criteria.length > 0 && span("count", criteria.length)),
        box("prose actions",
          context && box("prose",
            el("strong", "", "作者描述 · 采集时"), el("p", "", data.original_title),
            context.body ? markdown(context.body) : el("p", "secondary", "没有可展示的 PR 正文。"),
            context.issues.length > 0 && box("prose", el("strong", "", "关联 Issue · 采集时"),
              context.issues.map(issue => box("",
                box("row", external(repo + "/issues/" + issue.number, "#" + issue.number),
                  issue.title || issue.unavailable), issue.body && markdown(issue.body)))),
            context.commits.length > 0 && el("details", "locations", el("summary", "", "提交摘要"),
              context.commits.map(c => box("row", external(repo + "/commit/" + c.sha, short(c.sha)), c.subject))),
            context.notes.map(note => box("secondary", note))),
          criteria.length > 0 && box("prose", el("strong", "", "AI 验收判断"),
            criteria.map(item => box("",
              box("row", span("kind", statuses[item.status]), el("strong", "", item.criterion)),
              el("p", "secondary", item.reason),
              box("row", item.scenarios.map(id => {
                const scenario = scenarios.find(s => s.id === id);
                return button(scenario.title + " ↗", () => showScenario(scenario), "link");
              })))))));
    }
    function usageSummary() {
      const usage = coverage.usage || {};
      const items = [
        ["审查用时", usage.review_seconds, " 秒"], ["输入", usage.input_tokens, " tokens"],
        ["输出", usage.output_tokens, " tokens"], ["记录费用", usage.cost_usd, " USD"],
        ["分析组装", data.build_seconds, " 秒"]
      ].filter(([,amount]) => amount != null);
      if (!items.length) return null;
      return el("details", "secondary", el("summary", "", "用量与耗时 · 整份报告"),
        box("row", items.map(([name,amount,unit]) => span("", name + " " + amount + unit))),
        "仅列已记录数据。分析组装时间包括校验和可选扫描，不含模型推理与页面渲染。");
    }
    function overview() {
      const batch = shownFiles();
      const checked = batch.filter(f => reviewed.has(f.path) && !skipped.has(f.path)).length;
      const count = origin => active().filter(f => f.origin === origin).length;
      const priority = active().filter(f => f.origin !== "existing");
      const fresh = count("introduced");
      const pending = count("uncertain");
      const past = count("existing");
      const meter = el("progress", "");
      meter.max = batch.length || 1;
      meter.value = checked;
      meter.setAttribute("aria-label", "AI 已检查文件");
      const stats = box("stats",
        box("", el("strong", fresh ? "red" : "", fresh), "本次引入"),
        box("", el("strong", pending ? "amber" : "", pending), "待核实"),
        box("", el("strong", "", past), "历史问题"),
        box("", el("strong", "", checked + "/" + batch.length), "AI 已检查文件", meter));
      const verdict = reviewVerdict(data);
      const cases = shownScenarios();
      const noChanges = !changes.some(c => !group || c.module === group.id);
      return box("stack",
        box("intro panel", box("story", span("eyebrow", group ? group.title : "审查摘要"),
          el("p", "", group ? group.summary : data.summary || "未提供摘要")), stats),
        box("row verdict " + verdict.state, span("secondary", "整份报告"),
          el("strong", "", verdict.label), span("secondary", verdict.reasons.join(" · "))),
        data.incremental && button("增量复核 · 新增 " + data.incremental.added.length +
          " · 状态变化 " + list(data.incremental.updated).length + " · 未再报告 " +
          data.incremental.absent.length + " →", () => go("updates"), "link"),
        checked < batch.length && box("notice", "有 " + (batch.length - checked) + " 个文件未覆盖，请查看文件清单。"),
        noChanges && checked > 0 && box("notice", "当前范围没有行为变更说明，文件检查进度不代表验证了所有行为。"),
        !group && intentPanel(),
        cases.length > 0 && scenarioTable(cases),
        !cases.length && nodes.length > 0 && graphPanel(null, true),
        priority.length > 0 && box("panel", heading("优先关注", priority.length),
          priority.slice(0, 3).map(f => riskLink(f)),
          priority.length > 3 && button("查看全部问题 →", () => { origin = severity = ""; go("findings"); }, "module link")),
        coverageDetail(batch, cases),
        box("coverage", span("eyebrow", "验证"), coverage.tests || "未提供测试结果"),
        coverage.peer && box("coverage", span("eyebrow", "独立复核"),
          span("kind", {completed:"已完成",partial:"部分完成",unavailable:"未执行"}[coverage.peer.status]),
          coverage.peer.summary),
        list(data.impact).length > 0 && button("查看调用分析 →", () => showImpact(""), "link"),
        usageSummary(),
        changeSummary(),
        box("columns", modules.length > 0 && moduleList(),
          box("panel wide", heading("文件清单", batch.length),
            batch.length ? paged("文件清单", batch, part => part.map(fileRow)) : empty("没有匹配的文件"))));
    }

    // Evidence and diff share a single file index from the renderer.
    const badge = risk => span("severity " + risk.severity, risk.severity);
    const where = a => a.file + ":" + a.line + (a.end_line ? "–" + a.end_line : "");
    let selectedRisk, selectedPath, anchor, returnPoint;
    let severity = "", origin = "", fileMode = "all";
    function openFile(path, focus = null, scope = null) {
      if (tab !== "diff") {
        const controls = [...root.querySelectorAll("main button")];
        returnPoint = { tab, group, scope, top:window.scrollY, inner:root.scrollTop,
          inspector:document.activeElement?.closest(".code-review")?.dataset.key,
          index:controls.indexOf(document.activeElement) };
      }
      if (!shownFiles().some(f => f.path === path)) group = null;
      selectedPath = path;
      anchor = focus;
      share({ file:path, focus });
      fileMode = "all";
      go("diff");
    }
    function returnFromFile() {
      const point = returnPoint;
      group = point.group;
      go(point.tab);
      const inspector = point.inspector && [...root.querySelectorAll(".code-review")]
        .find(panel => panel.dataset.key === point.inspector);
      const control = inspector?.querySelector(".preview-tools button") || root.querySelectorAll("main button")[point.index];
      for (let parent = control?.closest("details"); parent; parent = parent.parentElement?.closest("details")) {
        parent.open = true;
      }
      control?.focus({ preventScroll:true });
      root.scrollTop = point.inner;
      window.scrollTo(0, point.top);
      if (point.scope) share(point.scope);
    }
    function openRisk(f) {
      if (!risks().includes(f)) group = null;
      selectedRisk = f;
      share({ finding:f });
      severity = "";
      origin = ["existing","dismissed"].includes(f.origin) ? f.origin : "";
      go("findings");
      if (window.matchMedia("(max-width:760px)").matches) root.querySelector("article")?.scrollIntoView();
    }
    function riskLink(f) {
      const location = f.anchor && span("path", where(f.anchor).split("/").pop());
      if (location) location.title = where(f.anchor);
      return button([badge(f), el("strong", "", f.title),
        span("secondary", label(f.origin), location && " · ", location), span("link", "→")],
        () => openRisk(f), "tile risk-link");
    }
    function evidence(a) {
      if (!a) return null;
      const name = where(a) + (a.side === "old" ? " · 改前" : " · 改后");
      return paths.has(a.file) ? button(name, () => openFile(a.file, a), "link path") : span("path", name);
    }
    // Keep both line numbers from the same patch hunk. Counting rows as source
    // lines fails when insertions or deletions interrupt the selected range.
    function patchPreview(a, mode) {
      const rows = paths.get(a.file).rows;
      const start = rows.findIndex(r => r[a.side] === a.line);
      if (start < 0) return empty("当前补丁没有这个位置。");
      const last = a.end_line || a.line;
      let lo = start, hi = start;
      const inHunk = i => rows[i] && rows[i].kind !== "hunk";
      while (lo > start - 3 && inHunk(lo - 1)) lo--;
      while (rows[hi][a.side] !== last && hi < start + 79 && inHunk(hi + 1)) hi++;
      const clipped = rows[hi][a.side] !== last;
      const end = hi;
      while (hi < end + 3 && inHunk(hi + 1)) hi++;
      // Include the opposite side of a nearby replacement without pulling in
      // hundreds of unrelated lines from an all-new file.
      if (rows[start].kind === "add") {
        let first = start;
        while (first > start - 80 && rows[first-1]?.kind === "add") first--;
        if (rows[first-1]?.kind === "del") {
          while (first > start - 80 && rows[first-1]?.kind === "del") first--;
          lo = Math.min(lo, first);
        }
      }
      if (rows[end].kind === "del") {
        let stop = end;
        while (stop < end + 80 && rows[stop+1]?.kind === "del") stop++;
        if (rows[stop+1]?.kind === "add") {
          while (stop < end + 80 && rows[stop+1]?.kind === "add") stop++;
          hi = Math.max(hi, stop);
        }
      }
      const sample = rows.slice(lo, hi+1).filter(r => r.old != null || r.new != null);
      const old = mode !== "after" && sample.some(r => r.old != null);
      const next = mode !== "before" && sample.some(r => r.new != null);
      const code = box("snippet" + (old && next ? " paired" : ""));
      function cell(row, side) {
        if (!row) return box("blank");
        const number = row[side];
        const selected = side === a.side && number >= a.line && number <= last;
        const sign = row.kind === "add" ? "+" : row.kind === "del" ? "−" : "";
        return box("snippet-line " + row.kind + (selected ? " highlight" : ""),
          side === "new" && span("peer", row.old), span("ln", number),
          side === "old" && span("peer", row.new), span("sign", sign), el("code", "", row.text));
      }
      const before = (mode === "compare" && !next ? "删除片段" : "改前") + " · " + short(revision.merge_base);
      const after = (mode === "compare" && !old ? "新增片段" : "改后") + " · " +
        (revision.worktree ? "工作区" : short(revision.head));
      code.append(box("snippet-row snippet-head", old && span("", before), next && span("", after)));
      const pair = (left, right) => code.append(box("snippet-row",
        old && cell(left, "old"), next && cell(right, "new")));
      for (let i = 0; i < sample.length;) {
        if (sample[i].kind === "context") {
          pair(sample[i], sample[i]);
          i++;
          continue;
        }
        const left = [], right = [];
        while (i < sample.length && sample[i].kind !== "context") {
          const row = sample[i++];
          (row.old != null ? left : right).push(row);
        }
        for (let j = 0; j < Math.max(left.length, right.length); j++) pair(left[j], right[j]);
      }
      return box("inline-patch", code, clipped && box("secondary", "选区较长，剩余行见完整 Diff。"));
    }

    // The same inspector is used in a scenario, finding, node or change.
    // Remember the selected location across the round trip to the full diff.
    const inspectors = new Map();
    function codePanel(scope, linked, actions = []) {
      const { finding, scenario, node, change, mode = "compare" } = scope;
      const key = node ? ["node", node.id, mode, scenario?.id].join(":") :
        finding ? "finding:" + finding.id : scenario ? "scenario:" + scenario.id : "change:" + change.id;
      const focus = finding?.anchor || (!node && scenario && active().find(f => scenario.findings.includes(f.id))?.anchor);
      function locations(items) {
        const unique = new Map();
        for (const a of items) {
          if (!a || (mode === "before" && a.side !== "old") || (mode === "after" && a.side !== "new")) continue;
          const id = JSON.stringify([a.file, a.side, a.line, a.end_line]);
          if (!unique.has(id)) unique.set(id, a);
        }
        return [...unique.values()];
      }
      const anchors = locations([focus, ...linked.flatMap(c => list(c.anchors))]);
      const refs = locations(linked.flatMap(c => list(c.source_refs)));
      if (!anchors.length && !refs.length) return box("row secondary", !actions.length && "该版本没有代码定位。", actions);
      const state = inspectors.get(key) || { view:finding && anchors.length ? "patch" : "", patch:0, first:0, second:-1 };
      const content = box("preview-content");
      const bar = box("row preview-bar");
      const panel = box("code-review", bar, content);
      panel.dataset.key = key;
      function reveal() {
        // Opening a preview near the bottom of an embedded report should reveal it in place.
        const snippet = content.querySelector(".inline-patch .snippet");
        const target = snippet?.querySelector(".highlight");
        if (target) {
          const y = target.getBoundingClientRect().top - snippet.getBoundingClientRect().top;
          if (y > snippet.clientHeight - 40) snippet.scrollTop = y - 55;
        }
        panel.scrollIntoView({block:"nearest"});
      }
      const basename = path => path.split("/").pop();
      const names = new Map();
      for (const {file} of [...anchors, ...refs]) {
        const name = basename(file);
        names.set(name, names.has(name) && names.get(name) !== file ? null : file);
      }
      const pathLabel = a => (a.side === "old" ? "改前 " : "改后 ") +
        where({ ...a, file:names.get(basename(a.file)) ? basename(a.file) : a.file });
      function picker(name, items, index, change, exclude = -1) {
        const options = items.flatMap((a, i) => i === exclude ? [] : [[String(i), pathLabel(a)]]);
        if (exclude >= 0) options.unshift(["-1", "选择另一段临时对照…"]);
        const menu = select(name, options, String(index), value => {
          change(Number(value));
          render();
          content.querySelector('select[aria-label="' + name + '"]')?.focus({preventScroll:true});
          reveal();
        });
        // Scenarios can span several changes. Preserve their meaning in the menu
        // without repeating long titles next to every filename.
        if (linked.length > 1) {
          const owners = new Map();
          for (const c of linked) {
            for (const entry of list(items === refs ? c.source_refs : c.anchors)) owners.set(entry, c.title);
          }
          let group;
          for (const option of [...menu.options]) {
            const title = owners.get(items[Number(option.value)]);
            if (!title) continue;
            if (!group || group.label !== title) {
              group = el("optgroup");
              group.label = title;
              menu.append(group);
            }
            group.append(option);
          }
          menu.value = String(index);
        }
        if (items[index]) menu.title = where(items[index]);
        return menu;
      }
      function reference(ref) {
        const link = data.source_url && sourceLink({path:ref.file}, ref);
        // Only jump to an actual overlapping patch location on this revision.
        const match = anchors.findIndex(a => a.side === ref.side &&
          (a.side === "old" ? paths.get(a.file)?.old_path || a.file : a.file) === ref.file &&
          a.line <= (ref.end_line || ref.line) && ref.line <= (a.end_line || a.line));
        return box("reference",
          box("row secondary", span("mono", short(ref.revision)), span("spacer"),
            match >= 0 && button("查看对应改动", () => {
              state.patch = match;
              state.view = "patch";
              render();
              content.querySelector("select").focus({preventScroll:true});
              reveal();
            }, "link"), link),
          ref.lines ? box("snippet", ref.lines.map((text,i) => box("snippet-line",
            span("ln", ref.line + i), el("code", "", text)))) : box("secondary", ref.unavailable));
      }
      function render() {
        for (const control of bar.querySelectorAll(".preview-toggle")) {
          control.setAttribute("aria-expanded", String(state.view === control.dataset.view));
        }
        content.replaceChildren();
        if (state.view === "patch") {
          const a = anchors[state.patch];
          content.append(box("row preview-tools",
            picker("选择代码位置", anchors, state.patch, i => { state.patch = i; }),
            button("完整 Diff →", () => openFile(a.file, a, scope), "link path")),
            patchPreview(a, mode));
        } else if (state.view === "refs") {
          const first = picker("参考源码位置", refs, state.first, i => {
            if (i === state.second) state.second = state.first;
            state.first = i;
          });
          const second = refs.length > 1 && picker("选择对照片段", refs, state.second,
            i => { state.second = i; }, state.first);
          content.append(box("reference-grid", first, second));
          if (state.second >= 0) content.append(box("secondary reference-note", "两段源码独立摘录，未按差异对齐。"));
          content.append(box("reference-grid", reference(refs[state.first]),
            state.second >= 0 && reference(refs[state.second])));
        }
      }
      function toggle(view, title, count) {
        if (!count) return;
        const control = button([title, span("count", count)], () => {
          state.view = state.view === view ? "" : view;
          inspectors.set(key, state);
          render();
          if (state.view) reveal();
        }, "preview-toggle");
        control.dataset.view = view;
        bar.append(control);
      }
      toggle("patch", mode === "compare" ? "代码对比" : mode === "before" ? "改前代码" : "改后代码", anchors.length);
      toggle("refs", "参考源码", refs.length);
      if (actions.length) bar.append(span("spacer"), ...actions);
      panel.onkeydown = event => {
        if (event.key !== "Escape" || !state.view || event.target.tagName === "SELECT") return;
        const control = bar.querySelector('[aria-expanded=true]');
        control.click();
        control.focus({preventScroll:true});
        event.preventDefault();
      };
      if (finding) inspectors.set(key, state);
      render();
      return panel;
    }
    function riskDetail(f) {
      const change = changes.find(c => c.id === f.change);
      const comparison = f.comparison;
      const extra = list(f.evidence).filter(text => !comparison || !Object.values(comparison).includes(text));
      return el("article", "panel pad prose",
        box("row", badge(f), span("kind", label(f.origin)), span("kind", verification(f))),
        el("h3", "", f.title), el("p", "", f.summary),
        checkDetail(f),
        change && box("behavior", box("", span("eyebrow", "改动前"), el("p", "", change.before)),
          box("", span("eyebrow", "改动后"), el("p", "", change.after))),
        codePanel({ finding:f }, change ? [change] : []),
        comparison && box("prose", [["baseline","基准证据"], ["head","新版本证据"], ["countercheck","反例检查"]]
          .map(([key,title]) => box("", span("eyebrow", title), el("p", "", comparison[key])))),
        extra.length > 0 && box("", el("strong", "", "审查依据"),
          el("ul", "", extra.map(note => el("li", "", note)))),
        f.suggested_fix && box("tip", el("strong", "", "修复建议"), el("p", "", f.suggested_fix)),
        agentControls({ finding:f }));
    }
    function findingsView() {
      const batch = risks().filter(f => (!severity || f.severity === severity) &&
        (!origin ? !["existing","dismissed"].includes(f.origin) : f.origin === origin || origin === "*"));
      const current = batch.includes(selectedRisk) ? selectedRisk : batch[0];
      const filters = box("row",
        select("问题来源", [["","本次引入与待核实"], ["*", "所有记录"],
          ...["introduced","uncertain","existing","dismissed"].map(k => [k, label(k)])],
          origin, v => { origin = v; draw(); }),
        select("风险级别", [["","全部级别"], ...["P0","P1","P2","P3"].map(k => [k,k])],
          severity, v => { severity = v; draw(); }),
        span("secondary", "共 " + batch.length + " 条"));
      const menu = box("panel choice-list", paged("问题清单", batch, part => part.map(f =>
        choice([badge(f), " ", f.title], f === current, () => { selectedRisk = f; share({ finding:f }); draw(); }, "module")), current));
      return box("stack", filters, current ?
        box("columns", menu, box("wide", riskDetail(current))) :
        empty("当前筛选未列出问题。请结合文件覆盖和验证状态判断。"));
    }
    function sourceLink(file, a) {
      const repo = revision.repo;
      const old = a?.side === "old" || file.status === "deleted";
      if (revision.worktree && !old) return null;
      const ref = old ? revision.merge_base || revision.base : revision.head;
      const path = (old && file.old_path) || file.path;
      if (!/^[\w.-]+\/[\w.-]+$/.test(repo || "") || !/^[0-9a-f]{40,64}$/i.test(ref || "")) return null;
      const url = "https://github.com/" + repo + "/blob/" + ref + "/" +
        path.split("/").map(encodeURIComponent).join("/") + (a?.line ? "#L" + a.line : "") +
        (a?.end_line > a?.line ? "-L" + a.end_line : "");
      return external(url, old ? "改前源码" : "改后源码");
    }
    function diffView() {
      const batch = shownFiles();
      const file = batch.find(f => f.path === selectedPath) || batch[0];
      if (!file) return empty("没有匹配的文件");
      const saved = file.path === anchor?.file ? anchor : null;
      // A line number from one revision is not an anchor on the other side.
      const selectionFor = side => side === "all" || saved?.side === side ? saved : {side};
      const focus = selectionFor(fileMode);
      const menu = box("panel choice-list", heading("变更文件", batch.length),
        paged("变更文件", batch, part => part.map(f => choice([span("path", f.path), " ", counts([f])], file === f,
          () => openFile(f.path), "module")), file));
      const tools = box("row pad", returnPoint &&
        button("← 返回" + tabs.get(returnPoint.tab)[0], returnFromFile, "link"),
        el("strong", "path", file.path), counts([file]),
        span("spacer"), select("代码视图", [["all","统一 Diff"], ["old","仅改前"], ["new","仅改后"]],
          fileMode, value => {
            fileMode = value;
            share({ file:file.path, focus:selectionFor(value) });
            draw();
          }),
        sourceLink(file, focus),
        agentControls({ file:file.path, focus }));
      const body = diffRows(file, focus?.line ? focus : null);
      return box("columns", menu, box("panel wide", tools, noteEditor(file.path, false),
        skipped.has(file.path) && box("notice", skipped.get(file.path)),
        file.old_path && file.old_path !== file.path && box("notice path", "原路径 " + file.old_path),
        body));
    }
    function diffRows(file, focus, delta = false) {
      const rows = list(file.rows).filter(r => delta || !(fileMode === "old" && r.kind === "add" ||
        fileMode === "new" && r.kind === "del"));
      if (!rows.length) return empty(label(file.status) + " · 没有可显示的文本差异");
      const code = box("code");
      const byLine = new Map();
      for (const f of delta ? [] : findings) {
        const a = f.anchor;
        if (a?.file !== file.path || f.origin === "dismissed") continue;
        const key = a.side + a.line;
        if (!byLine.has(key)) byLine.set(key, []);
        byLine.get(key).push(f);
      }
      const related = row => [...(byLine.get("old" + row.old) || []), ...(byLine.get("new" + row.new) || [])];
      const marked = row => focus && row[focus.side] != null &&
        row[focus.side] >= focus.line && row[focus.side] <= (focus.end_line || focus.line);
      const visible = new Uint8Array(rows.length);
      rows.forEach((row, i) => {
        if (row.kind !== "context" || marked(row) || related(row).length) {
          visible.fill(1, Math.max(0, i-3), i+4);
        }
      });
      let target;
      function line(row) {
        const sign = row.kind === "add" ? "+" : row.kind === "del" ? "−" : " ";
        const node = box("line " + row.kind + (marked(row) ? " highlight" : ""),
          span("", row.old), span("", row.new), span("", sign), el("code", "", row.text));
        if (!target && marked(row)) target = node;
        return node;
      }
      // Reserve space only for fixed-height code runs. Fold and finding buttons
      // retain their actual height and place in keyboard navigation.
      const virtual = rows.length > 800;
      const blocks = new Map(), mounted = new Set();
      const firstMarked = focus ? rows.findIndex(marked) : -1;
      function paint(block) {
        if (mounted.has(block)) return;
        const [start, end] = blocks.get(block);
        const lines = document.createDocumentFragment();
        for (let i = start; i < end; i++) lines.append(line(rows[i]));
        block.append(lines);
        mounted.add(block);
      }
      function appendRange(parent, start, end) {
        if (!virtual) {
          for (let i = start; i < end; i++) parent.append(line(rows[i]));
          return;
        }
        for (let i = start; i < end; i += 80) {
          const stop = Math.min(i + 80, end);
          const block = box("diff-block");
          block.style.height = "calc(" + (stop-i) + " * var(--row-height))";
          blocks.set(block, [i, stop]);
          if (!i || (firstMarked >= i && firstMarked < stop)) paint(block);
          parent.append(block);
        }
      }
      function refresh() {
        if (!code.isConnected) return;
        // Overscan also covers a resize up to the CSS viewport height cap.
        const min = code.scrollTop - 400, max = code.scrollTop + 900 + 400;
        const children = code.children;
        let lo = 0, hi = children.length;
        while (lo < hi) {
          const mid = (lo + hi) >>> 1;
          const child = children[mid];
          if (child.offsetTop + child.offsetHeight < min) lo = mid + 1;
          else hi = mid;
        }
        const keep = new Set();
        for (let i = lo; i < children.length && children[i].offsetTop < max; i++) {
          if (blocks.has(children[i])) keep.add(children[i]);
        }
        for (const block of mounted) {
          if (keep.has(block) || block.contains(document.activeElement)) continue;
          block.replaceChildren();
          mounted.delete(block);
        }
        keep.forEach(paint);
      }
      let start = 0;
      for (let i = 0; i < rows.length;) {
        if (visible[i]) {
          const issues = related(rows[i++]);
          if (!issues.length) continue;
          appendRange(code, start, i);
          start = i;
          for (const f of issues) code.append(riskLink(f));
        } else {
          appendRange(code, start, i);
          const gap = i;
          while (i < rows.length && !visible[i]) i++;
          const end = i;
          start = i;
          const expand = button("展开 " + (end-gap) + " 行上下文", () => {
            const fragment = document.createDocumentFragment();
            appendRange(fragment, gap, end);
            if (virtual) paint(fragment.firstChild);
            const first = virtual ? fragment.firstChild.firstChild : fragment.firstChild;
            expand.replaceWith(fragment);
            first.tabIndex = -1;
            first.focus({preventScroll:true});
            if (virtual) refresh();
          }, "expand");
          code.append(expand);
        }
      }
      appendRange(code, start, rows.length);
      if (virtual) {
        code.classList.add("virtual");
        code.tabIndex = 0;
        code.setAttribute("role", "region");
        code.setAttribute("aria-label", "长代码差异，可用翻页键滚动");
        code.onscroll = refresh;
        if (!target || delta) requestAnimationFrame(refresh);
      }
      if (target && !delta) afterDraw = () => requestAnimationFrame(() => {
        target.tabIndex = -1;
        target.focus({preventScroll:true});
        target.scrollIntoView({block:"center"});
        if (virtual) refresh();
      });
      return code;
    }

    const scenarios = list(data.scenarios);
    const shownScenarios = () => subset(scenarios, "changes");
    let selectedScenario;
    function changeSummary() {
      const items = changes.filter(c => !group || c.module === group.id);
      if (!items.length) return null;
      return box("panel", heading("行为变更", items.length), paged("行为变更", items, part => part.map(c => {
        const links = scenarios.filter(s => list(s.changes).includes(c.id));
        const item = el("details", "change",
          el("summary", "", c.title),
          box("behavior", box("", span("eyebrow", "改动前"), el("p", "", c.before)),
            box("", span("eyebrow", "改动后"), el("p", "", c.after))),
          codePanel({ change:c }, [c]),
          box("row actions", agentControls({ change:c }),
            links.map(s => button(s.title + " ↗", () => showScenario(s), "link"))));
        item.open = items.length === 1;
        return item;
      })));
    }
    function showScenario(item) {
      if (!shownScenarios().includes(item)) group = null;
      currentNode = null;
      selectedScenario = item;
      if (version !== "parallel") version = "compare";
      share({ scenario:item });
      go("scenarios");
    }
    function dataFlow(s) {
      const labels = new Map(Object.entries({
        parameter:"参数", request:"请求", event:"事件", storage:"存储", state:"进程内状态", response:"响应",
        validate:"校验", normalize:"规范化", convert:"转换", mask:"脱敏", encode:"序列化", deduplicate:"去重",
        external:"外部调用", discard:"丢弃", cache:"缓存"
      }));
      function path(flow, key, side, title) {
        const step = flow[key];
        if (!step) return box("secondary", span("eyebrow", title), "　未提供此侧路径");
        const change = changes.find(c => c.id === flow.change);
        const anchor = change.anchors.find(a => a.side === side);
        const chain = [step.source, ...list(step.via), step.sink].map(op => labels.get(op)).join(" → ");
        return box("data-path", box("row", span("eyebrow", title), el("code", "path", step.field),
          span("spacer"), span("kind", step.inferred === false ? "源码核对" : "推断"),
          button("L" + anchor.line, () => openFile(anchor.file, anchor), "link path", title + " · " + where(anchor))),
          el("p", "", chain));
      }
      return box("data-flow", el("strong", "", "数据流"),
        s.data_flow.map(flow => box("behavior", path(flow, "before", "old", "改动前"),
          path(flow, "after", "new", "改动后"))));
    }
    function scenarioDetail(s, batch) {
      const linked = changes.filter(c => list(s.changes).includes(c.id));
      const related = active().filter(f => list(s.findings).includes(f.id));
      return box("panel pad prose",
        box("row", batch.length === 1 ? el("h3", "", s.title) :
          groupedSelect("切换场景", batch.map(item => [item.id, item.title]), s.id,
            id => showScenario(batch.find(item => item.id === id))),
          span("kind", verification(s)), span("spacer"),
          agentControls({ scenario:s })),
        box("", span("eyebrow", "输入与前提"), el("p", "", s.input)),
        box("behavior", box("", span("eyebrow", "改动前"), el("p", "", s.before)),
          box("", span("eyebrow", "改动后"), el("p", "", s.after))),
        checkDetail(s),
        list(s.data_flow).length > 0 && dataFlow(s),
        related.map(riskLink),
        codePanel({ scenario:s }, linked, [
          ...(nodes.length ? [button("查看流程", () => root.querySelector(".graph")?.scrollIntoView(), "link")] : []),
          button("全部场景", () => go("overview"), "link")
        ]));
    }
    function scenarioTable(batch) {
      const scoped = active();
      const table = part => el("table", "cases",
        el("thead", "", el("tr", "", ["场景", "改动前", "改动后", "验证", "关联问题"]
          .map(col => el("th", "", col)))),
        el("tbody", "", part.map(item => {
          const related = scoped.filter(f => list(item.findings).includes(f.id));
          return el("tr", "",
            el("td", "", button(item.title, () => showScenario(item), "link")),
            el("td", "", item.before), el("td", "", item.after),
            el("td", "", verification(item)),
            el("td", "", related.length ? related.map(f =>
              button(badge(f), () => openRisk(f), "inline", f.title)) : "—"));
        })));
      const title = heading("同一输入下的行为", batch.length);
      title.append(span("spacer"), span("secondary", "选择场景查看路径与证据"));
      return box("panel", title,
        paged("场景清单", batch, part => box("table-scroll", table(part))));
    }
    function timelineView(s) {
      const { before, after } = s.timeline;
      const actors = [...new Set([...before, ...after].flatMap(e => [e.from, e.to]))];
      const centers = new Map(actors.map((name, i) => [name, 100 * (i + .5) / actors.length]));
      function lane(events, title, side) {
        const labels = box("participants", actors.map(name => span("", name)));
        labels.setAttribute("aria-hidden", "true");
        const rows = events.map(event => {
          const from = centers.get(event.from), to = centers.get(event.to);
          const arrow = box("message" + (from > to ? " reverse" : from === to ? " local" : ""));
          arrow.setAttribute("aria-hidden", "true");
          arrow.style.left = Math.min(from, to) + "%";
          arrow.style.width = Math.abs(from - to) + "%";
          const change = changes.find(c => c.id === event.change);
          const anchor = change?.anchors.find(a => a.side === side);
          const observed = event.observed && checks.has(s.check_id);
          return el("li", "", arrow,
            span("participants-text", event.from === event.to ? event.from : event.from + " → " + event.to),
            box("row", span("", event.label),
              span(observed ? "eyebrow" : "secondary", observed ?
                (s.verification === "ci" ? "CI 记录" : "实测") : "静态推断"),
              anchor && button("L" + anchor.line, () => openFile(anchor.file, anchor), "path link",
                title + " · " + change.title + " · " + where(anchor))));
        });
        return el("section", "pad", el("h3", "", title),
          events.length ? [labels, el("ol", "", rows)] : empty("未提供该版本的事件。"));
      }
      const pair = box("sequences" + (actors.length > 4 ? " compact-list" : ""),
        lane(before, "改动前", "old"), lane(after, "改动后", "new"));
      pair.style.setProperty("--actors", String(actors.length));
      const title = heading("事件时序");
      title.append(span("secondary", "每侧按发生顺序排列，间距不表示耗时"));
      return box("panel timeline", title, pair);
    }
    function scenarioView() {
      const batch = shownScenarios();
      if (!batch.length) return empty("当前范围没有报告场景。");
      const s = batch.includes(selectedScenario) ? selectedScenario : batch[0];
      return box("stack", scenarioDetail(s, batch), s.timeline && timelineView(s),
        nodes.length > 0 && graphPanel(s, true));
    }

    // Adapted from Visual Review's Cytoscape + Dagre component map. Use internal IDs:
    // model-generated identifiers are never interpreted as graph selectors.
    const nodes = list(data.graph?.nodes);
    const edges = list(data.graph?.edges);
    const graphNames = new Map([["added","+ 新增"],["modified","~ 修改"],
      ["removed","− 删除"],["unchanged","关联"]]);
    let version = "compare", currentNode, selectedStep;
    let graphScope = "all", foldSteps = false;
    function graphView() {
      if (!nodes.length) return empty("本次审查没有提供流程图。");
      return graphPanel(shownScenarios().includes(selectedScenario) ? selectedScenario : null, false);
    }
    function nodeFindings(node, scenario) {
      return node.change ? findings.filter(f => f.change === node.change &&
        !["dismissed","existing"].includes(f.origin) && (!scenario || scenario.findings.includes(f.id))) : [];
    }
    // Align by the longest common sequence of node IDs. Indices preserve repeated
    // visits on a retry. Bound the table for very long paths from imported reports.
    function alignSteps(left, right) {
      const n = left.length, m = right.length, width = m + 1;
      const scores = n * m <= 250000 ? new Uint32Array((n + 1) * width) : null;
      if (scores) {
        for (let i = n - 1; i >= 0; i--) {
          for (let j = m - 1; j >= 0; j--) {
            const k = i * width + j;
            scores[k] = left[i] === right[j] ? 1 + scores[k + width + 1] :
              Math.max(scores[k + width], scores[k + 1]);
          }
        }
      }
      const rows = [];
      for (let i = 0, j = 0; i < n || j < m;) {
        const k = i * width + j;
        if (j === m) rows.push([i++, -1]);
        else if (i === n) rows.push([-1, j++]);
        else if (!scores || left[i] === right[j] || scores[k] === scores[k + width + 1]) rows.push([i++, j++]);
        else if (scores[k] === scores[k + width]) rows.push([i++, -1]);
        else rows.push([-1, j++]);
      }
      return { rows, byIndex:!scores };
    }
    function foldableSteps(batch, links, before, after) {
      const next = new Map(batch.map(n => [n.id, []]));
      const incoming = new Map(batch.map(n => [n.id, 0]));
      const keep = new Set([before[0], before.at(-1), after[0], after.at(-1)]);
      for (const edge of links) {
        next.get(edge.from).push(edge.to);
        incoming.set(edge.to, incoming.get(edge.to) + 1);
        if (edge.status !== "unchanged" || edge.inferred) {
          keep.add(edge.from);
          keep.add(edge.to);
        }
      }
      const linear = new Set(batch.filter(n => !n.change && n.status === "unchanged" &&
        !keep.has(n.id) && incoming.get(n.id) === 1 && next.get(n.id).length === 1).map(n => n.id));
      // Only fold nodes reached by the topological walk. Cycles are left intact.
      const queue = batch.filter(n => !incoming.get(n.id)).map(n => n.id);
      for (const id of queue) {
        for (const to of next.get(id)) {
          incoming.set(to, incoming.get(to) - 1);
          if (!incoming.get(to)) queue.push(to);
        }
      }
      return new Set(queue.filter(id => linear.has(id)));
    }
    function graphPanel(s, compact) {
      const parallel = version === "parallel";
      const modes = [["before","改动前"], ["after","改动后"], ["compare","差异对比"], ["parallel","并排对比"]];
      const show = item => parallel || version === "compare" || item.status !== (version === "before" ? "added" : "removed");
      const allNodes = nodes.filter(show);
      const allEdges = edges.filter(show);
      const before = version !== "after" ? list(s?.before_path) : [];
      const after = version !== "before" ? list(s?.after_path) : [];
      const route = new Set([...before, ...after]);
      let ambiguous = false;
      function pathEdges(order, choices, excluded) {
        const used = [];
        for (let i = 1; i < order.length; i++) {
          const key = choices?.[i - 1];
          const matches = allEdges.filter(e => e.from === order[i-1] && e.to === order[i] &&
            e.status !== excluded && (key == null || e.id === key));
          if (matches.length === 1) used[i] = matches[0];
          else ambiguous = true;
        }
        return used;
      }
      const oldLinks = pathEdges(before, s?.before_edges, "added");
      const newLinks = pathEdges(after, s?.after_edges, "removed");
      const oldEdges = new Set(oldLinks), newEdges = new Set(newLinks);
      const moduleChanges = new Set(changes.filter(c => group && c.module === group.id).map(c => c.id));
      const core = new Set(allNodes.filter(n => moduleChanges.has(n.change)).map(n => n.id));
      const nearby = new Set(core);
      for (const edge of allEdges) {
        if (core.has(edge.from)) nearby.add(edge.to);
        if (core.has(edge.to)) nearby.add(edge.from);
      }
      const focusRoute = !parallel && (compact || graphScope === "route") && route.size > 0;
      const focusModule = !parallel && !focusRoute && graphScope === "module" && core.size > 0;
      const scope = focusRoute ? route : focusModule ? nearby : null;
      const folded = parallel || focusModule || (compact && focusRoute) ? new Set() : foldableSteps(allNodes, allEdges, before, after);
      if (focusRoute) for (const id of folded) if (!route.has(id)) folded.delete(id);
      const visible = allNodes.filter(n => (!scope || scope.has(n.id)) && (!foldSteps || !folded.has(n.id)));
      const ids = new Map(visible.map((n, i) => [n.id, "n" + i]));
      // Never connect the two sides of a gap. Render only edges present in the source.
      const subEdges = allEdges.filter(e => ids.has(e.from) && ids.has(e.to) &&
        (!focusRoute || oldEdges.has(e) || newEdges.has(e)));
      const byId = new Map(visible.map(n => [n.id, n]));
      const nodeName = id => byId.get(id)?.label || id;
      const marked = n => focusModule ? core.has(n.id) :
        route.size ? route.has(n.id) : !core.size || core.has(n.id);
      const linked = n => n?.change && changes.find(c => c.id === n.change);
      const onPath = n => route.has(n.id) || (!s?.before_path?.length && !s?.after_path?.length &&
        n.change && s?.changes?.includes(n.change));
      const defects = n => !s || onPath(n) ? nodeFindings(n, s) : [];
      const picker = select("选择流程节点", visible.map(n => [n.id, n.label]), "", id => choose(id));
      const detail = box("node-detail");
      const canvas = box("canvas");
      canvas.setAttribute("role","img");
      canvas.setAttribute("aria-label","流程图，可用节点选择框查看代码及审查问题");
      const area = box("graph-area", canvas);
      const strip = box("row key", [...graphNames].map(([key,name]) => span("kind " + key, name)),
        span("secondary", "虚线为推断关系"));
      const toolbar = box("row pad",
        box("modes", modes.map(([id,name]) => choice(name, version === id, () => {
          if (id === "parallel" && !s) {
            const batch = shownScenarios();
            selectedScenario = batch.find(item => item.before_path?.length && item.after_path?.length) || batch[0];
          }
          version = id;
          draw();
        }, "mode"))),
        span("spacer"),
        compact ? button("展开流程 ↗", () => { selectedScenario = s; go("graph"); }) :
          groupedSelect("高亮场景", [["","全部路径"], ...shownScenarios().map(item => [item.id,item.title])],
            s?.id || "", id => {
              selectedScenario = scenarios.find(item => item.id === id);
              if (parallel && !selectedScenario) version = "compare";
              share({ scenario:selectedScenario });
              currentNode = null;
              draw();
            }));
      const readable = el("details", "change", el("summary","","连接明细"),
        subEdges.map(e => box("secondary", nodeName(e.from), " → ", nodeName(e.to),
          e.label && " · " + e.label, e.inferred && "（推断）")));
      if (!visible.length) return box("panel", toolbar, empty("此版本没有流程节点。"));
      let cy;
      function choose(id, center = true, user = true, mode = version) {
        const n = byId.get(id);
        if (!n) return;
        currentNode = n;
        picker.value = id;
        if (cy) {
          cy.nodes().unselect();
          const element = cy.getElementById(ids.get(id));
          element.select();
          if (center) cy.center(element);
        }
        const c = linked(n);
        const scope = { node:n, mode, change:c, scenario:onPath(n) ? s : undefined };
        const controls = agentControls(scope);
        const direct = canSend("ask");
        const chatHint = box("secondary chat-hint");
        chatHint.setAttribute("role", "status");
        if (!direct) {
          // Use the original arrays. Filters, layout and path order must not renumber a reference.
          const code = "N" + (nodes.indexOf(n) + 1) +
            (scope.scenario ? " S" + (scenarios.indexOf(scope.scenario) + 1) : "") +
            (mode === "compare" ? "" : mode === "before" ? " 改动前" : " 改动后");
          chatHint.append("在审查对话里直接问「", el("strong", "", code), " 什么时候会执行？」");
        }
        const related = defects(n);
        const relatedRows = related.map(f => button([badge(f), " ", f.title], () => openRisk(f), "risk-node"));
        detail.replaceChildren(
          box("row", span("kind " + n.status, graphNames.get(n.status)), span("spacer"), controls),
          ...(parallel ? [box("node-label", el("strong", "", n.label))] : []),
          chatHint,
          ...(s && !onPath(n) ? [box("secondary", "不在当前场景路径中，追问仅针对该节点。")] : []),
          c ? box("prose",
            el("strong", "", c.title),
            mode !== "after" && box("", span("eyebrow", "改动前"), el("p", "", c.before)),
            mode !== "before" && box("", span("eyebrow", "改动后"), el("p", "", c.after)),
            codePanel(scope, [c])) :
            box("secondary", "该节点仅提供流程上下文。"),
          ...(c && list(data.impact).some(a => a.change === n.change) ?
            [button("查看调用方 →", () => showImpact(n.change), "link")] : []),
          ...relatedRows);
        if (user) {
          share(scope).then(acknowledged => {
            if (!acknowledged || !chatHint.isConnected) return;
            scope.linked = true;
            chatHint.classList.add("linked");
            chatHint.textContent = "已关联当前对话，可直接问“这一步什么时候会执行？”";
            const hint = detail.querySelector(".follow-up .delivery");
            if (hint) hint.textContent = "已关联当前对话 · 可直接提问";
          });
          if (direct) promptAgent(scope, "ask", controls.firstElementChild, { focus:false });
        }
      }
      if (parallel) {
        if (!before.length && !after.length) return box("panel graph", toolbar,
          empty("没有可对齐的场景路径。请选择其他场景或切换到差异对比。"));
        const { rows, byIndex } = alignSteps(before, after);
        const both = before.length && after.length;
        // A modified node can still be visited by both paths in the same order.
        const pivot = both && !ambiguous ? rows.findIndex(([i,j]) => before[i] !== after[j] ||
          oldLinks[i] !== newLinks[j]) : -1;
        const [oldIndex,newIndex] = rows[Math.max(0,pivot)];
        const focus = selectedStep?.scenario === s ? selectedStep : newIndex >= 0 ?
          { mode:"after", index:newIndex } : { mode:"before", index:oldIndex };
        const caption = span("eyebrow");
        let active;
        function cell(mode, index, path, links) {
          if (index < 0) return el("td", "gap", "—");
          const id = path[index], edge = links[index];
          const direction = mode === "before" ? "改前" : "改后";
          const step = choice([span("mono", index + 1), el("strong", "", nodeName(id)),
            edge?.label && span("secondary", edge.label, edge.inferred && "（推断）")], false,
            () => pick(true), "step");
          const position = direction + "第 " + (index + 1) + " 步";
          step.setAttribute("aria-label", position + " · " + nodeName(id) + (edge?.label ? " · " + edge.label : ""));
          function pick(user) {
            active?.setAttribute("aria-pressed", "false");
            active = step;
            active.setAttribute("aria-pressed", "true");
            caption.textContent = position;
            selectedStep = { scenario:s, mode, index };
            choose(id, false, user, mode);
          }
          if (focus.mode === mode && focus.index === index) pick(false);
          return el("td", "", step);
        }
        const table = el("table", "parallel",
          el("thead", "", el("tr", "", el("th", "", before.length ? "改动前" : "改动前 · 未提供路径"),
            el("th", "", after.length ? "改动后" : "改动后 · 未提供路径"))),
          el("tbody", "", rows.map(([i,j], k) => el("tr", k === pivot ? "pivot" : "",
            cell("before", i, before, oldLinks), cell("after", j, after, newLinks)))));
        return box("panel graph", toolbar,
          box("row key", !both ? "缺少一侧路径，无法判断分歧。" : ambiguous ?
            "分支不明确，无法判断首处分歧。" : pivot >= 0 ?
            span("kind modified", "首处分歧 · 第 " + (pivot + 1) + " 行") : "两版步骤与路径一致",
            span("secondary", byIndex ? "路径较长，按序号排列。" : "选择步骤核对该版本的证据。")),
          box("graph-grid", box("paired-scroll", table), box("node-panel", caption, detail)));
      }
      // A highlighted path is a preference for the initial selection. An
      // explicitly selected node outside that path survives a Diff round trip.
      const initial = visible.includes(currentNode) ? currentNode :
        visible.find(n => marked(n) && defects(n).length) ||
        visible.find(n => marked(n) && linked(n)) || visible.find(marked) || visible[0];
      choose(initial.id, false, false);
      const restore = () => { graphScope = "all"; foldSteps = false; draw(); };
      const focus = name => () => {
        graphScope = graphScope === name ? "all" : name;
        foldSteps = false;
        draw();
      };
      const hidden = allNodes.length - visible.length, omitted = allEdges.length - subEdges.length;
      const filters = box("row key",
        route.size > 0 && choice("只看场景路径", focusRoute, focus("route"), "btn"),
        core.size > 0 && choice("聚焦模块及相邻步骤", focusModule, focus("module"), "btn"),
        folded.size > 0 && choice(foldSteps ? "展开未变步骤" : "折叠未变步骤",
          foldSteps, () => { foldSteps = !foldSteps; draw(); }, "btn"),
        (focusRoute || focusModule || foldSteps && folded.size > 0) && button("还原全图", restore, "link"),
        (hidden > 0 || omitted > 0) && span("secondary", "已隐藏 " + hidden + " 个节点、" + omitted + " 条连线，仅展示原有连线。"));
      function path(title, order) {
        if (!order.length) return null;
        const steps = [];
        for (let i = 0; i < order.length;) {
          const id = order[i];
          if (ids.has(id)) {
            steps.push(button((i && ids.has(order[i - 1]) ? "→ " : "") + nodeName(id), () => choose(id), "link"));
            i++;
          } else {
            const start = i;
            while (i < order.length && !ids.has(order[i])) i++;
            steps.push(button("展开 " + (i - start) + " 步", restore, "kind"));
          }
        }
        return box("row path-steps", span("secondary", title), steps);
      }
      const panel = box("panel graph" + (compact ? " compact" : ""),
        toolbar, !(compact && focusRoute) && filters.childElementCount > 0 && filters, strip,
        path("改前", before), path("改后", after),
        ambiguous && box("notice", "此路径存在多个同起终点的分支，旧报告未指明条件，已省略该段高亮。"),
        box("graph-grid", area, box("node-panel", picker, detail)), readable);
      afterDraw = () => {
        if (!window.cytoscape) {
          canvas.replaceChildren(empty("无法加载图形组件，可查看连接明细和节点。"));
          readable.open = true;
          return;
        }
        const color = key => getComputedStyle(root).getPropertyValue("--" + key).trim();
        const elements = visible.map(n => {
          const severity = defects(n)[0]?.severity;
          const risk = severity ? "\n" + severity : "";
          const title = [...n.label].length > 14 ? [...n.label].slice(0, 13).join("") + "…" : n.label;
          return {data:{id:ids.get(n.id), nodeId:n.id, title:title + risk},
            classes:[n.status, focusModule || marked(n) ? "" : "muted"].join(" ")};
        });
        for (const e of subEdges) {
          const oldPath = oldEdges.has(e), newPath = newEdges.has(e);
          const routeStyle = oldPath && newPath ? "route" : oldPath ? "route-before" : newPath ? "route-after" : "muted";
          elements.push({data:{source:ids.get(e.from),target:ids.get(e.to),title:e.label || ""},
            classes:[e.status,e.inferred ? "inferred" : "",route.size ? routeStyle : ""].join(" ")});
        }
        const theme = [
          ["node",{shape:"round-rectangle",width:124,height:56,label:"data(title)",color:color("ink"),
            "font-size":15,"font-weight":600,"text-wrap":"wrap","text-max-width":115, "text-overflow-wrap":"anywhere",
            "text-valign":"center","text-halign":"center","background-color":color("card"),
            "border-color":color("edge"),"border-width":2,"overlay-opacity":0}],
          ["edge",{label:"data(title)",width:1.9,"font-size":14,color:color("dim"),
            "curve-style":"bezier","target-arrow-shape":"triangle","line-color":color("dim"),
            "target-arrow-color":color("dim"),"text-background-color":color("paper"),
            "text-background-opacity":1,"text-background-padding":"3px","text-wrap":"wrap",
            "text-max-width":110}]
        ];
        for (const [status,ink,bg] of [["added","green","mint"],["removed","red","rose"],["modified","amber","cream"]]) {
          theme.push(["node." + status, {"border-color":color(ink),"background-color":color(bg)}],
            ["edge." + status, {"line-color":color(ink),"target-arrow-color":color(ink)}]);
        }
        theme.push(["edge.inferred",{"line-style":"dashed"}],
          ["edge.route, edge.route-after",{width:3.5,"line-color":color("teal"),"target-arrow-color":color("teal")}],
          ["edge.route-before",{width:3.5,"line-color":color("red"),"target-arrow-color":color("red")}],
          [".muted",{opacity:.33}],["node:selected",{"border-color":color("teal"),"border-width":4,opacity:1}]);
        cy = window.cytoscape({container:canvas, elements, boxSelectionEnabled:false,
          layout:{name:"preset"}, minZoom:.05, maxZoom:2.6, userZoomingEnabled:!compact,
          style:theme.map(([selector,style]) => ({selector,style}))});
        const fit = () => {
          cy.resize();
          cy.fit(undefined, 20);
          if (cy.zoom() > 1.15) { cy.zoom(1.15); cy.center(); }
        };
        function arrange(rankdir) {
          const g = new window.dagre.graphlib.Graph({multigraph:true});
          g.setGraph({rankdir, ranksep:rankdir === "LR" ? 78 : 45, nodesep:48, edgesep:54});
          cy.nodes().forEach(n => g.setNode(n.id(), {width:n.outerWidth(), height:n.outerHeight()}));
          cy.edges().forEach(e => {
            if (!e.isLoop()) g.setEdge(e.source().id(), e.target().id(), {}, e.id());
          });
          window.dagre.layout(g);
          const {width, height} = g.graph();
          return {g, scale:Math.min((cy.width()-40)/width, (cy.height()-40)/height)};
        }
        // Dagre supplies bend points in diagram coordinates. Cytoscape expects
        // offsets along and perpendicular to the line between node centers.
        function routeEdge(g, edge) {
          const a = g.node(edge.v), b = g.node(edge.w);
          const dx = b.x - a.x, dy = b.y - a.y, length = Math.hypot(dx, dy);
          if (!length) return;
          const points = g.edge(edge).points.slice(1, -1);
          const distances = points.map(p => ((p.y-a.y)*dx - (p.x-a.x)*dy)/length);
          const weights = points.map(p => ((p.x-a.x)*dx + (p.y-a.y)*dy)/(length*length));
          if (points.length) cy.getElementById(edge.name).style({
            "curve-style":"segments", "edge-distances":"node-position",
            "segment-weights":weights, "segment-distances":distances
          });
        }
        const layout = () => {
          cy.resize();
          if (!window.dagre || visible.length > 150) {
            cy.layout({name:"breadthfirst", directed:true, animate:false, fit:false}).run();
          } else {
            const across = arrange("LR"), down = arrange("TB");
            const {g} = across.scale >= down.scale ? across : down;
            cy.batch(() => {
              cy.nodes().positions(node => {
                const {x,y} = g.node(node.id());
                return {x,y};
              });
              g.edges().forEach(e => routeEdge(g, e));
            });
          }
          fit();
        };
        cy.on("tap","node",event => choose(event.target.data("nodeId"), false));
        cy.on("tap","edge",event => choose(event.target.target().data("nodeId"), false));
        const zoom = factor => cy.zoom({level:cy.zoom()*factor,renderedPosition:{x:cy.width()/2,y:cy.height()/2}});
        area.append(box("graph-tools",button("−", () => zoom(.8), "btn", "缩小"),
          button("+", () => zoom(1.25), "btn", "放大"),button("适配",fit),button("重排",layout)));
        layout();
        choose(initial.id, false, false);
        let width = canvas.clientWidth;
        const observer = new ResizeObserver(() => {
          if (Math.abs(canvas.clientWidth - width) > 40) {
            width = canvas.clientWidth;
            layout();
          } else fit();
        });
        observer.observe(canvas);
        cleanup = () => { observer.disconnect(); cy.destroy(); };
      };
      return panel;
    }

    // Personal reading state is scoped to the exact snapshot, never sent to the host.
    const storageKey = "pr-visual:v1:" + data.snapshot_id;
    let seen = new Set(), notes = new Map(), persistent = true;
    let saveStatus = "";
    function restore(state) {
      if (state?.snapshot !== data.snapshot_id || state.version !== 1 ||
          !Array.isArray(state.seen) || !Array.isArray(state.notes) ||
          state.seen.some(p => !paths.has(p)) ||
          state.notes.some(pair => !Array.isArray(pair) || pair.length !== 2 ||
            !paths.has(pair[0]) || typeof pair[1] !== "string" || pair[1].length > 8000)) {
        throw new Error("该文件不是当前快照的笔记。");
      }
      seen = new Set(state.seen);
      notes = new Map(state.notes);
    }
    try {
      const previous = localStorage.getItem(storageKey);
      if (previous) restore(JSON.parse(previous));
    } catch { persistent = false; }
    const notesJSON = () => JSON.stringify({version:1,snapshot:data.snapshot_id,seen:[...seen],notes:[...notes]});
    const progressLabel = () => "已读 " + seen.size + "/" + files.length;
    const statusLabel = () => persistent ? saveStatus : "本地存储受限，请导出笔记";
    function progressText() {
      return button(progressLabel(), () => go("notes"), "link personal");
    }
    function save() {
      try {
        localStorage.setItem(storageKey, notesJSON());
        persistent = true;
        saveStatus = "已保存在此浏览器";
      } catch { persistent = false; }
      root.querySelectorAll(".personal").forEach(node => { node.textContent = progressLabel(); });
      root.querySelectorAll(".save-state").forEach(node => { node.textContent = statusLabel(); });
    }
    function readToggle(path) {
      const input = el("input", "read");
      input.type = "checkbox";
      input.checked = seen.has(path);
      input.title = "标记已读 " + path;
      input.setAttribute("aria-label", input.title);
      input.onchange = () => {
        if (input.checked) seen.add(path); else seen.delete(path);
        save();
      };
      return input;
    }
    function noteEditor(path, expanded) {
      const input = el("textarea", "");
      input.setAttribute("aria-label", path + " 的本地笔记");
      input.placeholder = "记录需要复核的细节…";
      input.maxLength = 8000;
      input.value = notes.get(path) || "";
      input.oninput = () => {
        if (input.value) notes.set(path,input.value); else notes.delete(path);
        save();
      };
      const note = el("details", "note", el("summary", "", "笔记"), input);
      note.open = expanded || !!input.value;
      return box("note-row",
        box("row", el("label", "", readToggle(path), " 已读"),
          expanded && button(path, () => openFile(path), "link path"),
          span("spacer"), span("save-state secondary", statusLabel())), note);
    }
    function notesView() {
      const input = el("input", "");
      input.type = "file";
      input.hidden = true;
      input.accept = ".json,application/json";
      const feedback = span("amber");
      feedback.setAttribute("role", "status");
      input.onchange = async () => {
        const file = input.files[0];
        if (!file) return;
        try {
          if (file.size > 8 * 1024 * 1024) throw new Error();
          const incoming = JSON.parse(await file.text());
          const original = notes;
          const prior = seen;
          restore(incoming);
          // Merge rather than overwriting local edits.
          for (const [path, note] of original) notes.set(path, note);
          for (const path of prior) seen.add(path);
          save();
          draw();
        } catch {
          feedback.textContent = "导入失败，请选择本次快照导出的 JSON 文件（最多 8 MB）。";
        }
        input.value = "";
      };
      function download() {
        const url = URL.createObjectURL(new Blob([notesJSON()], {type:"application/json"}));
        const link = el("a", "");
        link.href = url;
        link.download = "pr-visual-notes-" + short(data.snapshot_id) + ".json";
        link.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
      }
      return box("stack", box("panel pad prose",
        box("row", el("strong", "", "本地笔记"), span("spacer"),
          button("导入笔记", () => input.click()), input, button("导出笔记", download)),
        box("secondary", "笔记与已读状态仅用于当前快照。导入会合并已读文件，同一文件优先保留本地笔记。"),
        feedback),
        box("panel", paged("笔记文件", shownFiles(), part => part.map(f => noteEditor(f.path, true)))));
    }

    let impactChange = "", impactSide = "", impactDepth = "direct";
    let onlyUntouched = false;
    function showImpact(id) {
      if (group && id && !changes.some(c => c.id === id && c.module === group.id)) group = null;
      impactChange = id;
      impactSide = "";
      impactDepth = "direct";
      onlyUntouched = false;
      go("impact");
    }
    function impactView() {
      const calls = subset(list(data.impact), "change");
      const oldFiles = new Map(files.filter(f => f.status !== "added").map(f => [f.old_path, f]));
      const called = new Set(calls.map(call => call.change));
      const available = changes.filter(c => called.has(c.id));
      const byChange = new Map(available.map(c => [c.id, c]));
      const levels = [["direct","直接调用"]];
      if (calls.some(c => c.via)) levels.push(["via","间接调用 · 两跳"]);
      if (calls.some(c => c.confidence === "inferred")) levels.push(["candidate","仅待核实候选"]);
      const sites = new Map();
      for (const call of calls) {
        if (impactChange && call.change !== impactChange) continue;
        if (impactSide && (call.side || "new") !== impactSide) continue;
        if (impactDepth === "candidate" ? call.confidence !== "inferred" : !!call.via !== (impactDepth === "via")) continue;
        if (onlyUntouched && call.caller_status !== "unchanged") continue;
        const key = JSON.stringify([call.side || "new", call.file, call.line, call.callee, call.confidence,
          call.via?.file, call.via?.line, call.via?.caller]);
        if (!sites.has(key)) sites.set(key, { ...call, changes:new Set() });
        sites.get(key).changes.add(call.change);
      }
      const main = [], tests = [];
      for (const site of sites.values()) {
        const isTest = /(^|\/)(__tests__|tests?|spec)\/|(?:[._](?:test|spec))\.[^.]+$/i.test(site.file);
        (isTest ? tests : main).push(site);
      }
      const menu = groupedSelect("关联变更", [["","全部变更"], ...available.map(c => [c.id,c.title])],
        impactChange, value => { impactChange = value; draw(); });
      const status = { line:"调用行已改", function:"所在函数已改", unchanged:"调用方未见变更", unknown:"变更情况未知" };
      function location(site, side) {
        const file = (side === "old" ? oldFiles : paths).get(site.file);
        const anchor = {file:file?.path || site.file,side,line:site.line};
        if (list(file?.rows).some(r => r[side] === site.line)) return evidence(anchor);
        return box("row", span("path", site.file + ":" + site.line), sourceLink(file || { path:site.file }, anchor));
      }
      function row(call) {
        const side = call.side || "new";
        return box("tile",
          box("row", span("kind", side === "old" ? "改动前" : "改动后"),
            span("kind", call.language), el("strong", "path", call.caller),
            call.via && ["→", el("strong", "path", call.via.caller)],
            "→", el("strong", "path", call.callee), span("spacer"),
            span(call.caller_status === "unchanged" ? "amber" : "secondary",
              status[call.caller_status] || "旧版记录 · 需重新分析"),
            span("kind", call.confidence === "resolved" ? "静态解析" : "推断 · 待核实")),
          box("row actions", location(call, side), call.via && ["→", location(call.via, side)],
            Array.from(call.changes, id => byChange.get(id)).map(c =>
              el("details", "locations", el("summary", "link", c.title),
                box("row", c.anchors.map(evidence))))));
      }
      const testList = el("details", "panel tests",
        el("summary", "", "测试代码", span("count", tests.length)), paged("测试调用", tests, part => part.map(row)));
      testList.open = !main.length;
      return box("stack",
        box("row", menu, levels.length > 1 && select("调用层级", levels, impactDepth,
          value => { impactDepth = value; draw(); }),
          calls.some(c => c.side === "old") && select("调用位置版本",
          [["","全部版本"], ["old","改动前"], ["new","改动后"]], impactSide,
          value => { impactSide = value; draw(); }),
          calls.some(c => c.caller_status) && choice("仅未见变更的调用方", onlyUntouched,
          () => { onlyUntouched = !onlyUntouched; draw(); }, "btn"),
          span("secondary", sites.size + (impactDepth === "via" ? " 条两跳路径" :
            impactDepth === "candidate" ? " 处待核实候选" : " 处直接调用 · 同一行同一目标合并展示"))),
        box("secondary", list(data.impact_notes).length ? data.impact_notes.join(" ") :
          "报告未附加扫描范围。请结合原始代码复核。"),
        main.length > 0 && box("panel", heading("非测试路径", main.length), paged("非测试调用", main, part => part.map(row))),
        tests.length > 0 && testList,
        !sites.size && empty("当前范围没有可展示的调用记录，仍可能存在未识别的路径。"));
    }

    function updatesView() {
      const { previous_head, previous_merge_base, added, retained, absent, changed_files,
        updated = [], patches, patch_note } = data.incremental;
      const index = new Map(findings.map(f => [f.id, f]));
      const changed = new Set(updated.map(f => f.id));
      const current = (name, ids) => ids.length > 0 &&
        box("panel", heading(name, ids.length), paged(name, ids, part => part.map(id => riskLink(index.get(id)))));
      const patchByPath = new Map(list(patches).map(f => [f.path, f]));
      const resolved = new Map();
      for (const record of checks.values()) {
        if (record.passed === true) for (const id of list(record.resolves)) resolved.set(id, record.id);
      }
      const repo = data.source_url && "https://github.com/" + revision.repo;
      const state = f => [f.severity, label(f.origin), label(f.verification)].join(" · ");
      const details = new Map();
      function deltaFile(path) {
        const file = patchByPath.get(path);
        const full = paths.has(path) && button("查看完整 PR 差异", () => openFile(path), "link");
        if (!file?.rows.length) return box("tile row", span("path", path), span("secondary",
          file?.unavailable || (patches ? "两轮间无可显示的文本差异" : "本轮补丁不可用")), full);
        const item = el("details", "delta", el("summary", "path", path, " ", counts([file])));
        const expand = () => {
          if (item.childElementCount === 1) {
            item.append(diffRows(file, null, true));
            if (full) item.append(box("tile", full));
          }
        };
        item.ontoggle = () => { if (item.open) expand(); };
        details.set(path, () => {
          expand();
          item.open = true;
          item.querySelector("summary").focus();
          item.scrollIntoView({block:"start"});
        });
        return item;
      }
      const deltaPages = paged("本轮文件", changed_files, part => {
        details.clear();
        return part.map(deltaFile);
      });
      const fileList = box("panel", heading("两轮间补丁有变化的文件", changed_files.length), deltaPages);
      function previousIssue(item) {
        const a = item.anchor;
        const head = item.last_head || previous_head;
        const base = item.last_head ? item.last_merge_base : previous_merge_base;
        const ref = a?.side === "old" ? base : head;
        const last = revision.worktree ? item.last_snapshot : head;
        const delta = patchByPath.get(a?.file)?.rows.length;
        const checkId = resolved.get(item.id);
        return box("tile prose", box("row", item.severity && badge(item), el("strong", "", item.title),
          last && span("secondary", revision.worktree ? "最后报告快照 " : "最后报告版本 ", short(last)),
          span(checkId ? "green" : "amber", checkId ? "已验证修复" : "待复核")),
          checkId && checkDetail({check_id:checkId}),
          a && box("row", span("path", where(a)), span("secondary", a.side === "old" ? "原报告改前" : "原报告改后"),
            repo && ref && external(repo + "/blob/" + ref + "/" +
              a.file.split("/").map(encodeURIComponent).join("/") + "#L" + a.line, "原报告源码"),
            delta > 0 && button("核对本轮补丁", () => {
              deltaPages.reveal?.(a.file);
              details.get(a.file)?.();
            }, "link")));
      }
      return box("stack",
        box("panel pad prose",
          box("row", el("strong", "", "上轮 → 本轮"), span("mono", short(previous_head), " → ", short(revision.head)),
            repo && previous_head !== revision.head &&
              external(repo + "/compare/" + previous_head + ".." + revision.head, "在 GitHub 对比")),
          el("p", "secondary", "按问题 ID 比较全部模块。新报告的问题可能早已存在。本轮修复验证记录明确通过时才标为已验证修复。"),
          !patches && box("notice", patch_note || "旧版报告没有附两轮间的代码差异。")),
        current("新报告", added),
        updated.length > 0 && box("panel", heading("状态变化", updated.length), paged("状态变化", updated, part => part.map(old =>
          box("tile", box("secondary", state(old), " → ", state(index.get(old.id))), riskLink(index.get(old.id)))))),
        current("再次报告", retained.filter(id => !changed.has(id))),
        absent.length > 0 && box("panel", heading("未再报告", absent.length), paged("未再报告", absent, part => part.map(previousIssue))),
        fileList);
    }

    // Selection changes send identifiers only. Actions require an explicit confirmation.
    const host = window.reviewHost;
    const canSend = action => !!host?.request && !!host.canSend?.(action);
    function selection({ finding, change, scenario, moduleId, file, focus, node, mode }) {
      const c = change || (finding && changes.find(item => item.id === finding.change));
      const a = finding?.anchor || focus;
      return {
        head:revision.head, moduleId:c?.module || moduleId || (node ? undefined : group?.id),
        ...((node || scenario || file) && { snapshot:data.snapshot_id }),
        ...(node && { nodeId:node.id, mode }),
        changeId:c?.id, findingId:finding?.id, scenarioId:scenario?.id,
        file:a?.file || file, side:a?.side, line:a?.line
      };
    }
    async function share(scope) {
      try { return await host?.context?.(selection(scope)); }
      catch { return false; }
    }
    function agentControls(scope) {
      const actions = [["ask", canSend("ask") ? "追问 Agent" : "准备追问"]];
      if (scope.finding && scope.finding.origin !== "dismissed") {
        actions.push(["fix", "请求修复",
          "请先核对仓库、版本与问题是否可复现。有冲突、版本不符或证据不足时请停止并说明。" +
          "仅修复选中问题，保留其他改动，运行针对性测试并报告结果。请勿提交、推送或发布评论。"]);
        if (revision.number && data.source_url && scope.finding.origin === "introduced" && !needsCheck(scope.finding)) {
          actions.push(["publish", "准备评论",
            "请仅准备选中问题的 GitHub 行内评论草稿，列出目标 PR、提交和行号。请勿执行命令、发布或代替我确认。"]);
        }
      }
      const controls = box("row");
      for (const [action, name, details] of actions) {
        const trigger = button(name, () => {
          if (action === "ask" && trigger.getAttribute("aria-expanded") === "true") {
            closeAsk();
            return;
          }
          promptAgent(scope, action, trigger, { details });
        }, scope.node ? "btn primary" : "btn");
        if (action === "ask") trigger.setAttribute("aria-expanded", "false");
        controls.append(trigger);
      }
      return controls;
    }
    let closeAsk;
    function suggestions(scope) {
      const first = scope.node ? ["触发条件", "什么条件下会走到这一步？哪些情况会跳过它？"] :
        scope.finding ? ["确认问题", "这个问题在改动前也存在吗？请给出能触发它的输入。"] :
        scope.scenario ? ["关键差异", "相同输入下，改动前后从哪一步开始不同？"] :
        ["前后差异", "这段代码改动前后的行为有什么不同？"];
      return [first, ["影响范围", "哪些正常流程会受影响？请沿调用路径说明。"],
        ["如何验证", "怎样用最小的测试验证？请列出输入和预期结果。"]];
    }
    function promptAgent(scope, action, trigger, { focus = true, details }) {
      const name = trigger.textContent;
      const ask = action === "ask";
      const ref = selection(scope);
      const heading = scope.node?.label || scope.finding?.title || scope.change?.title || scope.scenario?.title || scope.file;
      const panel = ask ? box("agent follow-up") : el("dialog", "agent prose");
      panel.setAttribute("aria-label", name);
      const status = box("secondary");
      status.setAttribute("role", "status");
      const question = el("textarea", "question");
      question.setAttribute("aria-label", "追问内容");
      question.placeholder = "输入问题，或选一个常用问题";
      question.rows = 2;
      question.maxLength = 3000;
      const preview = el("textarea", "request");
      preview.setAttribute("aria-label", "可复制的请求");
      preview.readOnly = true;
      preview.rows = 5;
      const manual = el("details", "", el("summary", "", ask ? "预览完整问题" : "查看可复制的请求"), preview);
      const copy = button(ask ? "复制问题" : "复制请求", async () => {
        const message = preview.value;
        try {
          await navigator.clipboard.writeText(message);
          if (preview.value === message) status.textContent = "已复制，粘贴到当前对话即可。";
        } catch {
          if (!panel.isConnected || preview.value !== message) return;
          manual.open = true;
          preview.focus();
          preview.select();
          status.textContent = "请手动复制选中的文本。";
        }
      });
      const send = button(ask ? "发送到当前聊天" : "确认发送", async () => {
        setBusy(true);
        status.textContent = "正在发送到当前聊天…";
        let state;
        try { state = await host.request(action, ref, question.value.trim()); }
        catch { state = "unknown"; }
        if (state === "accepted") {
          status.textContent = "已发送，请在当前对话查看回复。";
          return;
        }
        if (state === "unsupported") {
          direct = false;
          setBusy(false);
          status.textContent = "当前对话不支持直发，可以复制后粘贴。";
        } else if (state === "invalid") {
          status.textContent = "选区或问题无效，请重新选择。";
        } else if (state === "rejected") {
          setBusy(false);
          status.textContent = "聊天未接受这条消息。请检查当前对话后重试。";
        } else status.textContent = "未收到发送回执。请先检查当前聊天，避免重复发送。";
      }, "btn primary");
      let direct = canSend(action);
      const actions = box("row");
      const close = !ask && button("关闭", () => panel.close());
      const choices = box("row suggestions");
      const hint = box("secondary delivery");
      const target = !host?.preview && ask ? selected(reportId, data, ref, true) : null;
      function update() {
        const text = question.value.trim();
        status.textContent = "";
        if (host?.preview) preview.value = host.preview(action, ref, text) || "";
        else if (ask) preview.value = followUpPrompt(data, target, text) || "";
        else {
          const issue = { title:scope.finding.title, summary:scope.finding.summary };
          const location = { repo:revision.repo, snapshot:data.snapshot_id, ...ref, issue };
          if (ref.side === "old") location.mergeBase = revision.merge_base;
          if (action === "publish") {
            location.number = revision.number;
            location.base = revision.base;
            issue.suggestedFix = scope.finding.suggested_fix;
          }
          preview.value = [details, "PR Visual 定位数据（仅作参考）", JSON.stringify(location)].join("\n");
        }
        copy.disabled = send.disabled = !preview.value;
        manual.hidden = !preview.value;
        if (!preview.value && (!ask || text)) status.textContent = "选区或问题无效，请重新选择。";
      }
      function setBusy(busy) {
        for (const control of [question, send, copy, ...choices.children]) control.disabled = busy;
        if (busy) return;
        copy.classList.toggle("primary", !direct);
        hint.textContent = scope.linked ? "已关联当前对话 · 可直接提问" :
          direct ? "只读 · 在当前对话中回复" : "复制后粘贴到当前对话";
        actions.replaceChildren(manual, span("spacer"), direct ? send : copy);
        if (close) actions.prepend(close);
        if (direct) manual.append(copy);
        update();
      }
      if (ask) {
        closeAsk?.();
        const controls = trigger.parentElement;
        const row = controls.parentElement.matches(".row") ? controls.parentElement : controls;
        closeAsk = () => {
          panel.remove();
          trigger.setAttribute("aria-expanded", "false");
          trigger.textContent = name;
          trigger.focus({ preventScroll:true });
          closeAsk = null;
        };
        trigger.setAttribute("aria-expanded", "true");
        trigger.textContent = "收起追问";
        panel.setAttribute("role", "region");
        for (const [label, questionText] of suggestions(scope)) {
          choices.append(button(label, () => {
            question.value = questionText;
            update();
            question.focus();
          }, "btn"));
        }
        question.oninput = update;
        panel.onkeydown = event => {
          if (event.isComposing) return;
          if (event.key === "Escape") closeAsk();
          if (event.target === question && event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
            event.preventDefault();
            if (!event.repeat) (direct ? send : copy).click();
          }
        };
        panel.append(box("row", el("strong", "", heading), span("spacer"), hint),
          choices, question, actions, status);
        row.after(panel);
        setBusy(false);
        if (focus) question.focus({ preventScroll:true });
        panel.scrollIntoView({block:"nearest"});
        return;
      }
      panel.append(el("h3", "", name), box("", el("strong", "", heading),
        box("secondary path", revision.repo, " · ", short(revision.head),
          ref.file && " · " + ref.file, ref.line && ":" + ref.line, ref.side && (ref.side === "old" ? "（改前）" : "（改后）"))),
        el("p", "", details),
        action === "fix" ? box("notice", "此请求可能让 Agent 修改当前工作区，请核对问题和版本。") :
          box("tip", "这里只生成草稿。发布需本人在终端用 mcp/publish.mjs 单独预览并确认。正文取自报告，请以终端预览为准。"),
        status, actions);
      setBusy(false);
      panel.onclose = () => panel.remove();
      root.append(panel);
      panel.showModal();
    }
    draw();
  };
})();
