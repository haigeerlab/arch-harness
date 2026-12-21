# 视觉设计系统与 Token 契约模板（`DESIGN-SYSTEM`）

> 本文件作为 `docs/DESIGN-SYSTEM.md` 的标准模板，配合 [COMPATIBILITY-AND-TARGET.template.md](./COMPATIBILITY-AND-TARGET.template.md) 与 [FRONTEND-UI-BASELINE.md](./FRONTEND-UI-BASELINE.md) 使用。
> 目标：动码前冻结 **6 组结构化 Token Scale**，开发期落地 **4 件强制沉淀资产**，并通过 `check-ui-consistency` 机械防漂移，避免跨页间距/色权漂移与容器穿框。

---

## 1. 六组结构化 Token Scale（动码前冻结）

### 1.1 Color & Contrast Pairs（明暗合法配对，普通文本 `>= 4.5:1`）

| 语义角色 | Light 配对（背景 / 前景） | Dark 配对（背景 / 前景） | 对比度核销 |
|---|---|---|---|
| 画布 / 主文本 | `--bg-canvas` / `--text-primary` | `--bg-canvas` / `--text-primary` | `>= 4.5:1` |
| 卡片 / 次级文本 | `--bg-surface` / `--text-secondary` | `--bg-surface` / `--text-secondary` | `>= 4.5:1` |
| 输入框 / Placeholder | `--bg-surface` / `--text-placeholder` | `--bg-surface` / `--text-placeholder` | `>= 4.5:1` |
| 禁用态（控件 / 文案） | `--bg-subtle` / `--text-disabled` | `--bg-subtle` / `--text-disabled` | 清晰可辨且不可交互 |
| 主动作（`primary`） | `--accent` / `--accent-contrast` | `--accent` / `--accent-contrast` | `>= 4.5:1` |
| 危险动作（`danger-outline`） | `--bg-surface` / `--danger` | `--bg-surface` / `--danger` | 仅描边与文本，禁与主按钮撞实心色 |
| 低权重 / 折叠动作（`ghost`） | `--bg-surface` 或透明 / `--text-primary`（或高对比次级色） | `--bg-surface`（或悬停态底色） / `--text-primary`（或高对比次级色） | `>= 4.5:1`，暗色下禁深灰底配低对比度灰字 |

### 1.2 Spacing, Radius & Page Metrics Scale（4px 阶梯 + 页面语义度量）

| Token | 默认推荐值 | 用途 |
|---|---|---|
| `--space-1` .. `--space-6` | `4 / 8 / 12 / 16 / 24 / 32px` | 组件内部间距与元素间隔（禁随意手写 `13px`/`7px`） |
| `--radius-sm` / `--radius-md` / `--radius-lg` | `4 / 8 / 12px` | 输入框/徽章、卡片/面板、弹窗（禁无层级全圆角） |
| `--page-padding` | `16px` 或 `24px` | 所有业务页面统一内边距 |
| `--section-gap` | `16px` 或 `24px` | 区块与表单组垂直间距 |
| `--card-padding` | `16px` | 信息卡与指标卡内边距 |
| `--sidebar-width` / `--topbar-height` | `220–240px` / `48–56px` | 固定侧栏与顶栏统一骨架度量 |

### 1.3 Typography & Overflow Rules

- 明确标题（`h1`–`h3`）、正文（`14px`）、辅助标签（`12px`）、等宽数据区（`JetBrains Mono` / 系统等宽栈）字阶，禁止跳级使用标题标签；
- 所有指标卡片、键值列表、多栏弹性容器强制声明 `min-width: 0; overflow-wrap: anywhere`，防止长字符串突破卡片右缘。
- 使用 `table-layout: fixed` 的数据表或双栏对比表**必须显式声明 `<colgroup>` 列宽**（如行号/符号列固定像素、代码列占剩余宽度），防止首行 `colspan` 将窄列等分撑爆导致短代码在宽屏下被硬裁切。

### 1.4 Action Weight & Control Sizing

- 四级动作色权：`primary`（实心强调色，每区最多 1 个主动作）/ `secondary`（浅底中性）/ `danger-outline`（危险描边，禁与主动作同为实心红）/ `ghost`（图标或低优先级操作）；
- 统一控件高度（如 `32px` / `36px`）；原生 `<select>` 统一预留右侧呼吸内边距（`padding-right: 28px`）防止箭头撞字；
- 复制/保存等状态反馈采用原位文案切换或固定预留宽度，避免动态插入徽章推挤相邻按钮。

