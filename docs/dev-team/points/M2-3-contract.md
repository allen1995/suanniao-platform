# M2-3 契约 · 12 个原子组件

> 三个 Agent 会并行按这份契约各写 4 个组件。契约先于实现，**不允许各组自行发明约定**。
> 有异议就提，不要默默改成自己习惯的写法——四份风格不一致的组件，比没有组件更糟。

---

## 0. 前置事实（不用再查）

- Tailwind v4 已接入，`@theme inline` 已把 `--color-*` 绑到 `--sn-*`；层序 `theme < base < legacy < compat < components < utilities`。
- 所以原子类**可以直接用**：`bg-surface-container`、`text-on-surface`、`border-outline-variant`、`p-4`（实测 16px）。
- 7 套配色通过 `<html data-theme="02" data-colorway="tide|ember|silver|moss">` 切换；`01` / `03` 是另两套主题。
- 已有 `src/ui/useTilt.ts`（`useTilt(ref, {depth, maxAngle, limit})`，>24 张自动关）与 `src/ui/motion.ts`。**不要改它们**。

## 1. 硬规则（违反即打回）

1. **零裸色值**。不许出现 `#hex`、`rgb()`、`rgba()`、Tailwind 的 `bg-slate-800` 这类具体色板类。需要半透明就用 `color-mix(in srgb, var(--sn-primary) 18%, transparent)` 或 `bg-primary/18`（Tailwind 对 `--color-primary` 支持 alpha）。
2. **不许改** `tokens.css`、`legacy.css`、`base.css`、`vite.config.ts`、`package.json`、任何已有 `.tsx` 页面。
3. **不许执行任何 git 命令**。
4. **`any` 与 `@ts-ignore` 各 0 处**。用 `unknown` / 泛型 / 联合类型解决。
5. 所有组件 `forwardRef` + `displayName`，`className` 拼在**最后**（外部覆盖优先）。
6. 用 `src/ui/components/cn.ts` 拼类名（已由主 Agent 提供，不许改），签名 `cn(...parts: (string | false | null | undefined)[]): string`。
7. 不用 `styled-components` / CSS Modules / 内联 style（`Progress` 的宽度这种动态值除外，用 CSS 变量传）。
8. 不用 `React.FC`。props 用 `interface XxxProps extends React.HTMLAttributes<...>`。

## 2. 语义与配色规则（项目已定，不是审美偏好）

- **涨跌不用红绿**：涨用 `text-primary`，跌用 `text-on-surface-variant`（ink-3），只有跌幅 >10% 才用 `text-error`。
- **状态靠「文字 + 色点」**，不靠颜色单独表达。`Badge` 必须同时有文字和 dot，不许只给色块。
- 颜色语义槽位只有四个：`primary`（强调/正向）、`secondary`（暖色/提醒）、`error`（错误/危险）、`outline`（中性）。
- **数字一律 `tabular-nums`**（`font-mono tabular-nums`），表格与指标里必须加。

## 3. 目录与导出

```
src/ui/components/
  cn.ts                 # 已提供，禁止修改
  Button.tsx  Input.tsx  Select.tsx  Avatar.tsx        # 组 A
  Card.tsx    TableRow.tsx  Progress.tsx  Badge.tsx     # 组 B
  Tabs.tsx    Toast.tsx  Skeleton.tsx  Tooltip.tsx      # 组 C
  index.ts              # 由主 Agent 最后汇总，各组不要写
  _kit/                 # 各组自建的试色页，文件名带组号
    group-a.html  group-b.html  group-c.html
```

每个组件文件**只导出同名组件**（`Toast` 除外，见下）。不要在这里写业务逻辑。

## 4. 各组的具体规格

### 组 A · 基础交互（Button / Input / Select / Avatar）

**Button**
```
variant?: 'primary' | 'secondary' | 'ghost' | 'danger'   // 默认 primary
size?:    'sm' | 'md' | 'lg'                             // 默认 md
loading?: boolean      // loading 时禁用交互，左侧显示 spinner（纯 CSS 转圈，不许引动画库）
iconOnly?: boolean     // 方形，需配 aria-label
```
高度：sm 28 / md 34 / lg 40。primary 用 `bg-primary text-on-primary`，danger 用 `bg-error text-on-error`，ghost 无底只 hover 提亮。
**`prefers-reduced-motion` 下 spinner 改为静态三点。**

**Input**
```
size?: 'sm' | 'md'
invalid?: boolean
prefix?: ReactNode    suffix?: ReactNode
```
焦点环用 `focus-visible:ring-2 ring-primary`，`invalid` 时 `border-error` + `aria-invalid`。

**Select**：原生 `<select>` 包壳，`options: {value, label, disabled?}[]`，`placeholder?`。不许自绘下拉面板（旧代码里 `dropdown.css` 有历史包袱，别碰它）。

