// Read one JSON snapshot from stdin. No module download or package hooks.
package main

import (
	"encoding/json"
	"fmt"
	"go/ast"
	"go/parser"
	"go/token"
	"go/types"
	"os"
	"path"
	"sort"
	"strings"
)

type span struct {
	File, Change string
	Start, End   int
}

type report struct {
	Invalid int    `json:"invalid"`
	Calls   []edge `json:"calls"`
	Limited bool   `json:"limited,omitempty"`
}

type site struct {
	Caller string `json:"caller"`
	File   string `json:"file"`
	Line   int    `json:"line"`
}

type edge struct {
	site
	Via        *site  `json:"via,omitempty"`
	Callee     string `json:"callee"`
	Change     string `json:"change"`
	Start      int    `json:"start"`
	End        int    `json:"end"`
	Confidence string `json:"confidence"`
}

type workspace struct {
	fset     *token.FileSet
	packages map[string][]*ast.File
	checked  map[string]*types.Package
	info     types.Info
	ranges   map[string][]span
}

// Resolve only modules in this snapshot. Detached dependencies are intentionally
// unavailable. The checker still produces bindings for names it can resolve.
func (w *workspace) Import(name string) (*types.Package, error) {
	p, seen := w.checked[name]
	if !seen && len(w.packages[name]) > 0 {
		w.checked[name] = nil // guard against cyclic imports
		config := types.Config{Importer: w, Error: func(error) {}, DisableUnusedImportCheck: true}
		p, _ = config.Check(name, w.fset, w.packages[name], &w.info)
		w.checked[name] = p
	}
	if p == nil {
		return nil, fmt.Errorf("unavailable package %s", name)
	}
	return p, nil
}

func packagePath(filename string, files map[string]string) string {
	dir := path.Dir(filename)
	for parent := dir; ; parent = path.Dir(parent) {
		if source, ok := files[path.Join(parent, "go.mod")]; ok {
			for _, line := range strings.Split(source, "\n") {
				f := strings.Fields(line)
				if len(f) >= 2 && f[0] == "module" {
					rel := strings.TrimPrefix(strings.TrimPrefix(dir, parent), "/")
					return path.Join(strings.Trim(f[1], "\""), rel)
				}
			}
			break
		}
		if parent == "." {
			break
		}
	}
	return "local/" + dir
}

func (w *workspace) changes(node ast.Node) []string {
	// Ignore //line directives. The report points to physical diff lines.
	start := w.fset.PositionFor(node.Pos(), false)
	end := w.fset.PositionFor(node.End(), false)
	var ids []string
	seen := map[string]bool{}
	for _, r := range w.ranges[start.Filename] {
		if r.Start <= end.Line && r.End >= start.Line && !seen[r.Change] {
			ids = append(ids, r.Change)
			seen[r.Change] = true
		}
	}
	return ids
}

func calleeName(x ast.Expr) (*ast.Ident, *ast.SelectorExpr) {
	for {
		switch t := x.(type) {
		case *ast.SelectorExpr:
			return t.Sel, t
		case *ast.Ident:
			return t, nil
		case *ast.IndexExpr:
			x = t.X
		case *ast.IndexListExpr:
			x = t.X
		case *ast.ParenExpr:
			x = t.X
		default:
			return nil, nil
		}
	}
}

