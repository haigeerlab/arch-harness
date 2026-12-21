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

## 实践经验（混编仓隔离与拆分）

- **多语言混编仓 `--target` 作用域隔离**：当仓库同时包含 Go 与前端目录（如 `node_modules/`）时，`gofmt` 与 `vet` / `test-race` 建议显式传入 `--target` 限定扫描范围，避免遍历 `node_modules/` 等非业务目录或误扫依赖包内携带的 `.go` 文件：

  ```bash
  arch-harness ext run ext-go check-go-toolchain -- --repo . --checks gofmt --target internal --target cmd
  arch-harness ext run ext-go check-go-toolchain -- --repo . --checks vet,test-race --target ./internal/... --target ./cmd/...
  ```

- **适配器按职责拆文件**：在服务/CLI 适配层中按职责拆分独立文件（建议单文件 `<= 350` 行），避免 HTTP 路由、存储层与进程管理堆入单个巨型文件。

模板配置见 [templates/single.manifest.json](./templates/single.manifest.json)。