### 1.5 Breakpoint & Column Budget Table（绑定 `Viewport Profile`）

| 视口区间 | 栏数 / 布局变形规则 | 最小列宽 / 卡片规则 |
|---|---|---|
| `<主视口断点，如 >= 1024px>` | `<例如：固定侧栏 + 内容区三栏>` | `grid-template-columns: repeat(auto-fit, minmax(180px, 1fr))` |
| `<窄窗断点，如 680–1023px>` | `<例如：侧栏折为顶栏 Tab 或两栏>` | 禁止强行塞入窄三栏导致标题/`<select>` 截断 |
| `<移动端断点（仅 mobile-first / responsive-dual）>` | `<例如：单列堆叠 + 抽屉导航>` | 零页面级与容器级横向溢出 |

### 1.6 UI Skill 与设计定稿路由声明

- **建构期必启 Skill**：`frontend-ui-engineering` + `modern-web-guidance`（无障碍深检配合 `accessibility-engineering`）；
- **高保真品牌新产品前置**：需求设计期先通过视觉参考与设计稿定稿设计契约（如 `design-md` / `explore-designs`），避免纯文字让 AI 凭空发明布局。

---

## 2. 代码开发期 4 件强制沉淀资产（防过度抽象）

| 沉淀资产 | 代码落点（单仓 / Monorepo） | 原生零依赖小项目 | 引入标准 UI 库的中大型项目 |
|---|---|---|---|
| **① 单一 Token 真源 + 主题桥** | `src/styles/tokens.css`（+ `theme-adapter.ts`） | 仅维护 `tokens.css`（`:root` / `[data-theme="dark"]`） | 同上 + 将第三方库（AntD/Naive/Element/TW）Theme Token 映射至同一真源 |
| **② 页面骨架与容器原语层** | `src/layout/`（或 `packages/layout/`） | 薄抽 `<AppShell>`、`<PageContainer>`、`<SectionCard>`、`<MetricGrid>` | 统一承载侧栏固定、页面边距、独立滚动、`minmax()` 与 `overflow-wrap` |
| **③ 项目基础组件封装层** | `src/ui/primitives/`（或 `packages/ui/`） | 仅收口高频 4–5 个组件（`<Button>`/`<Select>`/`<ConfirmDialog>`/`<StateView>`） | **仅薄封核心 5–6 个高频原语**，统一色权/按钮顺序/空错态，禁止全量重包 |
| **④ 仓内运行态视觉自检脚本** | `scripts/ui-audit.mjs` | 按 `Viewport Profile` 跑页面溢出 + 容器局部溢出 + 对比度抽检 + 0 报错 | 同上，接入 `MS-Final` 与 CI 冒烟槽位 |

---

## 3. 常态化防漂移门禁挂载与核销（`check-ui-consistency`）

> 本工具为纯静态零构建依赖检查，无 `--deferred` / `77` 分支（实际退出码 `0 / 1 / 2`）。

```json
{
  "gates": {
    "ui-consistency": {
      "status": "enabled",
      "command": ["arch-harness", "ext", "run", "ext-js-ts", "check-ui-consistency", "--", "--repo", ".", "--scan-mode", "diff"]
    }
  }
}
```

- **默认严重度**：`JS_UI_RAW_COLOR`、`JS_UI_STYLESHEET_BLOAT`、`JS_UI_MISSING_REDUCED_MOTION` 默认 `warn`（传入 `--strict-tokens` 可将裸色值升级为 `blocking`）；`JS_UI_RAW_LIB_IMPORT` 仅在显式配置 `--forbid-raw-ui-imports` 时启用且为 `blocking`。
- **全量扫描时机**：日常 PR 使用 `--scan-mode diff`；**首次 UI 基线建立与里程碑 `MS-Final` 必须单独运行 `--scan-mode full`**（按需附 `--strict-tokens`）。
- **`unverified` 核销要求**：每次 `MS-Final` 须人工确认报告中 `unverified[]` 列表（如未跟踪文件、仓内符号链接、超 `2 MiB` 样式文件、SFC `<style>` 膨胀排除、动态 JSX 样式或非包根命名 UI 导入），并在 `docs/TEST-PLAN.md` 记录处置结论。
