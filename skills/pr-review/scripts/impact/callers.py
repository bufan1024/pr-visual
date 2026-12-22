"""Infer Python calls from source text without importing reviewed modules."""
import ast
from collections import defaultdict
import json
import sys

FUNCTION = (ast.FunctionDef, ast.AsyncFunctionDef)


def scopes(tree):
    for node in tree.body:
        if isinstance(node, FUNCTION):
            yield "", node
        elif isinstance(node, ast.ClassDef):
            for child in node.body:
                if isinstance(child, FUNCTION):
                    yield node.name, child


class Bindings(ast.NodeVisitor):
    """Drop ambiguous or shadowed names instead of guessing by spelling."""

    def __init__(self, module, package):
        self.module, self.package = module, package
        self.names = {}

    def bind(self, name, value):
        self.names[name] = None if name in self.names else value

    def visit_Import(self, node):
        for item in node.names:
            root = item.name.split(".")[0]
            self.bind(item.asname or root, item.name if item.asname else root)

    def visit_ImportFrom(self, node):
        parts = self.package.split(".") if self.package else []
        if node.level > len(parts):
            return
        prefix = parts[:len(parts) + 1 - node.level] if node.level else []
        if node.module:
            prefix.append(node.module)
        for item in node.names:
            self.bind(item.asname or item.name, ".".join([*prefix, item.name]))

    def visit_FunctionDef(self, node):
        self.bind(node.name, self.module and self.module + "." + node.name)

    visit_AsyncFunctionDef = visit_ClassDef = visit_FunctionDef

    def visit_Name(self, node):
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            self.bind(node.id, None)


class Calls(ast.NodeVisitor):
    def __init__(self):
        self.calls = []

    def visit_Call(self, node):
        self.calls.append(node)
        self.generic_visit(node)

    def visit_FunctionDef(self, node):
        pass  # Visit supported scopes separately, with the correct bindings.

    visit_ClassDef = visit_Lambda = visit_AsyncFunctionDef = visit_FunctionDef


def analyze(files, ranges):
    targets, modules, calls = {}, [], []
    invalid = 0
    anchors = defaultdict(list)
    for r in ranges:
        anchors[r["file"]].append(r)
    for path, text in files.items():
        try:
            tree = ast.parse(text.removeprefix("\ufeff"))
        except (SyntaxError, ValueError, RecursionError):
            invalid += 1
            continue
        module = path[:-3].replace("/", ".")
        package = module.rpartition(".")[0]
        module = module.removesuffix(".__init__")
        modules.append((path, module, package, tree))
        for owner, fn in scopes(tree):
            key = ".".join(x for x in (module, owner, fn.name) if x)
            ids = {r["change"] for r in anchors[path] if r["start"] <= fn.end_lineno and r["end"] >= fn.lineno}
            targets[key] = ids if key not in targets else set()

    for path, module, package, tree in modules:
        outer = Bindings(module, package)
        outer.visit(tree)
        for owner, scope in [("", tree), *scopes(tree)]:
            names = outer.names.copy()
            scan = Calls()
            caller = "<module>"
            if scope is not tree:
                caller = ".".join(x for x in (owner, scope.name) if x)
                local = Bindings(None, package)
                for arg in ast.walk(scope.args):
                    if isinstance(arg, ast.arg):
                        local.bind(arg.arg, module + "." + owner if owner and arg.arg in ("self", "cls") else None)
                for stmt in scope.body:
                    local.visit(stmt)
                names.update(local.names)
            for stmt in scope.body:
                scan.visit(stmt)
            for call in scan.calls:
                node, attrs = call.func, []
                while isinstance(node, ast.Attribute):
                    attrs.append(node.attr)
                    node = node.value
                if not isinstance(node, ast.Name) or not names.get(node.id):
                    continue
                target = ".".join([names[node.id], *reversed(attrs)])
                for key in sorted(targets.get(target, ())):
                    block = scope if scope is not tree else call
                    calls.append(dict(file=path, line=call.func.end_lineno, start=block.lineno, end=block.end_lineno,
                                      caller=caller, callee=target, change=key, confidence="inferred"))
    return dict(calls=calls, invalid=invalid)


if __name__ == "__main__":
    source = json.load(sys.stdin)
    json.dump(analyze(source["files"], source["ranges"]), sys.stdout)
