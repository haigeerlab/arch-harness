package main

import (
	"encoding/json"
	"flag"
	"go/ast"
	"go/parser"
	"go/token"
	"io/fs"
	"os"
	"path/filepath"
	"strconv"
	"strings"
)

type finding struct {
	Code    string `json:"code"`
	File    string `json:"file"`
	Line    int    `json:"line"`
	Message string `json:"message"`
	FixHint string `json:"fixHint"`
}

var forbiddenImports = map[string]bool{
	"os": true, "os/exec": true, "os/signal": true, "io/fs": true, "io/ioutil": true,
	"net": true, "net/http": true, "database/sql": true, "syscall": true, "plugin": true,
}

func isBoundaryImport(pkg string, extra map[string]bool) bool {
	if forbiddenImports[pkg] || extra[pkg] {
		return true
	}
	for _, seg := range strings.Split(pkg, "/") {
		if seg == "adapters" || seg == "cli" {
			return true
		}
	}
	return false
}

func isErrNotNil(expr ast.Expr) bool {
	bin, ok := expr.(*ast.BinaryExpr)
	if !ok || bin.Op != token.NEQ {
		return false
	}
	lx, lOk := bin.X.(*ast.Ident)
	rx, rOk := bin.Y.(*ast.Ident)
	return lOk && rOk && ((lx.Name == "err" && rx.Name == "nil") || (lx.Name == "nil" && rx.Name == "err"))
}

type stringSliceFlag []string

func (s *stringSliceFlag) String() string { return strings.Join(*s, ",") }
func (s *stringSliceFlag) Set(v string) error {
	*s = append(*s, v)
	return nil
}

func isWithinRoot(root, candidate string) bool {
	rel, err := filepath.Rel(root, candidate)
	return err == nil && rel != ".." && !strings.HasPrefix(rel, ".."+string(filepath.Separator))
}

func main() {
	var repoRoot string
	var dirs, forbids stringSliceFlag
	flag.StringVar(&repoRoot, "repo", ".", "Repository root path")
	flag.Var(&dirs, "dir", "Absolute directory to scan (repeatable)")
	flag.Var(&forbids, "forbid", "Extra forbidden import path (repeatable)")
	flag.Parse()

	resolvedRoot, rerr := filepath.EvalSymlinks(repoRoot)
	if rerr != nil {
		resolvedRoot = repoRoot
	}
	extra := map[string]bool{}
	for _, p := range forbids {
		if s := strings.TrimSpace(p); s != "" {
			extra[s] = true
		}
	}

	out := []finding{}
	fset := token.NewFileSet()
	for _, dir := range dirs {
		if strings.TrimSpace(dir) == "" {
			continue
		}
		_ = filepath.WalkDir(dir, func(path string, d fs.DirEntry, err error) error {
			if err != nil {
				out = append(out, finding{"GO_WALK_ERROR", filepath.ToSlash(path), 1, err.Error(), "Ensure directory entries are readable"})
				return nil
			}
			if d.IsDir() || !strings.HasSuffix(path, ".go") || strings.HasSuffix(path, "_test.go") {
				return nil
			}
			target := path
			if d.Type()&fs.ModeSymlink != 0 {
				resolved, serr := filepath.EvalSymlinks(path)
				if serr != nil || !isWithinRoot(resolvedRoot, resolved) {
					out = append(out, finding{"GO_PATH_INVALID", filepath.ToSlash(path), 1, "Symlinked Go file escapes repository root or cannot be resolved", "Remove escaping or broken symlink"})
					return nil
				}
				target = resolved
			}
			rel, relErr := filepath.Rel(resolvedRoot, target)
			if relErr != nil || !isWithinRoot(resolvedRoot, target) {
				out = append(out, finding{"GO_PATH_INVALID", filepath.ToSlash(path), 1, "Go file escapes repository root", "Keep files inside the repository root"})
				return nil
			}
			rel = filepath.ToSlash(rel)
			file, perr := parser.ParseFile(fset, target, nil, 0)
			if perr != nil {
				out = append(out, finding{"GO_PARSE_ERROR", rel, 1, perr.Error(), "Fix Go syntax error"})
				return nil
			}
			for _, imp := range file.Imports {
				pkg, _ := strconv.Unquote(imp.Path.Value)
				if isBoundaryImport(pkg, extra) {
					out = append(out, finding{"GO_CORE_FORBIDDEN_IMPORT", rel, fset.Position(imp.Pos()).Line, "Forbidden import '" + pkg + "' in core package", "Move side effects to adapters/ and pass interfaces or data into core"})
				}
			}
			ast.Inspect(file, func(n ast.Node) bool {
				stmt, ok := n.(*ast.IfStmt)
				if ok && stmt.Else == nil && len(stmt.Body.List) == 0 && isErrNotNil(stmt.Cond) {
					out = append(out, finding{"GO_EMPTY_ERR_BRANCH", rel, fset.Position(stmt.Pos()).Line, "Empty `if err != nil {}` branch silently ignores error", "Handle or return the error explicitly"})
				}
				return true
			})
			return nil
		})
	}
	_ = json.NewEncoder(os.Stdout).Encode(out)
}