**Avatar**
```
size?: 'xs'|'sm'|'md'|'lg'   // 20/24/32/40
src?: string   name: string
status?: 'online'|'offline'|'busy'
```
无图时用 `name` 首字取色：底色 `bg-surface-container-high`，字色 `text-on-surface-variant`。status 用右下角 dot（`bg-primary` / `bg-outline` / `bg-secondary`）。

### 组 B · 容器与数据（Card / TableRow / Progress / Badge）

**Card**（本组重点）
```
title?: ReactNode   subtitle?: ReactNode   actions?: ReactNode
padding?: 'none'|'sm'|'md'|'lg'
interactive?: boolean          // hover 提亮 + cursor
tilt?: boolean                 // 3D 倾斜，内部调 useTilt(ref, {depth})
depth?: 'flat'|'raised'|'float'   // 阴影层级
```
- `tilt` 与 `interactive` 正交，可同时开。
- **`tilt` 必须在 `prefers-reduced-motion` 下静默不挂**（调 `useReducedMotion()` 判断）。
- 背景 `bg-surface-container`，边框 `border-outline-variant`，圆角 `rounded-xl`。

**TableRow**
```
columns: ReactNode[]           // 与表头对齐，长度固定
align?: ('left'|'right'|'center')[]   // 数字列 right
selected?: boolean
expandable?: boolean    expanded?: boolean   onToggle?: () => void
```
必须支持行内展开（方案定了「不做 modal 看详情」）。展开区用 `grid-template-rows: 0fr → 1fr` 过渡，reduce 下直接切换。
数字单元格自动加 `font-mono tabular-nums`。

**Progress**
```
value: number   max?: number   // 默认 100
label?: ReactNode
tone?: 'accent' | 'muted' | 'danger'   // 默认 accent
size?: 'sm' | 'md'
```
**宽度必须真的按 value 变化**（用 `style={{'--p': `${pct}%`}}` + `w-[var(--p)]`，不许写死）。
`role="progressbar"` + `aria-valuenow/min/max`。

**Badge**
```
tone?: 'accent'|'neutral'|'muted'|'danger'   // 默认 neutral
dot?: boolean      // 默认 true
size?: 'sm'|'md'
```
`children` 是文字，**必须有文字**。`dot` 的色跟 tone 走。

### 组 C · 反馈与浮层（Tabs / Toast / Skeleton / Tooltip）

**Tabs**
```
items: {value, label, badge?}[]   value: string   onChange: (v: string) => void
variant?: 'line' | 'pill'
```
键盘：左右箭头切换，`role="tablist"` / `role="tab"` / `aria-selected`。

**Toast**——需要 provider + hook：
```
export function ToastProvider({children})
export function useToast(): { show(msg: string, opts?: {type?: 'success'|'error'|'info', duration?: number}) }
export function Toast(props)   // 单条视图，可单独渲染
```
`ToastProvider` 用 `createPortal` 挂到 `document.body`，`role="status"` + `aria-live="polite"`。同屏最多 3 条，超出从旧往新挤掉。自动消失时长默认 4000ms，hover 暂停。

**Skeleton**
```
variant?: 'text'|'block'|'circle'   // 默认 text
lines?: number                       // text 时 1-5，默认 1
width?: string   height?: string
```
shimmer 动画必须在 `prefers-reduced-motion` 下关闭（改静态底色）。用 `animate-pulse` 或自写 keyframes，但要能关。

**Tooltip**
```
content: ReactNode   placement?: 'top'|'bottom'|'left'|'right'   // 默认 top
delay?: number       // 默认 300
```
纯 CSS + 少量 state，不用定位库。悬停与 `focus-visible` 都要触发（键盘可达）。`role="tooltip"`。

## 5. 各组必须自证的三件事

1. `npx tsc -b` exit 0、`npx vite build` exit 0。
2. **`grep -n "#[0-9a-fA-F]\{3,8\}\|rgb(\|rgba(" src/ui/components/<你的文件>` 结果为 0 行**。贴真实输出。
3. 试色页截图（Eagle Lite，`ego-browser`，禁止无头 Chromium）：至少覆盖 **01、02 默认、03 三套主题**，证明组件在深底浅底都可读。不用全 7 套配色，但 01/02/03 必须有。

## 6. 交付报告格式

```
## M2-3X 交付（X = A/B/C）
### 组件清单
（组件 | 关键 props | 一句话行为说明）
### 零裸色值证明
（grep 命令 + 输出）
### 构建
（tsc / build 真实结果）
### 试色截图
（路径 + 覆盖了哪几套主题）
### 与契约的偏差
（有就逐条说明理由，没有就写「无」）
```
