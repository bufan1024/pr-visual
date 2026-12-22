// Use a trusted TypeScript installation. Never load tsconfig, plugins or code
// from a reviewed checkout. Every module the compiler can see is in files.
const ts = require(process.argv[2]);
const { files, ranges, packages } = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const sources = new Map(Object.entries(files).map(([name, body]) => ["/" + name, body]));
const options = {
  noEmit: true, noLib: true, types: [], allowJs: true, checkJs: true,
  paths: packages,
  target: ts.ScriptTarget.Latest, jsx: ts.JsxEmit.Preserve,
  module: ts.ModuleKind.ESNext,
  moduleResolution: ts.ModuleResolutionKind.Node10 ?? ts.ModuleResolutionKind.NodeJs,
};
const host = {
  fileExists: name => sources.has(name),
  readFile: name => sources.get(name),
  getSourceFile: (name, version) => sources.has(name)
    ? ts.createSourceFile(name, sources.get(name), version, true) : undefined,
  getDefaultLibFileName: () => "/lib.d.ts",
  getCurrentDirectory: () => "/",
  getCanonicalFileName: name => name,
  useCaseSensitiveFileNames: () => true,
  getNewLine: () => "\n",
  writeFile: () => { throw new Error("unexpected emit"); },
};

const program = ts.createProgram([...sources.keys()], options, host);
const checker = program.getTypeChecker();
const report = { calls: [], invalid: 0 };
const byFile = new Map();
for (const r of ranges) {
  if (!byFile.has(r.file)) byFile.set(r.file, []);
  byFile.get(r.file).push(r);
}
const valid = program.getSourceFiles().filter(file => {
  if (file.isDeclarationFile) return false;
  if (!program.getSyntacticDiagnostics(file).length) return true;
  report.invalid++;
  return false;
});

const lineAt = (file, token) => file.getLineAndCharacterOfPosition(token).line + 1;
function changes(node) {
  const file = node.getSourceFile();
  const anchors = byFile.get(file.fileName.slice(1)) || [];
  const start = lineAt(file, node.getStart(file));
  const end = lineAt(file, node.end - 1);
  return [...new Set(anchors.filter(r => r.start <= end && r.end >= start).map(r => r.change))];
}

function owner(fn) {
  if (ts.isArrowFunction(fn) || ts.isFunctionExpression(fn)) {
    if (ts.isVariableDeclaration(fn.parent) || ts.isPropertyDeclaration(fn.parent)
       || ts.isPropertyAssignment(fn.parent)) return fn.parent;
  }
  return fn;
}

function label(fn) {
  const def = owner(fn);
  const name = def.name?.getText() || (ts.isConstructorDeclaration(fn) ? "constructor" : "<anonymous>");
  const container = def.parent;
  if (ts.isClassLike(container) && container.name) return container.name.text + "." + name;
  if (ts.isObjectLiteralExpression(container) && ts.isVariableDeclaration(container.parent)) {
    return container.parent.name.getText() + "." + name;
  }
  return name;
}

// Index actual declarations, not just names. Imports, overloads, methods and
// assigned arrows may have multiple equivalent declaration forms.
const targets = new Map();
const methods = new Map();
function index(node) {
  if (ts.isFunctionLike(node) && node.body) {
    const def = owner(node);
    if (def.name && (ts.isMethodDeclaration(def) || ts.isPropertyDeclaration(def))) {
      const name = def.name.getText();
      methods.set(name, methods.has(name) ? null : node);
    }
    const ids = changes(def);
    if (ids.length) {
      const target = { name: label(node), ids };
      targets.set(node, target);
      targets.set(def, target);
    }
  }
  ts.forEachChild(node, index);
}
valid.forEach(index);

function resolve(call, expression, registry) {
  let target = registry.get(checker.getResolvedSignature(call)?.declaration);
  let symbol = checker.getSymbolAtLocation(expression);
  if (symbol?.flags & ts.SymbolFlags.Alias) symbol = checker.getAliasedSymbol(symbol);
  for (const decl of symbol?.declarations || []) {
    target ||= registry.get(decl);
  }
  if (target) {
    // For a union the checker can return the first compatible implementation.
    // It is not evidence of which receiver is selected at runtime.
    const base = ts.isPropertyAccessExpression(expression) || ts.isElementAccessExpression(expression)
      ? expression.expression : expression;
    const type = checker.getTypeAtLocation(base);
    if (type.isUnion() && type.types.filter(t => !(t.flags & (ts.TypeFlags.Null | ts.TypeFlags.Undefined))).length > 1) {
      if (registry === targets) return { target, confidence: "inferred" };
      return;
    }
    return { target, confidence: "resolved" };
  }
  // A unique method on an unknown receiver remains a hint. Never walk
  // through that hint to derive an indirect path.
  const method = ts.isPropertyAccessExpression(expression) ? expression.name.text :
    ts.isElementAccessExpression(expression) && ts.isStringLiteral(expression.argumentExpression)
      ? expression.argumentExpression.text : null;
  if (registry === targets && !symbol && method) {
    const receiver = checker.getTypeAtLocation(expression.expression);
    const target = targets.get(methods.get(method));
    if (target && (receiver.flags & ts.TypeFlags.Any)) {
      return { target, confidence: "inferred" };
    }
  }
}

const intermediates = new Map();
let indirectCount = 0;
function visit(node, container, indirect) {
  if (report.limited) return;
  if (ts.isFunctionLike(node) && node.body) container = node;
  let expr;
  if (ts.isCallExpression(node) || ts.isNewExpression(node)) expr = node.expression;
  if (ts.isJsxSelfClosingElement(node) || ts.isJsxOpeningElement(node)) expr = node.tagName;
  if (expr) {
    const match = resolve(node, expr, indirect ? intermediates : targets);
    if (match) {
      const file = node.getSourceFile();
      const site = ts.isPropertyAccessExpression(expr) ? expr.name : expr;
      const scope = container ? owner(container) : node;
      const location = { caller: container ? label(container) : "<module>",
        file: file.fileName.slice(1), line: lineAt(file, site.getStart(file)) };
      const bounds = { start: lineAt(file, scope.getStart(file)), end: lineAt(file, scope.end - 1) };
      if (indirect) {
        for (const { target, change, via } of match.target) {
          if (intermediates.get(container) === match.target || targets.get(container) === target) continue;
          if (++indirectCount > 1000) { report.limited = true; return; }
          report.calls.push({ ...location, ...bounds, callee: target.name, change, via, confidence: "resolved" });
        }
      } else {
        for (const change of match.target.ids) {
          report.calls.push({ ...location, ...bounds, callee: match.target.name, confidence: match.confidence, change });
          if (container && match.confidence === "resolved" && targets.get(container) !== match.target) {
            const entries = intermediates.get(container) || [];
            entries.push({ target: match.target, via: location, change });
            intermediates.set(container, entries);
            intermediates.set(scope, entries);
          }
        }
      }
    }
  }
  ts.forEachChild(node, child => visit(child, container, indirect));
}
for (const source of valid) visit(source, null, false);
if (intermediates.size) for (const source of valid) visit(source, null, true);
process.stdout.write(JSON.stringify(report));
