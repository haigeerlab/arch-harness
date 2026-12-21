# 通用前端安全与上线就绪分级基线（`RELEASE-SECURITY-BASELINE`）

> 本基线面向 `extensions/ext-js-ts` 生态下的所有前端项目，配套 [FRONTEND-UI-BASELINE.md](./FRONTEND-UI-BASELINE.md) 与 [TEST-PLAN.template.md](./TEST-PLAN.template.md) 使用。
> 采用 **「累计分级 + 适用条件 + 推荐验证手段 / 原生门禁」** 结构，将质量目标与具体工具实现解耦；不适用项须显式标注 `N/A` 及理由，严禁口头豁免。

---

## 1. 累计分级关系与状态字段定义

- **累计关系**：**`L0`（所有前端项目通用底线） ⊂ `L1`（含 `L0` 全部 + 联网/多租户/认证/AI 增选） ⊂ `L2`（含 `L0 + L1` 全部 + 生产大版本/高风险上线专项）**。
- **字段分离**（在 `TEST-PLAN.md` 核销表中分列记录，严禁混写）：
  - **`验证方式`**：`auto`（自动化命令或测试套件） / `manual`（人工复核或走查）；
  - **`结果状态`**（沿用 `TEST-PLAN` 唯一状态枚举）：`PENDING` / `PASS` / `FAIL` / `BLOCKED` / `N/A`（严禁将 `manual` 当作已完成状态）。
- **放行判定**：本次适用等级下所有必需条目状态均为 `PASS`（或附合法理由的 `N/A`）方可放行；任一必需项为 `PENDING` / `FAIL` / `BLOCKED` 均阻止里程碑通过。

---

## 2. L0：所有前端项目通用底线（含纯本地离线工具）

| 编号 | 质量目标 | 适用条件 | 推荐验证手段 / 原生门禁 |
|---|---|---|---|
| **SEC-01** | 危险执行与 XSS 汇点受控、外部链接安全 | 所有前端项目 | 日常增量 PR 跑 `check-js-security.mjs --scope static --scan-mode diff`；**首次安全基线核销与发布 `MS-Final` 必跑 `--scope static --scan-mode full`**（记录扫描模式与基准）+ 白名单消毒库（如 DOMPurify）+ `TEST-PLAN` 第 5 象限恶意载荷测试（XSS、`javascript:`、导入 JSON `__proto__` 过滤、正则 ReDoS 边界）。经批准的富文本文件通过 `--allow-html-sink` 放行并记录消毒测试引用 |
| **SEC-02** | 单一 lockfile、冻结安装与高危依赖审计 | 所有含依赖的前端项目 | `check-js-security.mjs --scope supply-chain`（多单元独立安装边界分别检测）+ 目标仓原生冻结安装（`npm ci` / `pnpm install --frozen-lockfile`）+ 安装脚本门禁（默认禁跑未审生命周期脚本，如 pnpm `strictDepBuilds: true` / npm `ignore-scripts`）+ 原生 `audit --audit-level=high`（按可达性研判，禁盲跑 `--force`） |
| **SEC-03** | 生产产物防泄密与基础 CSP 兼容 | 所有有生产构建产物的项目 | `check-js-security.mjs --scope dist --dist dist`（严格 CSP 项目加 `--strict-csp`）；零 `*.map` 外泄、零高置信度私钥/密钥泄漏、禁敏感环境变量误挂 `VITE_*`/`NEXT_PUBLIC_*`；若出现超限未扫产物（`unverified[]`），不得直接口头宣称“零泄漏 `PASS`”，须记录处置或人工签字核销 |
| **REL-01** | 自动化无障碍基线（补强 `U0-6`） | 所有浏览器 UI | 目标仓自装 `@axe-core/cli` 或 `@axe-core/playwright`（`critical/serious = 0`）+ 文本/组件对比度（`4.5:1` / `3:1`）+ 200% 缩放检查；读屏未实测时验证方式记 `manual`、结果状态诚实标 `PENDING` 或 `BLOCKED` |
| **REL-02** | 包体预算与防膨胀棘轮 | 所有有生产构建产物的项目 | 目标仓自装 `size-limit` 或构建脚本断言（参考初始路由 JS `< 200–250KB gzip`、CSS `< 50KB gzip`，按项目体量校准并固化上限） |
| **REL-03** | 客户端旧版数据兼容与死代码清理 | 使用 `localStorage` / `IndexedDB` / 导入导出的项目 | 保留 Schema 版本号与旧版/损坏数据降级测试夹具（禁止直接白屏崩溃）；里程碑建议执行一次 `knip` 清理死代码与僵尸依赖 |

