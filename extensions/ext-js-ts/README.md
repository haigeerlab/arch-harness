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

## 4 个零依赖工具（统一 `0 / 1 / 2 / 77` 退出码与 4 态 `--json`）

| 工具 | 核心职责 |
|---|---|
| `bin/generate-eslint-rules.mjs` | 基于 `.harness/manifest.json` 与 `capabilities.json` 生成确定性 ESLint 9 Flat Config；支持 `--check <file>` 漂移检测与 `--scope <@org>`；对多 `apps/*` 工作区显式生成兄弟应用相对路径禁令 |
| `bin/check-js-floor.mjs` | JS/TS 语义级防偷懒：删断言（`JS_ASSERTION_DROPPED`）、`.skip`/`.only`（`JS_TEST_SKIP_OR_ONLY`）、跨行空 `catch {}`（`JS_EMPTY_CATCH`）、`Not implemented` 桩（`JS_UNIMPLEMENTED_STUB`） |
| `bin/check-coverage-ratchet.mjs` | 支持 `lcov.info` 与 `coverage-summary.json`；变更行最低覆盖（自动排除工具配置文件与 `*.generated.*`，在 `workspace` 形态下限定在已登记 `units[]` 内）+ 高水位棘轮（默认只读，`--update-baseline` 显式抬升，`--deferred` 缺产物返 `77`） |
| `bin/check-js-ghost-config.mjs` | 反检 `tsconfig.json` `references`、`pnpm-workspace.yaml`/`package.json` `workspaces`、`eslint.config.*` 具体单元幽灵配置，以及单元 `package.json` / 未知能力（支持 `--standalone`） |

> **ESLint Flat Config 叠加提示**：ESLint 9 Flat Config 中后匹配 block 的 `no-restricted-imports` 会整条覆盖前块。使用 `createExtJsTsConfig()` 时，项目专属的额外包禁令请通过 `no-restricted-syntax`（匹配 `ImportDeclaration`）叠加，避免覆盖生成的跨应用/分层边界规则。
>
> **`single` 混合目录能力建议**：当 `single` 仓同时包含 `src/core/` 与 `src/ui/` 时，单元 `.` 建议仅声明应用层标签（如 `react-spa` 或 `vue-spa`），勿将 `pure-ts` 与其混挂在 `.` 上以免全局封禁冲突；`src/core/**` 纯度由仓内 ESLint 针对 `src/core/**` 的 `files` 块约束，或拆分为 `workspace` 多单元。

## 最小双样例

- 单包样例：[examples/single-cli/](./examples/single-cli/)（`repoShape: "single"`, `node-cli`）
- 多包混搭样例：[examples/workspace-mix/](./examples/workspace-mix/)（`repoShape: "workspace"`, 混搭 `pure-ts` / `react-ui` / `react-spa` / `node-cli` 与 `deferred` `exit 77` 门禁）

## 测试

```bash
node --test extensions/ext-js-ts/tests/ext_js_ts.test.mjs
```
