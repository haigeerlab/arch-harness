# CONSTRAINTS.md — `arch-harness` 仓库自治红线

> A 档受保护文件：未经人工拍板禁止删改或放宽。预算：`<= 40` 行、`<= 15` 条。

- F01 运行时锁定 `Python >= 3.10` 纯标准库，严禁引入三方运行时依赖或使用 3.11+ 独占标准库 API。
- F02 `src/arch_harness/core/` 保持绝对 0 I/O，严禁导入 `adapters`/`cli`/`subprocess`/`os`/`shutil` 或调用 `Path.resolve()`/`open()`。
- F03 全部 4 个子命令共享同一前置协议预检；任何 Schema 非法（含 `enabled` 缺 `command`）一律返回退出码 `2`（`PROTOCOL_ERROR`）。
- F04 `adapters/fs_scan.py` 必须通过 `Path.resolve()` 与 `is_relative_to(repo_root)` 阻止 symlink 与相对路径越界。
- F05 `adapters/runner.py` 必须使用独立进程组并在超时时发送 `SIGTERM`/`SIGKILL`（`killpg`）清理子进程。
- F06 `floor` 命中疑似密钥时必须强制脱敏掩码输出，严禁在报告或日志中回显密钥明文。
- F07 顶层 JSON `status` 收敛为 4 态（`PASS`/`FAIL`/`SKIPPED`/`PROTOCOL_ERROR`），`--json` 时 stdout 绝不混入非 JSON 文本。
- F08 未知豁免规则与缺失目标文件必须 Fail-Closed 报错，严禁自动放行或删除豁免条目。
- F09 公开仓库严禁提交本机绝对路径、用户名、明文密钥或任何私有业务项目代号。
- F10 对 `autopilot` / `spec-guard` / `delegate` / `kb` 保持零改动，仅只读兼容 `CONSTRAINTS.md` 与 `spec/CAPABILITY-MAP.md`。
