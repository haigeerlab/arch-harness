# CHANGELOG

本文件记录 `haigeerlab/arch-harness` 的所有重要变更。格式遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 与语义化版本。

## [0.4.2] - 2026-12-26

### 修复

- 当 `TEST-PLAN.md` 中没有可识别的验收条目时，`milestone` 和 `final` 检查将 `test-plan` 标记为 `SKIPPED`，并在 `unverified` 中说明原因，避免空计划被误判为通过（#27）。

## [0.4.1] - 2026-12-26

补充测试计划模板规范并完成 `autopilot v2` 治理门禁接入与文档体系标准化：

### 优化

- **`TEST-PLAN.template.md` 升级**（#21）：主板与 `ext-js-ts` 模板同步补充下游影响面实跑、审写分离与轻量 Feature Map 条款。

### 工程与文档

- **接入 `autopilot v2` 与 `t4-guard` 门禁**（#22）：配置自动合并策略与 T4 防误操作保护。
- **核心文档标准化**（#23）：补齐 `FLOWS-AND-STATES.md`、ADR 与 `SECURITY.md` 并完成 L1 文档标准化。

## [0.4.0] - 2026-12-21

完成分阶段门禁、L1 通用 `TEST-PLAN` 核销、`spec-guard` 5 列能力图互通，以及 `protectedPaths` 通配与门禁失败脱敏输出增强：

### 新增

- **分阶段门禁、L1 通用 `TEST-PLAN` 与按需证据核销**（#19）：
  - `init --profile strict` 生成同时兼容 `spec-guard` 严格解析器与 `parse_passed_modules()` 的 5 列 `spec/CAPABILITY-MAP.md`（`Module id | Responsibility | Depends on | Milestone | Status` + `Build order:`，默认模块 ID 为 `core-slice`）。
  - `.harness/manifest.json` 的 `gates.<name>` 新增可选 `stage`（`module` 默认 / `milestone` / `final`）；`floor_rules.py` 按 `module < milestone < final` 拦截所有既有门禁（含 `deferred` 与 `enabled`）的阶段放宽或非法值。
  - 新增纯零 I/O 的 `core/test_plan_rules.py` 与随包分发的 L1 通用 `src/arch_harness/templates/TEST-PLAN.template.md`，并新增诊断码 `TP_ENTRY_UNRESOLVED` / `TP_REFERENCE_MISSING` / `TP_EVIDENCE_MISSING`。
  - `gate` 与 `check` 新增可选 `--stage module|milestone|final`（与 `--only` 互斥，遵循 F07 纯 JSON stdout）；`check` 新增本地 opt-in `--verify-evidence` 核验被 `.gitignore` 的媒体证据文件存在、非空且无 symlink 逃逸。
- **`protectedPaths` 目录前缀/单段通配与门禁失败脱敏 `outputTail`**（#18）：
  - 支持 `protectedPaths` 目录前缀与单段通配匹配规则，并同步更新 `docs/GLOSSARY.md`。
  - 门禁失败时附带先脱敏（含多行 PEM 私钥整块掩码）后截断（`<= 2048`）的 `outputTail`，方便排查失败根因且不泄露明文密钥。

## [0.3.1] - 2026-12-21

完成 UI 真浏览器自检闭环强化、共享原语去重瘦身与模板 Token 减重：

### 优化

- **UI 真浏览器自检闭环与缺工具 Fail-Closed 熔断**（#16）：在 `FRONTEND-UI-BASELINE.md` 与 `TEST-PLAN.template.md` 中强制要求「本地预览 → 真浏览器交互/双主题/多视口截图自检 → 原地修复复验 → 0 阻断进入 `MS-Final`」，缺工具或权限阻断时必须 `STOP_AND_ASK_HUMAN`，严禁静默标 `PENDING`/`BLOCKED` 直接交稿。
- **`ext-js-ts` 共享 I/O 原语去重与统一原型属性防护**：在 `lib/common.mjs` 抽离 `validateRepoDir` 与 `walkRepoEntries`（由 `check-ui-consistency.mjs` 与 `check-js-security.mjs` 复用），并将 `parseCliArgs` 参数存在性校验统一升级为 `Object.hasOwn`，消除重复胶水代码并同步防护所有 CLI 工具。
- **模板上下文 Token 瘦身**：精简 `TEST-PLAN.template.md` 冗余表述与重复示例表，完整保留全部核心章节、五象限、真浏览器自检、`SEC`/`REL` 与正向文档核销契约。

## [0.3.0] - 2026-12-21

