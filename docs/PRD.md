# `arch-harness` 产品需求文档（PRD v1.2 — 对齐 v0.4.0 现行基线）

> **定位**：AI 时代的通用软件工程护栏主板（`Universal Software Engineering Harness`）——管协议、传感器与脚手架正反自生长，**不替代各语言原生编译器、构建器或测试框架**。内核运行时锁定 **`Python >= 3.10` 标准库（零三方运行依赖）**。
>
> **状态**：已发布 **`v0.4.0`**，处于功能冻结期（转入业务仓实战，仅收缺陷与安全/兼容性修复）。
>
> **交叉索引**：[GLOSSARY.md](./GLOSSARY.md) · [ARCHITECTURE.md](./ARCHITECTURE.md) · [FLOWS-AND-STATES.md](./FLOWS-AND-STATES.md) · [decisions/README.md](./decisions/README.md) · [QUICKSTART.md](./QUICKSTART.md)

---

## 一、愿景与仓库命名

让个人或团队在 AI 协作下，用同一块极薄、极硬的工程主板，以统一质量标准从 Day-0 起盘并长期守住**前端、后端、库/CLI、桌面端乃至桌面游戏**等各类软件。

- **归属与仓名**：**`haigeerlab/arch-harness`**——与 `spec-guard`（守规格）、`autopilot`（守流程）组成语义对称的铁三角（`arch-harness` 守架构边界、工程护栏与脚手架自生长）。

---

## 二、与现有 AI 协作生态的松耦合联盟边界

**核心原则**：绝不推翻重做已有协作插件，也绝不把它们合并成巨型全家桶；各工具通过 **3 个仓库级纯文本契约** 握手，反向兼容优先。

| 生态组件 | 唯一职责 | 本期（M1）改动 | 后续（M2+）最小可选触点 |
|---|---|---|---|
| `autopilot` | 过程治理、PR/CI 闭环、风险门禁、经验回流 | **零改动** | 收尾《回流》栏增加 1 行可选的冷源漂移 / 死豁免 / 幽灵配置提醒（只提案） |
| `spec-guard` | 多模块 `CAPABILITY-MAP`、`spec`/`plan`/`todo` 推进 | **零改动** | `delivery-check` 可选校验 `.harness/manifest.json` 中已承诺门禁是否脱离 `deferred` |
| `delegate` | 异厂商只读红队审查与委派执行 | **零改动** | 直接复用 |
| `kb` | 跨项目个人长期经验沉淀 | **零改动** | 直接复用 |
| **`arch-harness`** | **可插拔架构蓝图 + 语言无关传感器核 + 生态扩展** | **新建母体仓** | 反向读取 `CONSTRAINTS.md` 与 `spec/CAPABILITY-MAP.md`，零侵入协同 |

**三大握手契约**：`CONSTRAINTS.md`（底线裁判） · `spec/CAPABILITY-MAP.md`（模块与里程碑进度） · `.harness/manifest.json`（单元、门禁启停与带期豁免）。

---

## 三、三层通用软件工程底座架构

```mermaid
flowchart TB
  subgraph L1["第 1 层 · 语言无关治理与传感器核（100% 全软件通吃）"]
    M[".harness/manifest.json 协议"]
    S1["floor<br/>多语言 Diff 防偷懒"]
    S2["structure<br/>文档预算/新单元/死豁免/幽灵单元"]
    S3["gate<br/>分期门禁调度（识 exit 77）"]
  end

  subgraph L2["第 2 层 · 可插拔架构蓝图（按运行范式选）"]
    B1["蓝图 A · SLGH 经纬法<br/>（Web / 后端 / 桌面双进程）"]
    B2["蓝图 D · 契约核 + 内外两圈<br/>（库 / CLI / 插件）"]
    B3["蓝图 B · 帧循环 / ECS + 软钩<br/>（桌面游戏 / 引擎，未来）"]
    B4["蓝图 C · DAG + Checkpoint<br/>（数据 / AI 管线，未来）"]
  end

  subgraph L3["第 3 层 · 生态工具链扩展（按需插拔，随包分发）"]
    E1["ext-js-ts（已实装）<br/>single / workspace + 单元级能力混搭 + UI/安全工具"]
    E2["ext-python（已实装，薄型）<br/>纯标准库 AST 纯度 + 原生工具链桥接"]
    E3["ext-go（已实装，薄型）<br/>go.mod 推导 + 原生工具链桥接"]
    E4["ext-php-laravel / ext-rust-tauri / ext-godot（预留槽位）"]
  end

  L1 --> L2
  L2 --> L3
```

