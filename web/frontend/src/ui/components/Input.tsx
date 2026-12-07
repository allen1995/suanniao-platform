/* Input —— 组 A · 基础交互
 *
 * 契约：size sm/md；invalid → border-error + aria-invalid；prefix / suffix 任意节点；
 * 焦点环 focus-visible:ring-2 ring-primary。
 * 这里用「外壳 + 内层原生 input」：焦点环画在外壳上（focus-within），
 * 这样 prefix/suffix 也一起被框住；input 自身的 focus-visible 环关掉，避免双环。
 * 边框用 border-outline（不是 outline-variant）：WCAG 2.1 1.4.11 要求可交互控件边界
 * ≥3:1，outline-variant 对 surface-container-low 只有 1.5–1.8:1，低视力用户看不出框。
 */
import { forwardRef } from 'react';
import type { InputHTMLAttributes, ReactNode } from 'react';
import { cn } from './cn';

export interface InputProps extends Omit<InputHTMLAttributes<HTMLInputElement>, 'size' | 'prefix'> {
  /** 默认 md（高度与 Button md 对齐） */
  size?: 'sm' | 'md';
  invalid?: boolean;
  prefix?: ReactNode;
  suffix?: ReactNode;
}

const WRAP_SIZE_CLASS = {
  sm: 'h-8 gap-1.5 px-2.5 text-xs',
  md: 'h-[34px] gap-2 px-3 text-sm',
} as const;

export const Input = forwardRef<HTMLInputElement, InputProps>(function Input(
  {
    size = 'md',
    invalid = false,
    prefix,
    suffix,
    className,
    disabled,
    type = 'text',
    ...rest
  },
  ref,
) {
  return (
    <span
      className={cn(
        'flex w-full items-center rounded-lg border bg-surface-container-low',
        'transition-[border-color,box-shadow] duration-[var(--sn-t-fast)] ease-[var(--sn-ease)]',
        'motion-reduce:transition-none',
        WRAP_SIZE_CLASS[size],
        invalid ? 'border-error' : 'border-outline',
        invalid ? 'focus-within:ring-error' : 'focus-within:ring-primary',
        'focus-within:ring-2',
        disabled ? 'cursor-not-allowed opacity-50' : 'hover:border-on-surface-variant',
      )}
    >
      {prefix !== undefined && prefix !== null ? (
        <span className="flex shrink-0 items-center text-on-surface-variant">{prefix}</span>
      ) : null}
      <input
        ref={ref}
        type={type}
        disabled={disabled}
        aria-invalid={invalid || undefined}
        className={cn(
          'min-w-0 flex-1 self-stretch bg-transparent text-on-surface outline-none',
          'placeholder:text-on-surface-variant/70',
          'disabled:cursor-not-allowed',
          className,
        )}
        {...rest}
      />
      {suffix !== undefined && suffix !== null ? (
        <span className="flex shrink-0 items-center text-on-surface-variant">{suffix}</span>
      ) : null}
    </span>
  );
});

Input.displayName = 'Input';
