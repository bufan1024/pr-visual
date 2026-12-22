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
  function external(url, title) {
    if (!url || !/^https:\/\//i.test(url)) return null;
    const link = el("a", "btn", title + " ↗");
    link.href = url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    return link;
  }
  const counts = files => span("counts", span("green", "+" + sum(files, "additions")),
    span("red", "−" + sum(files, "deletions")));
  let unmount;
  window.renderReview = data => {
    unmount?.();
    const root = document.getElementById("app");
    const { revision = {}, coverage = {} } = data;
    const files = list(data.files);
    const modules = list(data.modules);
    const findings = list(data.findings).slice().sort((a,b) => a.severity.localeCompare(b.severity));
    const changes = list(data.changes);
    const skipped = new Map(list(coverage.skipped).map(x => [x.file, x.reason]));
    const reviewed = new Set(list(coverage.reviewed));
    const paths = new Map(files.map(f => [f.path, f]));
    const countsFor = m => list(m.files).map(path => paths.get(path)).filter(Boolean);
    const tabs = new Map([
      ["overview", ["概览", overview]],
      ["scenarios", ["场景对比", scenarioView]],
      ["findings", ["审查问题", findingsView]],
      ["diff", ["代码 Diff", diffView]]
    ]);
    let tab = "overview";
    let group;
    let cleanup;
    let afterDraw;
    let dark = matchMedia("(prefers-color-scheme: dark)").matches;
    unmount = () => cleanup?.();

    function subset(items, field) {
      if (!group) return items;
      const ids = new Set(changes.filter(c => c.module === group.id).map(c => c.id));
      return items.filter(x => [x[field]].flat().some(id => ids.has(id)));
    }
    const risks = () => subset(findings, "change");
    const active = () => risks().filter(f => f.origin !== "dismissed");
    const shownFiles = () => group ? countsFor(group) : files;
    function go(next = tab) {
      tab = next;
      draw();
      window.scrollTo(0, 0);
    }
    function changeModule(id) {
      group = modules.find(item => item.id === id);
      selectedScenario = null;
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
        box("row meta", span("mono", short(revision.base) + " → " + short(revision.head)),
          span("", files.length + " 个文件"), counts(files)));
      const nav = el("nav", "row", [...tabs].map(([id, [name]]) =>
        choice(name, tab === id, () => go(id), "tab")));
      nav.setAttribute("aria-label", "审查视图");
      const filter = modules.length ? select("业务模块",
        [["", "全部模块"], ...modules.map(m => [m.id, m.title])], group?.id || "", changeModule) : null;
      root.replaceChildren(bar, box("page", title, box("nav", nav, filter), frame));
      frame.append(tabs.get(tab)[1]());
      afterDraw?.();
      afterDraw = null;
    }

    function moduleList() {
      return box("panel", heading("业务模块", modules.length),
        modules.map(m => choice([
          box("row", el("strong", "", m.title), span("spacer"), counts(countsFor(m))),
          box("secondary", m.summary),
          span("file-count", list(m.files).length + " 个文件")
        ], group === m, () => changeModule(group === m ? "" : m.id), "module")));
    }
    function fileRow(file) {
      const reason = skipped.get(file.path);
      const status = reason || !reviewed.has(file.path) ? "未覆盖" : "已审查";
      return box("file",
        box("row", span("kind", label(file.status)), button(file.path, () => openFile(file.path), "path link"),
          span("spacer"), counts([file]), span(status === "未覆盖" ? "amber" : "secondary", status)),
        file.old_path && file.old_path !== file.path && box("secondary path", "原路径 " + file.old_path),
        reason && box("secondary", reason));
    }
    function overview() {
      const batch = shownFiles();
      const checked = batch.filter(f => reviewed.has(f.path) && !skipped.has(f.path)).length;
      const count = origin => active().filter(f => f.origin === origin).length;
      const fresh = count("introduced");
      const pending = count("uncertain");
      const past = count("existing");
      const meter = el("progress", "");
      meter.max = batch.length || 1;
      meter.value = checked;
      meter.setAttribute("aria-label", "文件覆盖");
      const stats = box("stats",
        box("", el("strong", fresh ? "red" : "", fresh), "本次引入"),
        box("", el("strong", pending ? "amber" : "", pending), "待核实"),
        box("", el("strong", "", past), "历史问题"),
        box("", el("strong", "", checked + "/" + batch.length), "文件覆盖", meter));
      return box("stack",
        box("intro panel", box("story", span("eyebrow", group ? group.title : "审查摘要"),
          el("p", "", group ? group.summary : data.summary || "未提供摘要")), stats),
        box("coverage", span("eyebrow", "验证"), coverage.tests || "未提供测试结果",
          checked < batch.length && span("amber", "未覆盖 " + (batch.length - checked) + " 个文件")),
        changeSummary(),
        active().length > 0 && box("panel", heading("优先关注", active().length),
          active().slice(0, 3).map(f => riskLink(f)),
          active().length > 3 && button("查看全部问题 →", () => go("findings"), "module link")),
        box("columns", modules.length && moduleList(),
          box("panel wide", heading("文件清单", batch.length),
            batch.length ? batch.map(fileRow) : empty("没有匹配的文件"))));
    }

    // Evidence and diff share a single file index from the renderer.
    const badge = risk => span("severity " + risk.severity, risk.severity);
    const where = a => a.file + ":" + a.line + (a.end_line ? "–" + a.end_line : "");
    let selectedRisk, selectedPath, anchor;
    let severity = "", origin = "", fileMode = "all";
    function openFile(path, focus = null) {
      if (!shownFiles().some(f => f.path === path)) group = null;
      selectedPath = path;
      anchor = focus;
      fileMode = "all";
      go("diff");
    }
    function openRisk(f) {
      if (!risks().includes(f)) group = null;
      selectedRisk = f;
      origin = severity = "";
      go("findings");
    }
    function riskLink(f) {
      return button([badge(f), el("strong", "", f.title), span("secondary", label(f.origin)),
        span("spacer"), f.anchor && span("path", where(f.anchor)), span("link", "→")],
        () => openRisk(f), "row tile");
    }
    function evidence(a) {
      if (!a) return null;
      const name = where(a) + (a.side === "old" ? " · 改前" : " · 改后");
      return paths.has(a.file) ? button(name, () => openFile(a.file, a), "link path") : span("path", name);
    }
    function riskDetail(f) {
      const change = changes.find(c => c.id === f.change);
      return el("article", "panel pad prose",
        box("row", badge(f), span("kind", label(f.origin)), span("kind", label(f.verification))),
        el("h3", "", f.title), el("p", "", f.summary),
        change && box("behavior", box("", span("eyebrow", "改动前"), el("p", "", change.before)),
          box("", span("eyebrow", "改动后"), el("p", "", change.after))),
        box("row", evidence(f.anchor), list(change?.anchors)
          .filter(a => !f.anchor || a.line !== f.anchor.line || a.file !== f.anchor.file || a.side !== f.anchor.side)
          .map(evidence)),
        list(f.evidence).length > 0 && box("", el("strong", "", "审查依据"),
          el("ul", "", f.evidence.map(note => el("li", "", note)))),
        f.suggested_fix && box("tip", el("strong", "", "修复建议"), el("p", "", f.suggested_fix)));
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
      const menu = box("panel choice-list", batch.map(f =>
        choice([badge(f), " ", f.title], f === current, () => { selectedRisk = f; draw(); }, "module")));
      return box("stack", filters, current ?
        box("columns", menu, box("wide", riskDetail(current))) :
        empty("当前筛选未列出问题。请结合文件覆盖和验证状态判断。"));
    }
    function sourceLink(file, a) {
      const repo = revision.repo;
      const old = a?.side === "old" || file.status === "deleted";
      const ref = old ? revision.merge_base || revision.base : revision.head;
      const path = (old && file.old_path) || file.path;
      if (!/^[\w.-]+\/[\w.-]+$/.test(repo || "") || !/^[0-9a-f]{40,64}$/i.test(ref || "")) return null;
      const url = "https://github.com/" + repo + "/blob/" + ref + "/" +
        path.split("/").map(encodeURIComponent).join("/") + (a ? "#L" + a.line : "");
      return external(url, old ? "改前源码" : "改后源码");
    }
    function diffView() {
      const batch = shownFiles();
      const file = batch.find(f => f.path === selectedPath) || batch[0];
      if (!file) return empty("没有匹配的文件");
      const focus = file.path === anchor?.file ? anchor : null;
      const menu = box("panel choice-list", heading("变更文件", batch.length),
        batch.map(f => choice([span("path", f.path), " ", counts([f])], file === f,
          () => openFile(f.path), "module")));
      const tools = box("row pad", el("strong", "path", file.path), counts([file]),
        span("spacer"), select("代码视图", [["all","统一 Diff"], ["old","仅改前"], ["new","仅改后"]],
          fileMode, value => { fileMode = value; draw(); }),
        sourceLink(file, focus || (fileMode === "old" ? { side: "old" } : null)));
      const body = diffRows(file, focus);
      return box("columns", menu, box("panel wide", tools,
        skipped.has(file.path) && box("notice", skipped.get(file.path)),
        file.old_path && file.old_path !== file.path && box("notice path", "原路径 " + file.old_path),
        body));
    }
    function diffRows(file, focus) {
      const rows = list(file.rows).filter(r => !(fileMode === "old" && r.kind === "add" ||
        fileMode === "new" && r.kind === "del"));
      if (!rows.length) return empty(label(file.status) + " · 没有可显示的文本差异");
      const code = box("code");
      const byLine = new Map();
      for (const f of findings) {
        const a = f.anchor;
        if (a?.file !== file.path || f.origin === "dismissed") continue;
        const key = a.side + a.line;
        if (!byLine.has(key)) byLine.set(key, []);
        byLine.get(key).push(f);
      }
      const related = row => [...(byLine.get("old" + row.old) || []), ...(byLine.get("new" + row.new) || [])];
      const marked = row => focus && row[focus.side] != null &&
        row[focus.side] >= focus.line && row[focus.side] <= (focus.end_line || focus.line);
      const visible = new Set();
      rows.forEach((row, i) => {
        if (row.kind !== "context" || marked(row) || related(row).length) {
          for (let j = i - 3; j <= i + 3; j++) visible.add(j);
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
      for (let i = 0; i < rows.length;) {
        if (visible.has(i)) {
          const row = rows[i++];
          code.append(line(row));
          for (const f of related(row)) code.append(riskLink(f));
        } else {
          const start = i;
          while (i < rows.length && !visible.has(i)) i++;
          const omitted = rows.slice(start, i);
          const expand = button("展开 " + omitted.length + " 行上下文", () => {
            const fragment = document.createDocumentFragment();
            for (const row of omitted) fragment.append(line(row));
            expand.replaceWith(fragment);
          }, "expand");
          code.append(expand);
        }
      }
      if (target) afterDraw = () => requestAnimationFrame(() => target.scrollIntoView({block:"center"}));
      return code;
    }

    const scenarios = list(data.scenarios);
    const shownScenarios = () => subset(scenarios, "changes");
    let selectedScenario;
    function changeSummary() {
      const items = changes.filter(c => !group || c.module === group.id);
      if (!items.length) return null;
      return box("panel", heading("行为变更", items.length), items.map(c => {
        const links = scenarios.filter(s => list(s.changes).includes(c.id));
        const item = el("details", "change",
          el("summary", "", c.title),
          box("behavior", box("", span("eyebrow", "改动前"), el("p", "", c.before)),
            box("", span("eyebrow", "改动后"), el("p", "", c.after))),
          box("row actions", list(c.anchors).map(evidence),
            links.map(s => button(s.title + " ↗", () => showScenario(s), "link"))));
        item.open = items.length === 1;
        return item;
      }));
    }
    function showScenario(item) {
      if (!shownScenarios().includes(item)) group = null;
      selectedScenario = item;
      go("scenarios");
    }
    function scenarioDetail(s) {
      const linked = changes.filter(c => list(s.changes).includes(c.id));
      const related = findings.filter(f => list(s.findings).includes(f.id));
      return box("panel pad prose",
        box("row", el("h3", "", s.title), span("kind", label(s.verification))),
        box("", el("strong", "", "输入与前提"), el("p", "", s.input)),
        box("behavior", box("", span("eyebrow", "改动前"), el("p", "", s.before)),
          box("", span("eyebrow", "改动后"), el("p", "", s.after))),
        linked.map(c => box("row", c.title, list(c.anchors).map(evidence))),
        related.map(riskLink));
    }
    function scenarioView() {
      const batch = shownScenarios();
      if (!batch.length) return empty("当前范围没有报告场景。");
      const s = batch.includes(selectedScenario) ? selectedScenario : batch[0];
      const table = el("table", "cases",
        el("thead", "", el("tr", "", ["场景", "改动前", "改动后", "验证", "关联问题"]
          .map(col => el("th", "", col)))),
        el("tbody", "", batch.map(item => {
          const related = active().filter(f => list(item.findings).includes(f.id));
          return el("tr", item === s ? "chosen" : "",
            el("td", "", choice(item.title, s === item, () => showScenario(item), "link")),
            el("td", "", item.before), el("td", "", item.after),
            el("td", "", label(item.verification)),
            el("td", "", related.length ? related.map(f =>
              button(badge(f), () => openRisk(f), "inline", f.title)) : "—"));
        })));
      return box("stack", box("panel", heading("同一输入下的行为", batch.length),
        box("table-scroll", table)), scenarioDetail(s));
    }
    draw();
  };
})();