完成需求与 UI 质量闭环升级及多包 Workspace 泛化验证，并将视觉审查发现的避坑条款回流至模板：

### 新增

- **需求与 UI 质量闭环模板及零依赖防漂移工具**（#14）：
  - 新增 `COMPATIBILITY-AND-TARGET.template.md`（四大软件形态强制默认兼容基线与三档 `Viewport Profile`：`desktop-only` / `mobile-first` / `responsive-dual`）；
  - 新增 `DESIGN-SYSTEM.template.md`（6 组结构化 Token Scale 与 4 件开发期 UI 沉淀资产）；
  - 升级 `TEST-PLAN.template.md`（补充 `In-Scope`/`Out-of-Scope`、`FN-*` 等价类边界向量、`SC-*` Given-When-Then 场景、`IX-*` 组合矩阵与 `Spec-to-Test` 1:1 追溯）与 `FRONTEND-UI-BASELINE.md`（对齐配套链接与 `U0-4` `Viewport Profile` / `min-width: 0; overflow-wrap: anywhere`）；
  - 新增 `ext-js-ts/bin/check-ui-consistency.mjs` 与零 I/O 纯判定核 `lib/ui_rules.mjs`（支持 `single` 与 `workspace` 双形态，检查裸色值漂移、样式表膨胀、`prefers-reduced-motion` 与禁用 UI 库直导，支持 `--strict-tokens` 与 `git diff -z --diff-filter=AMRDT`）。

### 优化

- **多包 Workspace 与三视口视觉实证避坑回流**：
  - `DESIGN-SYSTEM.template.md` 明确 `ghost` 低权重/折叠按钮在明暗双主题下的前景对比度要求（`>= 4.5:1`），以及 `table-layout: fixed` 数据表/双栏对比表必须显式声明 `<colgroup>` 列宽以防首行 `colspan` 撑爆窄列裁切代码；
  - `TEST-PLAN.template.md` 补充截图验收稳定纪律（启用 `reducedMotion: "reduce"` 或等待完整过渡时长 `>= 250ms`），以及移动端视口须补拍滚动至主内容/数据区截图。

## [0.2.0] - 2026-12-21

完成跨语言 L1 主板扩展、随包第 3 层生态扩展分发与 12 站跨 4 语言栈（JS/TS、Python、Go、Rust）实证沉淀：

### 新增

- **跨仓 L3 扩展分发与薄型 `ext-python` / `ext-go`**（#11）：新增 `arch-harness ext list|path|run` CLI 与随包内置扩展，支持 `init --profile lite|standard|strict` 分档初始化，并实装零依赖薄型 `ext-python` 与 `ext-go` 扩展（纯标准库 AST 纯度检测 + 原生工具链薄桥接）。
- **L1 主板 Go 语言一等内置支持**（#10）：补齐 `manifest`/`init`/`floor`/`go.mod` 自动推导（含 `go-core` 能力与主版本后缀跳过）。
- **`ext-js-ts` 零依赖安全检查与分级上线模板**（#8）：新增 `bin/check-js-security.mjs` 与 `lib/security_rules.mjs`（危险汇点、供应链 lockfile/`.env`、生产产物 `.map`/内联脚本/脱敏密钥扫描），并新增 `RELEASE-SECURITY-BASELINE.md`（`L0 ⊂ L1 ⊂ L2` 累计分级）。
- **前端 UI 交付闭环模板**（#7）：新增 `FRONTEND-UI-BASELINE.md` 与 `TEST-PLAN.template.md`（三层测试分工、五象限矩阵、`MS-Final`「一表三证」与正向文档自循环）。

### 修复

- **首次建仓受保护文件与 `ruleKey` 推导**（#6）：`floor` 放行首次建仓新增 `CONSTRAINTS.md` 等受保护文件（新增行仍执行密钥与压制扫描），并支持 `init` 自动推导 `ruleKey`。
- **安全扫描误报修复**（#9）：修复 `check-js-security` 对类/对象 `eval()` 方法定义的误报。

### 文档

- **12 站跨 4 栈实证经验回流**（#12）：在 `ext-go`/`ext-python` README、`FRONTEND-UI-BASELINE.md` 与 `EXTENSION-GUIDE.md` 沉淀多语言作用域参数（`--target`/`--core-dir`/`--repo`/`--dist`）、适配器拆分上限、Python 3.13+ 软链严格解析与容器级溢出提示。

## [0.1.1] - 2026-12-20

基于多模块端到端对标实测修复 4 项真实缺口并补充文档提示：

