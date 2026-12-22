"""Project inline component scripts into the bounded TS compiler input."""
from collections import defaultdict
from html.parser import HTMLParser


class Scripts(HTMLParser):
    def __init__(self, svelte):
        super().__init__(convert_charrefs=False)
        self.svelte = svelte
        self.template = 0
        self.blocks = []
        self.script = None
        self.unsupported = False

    def handle_starttag(self, tag, attrs):
        if tag == "template":
            self.template += 1
        if tag == "script" and not self.template:
            attrs = dict(attrs)
            kind = attrs.get("lang", "js")
            if (len(self.blocks) >= 2 or "src" in attrs or kind not in ("js", "ts", "jsx", "tsx") or
                    attrs.get("type", "module") not in ("module", "text/javascript", "application/javascript")):
                self.unsupported = True
            else:
                if self.svelte:
                    module = "module" in attrs or attrs.get("context") == "module"
                    self.script = ("" if module else "instance.") + kind
                else:
                    self.script = ("setup." if "setup" in attrs else "") + kind

    def handle_endtag(self, tag):
        if tag == "template":
            self.template = max(0, self.template - 1)
        if tag == "script":
            self.script = None

    def handle_data(self, data):
        if self.script:
            self.blocks.append((self.script, self.getpos()[0], data))


def replace_scripts(files, ranges, notes):
    """Keep file and line identities for every inline script. Never import a project compiler."""
    components = {}
    skipped = 0
    changed = {r["file"] for r in ranges}
    for path in tuple(files):
        if not path.endswith((".vue", ".svelte")):
            continue
        parser = Scripts(path.endswith(".svelte"))
        source = files.pop(path)
        try:
            parser.feed(source)
            parser.close()
        except (AssertionError, ValueError):
            skipped += 1
            continue
        if parser.unsupported or parser.script or (path in changed and not parser.blocks):
            skipped += 1
        for suffix, line, text in parser.blocks:
            name = path + "." + suffix
            if name in files:
                skipped += 1
                continue
            components[name] = path
            # Avoid leaking top-level script bindings into other compiler inputs.
            files[name] = "\n" * (line - 1) + text + "\nexport {};\n"
    if skipped:
        notes.append(f"{skipped} 个组件或脚本块无法完整解析。")
    if not components:
        return components, ranges
    notes.append("Vue 和 Svelte 仅推断内联脚本的直接调用，不分析模板、跨脚本块引用或编译器宏。")
    virtual = defaultdict(list)
    for name, path in components.items():
        virtual[path].append(name)
    mapped = []
    for r in ranges:
        if r["file"] not in virtual:
            mapped.append(r)
            continue
        # Neither filesystem paths nor review IDs contain NUL. Keep other targets of a change separate.
        mapped.extend({**r, "file": name, "change": "\0" + r["change"]} for name in virtual[r["file"]])
    return components, mapped