- **单元级混搭原则**：能力标签（环境 × 框架）**挂在每个单元 `units[]` 上，而非死锁在仓库级**。同一个多包仓内可自由混搭 `pure-ts`、`node-cli`、`react-ui`、`react-spa`、`vue-spa`、`ssr-app`、`host-embedded` 等形态。
- **传感器核职责边界（诚实分层 + 自愈式报错）**：
  1. `floor`：通用核仅做文本/Diff **可高置信判定**的硬底线（7 语言压制注释表含 Go `//nolint`、硬编码密钥脱敏、`protectedPaths` 目录前缀与单段通配 A 档拦截、`.harness/manifest.json` 字段级 A/B 档与门禁 `stage` 防放宽判定、`TODO`/空块启发式告警）；语法级删断言与精准空块交由第 3 层语言扩展承担；
  2. `structure`：正向查新单元未登记（`workspace` 形态按安全 `unitRoots` 子集扫描；`single` 固定为 `.` 跳过子目录发现）与文档预算/断链，反向查死豁免（到期 / 目标缺失 / 已达标）与幽灵单元（仅检 `manifest.json` 内的 `units[].path`；语言原生白名单交第 3 层扩展），并兼容解析 `spec/CAPABILITY-MAP.md`（含 `init --profile strict` 生成的 5 列格式）触发门禁晋级提醒；
  3. `gate`：按 `manifest.json` 调度分期检查（支持 `gates.<name>.stage`：`module` / `milestone` / `final`，以及 `--stage` 累积过滤与 `unverified[]` 诚实记账），支持 `string[]`（推荐）与 `string`（经 `/bin/sh -c`）命令，强制超时（默认 120s）、`cwd` 锚定仓根、超时清理进程组（`killpg`），失败输出先脱敏再截断至 `<= 2048` 字符写入 `outputTail`；
  4. **`TEST-PLAN` 证据核销**：在 `check --stage milestone|final` 下只读校验 `docs/TEST-PLAN.md` 状态与引用；显式传入 `--verify-evidence` 时核验声明需媒体证据的 `PASS` 行对应的仓内文件存在、非空且无 symlink 逃逸；
  5. **土豆姐倒金字塔自愈契约**：所有传感器与工作流子命令（`doctor`/`floor`/`structure`/`gate`/`init`/`check`/`evolve`/`ext`）共享前置预检并支持 `--json`，顶层状态收敛为 4 态（`PASS` / `FAIL` / `SKIPPED` / `PROTOCOL_ERROR`），每条诊断强制附带结构化 `fixHint` 与唯一 `action`（`AUTO_FIXABLE` / `PLAN_UPDATE` / `STOP_AND_ASK_HUMAN`）。

---

## 四、核心协议规范 v1（主板“USB-C 接口”）

### 4.1 `.harness/manifest.json` 最小示例

```json
{
  "schemaVersion": 1,
  "repoShape": "workspace",
  "blueprint": "slgh",
  "languages": ["ts"],
  "unitRoots": ["packages/*", "apps/*"],
  "protectedPaths": ["CONSTRAINTS.md"],
  "units": [
    { "path": "packages/utils", "capabilities": ["pure-ts"], "ruleKey": "utils" },
    { "path": "apps/web", "capabilities": ["react-spa"], "ruleKey": "web" }
  ],
  "gates": {
    "size": { "status": "deferred", "enableAtModule": "shell" },
    "a11y": { "status": "enabled", "command": ["pnpm", "check:a11y"] }
  },
  "exemptions": [
    {
      "id": "EX-001",
      "rule": "max-lines",
      "path": "apps/web/src/legacy-entry.ts",
      "targetMax": 450,
      "expires": "2027-03-01",
      "reason": "待拆分历史入口"
    }
  ]
}
```

### 4.2 统一退出码契约

| 退出码 | 语义 | 调度规则 |
|---|---|---|
| `0` | `PASS` / `SKIPPED` | 正常通过（或目标门禁均为 `deferred` 合法跳过） |
| `1` | `FAIL` | 阻断交付；多门禁聚合时任一门禁非 `0`（且非合法 `77`）即总结果 `FAIL` |
| `2` | `PROTOCOL_ERROR` | 配置缺失、Schema 非法（含 `enabled` 门禁缺 `command`）、参数非法或运行环境不达标（`Python < 3.10` / 缺 `git`），四子命令共享前置预检 Fail-Closed 阻断 |
| `77` | `SKIPPED`（`N/A`） | **仅当 `gates.<name>.status == "deferred"` 时**调度层识别为 `SKIPPED`；一旦切为 `"enabled"`，再返 `77` **直接判 `FAIL`** |