### 修复

- **主板 `core/structure_rules.py`**：`parse_passed_modules` 按表头自动定位模块 ID 列（支持 `Module` / `Module id` / `模块` / `模块 ID`），兼容首列为序号 `#` 的多列 `CAPABILITY-MAP.md` 表格，避免漏报 `STR_GATE_PROMOTION_REQUIRED`。
- **主板 `core/floor_rules.py`**：`FLR_EMPTY_BLOCK_SUSPECT` 仅对代码文件后缀触发，消除 `CONSTRAINTS.md` 等 Markdown 文档正文提及 `catch {}` 时的误报警告。
- **`ext-js-ts` `lib/parsers.mjs`**：多 `apps/*` 工作区生成 ESLint 规则时显式追加兄弟应用相对路径禁令（`../<sibling>/**`、`../../<sibling>/**`）与同级相对 `src/` 深导禁令（`../../*/src/**`），封堵无 `apps/` 前缀的跨应用相对导入绕过。
- **`ext-js-ts` `bin/check-coverage-ratchet.mjs`**：变更行覆盖率分母排除工具配置文件（`*.config.[cm]?[jt]s`）与自动生成文件（`*.generated.[cm]?[jt]s`），并在存在合法 `workspace` `.harness/manifest.json` 时限定在已登记 `units[]` 内。

### 文档

- **`extensions/ext-js-ts/README.md`**：补充 ESLint 9 Flat Config 叠加提示（项目专属包禁令应使用 `no-restricted-syntax` 以免整条覆盖生成规则中的 `no-restricted-imports`）。

## [0.1.0] - 2026-12-20

首个公开可用版本，完成 M1 → M2 → M3a → M4 全链路闭环：

### 新增

- **M1 主板内核（零三方运行依赖，`Python >= 3.10` 纯标准库）**：
  - 实现 `doctor`、`floor`、`structure`、`gate` 四个核心子命令与共享前置协议预检（Schema 非法统一返退出码 `2`）。
  - 遵循 SLGH 单向三层边界：`core/` 绝对 0 I/O 纯判定核、`adapters/` 薄 I/O 适配壳（防 symlink 逃逸、`git diff` 边界解析与子进程 `killpg` 整组清理）、`cli/` 薄入口壳。
  - 统一 4 态 JSON 报告（`PASS` / `FAIL` / `SKIPPED` / `PROTOCOL_ERROR`）、结构化 `fixHint` + `action` 自愈动作与 `0/1/2/77` 退出码契约。
  - 覆盖字段级 `.harness/manifest.json` 权限拦截、6 语言压制注释、密钥脱敏、文档预算/断链、新单元/幽灵单元/死豁免反检（含目标缺失独立诊断与未知规则 Fail-Closed）及纯 PHP 非 JS/TS 语言夹具。
- **M2 `ext-js-ts` 第 3 层生态扩展**（#1，零改主板）：
  - 提供 `single` 与 `workspace` 单元级能力混搭模板（7 类能力标签）。
  - 实现零依赖 ESLint 9 Flat Config 生成器、语义级 JS/TS 防偷懒检测、覆盖率高水位棘轮与 JS/TS 幽灵配置反检。
- **M3a 轻量 CLI 工作流**（#2）：
  - 新增 `init`、`check`、`evolve` 三个子命令。
  - `init` 支持 `--dry-run` 一致预检、遇已有文件拒绝覆盖，并以 `dir_fd + O_NOFOLLOW + O_CREAT | O_EXCL` 内核级锚定仓根目录安全独占写盘。
  - `check` 按 `PROTOCOL_ERROR (2) > FAIL (1) > PASS (0)` 聚合 `doctor → structure → floor → gate` 四步证据报告。
  - `evolve` 严格只读输出 `required` / `advisory` 演进提案（绝不自动改盘）。
  - 已在真实非 JS/TS 仓库隔离副本完成零改主板全链路实测回放（全部 `PASS`）。
- **M4 开源门面与自动化验收**（#3）：
  - 新增 [docs/QUICKSTART.md](./docs/QUICKSTART.md)（10 分钟接入指南与按事件拆分的 CI 安全示例）、[docs/EXTENSION-GUIDE.md](./docs/EXTENSION-GUIDE.md)（第 3 层扩展编写指南）、[CONTRIBUTING.md](./CONTRIBUTING.md)，并升级 [README.md](./README.md)。
  - 新增新仓 `< 10` 分钟接入端到端测试与必检公开文档零断链回归测试。
