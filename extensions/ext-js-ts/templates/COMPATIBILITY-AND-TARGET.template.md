# 兼容版本基线与视口契约模板（`COMPATIBILITY-AND-TARGET`）

> 本文件作为 `docs/COMPATIBILITY-AND-TARGET.md` 的立项确认单模板，属于**模板与 AI 立项流程契约**（不会自动修改 `arch-harness init` 主板逻辑）。
> 立项时若用户未显式指定目标运行环境，须按对应软件形态填入下方**强制默认预设**并在需求摘要中**高亮明示**（请用户确认或下调）；若显式要求低于默认基线的版本，须在 `docs/TEST-PLAN.md` 增补至少 1 条降级兼容核销项。

---

## 1. 本项目声明摘要

- **软件形态**：`<Web 产品 / 桌面端 / 移动 App / 后端-CLI-SDK>`
- **兼容版本策略**：`<采用默认预设 / 显式下调至：...>`
- **Web / UI 视口契约（`Viewport Profile`）**：`<desktop-only / mobile-first / responsive-dual / N/A>`
- **验收视口清单**：`<如 1440×900 + 1024×768 / 375×812 + 430×932 / 1440×900 + 768×1024 + 375×812>`
- **低版本降级核销项 ID（若下调必填）**：`<N/A 或 TP-COMPAT-01>`

---

## 2. 四大软件形态强制默认兼容预设

| 软件形态 | 强制默认预设（未指定时生效） | 对应的机器配置文件（直连工具链） | 低版本降级触发策略 |
|---|---|---|---|
| **Web 产品** | **Baseline Widely Available**：`Chrome >= 114, Edge >= 114, Safari >= 16.4, Firefox >= 115` | `package.json` `browserslist` + `vite.config` `build.target` + `tsconfig.json` `target`/`lib` | 下调（如 Chrome 88 / Safari 14）时降低 `build.target`、按需启用 `autoprefixer`/legacy 产物，禁用或 polyfill `<dialog>`、`:has()`、Container Queries、`Object.hasOwn`、`Array.at` |
| **桌面端** | `macOS >= 13`, `Windows 10 21H2+`, `Ubuntu 22.04+`（Electron 锁主版本；Tauri/Wails 特别锚定 **WKWebView ≈ 系统 Safari 版本**） | `wails.json` / `tauri.conf.json` / Electron 版本 + 前端 `browserslist` | 需兼容 macOS 12 或旧 WebView2 时，前端 CSS/JS 须按对应 Safari 15 / 引擎基线降级，不得按最新 Chrome 编写 |
| **移动 App / 跨端** | `iOS >= 16`, `Android API >= 29`（Android 10） | `IPHONEOS_DEPLOYMENT_TARGET` / `minSdkVersion` / 跨端引擎配置 | 低于基线时切换兼容导航、权限申请与 WebView 降级路径 |
| **后端 / CLI / SDK** | `Node >= 20 LTS` / `Python >= 3.10` / `Go >= 1.22` / `Rust MSRV 1.80`；OS 明确 `POSIX` 或 `Cross-platform`；DB 明确最低版本（如 `SQLite >= 3.35`） | `engines.node` / `requires-python` + `ruff target-version` / `go.mod` / `Cargo.toml` `rust-version` | 低于基线时禁用新语法与新 SQL 特性（如 Python 3.9 禁运行时联合类型与 `match/case`；低版 SQLite 禁 `RETURNING`） |

### 机器配置核销清单（动码前落盘）

- [ ] 前端：`package.json` `browserslist` 与构建工具 `build.target` 已对齐上述基线；
- [ ] 类型/静态：`tsconfig.json` 或 `pyproject.toml`/`ruff`/`go.mod`/`Cargo.toml` 目标版本已对齐；
- [ ] 若显式下调至低于默认预设，已在 `docs/TEST-PLAN.md` 登记 `TP-COMPAT-*` 降级兼容测试项并说明验证方式。

---

## 3. Web / UI 三档视口契约（`Viewport Profile`）

> 存量未声明 `Viewport Profile` 的旧项目默认沿用原双视口验收基线（`1440×900` + `375×812`）。新项目立项时按产品形态显式三选一：

| 档位 | 适用产品与默认推荐 | 布局开发范围 | 自动化验收视口 |
|---|---|---|---|
| **`desktop-only`** | 后台系统、数据工作台、画布/IDE/编辑器、桌面端壳（默认） | 深挖桌面主视口与分屏窄窗；手机端仅保不白屏或提示桌面端访问，不做昂贵的移动端交互重写 | `1440×900` + `1024×768`（或桌面应用声明的默认窗/窄窗尺寸） |
| **`mobile-first`** | 移动 H5、扫码表单、活动页、嵌入式移动端（默认） | 主攻 `375–430px` 单列触控；桌面端居中限宽容器呈现 | `375×812` + `430×932` |
| **`responsive-dual`** | C 端官网、文档站、内容社区、明确要求跨端办公的 Web 应用 | 完整三档断点，且必须在 `docs/DESIGN-SYSTEM.md` 写死每个断点的布局变形规则（侧栏变抽屉、多栏变 Tab、表格变卡片） | `1440×900` + `768×1024` + `375×812` |