---

## 五、三条自循环主链路与三档权限红线

### 5.1 三条核心自循环

1. **起盘链路（Day-0）**：按大/中/小默认文档预算（既有治理、用户指令及 `autopilot`/`spec-guard` 优先）→ 大型项目走 6 步因果顺序（`PRD`+`GLOSSARY` → `FLOWS-AND-STATES`+API/Token 契约 → 蓝图 `ARCHITECTURE`+`DECISIONS` → 根宪法+`manifest`+Day-0 护栏 → `CAPABILITY-MAP` → 步行骨架全绿）。
2. **向上自生长（比楼先升半层）**：
   - `workspace` 形态下，按安全 POSIX 子集 `unitRoots`（`.` 与 `<dir>/*`）发现新子目录未登记进 `units[]` → `structure` **红灯拦截**；`single` 形态固定 `.` 跳过子目录发现；
   - `CAPABILITY-MAP.md` 中 `enableAtModule` 对应模块进入 `PASS` 后，若门禁仍为 `deferred` → `structure` 唯一裁决为 **`FAIL`（阻断）**，要求切换为 `enabled`；
   - 覆盖率高水位棘轮归第 3 层扩展（M2 `ext-js-ts`）负责，不在 M1 通用主板硬编码。
3. **向下自动拆旧（封顶拆架）**：
   - 踩坑规律机械化进 Lint/单测后，立刻从 `CONSTRAINTS.md` 出栈释放配额；
   - **死豁免反检**：M1 内置确定性判定——① 日期已过 `expires`；② `max-lines` 跳过空行与行首单行注释（`//`、`#`、`--`）的有效行数 `<= targetMax`；③ 目标文件缺失报独立诊断 `STR_EXEMPTION_TARGET_MISSING`（不冒充 `TARGET_MET`）。**未知规则 Fail-Closed 报错且不自动删豁免**；
   - **幽灵配置反检**：M1 仅检 `.harness/manifest.json` 的 `units[].path` 指向已删除目录 → **反向红灯**；语言原生白名单交第 3 层扩展；
   - 里程碑收口核对 1 句：**本轮是否变更了术语、错误码、状态机、Token、新单元或关键技术否决？**

### 5.2 A / B / C 三档变更权限（按语义定权，不按载体降权）

| 档位 | 覆盖资产 | 权限红线 |
|---|---|---|
| **A 档 · 契约与裁判** | `PRD`、`GLOSSARY`、`FLOWS`、`DESIGN-SYSTEM`、`CONSTRAINTS`、OpenAPI、**放宽/删除既有裁判规则** | **AI 仅提案，人工拍板才改**；`protectedPaths` 默认仅放 `["CONSTRAINTS.md"]`；对 `.harness/manifest.json` 执行字段级判定：仅修改 `schemaVersion`/`protectedPaths`、删除或降级既有 `gate`、新增/放宽 `exemptions` 触发 `STOP_AND_ASK_HUMAN` |
| **B 档 · 架构钢架** | 合法单元登记、门禁从 `deferred` 升 `enabled`、删除死豁免、`AGENTS.md`、`ARCHITECTURE.md`、`DECISIONS.md` | **随模块 Plan 审批，同 PR 交付**（先升半层再砌业务） |
| **C 档 · 执行与验证** | 单测、回归锚点、E2E、Mock 夹具、`spec` 变更记录、`todo.md` | **批准范围内 AI 自动生长**（受 `floor` 保护只准加严；**仅经人工批准的能力下线**可同步移除对应断言与夹具） |

---

## 六、全软件覆盖矩阵与明确不做（Non-Goals）

### 6.1 八大软件类别覆盖矩阵

