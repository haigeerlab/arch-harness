# `arch-harness` 总技术实现方案（ARCHITECTURE v1.0）

> **设计锚点**：严格遵循 [PRD.md](./PRD.md)、[GLOSSARY.md](./GLOSSARY.md)、[FLOWS-AND-STATES.md](./FLOWS-AND-STATES.md) 与 [decisions/README.md](./decisions/README.md)，以 **土豆姐（Lauren Tan `@poteto`）约束倒金字塔 × SLGH** 为第一性原理，构建零三方运行依赖（`Python >= 3.10` 标准库）的通用工程护栏主板。

---

## 一、第一性原理：土豆姐约束倒金字塔 × SLGH 落位

**核心信条**：约束能向下砸进结构和机器，绝不留在自然语言提示词里；**报错信息本身就是最好的自愈提示词**。

| 倒金字塔层级（由硬到软） | `arch-harness` 的精确工程落位 | 杜绝什么退化 |
|---|---|---|
| **L0 · 物理结构与数据契约（100% 硬）** | `manifest.json` 共享前置预检 Fail-Closed；`core/` 物理目录禁止 `subprocess`/写盘/`Path.resolve()`，只收纯数据结构 | 缺字段静默跳过、内核耦合特定语言或 OS |
| **L1 · 静态传感器 + 自愈报错** | `floor` / `structure` / `gate` 强制输出结构化 `fixHint` + 唯一 `action`（B/C 档指明改法，A 档 `STOP_AND_ASK_HUMAN`） | 只丢冷冰冰红字导致 AI 乱改、降标硬凑 |
| **L2 · 行为自证证据** | 所有子命令支持 `--json` 输出 4 态机器证据报告，供 `autopilot`/`spec-guard`/`delegate` 核验；M1 附正反双链路 + 纯 PHP 夹具 | 拿“没报错”或假绿充当验收证据 |
| **L3 · 自然语言与园艺剪枝** | `AGENTS.md`/`CONSTRAINTS.md` 压顶 + 规则迁 Lint 出栈 + **死豁免反检 + 幽灵单元反检** | 屎山文档膨胀、过期临时豁免永久赖着不走 |

---

## 二、仓库物理目录与单向依赖拓扑

仓库：`haigeerlab/arch-harness`

```text
arch-harness/
├── .harness/
│   └── manifest.json              # 自举：用自己守自己（repoShape: "single"）
├── AGENTS.md                      # <= 100 行 AI 地图
├── CONSTRAINTS.md                 # <= 15 条仓库自治红线
├── SECURITY.md                    # 安全漏洞反馈与防护边界
├── docs/                          # PRD / ARCHITECTURE / GLOSSARY / FLOWS-AND-STATES / decisions/ / QUICKSTART / EXTENSION-GUIDE
├── pyproject.toml                 # requires-python >= 3.10，零三方依赖
├── src/
│   └── arch_harness/
│       ├── core/                  # 【纯判定核】0 subprocess / 0 写盘 / 0 Path.resolve()
│       │   ├── manifest.py        # Schema v1 强校验与纯词法相对路径校验
│       │   ├── floor_rules.py     # diff 解析/字段级 manifest 权限/stage 防放宽/7 语言压制/密钥脱敏
│       │   ├── structure_rules.py # 文档预算/断链/新单元/幽灵单元/死豁免/5 列能力图门禁晋级
│       │   ├── gate_policy.py     # 0/1/2/77 退出码裁决、--stage 过滤与多门禁聚合纯函数
│       │   ├── init_rules.py      # init 参数校验、profile 模板（lite/standard/strict）与自检纯函数
│       │   ├── check_policy.py    # check 多步聚合纯函数
│       │   ├── evolve_rules.py    # evolve 只读提案与预警纯函数
│       │   ├── ext_rules.py       # L3 extension.json 声明校验与工具入口解析纯函数
│       │   ├── test_plan_rules.py # milestone/final 阶段 docs/TEST-PLAN.md 只读核销纯函数
│       │   └── report.py          # 4 态 JSON/文本渲染与唯一诊断码真值表
│       ├── adapters/              # 【薄 I/O 适配壳】仅封装外部世界读写
│       │   ├── git_diff.py        # 调用 git diff --unified=0 --find-renames 与基线选择
│       │   ├── fs_scan.py         # Path.resolve()+is_relative_to 防 symlink 越界、扫描与有效行数
│       │   ├── fs_write.py        # init 安全探测与 dir_fd + O_NOFOLLOW 独占写盘
│       │   ├── ext_registry.py    # 随包 L3 扩展发现与安全路径解析
│       │   └── runner.py          # 安全子进程执行（argv/sh -c + timeout + killpg + 脱敏 outputTail）
│       ├── templates/             # L1 通用随包模板（TEST-PLAN.template.md）
│       └── cli/                   # 【薄命令行入口】共享前置预检 + 组装 core/adapters
│           └── main.py            # 子命令：doctor / floor / structure / gate / init / check / evolve / ext
├── extensions/                    # 第 3 层生态扩展（ext-js-ts / ext-python / ext-go）
│   └── EXTENSION-PORT.md
└── tests/                         # 正反双链路单测 + 异常 manifest + 纯 PHP 夹具
    ├── fixtures/
    │   ├── php_sample/            # 验证主板零 JS/TS 耦合
    │   └── workspace_sample/      # 验证新单元/幽灵单元/死豁免/exit 77
    └── test_*.py
```

