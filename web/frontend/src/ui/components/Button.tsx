/* Button —— 组 A · 基础交互
 *
 * 契约：variant 默认 primary；高度 sm 28 / md 34 / lg 40；loading 纯 CSS 转圈，
 * prefers-reduced-motion 下换成静态三点；iconOnly 走方形尺寸（调用方必须给 aria-label）。
 * 颜色只用语义槽位（primary / secondary / error / outline…），不写任何具体色值。
 */
import { forwardRef } from 'react';
import type { ButtonHTMLAttributes } from 'react';
import { cn } from './cn';

export type ButtonVariant = 'primary' | 'secondary' | 'ghost' | 'danger';
export type ButtonSize = 'sm' | 'md' | 'lg';

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  /** 默认 primary */
  variant?: ButtonVariant;
  /** 默认 md */
  size?: ButtonSize;
  /** loading 时禁用交互并在左侧显示 spinner */
  loading?: boolean;
  /** 方形：只放图标时用，必须同时给 aria-label（TS 无法强制，靠 code review） */
  iconOnly?: boolean;
}

const VARIANT_CLASS: Record<ButtonVariant, string> = {
  primary: 'bg-primary text-on-primary hover:bg-primary/90 active:bg-primary/80',
  secondary: 'bg-secondary text-on-secondary hover:bg-secondary/90 active:bg-secondary/80',
  ghost: 'bg-transparent text-on-surface hover:bg-surface-container-high active:bg-surface-container-highest',
  danger: 'bg-error text-on-error hover:bg-error/90 active:bg-error/80',
};

/* 高度严格按契约：28 / 34 / 40 */
const SIZE_CLASS: Record<ButtonSize, string> = {
  sm: 'h-7 px-2.5 text-xs',
  md: 'h-[34px] px-3.5 text-sm',
  lg: 'h-10 px-5 text-base',
};

const ICON_SIZE_CLASS: Record<ButtonSize, string> = {
  sm: 'h-7 w-7 px-0',
  md: 'h-[34px] w-[34px] px-0',
  lg: 'h-10 w-10 px-0',
};

const SPINNER_SIZE_CLASS: Record<ButtonSize, string> = {
  sm: 'size-3',
  md: 'size-4',
  lg: 'size-4',
};

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  {
    variant = 'primary',
    size = 'md',
    loading = false,
    iconOnly = false,
    disabled,
    className,
    children,
    type = 'button',
    ...rest
  },
  ref,
) {
  return (
    <button
      ref={ref}
      type={type}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      className={cn(
        'inline-flex shrink-0 select-none items-center justify-center gap-2 rounded-lg',
        'font-medium whitespace-nowrap',
        'transition-[background-color,color,box-shadow] duration-[var(--sn-t-fast)] ease-[var(--sn-ease)]',
        'motion-reduce:transition-none',
        'outline-none focus-visible:ring-2 focus-visible:ring-primary',
        'focus-visible:ring-offset-2 focus-visible:ring-offset-background',
        'disabled:cursor-not-allowed disabled:opacity-40',
        VARIANT_CLASS[variant],
        iconOnly ? ICON_SIZE_CLASS[size] : SIZE_CLASS[size],
        className,
      )}
      {...rest}
    >
      {loading ? (
        <>
          {/* 纯 CSS 转圈：Tailwind 自带的 spin keyframes + border 缺口，不引动画库 */}
          <span className="flex shrink-0 items-center motion-reduce:hidden" aria-hidden="true">
            <span
              className={cn(
                'rounded-full border-2 border-current border-t-transparent animate-spin',
                SPINNER_SIZE_CLASS[size],
              )}
            />
          </span>
          {/* prefers-reduced-motion：改静态三点，完全不动 */}
          <span
            className="hidden shrink-0 items-center gap-[3px] motion-reduce:flex"
            aria-hidden="true"
          >
            <span className="size-1 rounded-full bg-current" />
            <span className="size-1 rounded-full bg-current" />
            <span className="size-1 rounded-full bg-current" />
          </span>
        </>
      ) : null}
      {children}
    </button>
  );
});

Button.displayName = 'Button';
