# AGENTS.md — `arch-harness` AI 导航地图

> `haigeerlab/arch-harness`（M1 主板内核）：`Python >= 3.10` 纯标准库，零三方运行依赖。

## 基准文档索引

- 产品与范围：[PRD.md](./docs/PRD.md)
- 唯一字段/退出码/诊断码字典：[GLOSSARY.md](./docs/GLOSSARY.md)
- 技术拓扑与实现算法：[ARCHITECTURE.md](./docs/ARCHITECTURE.md)
- 状态机与生命周期流转：[FLOWS-AND-STATES.md](./docs/FLOWS-AND-STATES.md)
- 架构决策记录（ADR）：[decisions/README.md](./docs/decisions/README.md)
- 自治红线（A 档受保护）：[CONSTRAINTS.md](./CONSTRAINTS.md)
- 安全说明与防护边界：[SECURITY.md](./SECURITY.md)
- 自举协议配置：[.harness/manifest.json](./.harness/manifest.json)
- 第 3 层扩展槽位规范：[EXTENSION-PORT.md](./extensions/EXTENSION-PORT.md)
- 10 分钟接入指南：[QUICKSTART.md](./docs/QUICKSTART.md)
- 第 3 层扩展编写指南：[EXTENSION-GUIDE.md](./docs/EXTENSION-GUIDE.md)
- 开源贡献指南：[CONTRIBUTING.md](./CONTRIBUTING.md)

## 目录分层与硬边界

- `src/arch_harness/core/`：**纯判定核**。禁止导入 `adapters`、`cli`、`subprocess`、`os`、`shutil`，禁止 `Path.resolve()` 与磁盘读写。
- `src/arch_harness/adapters/`：**薄 I/O 适配壳**。统一收敛 `Path.resolve()` + `is_relative_to` 防 symlink 逃逸、`git diff` 与子进程超时 `killpg` 清理。
- `src/arch_harness/cli/`：**薄入口壳**。全部子命令（`doctor`/`floor`/`structure`/`gate`/`init`/`check`/`evolve`/`ext`）共享同一前置协议或环境预检。
- `extensions/`：第 3 层生态扩展（`ext-js-ts`/`ext-python`/`ext-go`），随安装包内置并由 `arch-harness ext` 跨仓调用。
- `tests/`：正反双链路单测与跨语言夹具（含纯 PHP 夹具 `tests/fixtures/php_sample/`）。

## 常用检查命令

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

## 变更与提交纪律

- 提交说明、PR 标题与正文使用中文并带类型前缀（`feat:`/`fix:`/`docs:`/`test:`/`chore:`）；代码与注释使用英文。
- 严禁在本公开仓库写入本机路径、用户名或私有业务代号。
- 修改 `CONSTRAINTS.md` 或放宽 `.harness/manifest.json` 裁判字段前必须停下等待人工拍板。
- 严禁修改现有协作插件（`autopilot`、`spec-guard`、`delegate`、`kb`）。
