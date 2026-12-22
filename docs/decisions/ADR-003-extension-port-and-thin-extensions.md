# ADR-003: 采用 L3 声明式扩展槽位与薄型 `ext-*` 而非内置语言 Linter

## Status
Accepted

## Date
2026-12-21

## Context
不同语言生态（JS/TS、Python、Go、PHP、Rust 等）都有各自成熟的编译器、静态分析器和测试框架。若在 `arch-harness` L1 主板中硬编码某门语言的规则或重写原生 Linter，会导致主板迅速膨胀、耦合特定工具链并破坏语言无关性。

## Decision
1. L1 主板内核永不感知 `pnpm`、`eslint`、`ruff`、`go vet`、`cargo` 或 `composer` 等具体工具链。
2. 定义通用声明式第 3 层扩展槽位协议（`extensions/EXTENSION-PORT.md` 与各扩展根目录 `extension.json`），随安装包内置分发薄型扩展（目前实装 `ext-js-ts`、`ext-python`、`ext-go`）。
3. 通过 `arch-harness ext list|path|run` 统一发现并调度扩展工具：扩展在独立进程组中执行，原样透传 stdout/stderr 与退出码（`0`/`1`/`2`/`77`），不侵入 L1 纯判定核。

## Alternatives Considered

### 在 L1 主板内直接集成 JS/TS 与 Python 的 AST/ESLint 检查
- 优点：少一层扩展目录与调度。
- 缺点：破坏“纯标准库、语言无关”定位，非 JS/TS 仓库也会被迫承载无关规则与误报风险。
- 否决原因：扩展性差，难以支持 Go/PHP/Rust 等更多栈。

### 为每个语言扩展单独建一个仓库
- 优点：发版完全解耦。
- 缺点：维护成本陡增，跨仓接入用户需安装多个包，版本协同困难。
- 否决原因：当前薄型扩展体量极小且零运行依赖，随主板包内分发最简洁可靠。

## Consequences
- 新增语言栈只需按 `EXTENSION-PORT.md` 新增薄型扩展目录，无需改动 L1 主板代码。
- 纯 PHP 等尚未配备 L3 扩展的项目依然可以零改动使用 L1 的 `doctor`/`floor`/`structure`/`gate`。
- 代价是需要通过 `extension.json` 校验与 `ext_registry.py` 防止扩展入口越界与运行时缺失。
