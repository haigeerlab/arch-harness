# arch-harness

AI 时代的通用软件工程护栏主板（`haigeerlab/arch-harness`）：以 **`Python >= 3.10` 纯标准库（零三方运行依赖）** 管理协议、传感器核与脚手架自生长，不替代各语言原生编译器、构建器或测试框架。

## 核心能力（M1 + M3a）

| 子命令 | 职责 |
|---|---|
| `arch-harness doctor [--repo <path>] [--json]` | 共享前置预检：校验 Python >= 3.10、`git` 可用性与 `.harness/manifest.json` Schema v1 |
| `arch-harness floor [--base <ref>] [--repo <path>] [--json]` | Diff 防偷懒传感器：A 档 `protectedPaths` 拦截、`manifest.json` 字段级权限、6 语言压制注释、密钥脱敏检测、启发式告警 |
| `arch-harness structure [--repo <path>] [--today YYYY-MM-DD] [--json]` | 结构传感器：文档预算/断链、新单元未登记、幽灵单元、门禁晋级联动、死豁免反检（含目标缺失与未知规则 Fail-Closed） |
| `arch-harness gate [--only <name>] [--timeout <sec>] [--repo <path>] [--json]` | 分期门禁调度器：执行 `gates.<name>.command`（支持 `string[]` 或 `string`），强制超时与进程组清理，识别合法 `exit 77` |
| `arch-harness init --languages <lang> [--shape single\|workspace] [--dry-run] [--with-docs] [--json]` | 最小脚手架初始化：生成并自检 Schema v1 `.harness/manifest.json`，遇已有文件拒绝覆盖，防御 symlink 逃逸 |
| `arch-harness check [--base <ref>] [--today YYYY-MM-DD] [--only <name>\|--skip-gates] [--json]` | 聚合体检：按 `doctor → structure → floor → gate` 顺序执行并输出统一 4 态报告与 `steps` |
| `arch-harness evolve [--today YYYY-MM-DD] [--expiring-within <days>] [--json]` | 只读演进提案：基于结构结果与临期/预算压力生成 `required`/`advisory` 提案，绝不自动改盘 |

## 统一退出码

| 退出码 | 状态 | 含义 |
|---|---|---|
| `0` | `PASS` / `SKIPPED` | 检查通过（或目标门禁均为 `deferred` 合法跳过） |
| `1` | `FAIL` | 阻断级违规命中、启用门禁失败或错误返回 `77` |
| `2` | `PROTOCOL_ERROR` | 运行环境不达标、`manifest.json` 缺失或 Schema 非法、CLI 协议参数错误 |
| `77` | `SKIPPED`（仅子进程） | 仅允许 `status == "deferred"` 的门禁子进程返回 |

## 三层架构与文档

- [PRD v1.1](./docs/PRD.md) · [GLOSSARY v1.0](./docs/GLOSSARY.md) · [ARCHITECTURE v1.0](./docs/ARCHITECTURE.md)
- [AI 地图](./AGENTS.md) · [自治红线](./CONSTRAINTS.md) · [扩展槽位规范](./extensions/EXTENSION-PORT.md) · [M2 `ext-js-ts`](./extensions/ext-js-ts/README.md)

## 快速验证（自举）

```bash
python3 -m unittest discover -s tests -t . -v
ruff check src tests
PYTHONPATH=src python3 -m arch_harness doctor --json
PYTHONPATH=src python3 -m arch_harness structure --json
PYTHONPATH=src python3 -m arch_harness floor --json
PYTHONPATH=src python3 -m arch_harness gate --json
PYTHONPATH=src python3 -m arch_harness check --json
PYTHONPATH=src python3 -m arch_harness evolve --json
```
