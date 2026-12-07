/* ============================================================================
 * 组件总览页（开发期专用，路由 /__kit）
 *
 * 挂载条件见 src/main.tsx：`import.meta.env.DEV && location.pathname === '/__kit'`。
 * 生产构建里 DEV 被替换成 false，整块分支是死代码，本模块（含 kit.css）随之
 * 被 tree-shake 掉——试色页不能进用户页面。
 *
 * 四条硬约束：
 *   1. 零裸色值：本文件与 kit.css 只用 --sn-* 令牌 / 语义原子类。
 *   2. 可交互控件（Input / Select）的边框必须是 border-outline。组件内部已按
 *      WCAG 1.4.11 处理（outline-variant 对底色只有 1.5–1.8:1，低于 3:1），
 *      本页不额外覆盖边框色，避免把可读性改回去。
 *   3. 涨跌不用红绿：涨 primary、跌 on-surface-variant、仅跌幅 >10% 用 error；
 *      状态一律「文字 + 色点」双通道，颜色不单独承载信息。
 *   4. 7 套配色 = 01 / 02（默认）/ 02·tide / 02·ember / 02·silver / 02·moss / 03，
 *      切换只写 <html data-theme> 与 <html data-colorway>；02 默认配色时必须
 *      removeAttribute('data-colorway')，不能留着上一套的旧值。
 * ========================================================================== */

import { useEffect, useRef, useState } from 'react';
import type { ReactNode } from 'react';

import {
  Avatar,
  Badge,
  Button,
  Card,
  Input,
  Progress,
  Select,
  Skeleton,
  TableRow,
  Tabs,
  Toast,
  ToastProvider,
  Tooltip,
  cn,
  useToast,
} from './components';
import type { TabItem } from './components';
import { Text3D } from './Text3D';

import './kit.css';

/* ------------------------------------------------------------- 主题预设 ---- */

type Theme = '01' | '02' | '03';
type Colorway = 'tide' | 'ember' | 'silver' | 'moss';

interface Selection {
  theme: Theme;
  colorway: Colorway | null;
}

interface Preset extends Selection {
  key: string;
  label: string;
}

const PRESETS: readonly Preset[] = [
  { key: '01', label: '01 酸性金属', theme: '01', colorway: null },
  { key: '02', label: '02 弥散光影', theme: '02', colorway: null },
  { key: '02-tide', label: '02 · tide', theme: '02', colorway: 'tide' },
  { key: '02-ember', label: '02 · ember', theme: '02', colorway: 'ember' },
  { key: '02-silver', label: '02 · silver', theme: '02', colorway: 'silver' },
  { key: '02-moss', label: '02 · moss', theme: '02', colorway: 'moss' },
  { key: '03', label: '03 东方侘寂', theme: '03', colorway: null },
];

const FALLBACK_THEME: Theme = '02';

function pickTheme(raw: string | null): Theme {
  return raw === '01' || raw === '02' || raw === '03' ? raw : FALLBACK_THEME;
}

/** 只有 02 认 colorway；其余主题与非法值一律回落到「无 colorway」 */
function pickColorway(raw: string | null, theme: Theme): Colorway | null {
  if (theme !== '02') return null;
  return raw === 'tide' || raw === 'ember' || raw === 'silver' || raw === 'moss' ? raw : null;
}

/** ?theme=02&colorway=ember 初始化；非法值回落 02（不带 colorway） */
function readInitialSelection(): Selection {
  if (typeof window === 'undefined') return { theme: FALLBACK_THEME, colorway: null };
  const query = new URLSearchParams(window.location.search);
  const theme = pickTheme(query.get('theme'));
  return { theme, colorway: pickColorway(query.get('colorway'), theme) };
}

/* ------------------------------------------------------------ 版式基元 ---- */

function Field({ label, wide, children }: { label: string; wide?: boolean; children: ReactNode }) {
  return (
    <div className={cn('flex flex-col gap-1.5', wide && 'min-w-0')}>
      <span className="font-mono text-[10px] uppercase leading-none tracking-[0.12em] text-on-surface-variant">
        {label}
      </span>
      <div className="flex flex-wrap items-center gap-2">{children}</div>
    </div>
  );
}

