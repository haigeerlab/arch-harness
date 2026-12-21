# `ext-js-ts`（第 3 层 JS/TS 生态扩展）

> **零三方运行时依赖**：全部脚本仅依赖 `Node.js >= 20` 内置标准模块，按 [EXTENSION-PORT.md](../EXTENSION-PORT.md) 的 3 个声明式接入点对接 `arch-harness` 主板（不修改主板 `src/arch_harness/`）。

## 支持的 7 种单元能力标签（`capabilities.json`）

| 标签 | 环境 | 默认封闭边界要点 |
|---|---|---|
| `pure-ts` | `es2022` | 禁 `react`/`react-dom`/`vue`/`node:*`/DOM 全局变量/深导 `src/` |
| `node-cli` | `node` | 禁 `react`/`react-dom`/`vue`/DOM 全局变量/深导 `src/` |
| `react-ui` | `browser` | 含 `jsx-a11y`，禁 `node:*`/`vue`/逆向依赖 `apps/*`/深导 `src/` |
| `react-spa` | `browser` | 含 `jsx-a11y`，禁 `node:*`/`vue`/跨应用 `apps/*`/深导 `src/` |
| `vue-spa` | `browser` | 禁 `react`/`react-dom`/`node:*`/跨应用 `apps/*`/深导 `src/` |
| `ssr-app` | `universal` | 含 `jsx-a11y`，禁跨应用 `apps/*`/深导 `src/` |
| `host-embedded` | `browser` | 含 `jsx-a11y`，禁 `node:*`/跨应用 `apps/*`/深导 `src/` |

## 6 个零依赖工具（公共协议 `0 / 1 / 2 / 77` 与 4 态 `--json`）

| 工具 | 核心职责 |
|---|---|
| `bin/generate-eslint-rules.mjs` | 基于 `.harness/manifest.json` 与 `capabilities.json` 生成确定性 ESLint 9 Flat Config；支持 `--check <file>` 漂移检测与 `--scope <@org>`；对多 `apps/*` 工作区显式生成兄弟应用相对路径禁令 |
| `bin/check-js-floor.mjs` | JS/TS 语义级防偷懒：删断言（`JS_ASSERTION_DROPPED`）、`.skip`/`.only`（`JS_TEST_SKIP_OR_ONLY`）、跨行空 `catch {}`（`JS_EMPTY_CATCH`）、`Not implemented` 桩（`JS_UNIMPLEMENTED_STUB`） |
| `bin/check-coverage-ratchet.mjs` | 支持 `lcov.info` 与 `coverage-summary.json`；变更行最低覆盖（自动排除工具配置文件与 `*.generated.*`，在 `workspace` 形态下限定在已登记 `units[]` 内）+ 高水位棘轮（默认只读，`--update-baseline` 显式抬升，`--deferred` 缺产物返 `77`） |
| `bin/check-js-ghost-config.mjs` | 反检 `tsconfig.json` `references`、`pnpm-workspace.yaml`/`package.json` `workspaces`、`eslint.config.*` 具体单元幽灵配置，以及单元 `package.json` / 未知能力（支持 `--standalone`） |
| `bin/check-js-security.mjs` | 零依赖静态安全、供应链边界与生产产物防泄密检查：危险汇点（`eval`/`innerHTML`/`v-html`/`{@html}`/`javascript:`/凭证入 Web Storage/`target="_blank"` 漏 `noopener`）、多 lockfile 竞争与 `packageManager` 冲突、真实 `.env` 跟踪与 `.gitignore` 覆盖、以及 `dist` 的 `*.map`/内联可执行 `<script>`（`--strict-csp`）/脱敏密钥扫描（`--deferred` 仅对 `ENOENT` 缺产物生效且绝不掩盖 `blocking`/`PROTOCOL_ERROR`） |
| `bin/check-ui-consistency.mjs` | 零依赖静态 UI 一致性防漂移检查：非 Token 文件裸色值（`JS_UI_RAW_COLOR`，默认 `warn`、`--strict-tokens` 升 `blocking`）、独立样式文件行数膨胀（`JS_UI_STYLESHEET_BLOAT`，`warn`）、按单元归因的减弱动效策略存在性提示（`JS_UI_MISSING_REDUCED_MOTION`，`warn`）、以及显式启用的业务页面裸导 UI 库拦截（`JS_UI_RAW_LIB_IMPORT`，`blocking`）。**本工具无 `--deferred` / `77` 分支，实际退出码为 `0 / 1 / 2`** |

> **ESLint Flat Config 叠加提示**：ESLint 9 Flat Config 中后匹配 block 的 `no-restricted-imports` 会整条覆盖前块。使用 `createExtJsTsConfig()` 时，项目专属的额外包禁令请通过 `no-restricted-syntax`（匹配 `ImportDeclaration`）叠加，避免覆盖生成的跨应用/分层边界规则。
>
> **`single` 混合目录能力建议**：当 `single` 仓同时包含 `src/core/` 与 `src/ui/` 时，单元 `.` 建议仅声明应用层标签（如 `react-spa` 或 `vue-spa`），勿将 `pure-ts` 与其混挂在 `.` 上以免全局封禁冲突；`src/core/**` 纯度由仓内 ESLint 针对 `src/core/**` 的 `files` 块约束，或拆分为 `workspace` 多单元。

## 前端 UI 交付基线、设计系统与交互测试模板

为弥补纯静态门禁对浏览器运行态与交互层的盲区，同时保持 `ext-js-ts` **零三方运行时依赖**（不内置 Playwright 或公共浏览器检查器），本扩展提供五份可复用标准模板：

