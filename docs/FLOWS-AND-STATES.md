# `arch-harness` 状态机与生命周期流转规范（FLOWS-AND-STATES v1.0）

> **定位**：基于源码实现（`core/gate_policy.py`、`core/floor_rules.py`、`core/structure_rules.py`、`core/evolve_rules.py`、`core/check_policy.py`、`core/test_plan_rules.py`）整理的唯一状态流转与退出码聚合真源。
>
> **交叉索引**：[PRD.md](./PRD.md) · [GLOSSARY.md](./GLOSSARY.md) · [ARCHITECTURE.md](./ARCHITECTURE.md) · [decisions/README.md](./decisions/README.md)

---

## 一、门禁生命周期与单向加严状态机

每个在 `.harness/manifest.json` `gates.<name>` 中声明的门禁包含 `status`（`deferred` / `enabled`）与可选 `stage`（默认 `module`，有序等级 `module < milestone < final`）。

```mermaid
stateDiagram-v2
  [*] --> Deferred: "init / Plan 登记暂缓门禁"
  Deferred --> Enabled: "enableAtModule 标 PASS 后切换 (B 档)"
  Deferred --> Deferred: "可前移 stage (如 final -> milestone -> module)"
  Enabled --> Enabled: "可前移 stage (如 final -> milestone -> module)"
  Deferred --> Blocked: "enableAtModule 已 PASS 但仍 deferred\n(STR_GATE_PROMOTION_REQUIRED)"
  Enabled --> Blocked: "尝试回退 deferred / 删除门禁 /\n向后放宽 stage / 返回 exit 77"
```

### 转移守卫规则

| 动作 | 所属档位 | 判定规则 |
|---|---|---|
| `deferred` → `enabled` | B 档 | 允许（合法向上自生长）；须同时具备非空 `command`，否则 `PROTO_MANIFEST_INVALID (2)` |
| `enableAtModule` 已 `PASS` 且仍 `deferred` | B 档阻断 | `structure` 报 `STR_GATE_PROMOTION_REQUIRED (1)` |
| `enabled` → `deferred`、删除既有门禁或修改既有 `enabled` 门禁的 `command` | A 档阻断 | `floor` 报 `FLR_PROTECTED_PATH_TOUCHED (1)`，`action: STOP_AND_ASK_HUMAN` |
| `stage` 向后放宽（如 `module` → `milestone`、`milestone` → `final`）或改为非法值 | A 档阻断 | `floor` 通过 `GATE_STAGE_ORDER` 拦截并报 `FLR_PROTECTED_PATH_TOUCHED (1)` |
| 任意门禁前移 `stage`（如 `final` → `milestone`） | B 档 | 允许（严格加严） |
| `deferred` 门禁无 `command` 或返回 `exit 77` | — | 记为 `SKIPPED`（退出码 `0`） |
| `enabled` 门禁返回 `exit 77` | B 档阻断 | 报 `GAT_UNEXPECTED_NA (1)`，严禁冒充跳过 |

---

## 二、分阶段门禁执行与 `TEST-PLAN` 核销流（`--stage`）

`gate` 与 `check` 支持可选 `--stage module|milestone|final`（与 `--only` 互斥），按累积集合执行：`module ⊂ milestone ⊂ final`。注意：`docs/TEST-PLAN.md` 核销仅在 `arch-harness check --stage milestone|final` 中触发，单独运行 `arch-harness gate` 不执行 `test-plan` 检查。

```mermaid
flowchart TB
  START(["接收 --stage 参数"]) --> SELECT["select_gates_for_stage()\n筛选 rank <= target_rank 的门禁"]
  SELECT --> SKIP_HIGH["更高阶段门禁诚实写入\nunverified[]（不假绿）"]
  SELECT --> RUN_GATE["执行命中门禁\n(cwd 锚定仓根 + timeout + killpg)"]
  RUN_GATE --> FAIL_CHECK{"超时 / 非 0 /\nenabled 返 77?"}
  FAIL_CHECK -->|是| REDACT["脱敏掩码并截断 <= 2048 字符\n写入 gates[].outputTail"]
  FAIL_CHECK -->|否| TP_CHECK{"check 且 stage 为 milestone/final\n且存在 docs/TEST-PLAN.md?"}
  REDACT --> TP_CHECK
  TP_CHECK -->|否| AGG["aggregate_check()\n输出 4 态 JSON"]
  TP_CHECK -->|是| TP_EVAL["evaluate_test_plan() 只读核销"]
  TP_EVAL --> AGG
```

