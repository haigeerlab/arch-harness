# 安全说明

## 报告安全问题

请**不要**在公开 Issue 中披露漏洞利用细节。请在仓库的 **Security** 页点击 **Report a vulnerability**（[直接打开](https://github.com/haigeerlab/arch-harness/security/advisories/new)），写明受影响的版本/提交、触发路径与最小复现步骤；报告仅对提交者与维护者可见。安全修复面向最新 `main` 分支合入，并记录于 [CHANGELOG.md](./CHANGELOG.md)。

## 防护范围

`arch-harness` 是纯标准库通用工程护栏主板（`Python >= 3.10`），遵循 **纯判定核 + 薄 I/O 适配壳 + Fail-Closed 协议预检** 边界（详见 [ARCHITECTURE.md](./docs/ARCHITECTURE.md) 与 [GLOSSARY.md](./docs/GLOSSARY.md)）。

**它保证的**

- **零第三方运行依赖**：L1 主板内核仅使用 Python 3.10+ 标准库，不引入外部运行时依赖。
- **防 symlink 逃逸与独占安全写盘**：`adapters/fs_scan.py` 与 `adapters/ext_registry.py` 统一执行 `Path.resolve()` 与边界校验（`relative_to` / `is_relative_to`）；`init` 通过 `dir_fd + O_NOFOLLOW` 独占创建文件并拒绝覆盖已有文件。
- **受控子进程执行**：`gate` 与 `ext run` 在独立进程组（`start_new_session=True`）执行命令，超时按 `SIGTERM → SIGKILL`（`killpg`）回收整组；失败 `outputTail` 先执行密钥脱敏再截断至 `<= 2048` 字符。
- **隐私与脱敏扫描**：`floor` 拦截疑似硬编码密钥时强制脱敏掩码输出，绝不回显明文；公开仓文档严禁提交本机家目录路径、用户名或私有代号。

**它不保证的**

- **未审查外部 PR 的命令执行隔离**：严禁对未审查外部 PR 直接运行 `gate`、`check`（完整版）或 `ext run`；应先使用只读静态模式（如 `check --skip-gates`）。目标仓 `.harness/manifest.json` 中自行声明的门禁命令安全性由仓库维护者负责。
- **同用户本地权限隔离**：不防同一系统用户下已具备同等文件读写权限的恶意本地进程。
