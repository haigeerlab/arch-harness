# ADR-001: 锁定 Python >= 3.10 纯标准库与 `core/` 零 I/O 纯判定核

## Status
Accepted

## Date
2026-12-20

## Context
`arch-harness` 需要作为通用软件工程护栏主板嵌入前端、后端、CLI 与多语言仓库的本地开发与 CI 环境。如果主板内核引入第三方 Python 运行依赖或把文件系统/子进程 I/O 混入判定逻辑，会带来安装失败、供应链风险、跨平台环境脆弱以及单测难以确定性复现等问题。

## Decision
1. 主板内核锁定 `Python >= 3.10` 纯标准库，零第三方运行依赖（`pyproject.toml` 不声明运行时依赖）。
2. 采用严格单向三层边界：
   - `src/arch_harness/core/` 为纯判定核：禁止导入 `adapters`、`cli`、`subprocess`、`os`、`shutil`，禁止 `Path.resolve()` 与任何磁盘读写。
   - `src/arch_harness/adapters/` 为薄 I/O 适配壳：统一收敛 `Path.resolve()` + `is_relative_to` 防 symlink 逃逸、`git diff` 基线解析与子进程超时 `killpg` 整组清理。
   - `src/arch_harness/cli/` 为薄入口壳：全部子命令共享前置协议预检。

## Alternatives Considered

### 引入 Pydantic / Click / PyYAML 等第三方库
- 优点：CLI 解析与 Schema 校验代码更少。
- 缺点：新增安装依赖步骤与供应链审计负担，无法在裸 Python 环境直接以 `PYTHONPATH=src python3 -m arch_harness` 零成本启动。
- 否决原因：护栏主板越薄、依赖越少，越容易在异构项目和 CI 中稳定运行。

### 将规则判断直接写在 CLI / Shell 脚本中
- 优点：初期开发快。
- 缺点：I/O 与业务逻辑耦合，难以做纯输入输出双链路单测，跨平台兼容性差。
- 否决原因：长期维护成本高且容易出现静默误判。

## Consequences
- 任何满足 `Python >= 3.10` 且有 `git` 的环境可直接运行主板内核，无需额外安装包。
- `core/` 的全部判定（`manifest`、`floor`、`structure`、`gate_policy`、`test_plan_rules`、`evolve_rules`）均可注入纯数据结构与 `--today` 实现 100% 确定性单测。
- 代价是需要自行维护紧凑的 Schema 校验与参数解析代码。
