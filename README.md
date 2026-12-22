# arch-harness

AI 时代的通用软件工程护栏主板（`haigeerlab/arch-harness`）：以 **`Python >= 3.10` 纯标准库（零三方运行依赖）** 管理 `.harness/manifest.json` 协议、语言无关传感器核与脚手架自生长，不替代各语言原生编译器、构建器或测试框架。

## 为什么选择 `arch-harness`

- **极薄极硬**：内核零三方运行依赖，`core/` 绝对 0 I/O，`adapters/` 收敛 symlink 防御与子进程 `killpg` 清理，`cli/` 共享前置预检 Fail-Closed。
- **自愈式报错**：全子命令支持 `--json` 输出统一 4 态报告（`PASS` / `FAIL` / `SKIPPED` / `PROTOCOL_ERROR`），每条诊断附带结构化 `fixHint` 与唯一 `action`（`AUTO_FIXABLE` / `PLAN_UPDATE` / `STOP_AND_ASK_HUMAN`）。
- **三层松耦合**：语言无关传感器核（L1）→ 可插拔架构蓝图（L2：`slgh` / `contract-core`）→ 声明式生态扩展（L3：已实装 [`ext-js-ts`](./extensions/ext-js-ts/README.md) / [`ext-python`](./extensions/ext-python/README.md) / [`ext-go`](./extensions/ext-go/README.md)），零改动兼容既有 `CONSTRAINTS.md` 与 `spec/CAPABILITY-MAP.md`。

## 1 分钟快速开始

```bash
# 从 GitHub 安装（或免安装使用 PYTHONPATH=src python3 -m arch_harness）
python3 -m pip install git+https://github.com/haigeerlab/arch-harness.git

# 在你的 Git 仓库预览并初始化（不覆盖已有文件）
arch-harness init --shape single --blueprint contract-core --languages py --with-docs --dry-run --json
arch-harness init --shape single --blueprint contract-core --languages py --with-docs --json

# 运行聚合体检与只读演进提案
arch-harness check --json
arch-harness evolve --json
```

完整单包 / 多包接入与 CI 集成见 **[10 分钟接入指南（QUICKSTART）](./docs/QUICKSTART.md)**。

## 核心子命令

| 子命令 | 职责 |
|---|---|
| `arch-harness doctor [--repo <path>] [--json]` | 共享前置预检：校验 `Python >= 3.10`、`git` 可用性与 `.harness/manifest.json` Schema v1 |
| `arch-harness floor [--base <ref>] [--repo <path>] [--json]` | Diff 防偷懒传感器：A 档 `protectedPaths` 拦截、`manifest.json` 字段级权限、7 语言压制注释、密钥脱敏检测、启发式告警 |
| `arch-harness structure [--repo <path>] [--today YYYY-MM-DD] [--json]` | 结构传感器：文档预算/断链、新单元未登记、幽灵单元、门禁晋级联动、死豁免反检（含目标缺失与未知规则 Fail-Closed） |
| `arch-harness gate [--only <name>] [--timeout <sec>] [--repo <path>] [--json]` | 分期门禁调度器：执行 `gates.<name>.command`（支持 `string[]` 或 `string`），强制超时与进程组清理，识别合法 `exit 77` |
| `arch-harness init --languages <lang> [--shape single\|workspace] [--profile lite\|standard\|strict] [--dry-run] [--with-docs] [--json]` | 最小脚手架初始化：生成并自检 Schema v1 `.harness/manifest.json`，遇已有文件拒绝覆盖，内核级 `dir_fd + O_NOFOLLOW` 防逃逸 |
| `arch-harness ext list\|path\|run <ext> <tool> [-- <args...>]` | 跨仓第 3 层扩展调度：发现并执行随包分发的 `ext-js-ts` / `ext-python` / `ext-go` 工具，独立进程组超时清理并透传退出码 |
| `arch-harness check [--base <ref>] [--today YYYY-MM-DD] [--only <name>\|--skip-gates] [--json]` | 聚合体检：按 `doctor → structure → floor → gate` 顺序执行并输出统一 4 态报告与 `steps` |
| `arch-harness evolve [--today YYYY-MM-DD] [--expiring-within <days>] [--json]` | 只读演进提案：基于结构结果与临期/预算压力生成 `required`/`advisory` 提案，绝不自动改盘 |

> **安全提醒**：严禁对未审查外部 PR 直接运行 `gate` 或完整 `check`（应先用 `check --skip-gates` 仅执行只读静态检查）。

## 统一退出码

| 退出码 | 状态 | 含义 |
|---|---|---|
| `0` | `PASS` / `SKIPPED` | 检查通过（或目标门禁均为 `deferred` 合法跳过） |
| `1` | `FAIL` | 阻断级违规命中、启用门禁失败或错误返回 `77` |
| `2` | `PROTOCOL_ERROR` | 运行环境不达标、`manifest.json` 缺失或 Schema 非法、CLI 协议参数错误 |
| `77` | `SKIPPED`（仅子进程） | 仅允许 `status == "deferred"` 的门禁子进程返回 |

## 文档与扩展生态

- **快速上手**：[10 分钟接入指南（QUICKSTART）](./docs/QUICKSTART.md) · [贡献指南（CONTRIBUTING）](./CONTRIBUTING.md) · [变更日志（CHANGELOG）](./CHANGELOG.md)
- **设计基准**：[PRD.md](./docs/PRD.md) · [GLOSSARY.md](./docs/GLOSSARY.md) · [ARCHITECTURE.md](./docs/ARCHITECTURE.md) · [FLOWS-AND-STATES.md](./docs/FLOWS-AND-STATES.md) · [ADR 索引](./docs/decisions/README.md)
- **治理契约**：[AI 地图](./AGENTS.md) · [自治红线](./CONSTRAINTS.md) · [安全说明](./SECURITY.md)
- **扩展生态**：[扩展槽位规范](./extensions/EXTENSION-PORT.md) · [扩展编写指南](./docs/EXTENSION-GUIDE.md) · [`ext-js-ts`](./extensions/ext-js-ts/README.md) · [`ext-python`](./extensions/ext-python/README.md) · [`ext-go`](./extensions/ext-go/README.md)

## 快速验证（自举）

```bash
ruff check src tests
python3 -m unittest discover -s tests -t . -v
PYTHONPATH=src python3 -m arch_harness doctor --json
PYTHONPATH=src python3 -m arch_harness structure --json
PYTHONPATH=src python3 -m arch_harness floor --json
PYTHONPATH=src python3 -m arch_harness gate --json
PYTHONPATH=src python3 -m arch_harness check --json
PYTHONPATH=src python3 -m arch_harness evolve --json
```

## License

本项目采用 [MIT License](./LICENSE) 开源。