---

## 3. L1：联网 / 多租户 / 含认证或 AI 输出项目增选（累计含 L0）

| 编号 | 质量目标 | 适用条件 | 推荐验证手段 / 原生门禁 |
|---|---|---|---|
| **SEC-04** | 安全响应头、CORS 与会话凭据边界 | 存在服务端/API/登录态 | 响应头核对（`CSP`、`HSTS`、`X-Content-Type-Options: nosniff`、`X-Frame-Options`、`Referrer-Policy`、`Permissions-Policy`）；CORS 显式源白名单（禁 `*` + credentials）；认证凭据走 `httpOnly` / `secure` / `sameSite` Cookie，**禁存 `localStorage` / `sessionStorage`**；登出/切租户彻底清理缓存与复合存储键 |
| **SEC-05** | 隐私最小化（PII）与 AI/LLM 输出边界 | 采集用户数据或含 AI 功能 | PII 最小化与留存/删除路径；日志、埋点与错误上报禁止透出 Token/密码/PII；LLM 输出一律按不可信输入（`OWASP LLM05`），先校验与编码再渲染或路由 |
| **REL-04** | Core Web Vitals、长时内存与异步稳态 | 联网业务/长驻页面 | 固定测量口径（生产构建同源预览、桌面 `1440×900` 与移动 `375×812` Slow 4G、Lighthouse 3 次冷启动中位数）：`LCP <= 2.5s`、`CLS <= 0.1`、`INP <= 200ms`；长驻 WebSocket/定时器场景验证堆内存趋势；错误上报接入结构化字段与 `requestId`，清除调试 `console.log` |
| **REL-05** | 跨引擎抽样、弱网与低版本降级 | 面向公网多浏览器用户 | 里程碑抽样 Safari（WebKit）与 Firefox（Gecko）；覆盖弱网/断网/超时可恢复错态；低于基线的旧浏览器提供友好降级提示页（禁静默白屏） |

---

## 4. L2：生产大版本 / 高风险上线专项（累计含 L0 + L1）

| 编号 | 质量目标 | 适用条件 | 推荐验证手段 / 原生门禁 |
|---|---|---|---|
| **SEC-06** | 5 分钟轻量威胁建模与 Abuse Case | 新建高风险链路（认证/支付/上传/外链导入） | 列出信任边界、敏感资产、STRIDE 简表与对应 Abuse Case，随方案与用例一并入库审查 |
| **REL-06** | 上线开关、灰度阈值、回滚预案与公网 Meta | 首次公网发布或大版本切换 | Feature Flag（双态测试 + 过期清理日期）；回滚红线须注明对比基准版本、统计窗口（如 `15–30` 分钟）与最小样本量（参考：报错率 `> 2x` 基线、P95 `> +50%` 基线、新 JS 报错 `> 0.1%` 会话；低流量/首版项目标明最小样本下限并改用人工盯盘 + 绝对错数阈值）；上线后 1 小时首检清单；公网站点补齐 Title/Meta/OG/Canonical/Robots 与静态资源缓存头核对 |

---

## 5. 挂载与边界说明

- `extensions/ext-js-ts` 本身保持**零三方运行时依赖**，不内置 Playwright、`@axe-core/*`、`size-limit`、`knip` 或 Lighthouse；
- 静态安全检查工具 `bin/check-js-security.mjs` 的 `string[]` `argv` 挂载示例及 `deferred -> enabled` 迁移约束见 [ext-js-ts README](../README.md)；
- 静态正则扫描无法替代 AST 级 SAST、运行时安全头验证与原生依赖漏洞库审计，相关边界已在报告 `unverified[]` 中诚实声明。