| 软件大类 | 第 1 层通用核 | 第 2 层蓝图 | 第 3 层扩展要点 |
|---|---|---|---|
| 1. 交互式前端（SPA/SSR/小程序） | ✅ 100% | SLGH 经纬法 | `ext-js-ts`：类型/分层/覆盖率棘轮/`knip`/运行态门 |
| 2. 后端服务（API/单体/微服务） | ✅ 100% | SLGH 经纬法（含 Outbox 硬钩） | 未来 `ext-php-laravel` 等：静态类型/`Deptrac`/幂等测 |
| 3. 库 / SDK / CLI / 插件 | ✅ 100% | 契约核 + 内外两圈 | `ext-js-ts` `single` 壳：`exports`/包体/Manifest 校验 |
| 4. 桌面端软件（Electron/Tauri/Qt） | ✅ 100% | SLGH 双进程 + IPC 硬闸 | 未来 `ext-rust-tauri`：双语言检查/IPC Schema/冷启内存 |
| 5. 桌面游戏 / 实时引擎 | ✅ 100% | **帧循环 / ECS + 软钩**（不硬套请求主线） | 未来 `ext-godot`：资源断链/Headless 玩法测/帧率显存 |
| 6. 数据与 AI 管线 | ✅ 100% | **DAG + Checkpoint** | 未来扩展：Schema/Eval 回归/Token 与耗时预算 |
| 7. 运维 / 自动化脚本 | ✅ 100% | 契约核退化（幂等 + Dry-Run） | `shellcheck` / Dry-Run 校验 |
| 8. 硬实时嵌入式 / OS 内核 | ⚠️ 部分 | ❌ **超出舒适区** | 交由专门实时系统与硬件在环流程 |

### 6.2 明确不做（Non-Goals）

- ❌ 不做大而全的交互式脚手架生成器（不替代 Yeoman / Nx / `create-*`）；
- ❌ 不提前编写缺乏真实项目验证的后端、桌面端或游戏空壳扩展；
- ❌ 不把单次项目迭代自动回写母体（**须经 ≥2 个真实项目验证后人工反哺**）；
- ❌ 严禁堆砌碎片函数风格 Lint（如硬限函数行数或圈复杂度），避免高误报逼出碎片包装；
- ❌ 严禁 AI 静默修改 A 档裁判文件或跳过传感器红灯。

---

## 七、M1–M4 里程碑与硬验收标准

| 里程碑 | 核心交付 | 可机器验证的退出标准 |
|---|---|---|
| **M1 · 立主板内核** | 协议 v1 Schema + 4 个零依赖子命令（`doctor`/`floor`/`structure`/`gate`）+ 与现有插件 3 契约说明 + 文档模板 | **已完成**（`v0.1.0`）：正反双链路单测 + 纯 PHP 夹具全绿 + 异厂商只读红队 `0 blocking` |
| **M2 · 首插 `ext-js-ts`** | 覆盖 `single` 与 `workspace` 双壳 + 单元级能力混搭 ESLint/检查模板 + 覆盖率棘轮 + UI 一致性与安全检查工具 | **已完成**（`v0.1.0`–`v0.3.1`）：单包/多包样例与真实多包前端回放校验通过 |
| **M3 · 工具化与跨生态** | `init --profile lite\|standard\|strict`、`check --stage/--verify-evidence`、`evolve`、`ext list\|path\|run`；内置 Go 语言支持与薄型 `ext-python`/`ext-go`；5 列能力图互通 | **已完成**（`v0.2.0`–`v0.4.0`）：跨 4 语言栈（JS/TS、Python、Go、Rust）实证验证通过 |
| **M4 · 开源与体系输出** | 100% 脱敏公开文档、10 分钟接入指南、扩展编写指南、`SECURITY.md`、ADR 与状态流转规范 | **已完成**（`v0.4.0` 文档标准化）：满足 `Python >= 3.10` 新仓 10 分钟内完成接入 |

---

## 八、已锁定决策（Locked Decisions）

> 完整背景与备选方案权衡见 [docs/decisions/README.md](./decisions/README.md)。

- **D1 · 仓名**：`haigeerlab/arch-harness`。
- **D2 · 主板传感器核运行时**：**`Python >= 3.10` 纯标准库**（零三方运行依赖，版本不足直接返退出码 `2`；见 [ADR-001](./decisions/ADR-001-stdlib-only-and-pure-core.md)）。
- **D3 · 与 `autopilot` 单轨边界**：仓内静态检查与分阶段门禁单轨归 `arch-harness`，与既有插件只读纯文本契约握手（见 [ADR-002](./decisions/ADR-002-single-track-boundary-with-autopilot.md)）。
- **D4 · 声明式 L3 扩展槽位**：主板不内置原生语言 Linter，扩展通过 `extension.json` 与 `arch-harness ext` 跨仓分发（见 [ADR-003](./decisions/ADR-003-extension-port-and-thin-extensions.md)）。
