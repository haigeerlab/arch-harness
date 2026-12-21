# `arch-harness` 权威术语与协议字典（GLOSSARY v1.0）

> **定位**：与 [PRD v1.1](./PRD.md) 及 [ARCHITECTURE v1.0](./ARCHITECTURE.md) 严格对齐的唯一字段、枚举、退出码与诊断码字典。**代码实现与文档发生冲突时以本字典为准。**

---

## 一、核心领域术语唯一表

| 中文术语 | 英文标识 | 唯一定义 |
|---|---|---|
| 主板 | `Core Harness` | 第 1 层语言无关协议与零依赖传感器核（`Python >= 3.10` 标准库），不耦合任何语言原生构建器 |
| 单元 | `Unit` | 仓库内独立登记的模块/包/应用边界（`single` 形态唯一固定为 `.`；`workspace` 形态由安全 `unitRoots` 子集发现） |
| 能力标签 | `Capability Tag` | 挂在单个 `Unit` 上描述“环境 × 框架”的标签（如 `pure-ts`、`node-cli`、`react-ui`、`react-spa`） |
| 蓝图 | `Blueprint` | 第 2 层架构范式（`slgh` / `contract-core`；预留 `frame-loop` / `dag-pipeline`） |
| 生态扩展 | `Adapter Extension` | 第 3 层按语言/引擎插拔的规则模板与工具链命令映射（如 `ext-js-ts`） |
| 死豁免 | `Stale Exemption` | `exemptions[]` 中已超过 `expires` 日期，或目标文件实际有效行数 `<= targetMax` 的残留豁免（目标文件缺失另报 `STR_EXEMPTION_TARGET_MISSING`） |
| 幽灵配置 | `Ghost Config` | M1 范围仅指 `manifest.json` 的 `units[].path` 指向磁盘上已不存在目录的失效条目；语言原生白名单交第 3 层扩展 |
| 三档权限 | `Tier A / B / C` | 按变更语义分级的写权限：A（契约/裁判，人工拍板）、B（架构钢架，随 Plan 审批）、C（执行验证，AI 自动生长） |

---

## 二、`.harness/manifest.json` v1 字段字典

> **Fail-Closed 原则**：顶层或子对象出现未定义键、类型不符（含 `bool` 冒充 `int`）、重复 `units[].path` / `units[].ruleKey` / `exemptions[].id`、非法相对路径（含 `..` 或绝对路径）、非法枚举、或 `enabled` 门禁缺 `command`，一律返回退出码 `2`（`PROTOCOL_ERROR`），绝不静默跳过。

| 字段路径 | 类型 | 必填 | 合法值 / Fail-Closed 校验规则 |
|---|---|---|---|
| `schemaVersion` | `int` | 是 | 固定 `1`（严格排除 `bool`）；其他值报 `PROTO_SCHEMA_UNSUPPORTED` |
| `repoShape` | `enum` | 是 | `"single"` \| `"workspace"` |
| `blueprint` | `string` | 是 | 非空 kebab-case（M1 已支持 `"slgh"`、`"contract-core"`；未知值报 `PROTO_BLUEPRINT_UNKNOWN`） |
| `languages` | `string[]` | 是 | 非空数组，元素须在内置语言集合内（内置：`ts`, `js`, `py`, `php`, `rs`, `cs`, `gd`, `go`） |
| `unitRoots` | `string[]` | 是 | 非空安全 POSIX 子集数组（仅允许 `"."` 与 `<clean_rel_dir>/*`）；`single` 固定为 `["."]`；严禁绝对路径、`..` 与其他通配符 |
| `protectedPaths` | `string[]` | 是 | A 档受保护路径模式列表，默认仅放 `["CONSTRAINTS.md"]`；支持精确相对路径、尾 `/` 目录前缀（如 `".github/workflows/"`）与末段 `*` 通配（如 `"scripts/check-*.mjs"`，禁 `**`/`?`/裸 `*`）；`.harness/manifest.json` 走字段级权限判定 |
| `units[]` | `object[]` | 是 | 每个元素含 `path`（唯一相对目录；`single` 仅允许唯一 `"."`；`workspace` 须匹配 `unitRoots`）、`capabilities`（非空字符串数组）、`ruleKey`（唯一非空字符串） |
| `gates.<name>` | `object` | 否 | 含 `status`（`"deferred"` \| `"enabled"`）、可选 `stage`（`"module"` \| `"milestone"` \| `"final"`，缺省 `"module"`；**`floor` 禁止将任意既有门禁向后放宽阶段**）、可选 `enableAtModule`（string）、可选 `command`（非空 `string` 或非空 `string[]`，推荐 `string[]`；**`status=="enabled"` 时必填，缺失报 `PROTO_MANIFEST_INVALID` 退出码 `2`**） |
| `exemptions[]` | `object[]` | 否 | 含 `id`（唯一）、`rule`（非空字符串；M1 支持 `"max-lines"`，未知规则在 `structure` 中报 `STR_EXEMPTION_RULE_UNKNOWN` Fail-Closed）、`path`（相对路径）、`expires`（合法公历 `YYYY-MM-DD`）、`targetMax`（`rule=="max-lines"` 时必填正整数）、`reason`（非空） |