function Panel({ no, title, hint, children }: { no: string; title: string; hint: string; children: ReactNode }) {
  return (
    <section className="flex min-w-0 flex-col gap-2 rounded-xl border border-outline-variant bg-surface-container/70 p-2.5">
      <header className="flex items-baseline gap-2 border-b border-outline-variant pb-1.5">
        <span className="grid size-5 shrink-0 place-items-center self-center rounded-md bg-primary/10 font-mono text-[10px] font-semibold text-primary">
          {no}
        </span>
        <h2 className="text-[13px] font-semibold leading-tight text-on-surface">{title}</h2>
        <span className="ml-auto truncate font-mono text-[10px] text-on-surface-variant">{hint}</span>
      </header>
      <div className="flex flex-col gap-2.5">{children}</div>
    </section>
  );
}

/* ----------------------------------------------------------- 各组件样例 ---- */

const SELECT_OPTIONS = [
  { value: 'draft', label: '草稿' },
  { value: 'review', label: '审核中' },
  { value: 'published', label: '已发布' },
  { value: 'archived', label: '已归档', disabled: true },
];

function GroupA() {
  return (
    <Panel no="A" title="形态与输入" hint="Avatar / Button / Input / Select / Tooltip">
      <Field label="Avatar · 尺寸 + 状态（色点 + aria 文字）">
        <Avatar name="阿蒜" size="xs" />
        <Avatar name="蒜鸟" size="sm" status="online" />
        <Avatar name="编辑" size="md" status="busy" />
        <Avatar name="运营" size="lg" status="offline" />
      </Field>

      <Field label="Button · variant + disabled / loading">
        <Button variant="primary">主要</Button>
        <Button variant="secondary">次要</Button>
        <Button variant="ghost">幽灵</Button>
        <Button variant="danger">危险</Button>
        <Button variant="primary" disabled>
          禁用
        </Button>
        <Button variant="ghost" loading>
          加载中
        </Button>
      </Field>

      <Field label="Input · default / 前缀后缀 / invalid / disabled" wide>
        <div className="w-full max-w-[200px]">
          <Input placeholder="搜索选题" aria-label="搜索选题" />
        </div>
        <div className="w-full max-w-[200px]">
          <Input prefix="¥" suffix="元" defaultValue="1280" aria-label="预算" />
        </div>
        <div className="w-full max-w-[200px]">
          <Input invalid defaultValue="标题不能为空" aria-label="标题（错误）" />
        </div>
        <div className="w-full max-w-[200px]">
          <Input disabled defaultValue="已锁定" aria-label="锁定字段" />
        </div>
      </Field>

      <Field label="Select · default / placeholder / disabled" wide>
        <div className="w-full max-w-[200px]">
          <Select options={SELECT_OPTIONS} defaultValue="review" aria-label="状态" />
        </div>
        <div className="w-full max-w-[200px]">
          <Select options={SELECT_OPTIONS} value="" placeholder="请选择平台" aria-label="平台" />
        </div>
        <div className="w-full max-w-[200px]">
          <Select options={SELECT_OPTIONS} defaultValue="draft" disabled aria-label="已禁用" />
        </div>
      </Field>

      <Field label="Tooltip · top / right（悬停或键盘 Tab）">
        <Tooltip content="上方位提示" placement="top">
          <Button variant="ghost" size="sm">
            悬停 · top
          </Button>
        </Tooltip>
        <Tooltip content="右侧提示文本" placement="right">
          <Button variant="ghost" size="sm">
            悬停 · right
          </Button>
        </Tooltip>
      </Field>
    </Panel>
  );
}

