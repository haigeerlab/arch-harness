# 架构决策记录（ADR）索引

本目录记录 `arch-harness` 中难以逆转的关键架构取舍与备选方案。

## 状态说明

- `Proposed`：提案待确认
- `Accepted`：已拍板生效
- `Superseded by ADR-XXX`：已被新决策取代（旧记录保留作历史追溯，严禁删除）
- `Deprecated`：已废弃

## 决策清单

| 编号 | 标题 | 状态 | 日期 |
|---|---|---|---|
| [ADR-001](./ADR-001-stdlib-only-and-pure-core.md) | 锁定 Python >= 3.10 纯标准库与 `core/` 零 I/O 纯判定核 | Accepted | 2026-12-20 |
| [ADR-002](./ADR-002-single-track-boundary-with-autopilot.md) | 与 `autopilot` 划定单轨边界并保持对协作插件零回写 | Accepted | 2026-12-20 |
| [ADR-003](./ADR-003-extension-port-and-thin-extensions.md) | 采用 L3 声明式扩展槽位与薄型 `ext-*` 而非内置语言 Linter | Accepted | 2026-12-21 |