```mermaid
flowchart LR
  CLI["cli/main.py<br/>共享预检与退出码映射"] --> AD["adapters/<br/>git / fs / subprocess"]
  CLI --> CORE["core/<br/>0 I/O 纯判定核"]
  AD -. "纯 dataclass/dict 输入" .-> CORE
  CORE -. "Report + Findings + fixHint" .-> CLI
  CORE -. "0 依赖" .-> EXT["extensions/*（声明式接入）"]
```

**路径解析分工红线**：`core/manifest.py` 仅做纯词法相对路径校验（禁绝对路径、`\`、`\x00`、`..`、冗余 `.`、尾 `/` 与 `//`）；真实 `Path.resolve()` 与 `is_relative_to(repo_root)` 防 symlink 逃逸统一收敛在 `adapters/fs_scan.py`。`core/` 严禁导入 `adapters/`、`cli/`、`subprocess`、`os`、`shutil` 或调用 `open()` / `Path.resolve()`。

---

## 三、统一 JSON 证据报告与 `fixHint` 契约

全部子命令支持 `--json`，stdout 仅输出合法 JSON，顶层 `status` 收敛为 4 态（`PASS` / `FAIL` / `SKIPPED` / `PROTOCOL_ERROR`）：

```json
{
  "schemaVersion": 1,
  "tool": "structure",
  "status": "FAIL",
  "exitCode": 1,
  "findings": [
    {
      "code": "STR_EXEMPTION_TARGET_MET",
      "severity": "blocking",
      "tier": "B",
      "file": ".harness/manifest.json",
      "line": 1,
      "message": "EX-001 目标文件 apps/web/src/legacy-entry.ts 有效行数 310 <= 450，豁免已失效",
      "fixHint": "从 .harness/manifest.json 的 exemptions[] 删除 EX-001，并清理对应 Lint 豁免",
      "action": "PLAN_UPDATE"
    }
  ],
  "summary": { "blocking": 1, "warn": 0, "skipped": 0 },
  "unverified": []
}
```

---

## 四、四大核心子命令精确实现算法

### 4.1 共享前置协议预检（四子命令统一入口）
1. 校验 `sys.version_info >= (3, 10)`（否则 `PROTO_PYTHON_TOO_OLD`，退出码 `2`）；
2. 校验 `shutil.which("git")` 与目标路径为有效目录/Git 仓（否则 `PROTO_GIT_MISSING`，退出码 `2`）；
3. 读取并严格校验 `.harness/manifest.json`（缺失报 `PROTO_MANIFEST_MISSING`；字段白名单、无重复 `path`/`ruleKey`/`id`、纯词法相对路径、`single` 固定 `unitRoots == ["."]` 且唯一单元 `"."`、`enabled` 门禁必填 `command`、`blueprint` 合法），任何失败一律返退出码 `2`（`PROTOCOL_ERROR`）。

### 4.2 `arch-harness doctor [--repo <path>] [--json]`
运行共享前置预检，全过返 `PASS (0)`，并在文本模式提示“未审查外部 PR 禁止直接运行 `gate`”。