function GroupB() {
  const [expanded, setExpanded] = useState(true);

  return (
    <Panel no="B" title="容器与数据" hint="Badge / Card / Progress / Skeleton / TableRow">
      <Field label="Badge · tone（文字 + 色点）">
        <Badge tone="accent">已发布</Badge>
        <Badge tone="neutral">待审核</Badge>
        <Badge tone="muted" size="sm">
          草稿
        </Badge>
        <Badge tone="danger">失败</Badge>
      </Field>

      <Field label="Card · flat(header) / interactive + raised">
        <Card
          padding="sm"
          depth="flat"
          title="本周发布"
          subtitle="12 篇草稿待审"
          actions={<Badge tone="accent">草稿</Badge>}
          className="w-full"
        >
          <p className="text-xs leading-relaxed text-on-surface-variant">
            头部、副标题与右侧 actions 三槽位，padding 与 depth 正交。
          </p>
        </Card>
        <Card padding="sm" depth="raised" interactive title="可交互卡片" className="w-full">
          <p className="text-xs leading-relaxed text-on-surface-variant">hover 提亮、cursor-pointer，不接管点击。</p>
        </Card>
      </Field>

      <Field label="Progress · accent / muted / danger" wide>
        <div className="flex w-full flex-col gap-2">
          <Progress value={72} label="本周产能" />
          <Progress value={38} tone="muted" size="sm" label="已用配额" />
          <Progress value={8} tone="danger" size="sm" label="失败率" />
        </div>
      </Field>

      <Field label="Skeleton · 多行 / block / circle">
        <div className="w-full max-w-[190px]">
          <Skeleton variant="text" lines={3} />
        </div>
        <Skeleton variant="block" width="64px" height="34px" />
        <Skeleton variant="circle" width="34px" />
      </Field>

      <Field label="TableRow · 选中 / 行内展开" wide>
        <div className="w-full rounded-lg border border-outline-variant bg-surface-container-low">
          <TableRow columns={['选题', '阅读', '涨跌']} selected expandable expanded={expanded} onToggle={() => setExpanded((v) => !v)}>
            <p className="text-xs text-on-surface-variant">
              详情不弹窗：行内 grid-rows 0fr → 1fr 过渡，reduced-motion 下瞬时切换。
            </p>
          </TableRow>
          <TableRow columns={['短视频脚本', '8,420', '-1.8%']} />
        </div>
      </Field>
    </Panel>
  );
}

const LINE_TABS: readonly TabItem[] = [
  { value: 'all', label: '全部', badge: '12' },
  { value: 'draft', label: '草稿', badge: '3' },
  { value: 'done', label: '已发布' },
];

const PILL_TABS: readonly TabItem[] = [
  { value: 'week', label: '本周' },
  { value: 'month', label: '本月' },
];

function TabsDemo() {
  const [line, setLine] = useState('all');
  const [pill, setPill] = useState('week');
  return (
    <>
      <Field label="Tabs · line（含徽标）">
        <Tabs items={LINE_TABS} value={line} onChange={setLine} className="w-full" />
      </Field>
      <Field label="Tabs · pill">
        <Tabs items={PILL_TABS} value={pill} onChange={setPill} variant="pill" />
      </Field>
    </>
  );
}

function ToastTriggers() {
  const toast = useToast();
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Button size="sm" variant="primary" onClick={() => toast.show('已发布到 3 个渠道', { type: 'success' })}>
        触发成功
      </Button>
      <Button size="sm" variant="danger" onClick={() => toast.show('渲染失败，请重试', { type: 'error' })}>
        触发错误
      </Button>
      <Button size="sm" variant="ghost" onClick={() => toast.show('草稿已保存', { type: 'info' })}>
        触发提示
      </Button>
    </div>
  );
}