func main() {
	var input struct {
		Files  map[string]string
		Ranges []span
	}
	if err := json.NewDecoder(os.Stdin).Decode(&input); err != nil {
		panic(err)
	}
	result := report{Calls: []edge{}}
	w := workspace{
		fset: token.NewFileSet(), packages: map[string][]*ast.File{},
		checked: map[string]*types.Package{}, ranges: map[string][]span{},
		info: types.Info{Defs: map[*ast.Ident]types.Object{}, Uses: map[*ast.Ident]types.Object{}},
	}
	for _, r := range input.Ranges {
		w.ranges[r.File] = append(w.ranges[r.File], r)
	}
	var filenames []string
	for f := range input.Files {
		if strings.HasSuffix(f, ".go") {
			filenames = append(filenames, f)
		}
	}
	sort.Strings(filenames)
	var files []*ast.File
	for _, name := range filenames {
		f, err := parser.ParseFile(w.fset, name, input.Files[name], parser.SkipObjectResolution)
		if err != nil {
			result.Invalid++
			continue
		}
		pkg := packagePath(name, input.Files)
		if strings.HasSuffix(f.Name.Name, "_test") {
			pkg += "_test"
		}
		w.packages[pkg] = append(w.packages[pkg], f)
		files = append(files, f)
	}
	var names []string
	for name := range w.packages {
		names = append(names, name)
	}
	sort.Strings(names)
	for _, name := range names {
		w.Import(name)
	}

	// A syntactic match is only a hint when a receiver type cannot be resolved.
	targets := map[*types.Func][]string{}
	methods := map[string][]*types.Func{}
	for _, file := range files {
		for _, d := range file.Decls {
			decl, ok := d.(*ast.FuncDecl)
			if !ok {
				continue
			}
			fn, _ := w.info.Defs[decl.Name].(*types.Func)
			if fn == nil {
				continue
			}
			if decl.Recv != nil {
				methods[fn.Name()] = append(methods[fn.Name()], fn)
			}
			if ids := w.changes(decl); len(ids) > 0 {
				targets[fn] = ids
			}
		}
	}
	type hop struct {
		target *types.Func
		change string
		via    site
	}
	intermediates := map[*types.Func][]hop{}
	indirectCount := 0
	scan := func(file *ast.File, indirect bool) {
		var parent *ast.FuncDecl
		var closureEnd token.Pos
		ast.Inspect(file, func(n ast.Node) bool {
			if result.Limited {
				return false
			}
			if d, ok := n.(*ast.FuncDecl); ok {
				parent = d
			}
			if literal, ok := n.(*ast.FuncLit); ok && literal.End() > closureEnd {
				closureEnd = literal.End()
			}
			call, ok := n.(*ast.CallExpr)
			if !ok {
				return true
			}
			name, sel := calleeName(call.Fun)
			if name == nil {
				return true
			}
			obj := w.info.Uses[name]
			fn, _ := obj.(*types.Func)
			confidence := "resolved"
			if fn != nil {
				fn = fn.Origin()
				if recv := fn.Type().(*types.Signature).Recv(); recv != nil && len(methods[name.Name]) == 1 {
					if iface, ok := recv.Type().Underlying().(*types.Interface); ok {
						candidate := methods[name.Name][0]
						t := candidate.Type().(*types.Signature).Recv().Type()
						if types.Implements(t, iface) || types.Implements(types.NewPointer(t), iface) {
							fn, confidence = candidate, "inferred"
						}
					}
				}
			} else if obj == nil && sel != nil && len(methods[name.Name]) == 1 {
				if x, ok := sel.X.(*ast.Ident); ok {
					if _, pkg := w.info.Uses[x].(*types.PkgName); pkg {
						return true
					}
				}
				fn = methods[name.Name][0]
				confidence = "inferred"
			}
			if (!indirect && len(targets[fn]) == 0) || (indirect && (confidence != "resolved" || len(intermediates[fn]) == 0)) {
				return true
			}
			caller := file.Name.Name + ".<init>"
			var outer *types.Func
			var owner ast.Node = call
			if parent != nil && call.End() <= parent.End() {
				caller = file.Name.Name + "." + parent.Name.Name
				if f, ok := w.info.Defs[parent.Name].(*types.Func); ok {
					caller = f.FullName()
					outer = f.Origin()
				}
				owner = parent
			}
			pos := w.fset.PositionFor(name.Pos(), false)
			record := edge{site: site{caller, pos.Filename, pos.Line}, Confidence: confidence,
				Start: w.fset.PositionFor(owner.Pos(), false).Line,
				End:   w.fset.PositionFor(owner.End(), false).Line}
			if indirect {
				for _, p := range intermediates[fn] {
					if outer == fn || outer == p.target || call.Pos() < closureEnd {
						continue
					}
					if indirectCount >= 1000 {
						result.Limited = true
						return false
					}
					indirectCount++
					via := p.via
					record.Via, record.Change, record.Callee = &via, p.change, p.target.FullName()
					result.Calls = append(result.Calls, record)
				}
			} else {
				for _, id := range targets[fn] {
					record.Change, record.Callee = id, fn.FullName()
					result.Calls = append(result.Calls, record)
					if outer != nil && outer != fn && confidence == "resolved" && call.Pos() >= closureEnd {
						intermediates[outer] = append(intermediates[outer], hop{fn, id, record.site})
					}
				}
			}
			return true
		})
	}
	for _, file := range files {
		scan(file, false)
	}
	if len(intermediates) > 0 {
		for _, file := range files {
			scan(file, true)
		}
	}
	if err := json.NewEncoder(os.Stdout).Encode(result); err != nil {
		panic(err)
	}
}