### 4.3 `arch-harness floor [--base <ref>] [--repo <path>] [--json]`
1. 由 `adapters/git_diff.py` 解析默认 `--base`（显式 `--base` 先 `rev-parse --verify` 校验，失败返 `2`；缺省时当前非 `main` 分支且 `main` 存在则取 `main`，否则取 `HEAD`，空仓回退空树 SHA），执行 `git -c core.quotepath=false diff --unified=0 --no-color --find-renames <base>`；
2. 由 `core/floor_rules.py` 解析 `rename from`/`rename to`/`deleted file mode`/`+++ /dev/null`/二进制 hunk 并执行纯函数判定：
   - **A 档保护**：命中 `manifest.protectedPaths` → `FLR_PROTECTED_PATH_TOUCHED`（`tier: A`，`action: STOP_AND_ASK_HUMAN`）；
   - **`.harness/manifest.json` 字段级权限**：仅修改 `schemaVersion`/`protectedPaths`、删除或降级既有 `gate`、新增/放宽既有 `exemptions`（延后 `expires`、增大 `targetMax`、篡改 `rule`/`path`）触发 A 档阻断；合法单元登记、`deferred -> enabled` 与删死豁免走 B 档不误拦；
   - **7 语言压制注释表**：`ts/js`、`py`、`php`、`rs`、`cs`、`gd`、`go`（`//nolint`） → `FLR_SUPPRESSION_ADDED`（`blocking`）；
   - **密钥正则**：命中后**强制脱敏掩码输出**，绝不回显明文 → `FLR_SECRET_SUSPECT`（`blocking`）；
   - **启发式提示**：新增注释 `TODO:`/`FIXME:` / 明显空 `catch {}` 或 `except: pass` → `FLR_TODO_ADDED` / `FLR_EMPTY_BLOCK_SUSPECT`（`warn`）。
3. 汇总：`blocking > 0` 返 `FAIL (1)`，否则返 `PASS (0)`。

### 4.4 `arch-harness structure [--repo <path>] [--today YYYY-MM-DD] [--json]`
支持注入 `--today` 保证单测 100% 确定性：
1. **文档预算与断链**：检 `AGENTS.md <= 100` 行、`CONSTRAINTS.md <= 40` 行且规则条数 `<= 15`；扫描根 `AGENTS.md` 内相对 Markdown 链接目标存在性（防越界）；
2. **正向新单元拦截**：仅 `workspace` 形态按安全 `unitRoots` 子集扫描真实直接子目录（排除隐藏目录与构建缓存），未登记进 `units[].path` → `STR_UNIT_UNREGISTERED`；`single` 形态跳过子目录发现；
3. **反向幽灵单元反检**：仅检 `manifest.json` 内的 `units[].path`，磁盘不存在 → `STR_GHOST_UNIT`；
4. **门禁晋级联动**（若 `spec/CAPABILITY-MAP.md` 存在）：解析已标 `PASS` 的模块 ID，若某 `gates.<name>` 为 `deferred` 且 `enableAtModule` 命中 `PASS` → `STR_GATE_PROMOTION_REQUIRED`；
5. **死豁免反检**：遍历 `exemptions[]`：
   - 未知 `rule` → 仅报 `STR_EXEMPTION_RULE_UNKNOWN`（`tier: A`，`STOP_AND_ASK_HUMAN`，Fail-Closed，绝不自动放行或删除）；
   - `today > expires` → `STR_EXEMPTION_EXPIRED`；
   - 目标文件缺失、越界或非普通文件 → `STR_EXEMPTION_TARGET_MISSING`（不冒充 `TARGET_MET`）；
   - `rule == "max-lines"` 时按跳过空行与行首单行注释（`//`、`#`、`--`）的有效行计数；`<= targetMax` → `STR_EXEMPTION_TARGET_MET`。

