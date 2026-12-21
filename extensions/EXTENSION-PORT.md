# Extension Port v1（第 3 层生态扩展插槽规范）

> 主板内核 `arch-harness` 永远不感知 `pnpm`、`eslint`、`composer`、`cargo` 或 `godot`。第 3 层扩展（M2 首实装 `ext-js-ts`）仅通过以下 3 个纯声明式接入点对接主板。实操目录布局与验收清单见 [EXTENSION-GUIDE.md](../docs/EXTENSION-GUIDE.md)。

## 1. 单元能力模板（Unit Capability Templates）

- 每个扩展针对一种或多种 `capabilities` 标签（例如 `pure-ts`、`react-spa`、`php-laravel`、`rust-tauri`、`godot-game`）提供推荐目录骨架与语言原生规则配置模板。
- 扩展不得修改 `core/` 纯判定核，也不得将语言原生白名单校验硬编码进主板。
- **M2 `ext-js-ts` 槽位契约**：已实装于 [ext-js-ts/README.md](./ext-js-ts/README.md)（支持 `single` 与 `workspace` 双形态单元能力混搭模板、语义级防偷懒、覆盖率高水位棘轮与 JS/TS 幽灵配置反检）。
- **薄型 `ext-python` / `ext-go`**：已实装于 [ext-python/README.md](./ext-python/README.md) 与 [ext-go/README.md](./ext-go/README.md)，纯度检查仅用语言标准库 AST（`ast` / `go/parser`），工具链检查薄桥接原生工具。
- **跨仓分发入口**：所有带 `extension.json` 的第 3 层扩展随安装包内置，目标仓统一通过 `arch-harness ext list|path|run` 调用。

## 2. 门禁命令映射（Gate Command Mapping）

- 扩展将语言原生检查命令填入目标仓 `.harness/manifest.json` 的 `gates.<name>.command`：
  - **推荐 `string[]`（argv 直传）**：无 shell 注入风险，例如 `["pnpm", "check:a11y"]`；
  - 兼容 `string`（经 `/bin/sh -c` 执行）。
- 子进程必须遵守统一退出码契约：
  - `0`：`PASS`；
  - `1`（或其他非 `0`/非合法 `77`）：`FAIL`；
  - `77`：`SKIPPED`（仅在 `gates.<name>.status == "deferred"` 时合法；若门禁已切为 `"enabled"`，返回 `77` 将被主板判为 `GAT_UNEXPECTED_NA` / `FAIL`）。

## 3. 语义级补充检查（Semantic Extensions）

以下需要 AST 或工具链深度语义的能力由第 3 层扩展自行实现，主板只消费其退出码或报告：

- 语法级删断言检测与精确空块 AST 判定；
- 覆盖率高水位棘轮（仅升不降）；
- 语言原生幽灵配置白名单反检（如 `tsconfig` / `eslint` / `composer.json` 路径映射）；
- 包体、A11y、CWV、E2E、内存等运行态门槛。