> **路径解析分工**：`core/manifest.py` 仅做纯词法相对路径校验（禁绝对路径、`\`、`\x00`、`..`、冗余 `.`、尾 `/` 与 `//`）；真实 `Path.resolve()` 与防 symlink 穿越统一收敛在 `adapters/fs_scan.py`。

---

## 三、统一退出码、四态报告口径与自愈动作枚举

### 3.1 进程退出码（全部 CLI 子命令统一）

| 退出码 | 状态 | 含义与聚合优先级（高 → 低） |
|---|---|---|
| `2` | `PROTOCOL_ERROR` | 最高优先级：运行环境不达标（`Python < 3.10` / 缺 `git`）、`manifest.json` 缺失或非法（含 `enabled` 缺 `command`）、CLI 参数错误 |
| `1` | `FAIL` | 任一阻断级违规命中、启用门禁返回非 `0`（含错误返回 `77`）、到期/达标死豁免、豁免目标缺失、未知豁免规则、`enableAtModule` 已 `PASS` 但门禁仍 `deferred` |
| `0` | `PASS` / `SKIPPED` | 全部检查通过（`PASS`），或 `gate` 仅命中 `deferred` 门禁合法跳过（`SKIPPED`） |
| `77` | `SKIPPED`（`N/A`） | 仅允许**单个未启用门禁子进程**返回；`gate` 仅在 `status == "deferred"` 时识别为 `SKIPPED` |

### 3.2 顶层 JSON 报告状态枚举（`status` 字段）

M1 顶层 JSON `status` 收敛为 **4 态**：`PASS` · `FAIL` · `SKIPPED` · `PROTOCOL_ERROR`。

### 3.3 自愈动作枚举（JSON `findings[].action` 字段）

| 枚举值 | 含义 | AI 收到后怎么干 |
|---|---|---|
| `AUTO_FIXABLE` | C 档确定性机械修补 | 直接按 `fixHint` 修复并重跑验证 |
| `PLAN_UPDATE` | B 档脚手架变更（登记新单元 / 启用门禁 / 删死豁免 / 核对缺失豁免） | 按 `fixHint` 随模块 Plan 同步更新 `manifest.json` 与白名单 |
| `STOP_AND_ASK_HUMAN` | A 档裁判/契约红线（触碰 `protectedPaths`、放宽 `manifest.json` 裁判字段、未知豁免规则） | **立即停下**，向人工呈报改动理由与配额变化，等待拍板 |

---

## 四、机器诊断码字典（唯一 `severity` / `tier` / `action`）