### 4.5 `arch-harness gate [--only <name>] [--timeout <sec>] [--repo <path>] [--json]`
1. 经共享前置预检保证 `enabled` 门禁已配有效 `command`；`--only` 指向不存在的门禁返 `GAT_UNKNOWN_GATE`（退出码 `2` / `PROTOCOL_ERROR`）；
2. 遍历目标 `manifest.gates`：
   - `status == "deferred"`：无 `command` 直接 `SKIPPED`；有 `command` 则执行，`0 -> PASS`、`77 -> SKIPPED`、超时 -> `GAT_CMD_TIMEOUT`、其他非零 -> `GAT_CMD_FAILED`；
   - `status == "enabled"`：`0 -> PASS`、**`77 -> GAT_UNEXPECTED_NA (FAIL)`**、超时 -> `GAT_CMD_TIMEOUT`、其他非零 -> `GAT_CMD_FAILED`。
3. 聚合：任一 `FAIL` → `FAIL (1)`；否则全为 `SKIPPED` 且数量 > 0 → `SKIPPED (0)`；否则 `PASS (0)`。
4. **安全执行契约**：`command` 支持 `string[]`（argv 直传，推荐）或 `string`（经 `/bin/sh -c`）；`cwd` 锚定 `repo_root.resolve()`；`start_new_session=True` 独立进程组，超时（默认 120s）依次发 `SIGTERM`/`SIGKILL`（`killpg`）清理整个进程组。

### 4.6 M3a 轻量工作流子命令（`init` / `check` / `evolve`）
- **`init`**：共用环境预检（Python >= 3.10 + `git`），生成最小 Schema v1 `.harness/manifest.json` 并经 `parse_manifest` 自检；`adapters/fs_write.py` 逐段拒绝 symlink 与越界路径，全量预检后以 `"x"` 模式独占写盘；目标已存在报 `INIT_TARGET_EXISTS (1)`（`--dry-run` 亦不假绿）；
- **`check`**：前置一次性校验全部参数（`--today`、`--timeout`、`--only`、`--base`、`--skip-gates` 互斥），按 `doctor → structure → floor → gate` 顺序执行并经 `core/check_policy.py` 以 `PROTOCOL_ERROR (2) > FAIL (1) > PASS (0)` 聚合；
- **`evolve`**：严格只读，复用 `scan_structure` 与 `evaluate_structure`，经 `core/evolve_rules.py` 生成结构化 `required`（阻断）与 `advisory`（临期豁免与文档预算压力）提案，绝不提供自动改盘开关。

---

## 五、生态扩展插槽规范（Extension Port v1）

详见 [EXTENSION-PORT.md](../extensions/EXTENSION-PORT.md)。主板内核永远不感知 `pnpm`、`eslint`、`composer`、`cargo` 或 `godot`，扩展仅通过单元能力模板、门禁命令映射（`0/1/77`）与语义级补充检查（如覆盖率棘轮、语言原生白名单）3 个纯声明点接入。

---

## 六、M1 自举（Dogfooding）与测试矩阵

- **自举**：`arch-harness` 根目录自带 `.harness/manifest.json`（`repoShape: "single"`, `blueprint: "contract-core"`, `languages: ["py"]`, `protectedPaths: ["CONSTRAINTS.md"]`），每次改动跑通自己的 `doctor` / `floor` / `structure` / `gate`。
- **M1 必过测试矩阵**（`python3 -m unittest discover -s tests -t .`）：
  1. `manifest` 强校验：缺必填、未知键、重复 `path`/`ruleKey`/`id`、路径穿越/绝对路径、`single` 配错 `unitRoots`、`enabled` 缺 `command`、未知 `blueprint` 全部返回退出码 `2`；
  2. `floor` 与 `git_diff` 正反双链路：7 语言压制注释命中 + 密钥脱敏 + A 档路径与 `manifest.json` 字段级权限 + rename/delete/二进制 hunk + 默认 `--base` 选择；
  3. `structure` 正反双链路：超行/超条数文档、断链、`single` 跳过子目录、`workspace` 新单元拦截与缓存排除、幽灵单元、门禁晋级联动、死豁免（过期/目标缺失/达标/未知规则 Fail-Closed）、symlink 逃逸防御、**纯 PHP 夹具仓零 JS 耦合通过**；
  4. `gate` 退出码矩阵：`deferred` 无命令/`77` → `SKIPPED (0)`、`enabled` 返 `77` → `GAT_UNEXPECTED_NA (1)`、`string[]` 与 `string` 命令、超时 `killpg` 清理进程组、混合聚合与 `--only` 未知门禁返 `2`。
