# 贡献指南（CONTRIBUTING）

感谢关注 `haigeerlab/arch-harness`！在提交 Issue 或 Pull Request 前，请确认以下核心约定。

## 1. 运行时与分层硬红线

- **零三方运行依赖**：主板内核锁定 `Python >= 3.10` 纯标准库，严禁引入三方运行时依赖，也严禁使用 `Python 3.11+` 独占标准库 API。
- **SLGH 单向三层边界**（由 `tests/test_arch_invariants.py` 的 AST 检查强制守护）：
  - `src/arch_harness/core/`：纯判定核，**绝对 0 I/O**（禁止导入 `adapters`/`cli`/`subprocess`/`os`/`shutil`/`pathlib`，禁止 `open()`/`resolve()`）；
  - `src/arch_harness/adapters/`：薄 I/O 适配壳（统一防 symlink 逃逸、`git diff`、子进程 `killpg` 与独占写盘）；
  - `src/arch_harness/cli/`：薄入口壳（共享前置环境/协议预检与退出码映射）。
- **零入侵生态插件**：不修改 `autopilot` / `spec-guard` / `delegate` / `kb`，仅只读兼容 `CONSTRAINTS.md` 与 `spec/CAPABILITY-MAP.md`。
- **第 3 层扩展规范**：新增语言/框架扩展请遵循 [EXTENSION-GUIDE.md](./docs/EXTENSION-GUIDE.md)，保持 `src/arch_harness/` 零改动。

## 2. 提交、PR 与脱敏规范

- 提交说明、PR 标题与正文一律使用中文，首行带类型前缀（`feat:` / `fix:` / `docs:` / `test:` / `chore:`）；代码与代码注释使用英文。
- 公开仓库严禁提交本机绝对路径、用户名、明文密钥或任何私有业务项目代号。
- 修改 `CONSTRAINTS.md` 或放宽 `.harness/manifest.json` 的 A 档裁判字段，须先停下说明理由并等待维护者明确拍板。

## 3. 提交前本地必跑校验

在独立分支开发，提交 PR 前请确认以下命令全部通过：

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

新增或修改文档时，请确认所有相对 Markdown 链接有效（`tests/test_quickstart_onboarding.py` 会自动校验）。
