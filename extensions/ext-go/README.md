# `ext-go`（薄型第 3 层 Go 生态扩展）

> 遵循薄型适配原则：纯度检查直接调用 Go 标准库 `go/parser` + `go/ast`（零正则解析器），工具链检查仅薄桥接原生 `gofmt` / `go vet` / `go test -race` / `govulncheck`，统一输出 `0 / 1 / 2 / 77` 与 4 态 JSON。

## 工具清单

| 工具 | 入口 | 核心职责 |
|---|---|---|
| `check-go-purity` | `bin/check_go_purity.py` + `astcheck/main.go` | 基于真实 Go AST 校验 `internal/core/` 纯度（禁 OS/网络/SQL 与 `adapters`/`cli` 导入，禁空 `if err != nil {}`） |
| `check-go-toolchain` | `bin/check_go_toolchain.py` | 薄桥接 `gofmt` / `go vet` / `go test -race` / `govulncheck`（缺失工具时 `--deferred` 返 `77`，否则返 `2`） |

## 跨仓调用示例

```bash
arch-harness ext run ext-go check-go-purity -- --repo . --json
arch-harness ext run ext-go check-go-toolchain -- --repo . --checks gofmt,vet,test-race --json
```

模板配置见 [templates/single.manifest.json](./templates/single.manifest.json)。