- [templates/COMPATIBILITY-AND-TARGET.template.md](./templates/COMPATIBILITY-AND-TARGET.template.md)：4 大软件形态强制默认兼容版本预设、机器配置核销清单与 Web 三档视口契约（`Viewport Profile`）；
- [templates/DESIGN-SYSTEM.template.md](./templates/DESIGN-SYSTEM.template.md)：6 组结构化 Token Scale、代码开发期 4 件强制沉淀资产分档对照表与 `check-ui-consistency` 常态化挂载口径；
- [templates/FRONTEND-UI-BASELINE.md](./templates/FRONTEND-UI-BASELINE.md)：按「质量目标 + 适用条件 + 推荐默认做法」组织的 Tier 0 / Tier 1 前端 UI 基线（核心状态、容错与 404、防呆、按 `Viewport Profile` 验收视口与 `fit-to-view`、零未捕获异常与零非预期同源 404、动效微交互/无障碍与视觉克制）；
- [templates/RELEASE-SECURITY-BASELINE.md](./templates/RELEASE-SECURITY-BASELINE.md)：按 `L0 ⊂ L1 ⊂ L2` 累计分级组织的通用前端安全与上线就绪基线（静态安全汇点、单一 lockfile 与原生审计、产物防泄密、自动化无障碍、包体预算、旧版存储兼容、CWV/内存/跨引擎抽样及回滚红线）；
- [templates/TEST-PLAN.template.md](./templates/TEST-PLAN.template.md)：三层测试职责分工、范围边界表、`FN-*`/`SC-*`/`IX-*` 可执行规格与 `Spec-to-Test` 映射、五象限单模块交互与安全矩阵、里程碑「一表三证」交付场景表、上线安全与非 UI 出厂门禁核销块、正向文档自循环规约与全模块必填《文档影响核销表》（含最小填写示例）。

### 原生命令插槽挂载浏览器冒烟与契约说明

1. **退出码映射分层（CLI 报告 vs 主板门禁）**：扩展 CLI 自身 `--json` 报告使用 4 态与 `0 / 1 / 2 / 77`（非法参数或边界校验失败返回 `PROTOCOL_ERROR` / `2`）；但依据 [EXTENSION-PORT.md](../EXTENSION-PORT.md) 第 18 行，主板 `arch-harness gate` 消费子进程退出码时，除 `0` 与合法 `77` 以外的所有非零退出码（包括 `2`）均统一判为门禁 `FAIL`。
2. **能力标签选择与原生 `argv` 挂载示例**：默认 [templates/single.manifest.json](./templates/single.manifest.json) 保持 `node-cli`。前端目标仓初始化时须按实际 UI 技术栈声明 `react-spa` / `vue-spa` 等能力标签（并沿用上方 `single` 混合目录建议，勿将 `pure-ts` 与应用层标签混挂在 `.`），推荐通过 `arch-harness ext run` 跨仓调用（在 `arch-harness` 源仓内也可直接用 `node extensions/ext-js-ts/bin/<tool>.mjs`）：

   ```json
   {
     "gates": {
       "security-static": {
         "status": "enabled",
         "command": ["arch-harness", "ext", "run", "ext-js-ts", "check-js-security", "--", "--repo", ".", "--scope", "static", "--scan-mode", "diff"]
       },
       "security-dist": {
         "status": "deferred",
         "command": ["arch-harness", "ext", "run", "ext-js-ts", "check-js-security", "--", "--repo", ".", "--scope", "dist", "--dist", "dist", "--deferred"]
       },
       "ui-consistency": {
         "status": "enabled",
         "command": ["arch-harness", "ext", "run", "ext-js-ts", "check-ui-consistency", "--", "--repo", ".", "--scan-mode", "diff"]
       },
       "ui-smoke": {
         "status": "deferred",
         "command": ["node", "tests/e2e/ui-smoke.mjs", "--deferred"]
       }
     }
   }
   ```

   > 日常增量 PR 推荐使用 `--scan-mode diff`；**首次基线核销与发布 `MS-Final` 必须单独运行 `check-js-security --scope static --scan-mode full`（结合 `--scope dist --dist dist`）以及 `check-ui-consistency --scan-mode full`（按需附 `--strict-tokens`）**，并在 `docs/TEST-PLAN.md` 核销报告中 `unverified[]` 条目。`check-ui-consistency` 本身无 `--deferred` / `77` 分支（退出码仅 `0 / 1 / 2`）。

3. **`deferred` → `enabled` 迁移约束**：门禁从 `"status": "deferred"` 切换为 `"enabled"` 时，**必须同步移除**命令数组中的 `--deferred` 兼容跳过参数；否则缺少前置运行时返回 `77` 会被主板判为 `GAT_UNEXPECTED_NA`（`FAIL`）。
4. **路径校验安全分工**：若目标仓自定义 Node 脚本复用 [lib/common.mjs](./lib/common.mjs)，须先调用 `safeResolveWithin(repoRoot, relPath)` 仅做路径边界与防 symlink 逃逸校验（该函数会重建不存在的路径尾部并返回非空路径，**不保证目标存在**），再独立调用 `isDirWithinRepo` / `isFileWithinRepo`（两者内部已封装 `safeResolveWithin`）确认构建产物目录与入口文件真实存在。

## 最小双样例

- 单包样例：[examples/single-cli/](./examples/single-cli/)（`repoShape: "single"`, `node-cli`）
- 多包混搭样例：[examples/workspace-mix/](./examples/workspace-mix/)（`repoShape: "workspace"`, 混搭 `pure-ts` / `react-ui` / `react-spa` / `node-cli` 与 `deferred` `exit 77` 门禁）

## 测试

```bash
node --test extensions/ext-js-ts/tests/*.test.mjs
```
