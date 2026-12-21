# `arch-harness` 10 分钟接入指南（QUICKSTART）

本指南帮助你在满足前置条件的新仓库或存量仓库中，**10 分钟内**完成 `arch-harness` 协议接入、全套传感器验证与 CI 集成。

---

## 1. 前置条件

- `Python >= 3.10`（纯标准库运行，**零三方运行依赖**）
- `git`（且目标目录位于有效 Git 工作树内）

## 2. 安装或免安装调用

目前可通过源码安装或直接通过 `PYTHONPATH` 调用（尚未发布至 PyPI）：

```bash
# 方式 A：从 GitHub 直接安装
python3 -m pip install git+https://github.com/haigeerlab/arch-harness.git

# 方式 B：克隆后可编辑安装
python3 -m pip install -e .

# 方式 C：免安装直接调用（以下示例若未安装可替换为该前缀）
PYTHONPATH=src python3 -m arch_harness doctor --json
```

---

## 3. 场景 A：单包 / CLI / 服务仓（`single`，约 3 分钟）

进入你的目标 Git 仓库根目录后执行：

```bash
# 第 1 步：预览初始化计划（零写盘，且会预检 symlink 与冲突）
arch-harness init \
  --repo . \
  --shape single \
  --blueprint contract-core \
  --languages py \
  --gate test="python3 -m unittest" \
  --with-docs \
  --dry-run \
  --json

# 第 2 步：确认计划无误后实际落盘（去掉 --dry-run）
arch-harness init \
  --repo . \
  --shape single \
  --blueprint contract-core \
  --languages py \
  --gate test="python3 -m unittest" \
  --with-docs \
  --json

# 第 3 步：提交 .harness/manifest.json 后运行全套传感器
git add .harness/manifest.json
git commit -m "chore: 接入 arch-harness 协议配置"
arch-harness doctor --json
arch-harness structure --json
arch-harness floor --json
arch-harness gate --json
arch-harness check --json
arch-harness evolve --json
```

安全说明：
- 若 `.harness/manifest.json` 已存在，`init` 即使带 `--dry-run` 也会返回 `INIT_TARGET_EXISTS`（退出码 `1`），绝不静默覆盖；
- `--with-docs` 仅在缺失时生成符合预算的最小 `AGENTS.md` 与 `CONSTRAINTS.md`，已存在的文件自动标为 `skipped_exists` 并保留原样；
- `--profile lite|standard|strict` 支持分档接入：`lite` 最小配置（默认不生文档且 `protectedPaths: []`）、`standard`（默认，保持最小受保护基线）、`strict`（自动补齐 `AGENTS.md`/`CONSTRAINTS.md`/`spec/CAPABILITY-MAP.md` 与 `lint`/`test`/`security` 占位 `deferred` 门禁）；
- `arch-harness ext list|path|run` 跨仓调用随包分发的第 3 层扩展（`ext-js-ts` / `ext-python` / `ext-go`），无需目标仓拷贝 `extensions/` 目录；
- `single` 形态的 `ruleKey` 按 `--rule-key` > `package.json`（自动去除 `@scope/` 前缀）/`pyproject.toml` `[project].name` / `go.mod` `module`（自动跳过 `/v2` 等主版本后缀） > 目录名顺序推导；
- `floor` 放行首次建仓新增受保护文件（如初始创建 `CONSTRAINTS.md`，其新增行仍照常接受密钥与压制扫描），但提交入库后的任何修改、删除或重命名均触发 A 档 `FLR_PROTECTED_PATH_TOUCHED` 拦截；
- `--gate NAME=COMMAND` 无 shell 元字符时自动拆为推荐的 `string[]`（argv 直传），含管道/重定向等元字符时保留为 `string`（经 `/bin/sh -c` 执行）。

---

## 4. 场景 B：多包 Monorepo（`workspace`，约 5 分钟）

对于包含 `packages/*` 或 `apps/*` 等子目录的多包仓库：

```bash
arch-harness init \
  --repo . \
  --shape workspace \
  --blueprint slgh \
  --unit-roots 'packages/*,apps/*' \
  --languages ts \
  --deferred-gate size=shell \
  --dry-run \
  --json
```

- `init` 会自动发现 `unitRoots` 下的真实子目录（跳过隐藏目录与 `node_modules`/`dist`/`build` 等缓存目录），并为每个单元生成唯一的 `ruleKey`；
- 如需自定义目录范围，可重复传 `--unit <path>`；若未发现任何单元，`init` 将 Fail-Closed 返回退出码 `2`；
- JS/TS 生态的单元能力混搭 ESLint 模板、语义级防偷懒、覆盖率高水位棘轮与幽灵配置反检，详见 [ext-js-ts/README.md](../extensions/ext-js-ts/README.md)。

---

## 5. 日常协作、CI 集成与退出码

### 5.1 最小 GitHub Actions 示例

```yaml
name: harness
on:
  pull_request:
  push:
    branches: [main]
jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
      - uses: actions/setup-python@v5
        with:
          python-version: "3.10"
      - run: python3 -m pip install git+https://github.com/haigeerlab/arch-harness.git
      - name: PR read-only static checks
        if: github.event_name == 'pull_request'
        run: arch-harness check --skip-gates --base origin/main --json
      - name: Trusted main full checks
        if: github.event_name == 'push'
        run: arch-harness check --base HEAD~1 --json
```

