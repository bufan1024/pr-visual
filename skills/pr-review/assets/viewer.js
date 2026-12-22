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
    const tabs = new Map([["overview", ["概览", overview]]]);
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
        box("row", span("kind", label(file.status)), span("path", file.path),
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
        box("columns", modules.length && moduleList(),
          box("panel wide", heading("文件清单", batch.length),
            batch.length ? batch.map(fileRow) : empty("没有匹配的文件"))));
    }
    draw();
  };
})();