### `docs/TEST-PLAN.md` 行状态规则（`core/test_plan_rules.py`）

- 合法枚举：`PASS` / `N/A` / `PENDING` / `FAIL` / `BLOCKED`（其余值报 `TP_ENTRY_UNRESOLVED`）。
- `FAIL` / `BLOCKED`：在 `milestone` 与 `final` 均阻断（`TP_ENTRY_UNRESOLVED`）。
- `PENDING`：
  - `final` 阶段：一律阻断（`TP_ENTRY_UNRESOLVED`）。
  - `milestone` 阶段：若该行关联的任一 `module` 已在能力图标 `PASS` 则阻断；尚未开始模块诚实记入 `unverified[]`。
- `PASS`：若表格含「测试引用」列且为占位符，报 `TP_REFERENCE_MISSING`；若声明需媒体证据（`截图`/`录屏`/`screenshot`/`video` 且未否定），未传 `--verify-evidence` 时诚实记入 `unverified[]`，传入 `--verify-evidence` 时核验仓内文件存在、非空且无 symlink 逃逸（否则报 `TP_EVIDENCE_MISSING`）。
- `N/A`：测试引用或备注列必须提供非占位符理由（否则报 `TP_REFERENCE_MISSING`）。

---

## 三、豁免（`exemptions[]`）与 `evolve` 生命周期

```mermaid
stateDiagram-v2
  [*] --> Active: "登记 max-lines 豁免 (带 expires + targetMax)"
  Active --> ExpiringSoon: "0 <= (expires - today) <= expiring_within_days\n(默认 14 天，evolve: advisory)"
  Active --> Expired: "today > expires\n(STR_EXEMPTION_EXPIRED, required)"
  ExpiringSoon --> Expired: "超过 expires 未处理"
  Active --> TargetMet: "有效行数 <= targetMax\n(STR_EXEMPTION_TARGET_MET, required)"
  Active --> TargetMissing: "目标缺失 / 越界 / 非普通文件\n(STR_EXEMPTION_TARGET_MISSING, required)"
  Active --> UnknownRule: "rule != max-lines\n(STR_EXEMPTION_RULE_UNKNOWN, A 档阻断)"
  Expired --> [*]: "人工审批或 B 档清理"
  TargetMet --> [*]: "B 档移除死豁免"
```

- **Fail-Closed 原则**：未知豁免规则绝不自动删除或放行，统一报 `STR_EXEMPTION_RULE_UNKNOWN`（`tier: A`，`STOP_AND_ASK_HUMAN`）。
- **只读原则**：`arch-harness evolve` 复用 `structure` 评估结果并叠加临期豁免（默认 14 天）与文档预算压力（`AGENTS.md > 80` 行、`CONSTRAINTS.md > 32` 行或规则数 `>= 12`），绝不自动改盘。

---

## 四、`check` 聚合优先级与退出码矩阵

`arch-harness check` 依次执行 `doctor → structure → floor → gate`（`milestone`/`final` 阶段按需追加 `test-plan`），由 `core/check_policy.py:aggregate_check()` 按严格优先级收敛顶层状态：

| 优先级 | 触发条件 | 顶层 `status` | 退出码 |
|---|---|---|---|
| 1（最高） | 任一步骤 `status == "PROTOCOL_ERROR"` 或 `exitCode == 2` | `PROTOCOL_ERROR` | `2` |
| 2 | 任一步骤 `status == "FAIL"`、`exitCode == 1` 或 `blocking > 0` | `FAIL` | `1` |
| 3 | 全部步骤通过（或仅有合法跳过与 `warn`） | `PASS` | `0` |

> **单独运行 `arch-harness gate` 时**：若至少 1 个目标门禁且全部结果均为 `SKIPPED`，顶层 `status` 为 `SKIPPED`、退出码仍为 `0`。