> **安全提醒**：严禁对未审查的外部 PR 直接运行 `gate` 或完整 `check`（二者会执行仓内配置的门禁命令）；上述示例在 `pull_request` 上默认使用 `--skip-gates` 仅跑只读静态检查，完整门禁仅在可信分支（如 `main` 的 `push`）或维护者审查后的受控流程中运行。

### 5.2 统一退出码与三档自愈动作

| 退出码 | 顶层 `status` | 含义 |
|---|---|---|
| `0` | `PASS` / `SKIPPED` | 检查通过（或目标门禁均为 `deferred` 合法跳过） |
| `1` | `FAIL` | 阻断级违规命中、启用门禁失败或错误返回 `77` |
| `2` | `PROTOCOL_ERROR` | Python 版本不足、缺 `git`、路径解析失败、`manifest.json` 非法或 CLI 参数错误 |
| `77` | `SKIPPED`（仅子进程） | 仅允许 `status == "deferred"` 的门禁子进程返回；`enabled` 门禁返 `77` 直接判 `FAIL` |

每条诊断均附带 `fixHint` 与唯一 `action`：
- `AUTO_FIXABLE`（C 档）：确定性机械修复后重跑验证；
- `PLAN_UPDATE`（B 档）：随模块计划更新单元登记、门禁晋级或删除死豁免；
- `STOP_AND_ASK_HUMAN`（A 档）：涉及 `protectedPaths`、裁判字段放宽或未知豁免规则，必须停下等待人工拍板。

---

## 6. 与既有协作文件零侵入协同

- `CONSTRAINTS.md`（若存在）：自动校验 `<= 40` 行且规则条数 `<= 15`，并默认纳入 `protectedPaths` 监控；
- `spec/CAPABILITY-MAP.md`（若存在）：仅只读解析状态列；当 `enableAtModule` 对应模块进入 `PASS` 后，若门禁仍为 `deferred`，`structure` 与 `evolve` 将阻断并提示晋级为 `enabled`。`init --profile strict` 默认生成同时兼容 `spec-guard` 严格解析器的 5 列表格（`Module id | Responsibility | Depends on | Milestone | Status` + `Build order:`）。

### 6.1 分阶段门禁与通用 `TEST-PLAN` 核销

- `.harness/manifest.json` 的 `gates.<name>` 支持可选 `stage` 字段（`"module"` 默认 / `"milestone"` / `"final"`），`floor` 禁止向后放宽阶段。
- 省略 `--stage` 保持全量运行；显式传入 `--stage module|milestone|final` 按 `module ⊂ milestone ⊂ final` 累积执行，被跳过的更高阶段门禁记入 `unverified[]`。
- 通用语言无关模板位于 [TEST-PLAN.template.md](../src/arch_harness/templates/TEST-PLAN.template.md)（随安装包分发）；若仓库存在 `docs/TEST-PLAN.md`，`check --stage milestone|final` 自动执行只读契约核销（不强绑 `commitSha == HEAD`）。
- 截图/按需录屏二进制严禁入 Git（推荐落盘 `.harness/evidence/` 并加入 `.gitignore`）；本地交付前可额外传 `--verify-evidence` 核验媒体文件存在且非空，CI 默认不阻断。

---

## 7. 开工前置：跨栈兼容版本基线默认预设与视口契约

> 本节为立项流程与模板契约（不会修改 `arch-harness init` 主板逻辑）。详细填写表与机器配置核销清单见 [COMPATIBILITY-AND-TARGET.template.md](../extensions/ext-js-ts/templates/COMPATIBILITY-AND-TARGET.template.md)。

| 软件形态 | 默认预设（未指定时生效） | 机器配置文件 |
|---|---|---|
| **Web 产品** | `Chrome >= 114, Edge >= 114, Safari >= 16.4, Firefox >= 115`（Baseline Widely Available） | `browserslist` / `build.target` / `tsconfig` |
| **桌面端** | `macOS >= 13`, `Windows 10 21H2+`, `Ubuntu 22.04+`（Tauri/Wails WKWebView 锚定 Safari） | `wails.json` / `tauri.conf.json` / Electron + `browserslist` |
| **移动 App** | `iOS >= 16`, `Android API >= 29`（Android 10） | `IPHONEOS_DEPLOYMENT_TARGET` / `minSdkVersion` |
| **后端 / CLI / SDK** | `Node >= 20 LTS` / `Python >= 3.10` / `Go >= 1.22` / `Rust MSRV 1.80`（含 OS 与 DB 最低版） | `engines` / `requires-python` / `go.mod` / `rust-version` |

- Web/UI 项目立项须显式三选一 **`Viewport Profile`**（`desktop-only` / `mobile-first` / `responsive-dual`），验收视口与所选档位绑定；存量未声明项目默认沿用 `1440×900` + `375×812`。

完整字段与诊断码真值表见 [GLOSSARY.md](./GLOSSARY.md)，架构与算法见 [ARCHITECTURE.md](./ARCHITECTURE.md)。