function TrendRow({ name, value, dir }: { name: string; value: string; dir: 'up' | 'down' | 'heavy' }) {
  const tone = dir === 'up' ? 'text-primary' : dir === 'heavy' ? 'text-error' : 'text-on-surface-variant';
  const dot = dir === 'up' ? 'bg-primary' : dir === 'heavy' ? 'bg-error' : 'bg-outline';
  const word = dir === 'up' ? '涨' : '跌';
  return (
    <div className="flex items-center gap-2 rounded-md bg-surface-container-high px-2 py-1">
      <span aria-hidden="true" className={cn('size-1.5 shrink-0 rounded-full', dot)} />
      <span className="min-w-0 flex-1 truncate text-xs text-on-surface">{name}</span>
      <span className="font-mono text-[11px] text-on-surface-variant">{word}</span>
      <span className={cn('font-mono text-xs tabular-nums', tone)}>{value}</span>
    </div>
  );
}

function GroupC() {
  return (
    <Panel no="C" title="导航与反馈" hint="Tabs / Toast / 涨跌语义">
      <TabsDemo />

      <Field label="Toast · 静态三条 + 真实触发（useToast）" wide>
        <div className="flex w-full flex-col gap-1.5">
          <Toast type="success" message="已发布到 3 个渠道" duration={0} />
          <Toast type="error" message="渲染失败，请重试" duration={0} />
          <Toast type="info" message="草稿已保存" duration={0} />
        </div>
        <ToastTriggers />
      </Field>

      <Field label="涨跌语义 · 不用红绿（跌幅 >10% 才用 error）" wide>
        <div className="flex w-full flex-col gap-1.5">
          <TrendRow name="涨 · 主色" value="+3.42%" dir="up" />
          <TrendRow name="跌 · 常规" value="-1.80%" dir="down" />
          <TrendRow name="跌 · 超过 10%" value="-12.65%" dir="heavy" />
        </div>
      </Field>
    </Panel>
  );
}

/* ------------------------------------------------------- 3D 字与 3D 卡 ---- */

/**
 * Card 的 tilt 能力位演示。
 *
 * 只放 1 张 tilt 卡：useTilt 有全局上限（TILT_CARD_LIMIT = 24，超过就全部
 * 自动关掉），演示用的卡越多越容易把整页 tilt 逼到 off。
 *
 * 「tilt 当前：xxx」读的是元素上的 data-tilt 属性（useTilt 落的终态标记：
 * on / off；reduced-motion 下 Card 干脆不挂 TiltMounter，属性不存在）。
 * 用 MutationObserver 跟属性，而不是 setInterval —— 总览页不该有轮询。
 */
function TiltCardDemo() {
  const cardRef = useRef<HTMLDivElement | null>(null);
  const [tiltAttr, setTiltAttr] = useState('(未挂载)');

  useEffect(() => {
    const el = cardRef.current;
    if (!el) return;
    const read = (): void => setTiltAttr(el.dataset.tilt ?? '(无 data-tilt)');
    read();
    const observer = new MutationObserver(read);
    observer.observe(el, { attributes: true, attributeFilter: ['data-tilt'] });
    return () => observer.disconnect();
  }, []);

  return (
    <Field label="Card · tilt 能力位（鼠标移上去倾斜；同页只放 1 张，阈值 24）" wide>
      <div className="flex w-full flex-col gap-2">
        <Card
          ref={cardRef}
          tilt
          interactive
          depth="raised"
          padding="sm"
          title="3D 卡 · tilt"
          subtitle="pointer 驱动 · 角 9° · 位移 6px"
          actions={<Badge tone="accent">data-tilt</Badge>}
          className="w-full"
        >
          <p className="text-xs leading-relaxed text-on-surface-variant">
            pointermove 逐帧写 transform，pointerleave 归零；reduced-motion 下不挂监听、不排 rAF。
          </p>
        </Card>
        <p className="font-mono text-[11px] leading-none text-on-surface-variant">
          tilt 当前：
          <span data-testid="tilt-state" className="font-semibold text-on-surface">
            {tiltAttr}
          </span>
        </p>
      </div>
    </Field>
  );
}

