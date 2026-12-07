/**
 * 原子组件桶入口。
 *
 * 12 个组件按「形态 / 数据 / 反馈」分三组，对应 `_kit/group-{a,b,c}.html` 三个试色页。
 * 所有组件都遵循 `docs/dev-team/points/M2-3-contract.md` 的 8 条硬规矩：
 * 零裸色值、无 any/@ts-ignore、forwardRef + displayName、className 经 cn() 并置于末位、
 * 不新增依赖、除 CSS 变量驱动外不用内联样式、不用 React.FC、Props 继承自带 HTMLAttributes。
 *
 * 副作用提示：`ToastProvider` 必须在用到 `useToast()` 的子树外层挂一次，
 * 否则 `useToast()` 会抛错（见 Toast.tsx:205）。
 */

// ── 组 A：形态与输入 ────────────────────────────────────────────────
export { Avatar } from './Avatar';
export type { AvatarProps, AvatarSize, AvatarStatus } from './Avatar';

export { Button } from './Button';
export type { ButtonProps, ButtonSize, ButtonVariant } from './Button';

export { Input } from './Input';
export type { InputProps } from './Input';

export { Select } from './Select';
export type { SelectOption, SelectProps } from './Select';

export { Tooltip } from './Tooltip';
export type { TooltipPlacement, TooltipProps } from './Tooltip';

// ── 组 B：容器与数据 ────────────────────────────────────────────────
export { Badge } from './Badge';
export type { BadgeProps } from './Badge';

export { Card } from './Card';
export type { CardProps } from './Card';

export { Progress } from './Progress';
export type { ProgressProps } from './Progress';

export { Skeleton } from './Skeleton';
export type { SkeletonProps } from './Skeleton';

export { TableRow } from './TableRow';
export type { TableRowProps } from './TableRow';

// ── 组 C：导航与反馈 ────────────────────────────────────────────────
export { Tabs } from './Tabs';
export type { TabItem, TabsProps } from './Tabs';

export { Toast, ToastProvider, useToast } from './Toast';
export type { ToastApi, ToastItem, ToastOptions, ToastProps, ToastType } from './Toast';

// ── 工具 ────────────────────────────────────────────────────────────
export { cn } from './cn';
export type { ClassValue } from './cn';