| 诊断码 | 归属 | `severity` | 默认 `tier` | 默认 `action` | 触发语义 |
|---|---|---|---|---|---|
| `PROTO_PYTHON_TOO_OLD` | `preflight` | `blocking` | `A` | `STOP_AND_ASK_HUMAN` | `Python < 3.10` |
| `PROTO_GIT_MISSING` | `preflight` | `blocking` | `A` | `STOP_AND_ASK_HUMAN` | 缺 `git` 或目标非有效 Git 仓 |
| `PROTO_MANIFEST_MISSING` | `preflight` | `blocking` | `B` | `PLAN_UPDATE` | 缺 `.harness/manifest.json` |
| `PROTO_MANIFEST_INVALID` | `preflight` | `blocking` | `B` | `PLAN_UPDATE` | JSON 非法、Schema 违规、`enabled` 缺 `command` 或 CLI 协议参数非法 |
| `PROTO_SCHEMA_UNSUPPORTED` | `preflight` | `blocking` | `A` | `STOP_AND_ASK_HUMAN` | `schemaVersion != 1` |
| `PROTO_BLUEPRINT_UNKNOWN` | `preflight` | `blocking` | `B` | `PLAN_UPDATE` | `blueprint` 不在 M1 支持集合内 |
| `FLR_PROTECTED_PATH_TOUCHED` | `floor` | `blocking` | `A` | `STOP_AND_ASK_HUMAN` | 修改 `protectedPaths` 或触发 `manifest.json` A 档裁判字段变更 |
| `FLR_SUPPRESSION_ADDED` | `floor` | `blocking` | `C` | `AUTO_FIXABLE` | 新增 7 语言压制注释 |
| `FLR_SECRET_SUSPECT` | `floor` | `blocking` | `C` | `AUTO_FIXABLE` | 疑似硬编码密钥（强制脱敏掩码输出） |
| `FLR_TODO_ADDED` | `floor` | `warn` | `C` | `AUTO_FIXABLE` | 新增注释内 `TODO:` / `FIXME:` |
| `FLR_EMPTY_BLOCK_SUSPECT` | `floor` | `warn` | `C` | `AUTO_FIXABLE` | 启发式疑似空 `catch {}` / `except: pass` |
| `STR_DOC_BUDGET_EXCEEDED` | `structure` | `blocking` | `B` | `PLAN_UPDATE` | `AGENTS.md > 100` 行、`CONSTRAINTS.md > 40` 行或规则条数 `> 15` |
| `STR_DOC_LINK_BROKEN` | `structure` | `blocking` | `B` | `PLAN_UPDATE` | 根 `AGENTS.md` 相对 Markdown 链接目标不存在或越界 |
| `STR_UNIT_UNREGISTERED` | `structure` | `blocking` | `B` | `PLAN_UPDATE` | `workspace` 新发现子目录未登记进 `units[]` |
| `STR_GHOST_UNIT` | `structure` | `blocking` | `B` | `PLAN_UPDATE` | `units[].path` 指向已删除目录 |
| `STR_GATE_PROMOTION_REQUIRED` | `structure` | `blocking` | `B` | `PLAN_UPDATE` | `enableAtModule` 已 `PASS` 但门禁仍 `deferred` |
| `STR_EXEMPTION_EXPIRED` | `structure` | `blocking` | `B` | `PLAN_UPDATE` | `today > expires` |
| `STR_EXEMPTION_TARGET_MET` | `structure` | `blocking` | `B` | `PLAN_UPDATE` | 目标文件有效行数 `<= targetMax` |
| `STR_EXEMPTION_TARGET_MISSING` | `structure` | `blocking` | `B` | `PLAN_UPDATE` | 豁免目标文件缺失、越界或非普通文件（不冒充 `TARGET_MET`） |
| `STR_EXEMPTION_RULE_UNKNOWN` | `structure` | `blocking` | `A` | `STOP_AND_ASK_HUMAN` | 未知豁免规则（Fail-Closed，绝不自动删豁免） |
| `GAT_UNKNOWN_GATE` | `gate` | `blocking` | `B` | `PLAN_UPDATE` | `--only` 指定门禁不存在 |
| `GAT_UNEXPECTED_NA` | `gate` | `blocking` | `B` | `PLAN_UPDATE` | `enabled` 门禁返回 `77` |
| `GAT_CMD_FAILED` | `gate` | `blocking` | `C` | `AUTO_FIXABLE` | 门禁命令返回非 `0`（且非合法 `77`） |
| `GAT_CMD_TIMEOUT` | `gate` | `blocking` | `C` | `AUTO_FIXABLE` | 门禁命令超时并已清理进程组 |
| `INIT_TARGET_EXISTS` | `init` | `blocking` | `B` | `PLAN_UPDATE` | 目标 `.harness/manifest.json` 或待创建文件已存在，拒绝覆盖 |
| `INIT_WRITE_FAILED` | `init` | `blocking` | `A` | `STOP_AND_ASK_HUMAN` | 初始化写盘目标存在 symlink 逃逸或底层写入失败 |
| `EXT_UNKNOWN` | `ext` | `blocking` | `B` | `PLAN_UPDATE` | 未知第 3 层扩展名或工具名 |
| `EXT_RUNTIME_MISSING` | `ext` | `blocking` | `A` | `STOP_AND_ASK_HUMAN` | 扩展声明的运行时（`python`/`node`）缺失 |
| `EXT_MANIFEST_INVALID` | `ext` | `blocking` | `A` | `STOP_AND_ASK_HUMAN` | `extension.json` 缺失、非法、或工具入口越界 |
| `TP_ENTRY_UNRESOLVED` | `test-plan` | `blocking` | `C` | `AUTO_FIXABLE` | `milestone`/`final` 阶段 `docs/TEST-PLAN.md` 存在非法状态、`FAIL`/`BLOCKED`、或不允许的 `PENDING` |
| `TP_REFERENCE_MISSING` | `test-plan` | `blocking` | `C` | `AUTO_FIXABLE` | `PASS` 行缺有效测试引用，或 `N/A` 行缺非占位符理由 |
| `TP_EVIDENCE_MISSING` | `test-plan` | `blocking` | `C` | `AUTO_FIXABLE` | 显式 `--verify-evidence` 下，声明需 `截图`/`录屏` 的 `PASS` 行缺仓内非空有效证据文件（或 symlink 逃逸） |