function GroupD() {
  return (
    <Panel no="D" title="3D 字与 3D 卡" hint="Text3D extrude / layered · Card tilt">
      <Field label="3D 字 · extrude（6 层 text-shadow，正下厚度；适合 40–64px 标题）">
        <Text3D text="蒜鸟说算了" variant="extrude" className="text-[44px] font-semibold text-primary" />
      </Field>

      <Field label="3D 字 · layered（逐字 translateZ 0–24px，指针视差 ±4°）">
        <Text3D text="蒜鸟说算了" variant="layered" className="text-[44px] font-semibold text-primary" />
      </Field>

      <TiltCardDemo />

      <p className="text-[11px] leading-relaxed text-on-surface-variant">
        3D 字只用 首页 hero / 空态插画区 / 成片墙标题 / 404 四处，数据区不用（数字挤出会读错）。
      </p>
    </Panel>
  );
}

/* ---------------------------------------------------------------- 页面 ---- */

function ThemeSwitcher({
  selection,
  onPick,
}: {
  selection: Selection;
  onPick: (preset: Preset) => void;
}) {
  return (
    <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="配色切换">
      {PRESETS.map((preset) => {
        const active = preset.theme === selection.theme && preset.colorway === selection.colorway;
        return (
          <button
            key={preset.key}
            type="button"
            aria-pressed={active}
            onClick={() => onPick(preset)}
            className={cn(
              'inline-flex h-7 items-center rounded-lg border px-2.5 font-mono text-[11px] font-medium',
              'transition-colors duration-[var(--sn-t-fast)] ease-[var(--sn-ease)] motion-reduce:transition-none',
              'outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2',
              'focus-visible:ring-offset-background',
              active
                ? 'border-primary bg-primary text-on-primary'
                : 'border-outline-variant bg-surface-container-low text-on-surface-variant hover:border-outline hover:text-on-surface',
            )}
          >
            {preset.label}
          </button>
        );
      })}
    </div>
  );
}

function KitBody() {
  const [selection, setSelection] = useState<Selection>(readInitialSelection);

  /* 唯一副作用：把选择写到 <html>。02 默认配色必须删掉 colorway 属性。 */
  useEffect(() => {
    const root = document.documentElement;
    root.dataset.theme = selection.theme;
    if (selection.theme === '02' && selection.colorway) {
      root.dataset.colorway = selection.colorway;
    } else {
      delete root.dataset.colorway;
      root.removeAttribute('data-colorway');
    }
  }, [selection]);

  const current = selection.theme === '02' && selection.colorway ? `02 · ${selection.colorway}` : selection.theme;

  return (
    <div className="kit-shell bg-background text-on-surface">
      <header className="sticky top-0 z-[var(--sn-z-sticky)] border-b border-outline-variant bg-background/90 px-3 py-2 backdrop-blur">
        <div className="mx-auto flex max-w-[1360px] flex-wrap items-center gap-x-3 gap-y-2">
          <div className="flex min-w-0 flex-col">
            <h1 className="truncate text-sm font-semibold leading-tight text-on-surface">组件总览 · Component Kit</h1>
            <p className="font-mono text-[10px] leading-tight text-on-surface-variant">
              /__kit · 仅开发期 · 12 原子组件 · 当前 {current}
            </p>
          </div>
          <div className="ml-auto">
            <ThemeSwitcher selection={selection} onPick={setSelection} />
          </div>
        </div>
      </header>

      <main className="mx-auto flex w-full max-w-[1360px] flex-1 flex-col gap-2.5 p-3">
        <div className="kit-grid">
          <GroupA />
          <GroupB />
          <GroupC />
          <GroupD />
        </div>

        <p className="mt-auto font-mono text-[10px] leading-relaxed text-on-surface-variant">
          本页只用 --sn-* 令牌；可交互控件边框走 border-outline（≥3:1），Card 等装饰容器走
          border-outline-variant。涨跌与状态一律「文字 + 色点」，不靠颜色单独承载信息。
        </p>
      </main>
    </div>
  );
}

/** ToastProvider 必须包住所有 useToast() 的调用方，否则 useToast 会抛错。 */
export function KitPage() {
  return (
    <ToastProvider>
      <KitBody />
    </ToastProvider>
  );
}
