# 第 3 层生态扩展编写指南（EXTENSION-GUIDE）

本指南以已落地的 [`ext-js-ts`](../extensions/ext-js-ts/README.md) 为参考实现，说明如何为 `arch-harness` 新增第 3 层生态扩展（例如未来经真实项目驱动的 `ext-php-laravel`、`ext-rust-tauri`、`ext-godot`）。

契约总览见 [EXTENSION-PORT.md](../extensions/EXTENSION-PORT.md)。

---

## 1. 核心铁律

1. **零改动主板内核**：严禁修改 `src/arch_harness/`（尤其不得在 `core/` 硬编码语言工具名或白名单规则）；
2. **禁止造空壳扩展**：没有真实目标仓库验证前，不提前编写占位扩展；
3. **只通过 3 个声明式接入点对接主板**：单元能力模板、门禁命令映射（`0/1/77`）、语义级补充检查。

---

## 2. 标准目录布局

在 `extensions/` 下新增 `ext-<ecosystem>/`：

```text
extensions/ext-<ecosystem>/
├── README.md                          # 安装、能力标签、命令用法与验证说明
├── extension.json                     # 跨仓分发工具清单（arch-harness ext list/path/run 消费）
├── capabilities.json                  # 单元级能力标签声明（环境 × 框架）
├── templates/
│   ├── single.manifest.json           # 单包仓 .harness/manifest.json 模板
│   └── workspace.manifest.json        # 多包仓 .harness/manifest.json 模板
├── bin/                               # 语义级检查脚本（仅在需要时提供，遵守 0/1/2/77）
├── examples/
│   ├── single-<sample>/               # 最小单包可运行样例
│   └── workspace-<sample>/            # 最小多包混搭可运行样例
└── tests/                             # 扩展自身正反双链路单测
```

---

## 3. 必须遵守的 4 项契约

### 3.1 `capabilities.json`（单元级能力标签）

能力标签挂在每个 `units[]` 条目上，而非仓库全局锁死，支持同一多包仓内自由混搭（参考 `extensions/ext-js-ts/capabilities.json`）：

```json
{
  "schemaVersion": 1,
  "extension": "ext-<ecosystem>",
  "capabilities": {
    "example-lib": {
      "description": "Pure library unit without framework runtime coupling",
      "forbiddenImports": []
    }
  }
}
```

### 3.2 门禁退出码契约

所有挂入 `.harness/manifest.json` `gates.<name>.command` 的扩展脚本必须遵守：

| 退出码 | 扩展脚本独立运行语义 | 作为 `gates.<name>.command` 子进程时的主板裁决 |
|---|---|---|
| `0` | `PASS` | `PASS`（门禁通过） |
| `1`（或其他非 `0`/非合法 `77`） | `FAIL` | `GAT_CMD_FAILED`（`FAIL`，阻断交付） |
| `2` | `PROTOCOL_ERROR`（配置/输入/环境异常） | `GAT_CMD_FAILED`（`FAIL`；主板仅对自身协议预检返回顶层 `2`） |
| `77` | `SKIPPED` | **仅 `status == "deferred"` 时为 `SKIPPED`**；`enabled` 门禁返 `77` 直接判 `GAT_UNEXPECTED_NA (FAIL)` |

优先推荐在模板中使用 `string[]`（argv 直传）形式配置 `command`，避免 shell 注入。

### 3.3 统一 4 态 JSON 输出

扩展脚本支持 `--json` 时，stdout 必须只输出合法 JSON，顶层 `status` 收敛为 4 态（`PASS` / `FAIL` / `SKIPPED` / `PROTOCOL_ERROR`），每条 `findings` 附带 `code`、`severity`、`tier`、`file`、`line`、`message`、`fixHint` 与 `action`。

### 3.4 安全路径与只读默认

- 任何涉及文件读写的扩展脚本，必须先规范化路径并拒绝穿越仓库根目录或经 symlink 逃逸；
- 在 Python 3.13+ 中，`Path.resolve(strict=False)` 对循环软链不再抛 `RuntimeError`；对既有文件或软链做防逃逸校验时应使用 `resolve(strict=True)` 并同时捕获 `(OSError, RuntimeError)`，确保跨 Python 3.10–3.13 均保持 Fail-Closed 行为；
- 多语言混编仓可同时挂载多个生态扩展（例如 `ext-go` + `ext-js-ts`），并通过各工具支持的作用域参数限定范围（`check-go-toolchain` / `check-py-toolchain` 用 `--target`，`check-go-purity` / `check-py-purity` 用 `--core-dir`，`ext-js-ts` 工具用 `--repo` / `--dist` 等），避免跨生态误扫或遍历 `node_modules/` 等非业务目录；
- 涉及 `git diff` 基线或覆盖率报告解析时，遇到输入缺失或损坏应 Fail-Closed 返回退出码 `2`，严禁静默放行。

---

## 4. 验收清单（提 PR 前必过）

1. **双样例全绿**：`examples/single-*` 与 `examples/workspace-*` 均能被主板 `doctor`、`structure`、`floor`、`gate`、`check` 跑通；
2. **真实仓隔离回放**：选取至少 1 个真实目标仓库的临时副本做只读回放，零误报且原仓 `git status` 干净；
3. **人工注入必检出**：对扩展覆盖的每类违规（如删断言、空块、覆盖率回退、幽灵配置），在单测中验证正反双链路 100% 检出；
4. **主板集成测试**：在 `tests/` 添加 `test_ext_<ecosystem>_integration.py`，验证扩展测试套件与主板端到端联动；
5. **零改主板核验**：执行 `git diff --name-only main -- src/` 确认输出为空；
6. **公开仓脱敏**：确认无本机绝对路径、用户名、明文密钥或私有业务代号。
