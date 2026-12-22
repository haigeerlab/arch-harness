# ADR-002: 与 `autopilot` 划定单轨边界并保持对协作插件零回写

## Status
Accepted

## Date
2026-12-20

## Context
在 `haigeerlab` 生态中已经存在 `autopilot`（研发治理、T4 门禁、PR/CI 闭环与插件发版）、`spec-guard`（多模块能力图与 `spec`/`plan`/`todo` 约定）、`delegate`（异厂商审查）和 `kb`（个人经验库）。如果 `arch-harness` 再复制一套 PR 合并策略或反向修改邻居插件，会产生双轨漂移和循环耦合。

## Decision
1. 确立单轨分工：`autopilot` 专责研发流程治理、风险分级、T4 防自放权与发版；`arch-harness` 专责仓内工程结构、`floor` 底线、分阶段门禁与 `TEST-PLAN` 核销。后续新增仓内静态检查统一落 `arch-harness`，不在 `autopilot-hub/rules/` 双轨扩编。
2. 与既有插件仅通过只读纯文本契约握手：`CONSTRAINTS.md`（行数/规则预算与 A 档保护）与 `spec/CAPABILITY-MAP.md`（兼容解析含 Module ID 与 Status 列的表格，由 `init --profile strict` 生成 5 列格式）。
3. 严禁从 `arch-harness` 修改或回写任何协作插件代码及内部状态目录。

## Alternatives Considered

### 将工程护栏合并进 `autopilot-hub` 作为新模块
- 优点：少维护一个仓库。
- 缺点：`autopilot` 绑定 GitHub/GitLab 治理与插件发版流程，混入仓内架构传感器会使其职责膨胀，也不利于非 GitHub 仓库或外部用户单独使用 `arch-harness`。
- 否决原因：违背单一职责，无法独立作为开源通用护栏主板复用。

### 双向同步修改 `spec-guard` 与 `autopilot` 内部状态
- 优点：联动体验略紧耦合。
- 缺点：引入跨仓破坏性变更风险，违反零反向耦合底线。
- 否决原因：通过只读契约文件已经足够完成门禁晋级与底线校验。

## Consequences
- 两个工具职责清晰，可单独接入或组合接入。
- `arch-harness` 可安全用于不包含 `autopilot` 或 `spec-guard` 的外部单仓与多包项目。
- 代价是跨工具联动必须严格维持公共纯文本契约兼容（如 5 列 `CAPABILITY-MAP.md` 表头）。
