# `ext-python`（薄型第 3 层 Python 生态扩展）

> 遵循薄型适配原则：纯度检查直接依赖 Python 3.10+ 标准库 `ast`（零正则解析器），工具链检查仅薄桥接原生 `ruff` / `mypy` / `pyright` / `bandit` / `unittest`，统一输出 `0 / 1 / 2 / 77` 与 4 态 JSON。

## 工具清单

| 工具 | 入口 | 核心职责 |
|---|---|---|
| `check-py-purity` | `bin/check_py_purity.py` | 基于 `ast` 校验 `core/` 0 I/O（禁 I/O 库导入、`pathlib.Path`、`adapters`/`cli` 逆向导入、`open()`/`.resolve()` 与空宽泛 `except`） |
| `check-py-toolchain` | `bin/check_py_toolchain.py` | 薄桥接 `ruff` / `mypy` / `pyright` / `bandit` / `unittest`（缺失工具时 `--deferred` 返 `77`，否则返 `2`） |

## 跨仓调用示例

```bash
arch-harness ext run ext-python check-py-purity -- --repo . --json
arch-harness ext run ext-python check-py-toolchain -- --repo . --checks ruff,unittest --json
```

## 实践经验（适配器拆分与跨版本路径校验）

- **适配器按职责拆文件**：在服务/CLI 适配层按仓储、鉴权、HTTP 路由、解析等职责拆分为独立文件（建议单文件 `<= 350` 行），避免单文件膨胀。
- **Python 3.13+ 软链循环校验**：Python 3.13 中 `Path.resolve(strict=False)` 对循环软链不再抛 `RuntimeError`，对已存在路径/软链做防逃逸校验时应使用 `Path.resolve(strict=True)` 并同时捕获 `(OSError, RuntimeError)`（保持 Python 3.10–3.13 Fail-Closed 行为一致）。

模板配置见 [templates/single.manifest.json](./templates/single.manifest.json)。