### 4.1 工作流子命令扩展（M3a / 产品化分发）

- `init`：最小 Schema v1 脚手架初始化（自检 `parse_manifest`，遇已有文件拒绝覆盖，支持 `--profile lite|standard|strict` 分档、`--dry-run` 预览与 `--with-docs` 补缺，输出 `plannedFiles`；`strict` 生成与 `spec-guard` 严格兼容的 5 列 `spec/CAPABILITY-MAP.md`）；
- `check`：按 `PROTOCOL_ERROR (2) > FAIL (1) > PASS (0)` 优先级聚合 `doctor` → `structure` → `floor` → `gate`（输出 `steps`，`--skip-gates` 记录 `unverified`；可选 `--stage module|milestone|final` 累积过滤门禁并在 `milestone`/`final` 启用只读 `test-plan` 步骤，与 `--only` 互斥；本地可选 `--verify-evidence` 校验被忽略的 `.harness/evidence/` 媒体文件存在且非空；失败/超时门禁会在 `gates[]` 中附带经 F06 脱敏截断的 `outputTail`，上限 `2048` 字符）；
- `gate`：支持可选 `--stage module|milestone|final`（与 `--only` 互斥），被跳过的更高阶段门禁诚实记入 `unverified[]`；
- `evolve`：严格只读提案（绝不自动改盘），输出 `proposals`（`required` 阻断对应 `FAIL (1)`，`advisory` 临期/预算压力预警保持 `PASS (0)`）；
- `ext`：跨仓第 3 层扩展调度（`list` / `path` / `run`），仅消费通用声明式 `extension.json`，独立进程组执行并原样透传子进程 stdout/stderr 与退出码（`0`/`1`/`2`/`77`）。

---

## 五、与现有 `haigeerlab` 协作插件的只读契约映射

| 外部文件 | 所属插件 | `arch-harness` 读取范围（**绝对只读，绝不回写**） |
|---|---|---|
| `CONSTRAINTS.md` | `autopilot` | 校验行数 `<= 40`、条数 `<= 15`（正则匹配 `^- F\d+ ` 或 `^\| C\d+ \|`）；默认纳入 `protectedPaths` 监控 |
| `spec/CAPABILITY-MAP.md` | `spec-guard` | 仅解析 Markdown 表格中模块 ID 与状态列，判定 `enableAtModule` 是否已进入 `PASS`；文件不存在时跳过该项联动（不报协议错） |
| `.agent/config.json` | `spec-guard` / `autopilot` | M1 不强依赖；M2+ 可选读取 `workflow` / 启用状态，冲突时以既有治理文件优先 |
