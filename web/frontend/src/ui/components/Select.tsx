/* Select —— 组 A · 基础交互
 *
 * 契约：包原生 <select>，options: {value,label,disabled?}[]，placeholder?。
 * 不自绘下拉面板，不碰 web/static/dropdown.css 的 .model-dd 系列。
 * 只用 appearance-none + 一个 currentColor 的箭头图标，保证键盘/移动端原生行为不变。
 * 边框用 border-outline（不是 outline-variant）：WCAG 2.1 1.4.11 要求可交互控件边界
 * ≥3:1，outline-variant 对 surface-container-low 只有 1.5–1.8:1，低视力用户看不出框。
 */
import { forwardRef } from 'react';
import type { ReactNode, SelectHTMLAttributes } from 'react';
import { cn } from './cn';

export interface SelectOption {
  value: string;
  label: string;
  disabled?: boolean;
}

export interface SelectProps extends Omit<SelectHTMLAttributes<HTMLSelectElement>, 'size'> {
  /** 默认 md（高度与 Button md 对齐） */
  size?: 'sm' | 'md';
  options: SelectOption[];
  /** 空值时显示的占位项（value="" 且不可选） */
  placeholder?: string;
  /** 只读用的插槽，落在外壳右侧（如单位说明），不要用它替换箭头 */
  suffix?: ReactNode;
}

const SIZE_CLASS = {
  sm: 'h-8 pl-2.5 pr-8 text-xs',
  md: 'h-[34px] pl-3 pr-8 text-sm',
} as const;

const CHEVRON_CLASS = {
  sm: 'right-2 size-3.5',
  md: 'right-2.5 size-4',
} as const;

export const Select = forwardRef<HTMLSelectElement, SelectProps>(function Select(
  { size = 'md', options, placeholder, suffix, className, disabled, value, defaultValue, ...rest },
  ref,
) {
  /* 有 placeholder 时插一个 value="" 的禁用项，只在「当前无值」时可见 */
  const showPlaceholder = Boolean(placeholder) && (value === '' || value === undefined);
  /* 受控 / 非受控二选一，避免同时出现 value 与 defaultValue 触发 React 告警 */
  const valueProps = value !== undefined ? { value } : { defaultValue: showPlaceholder ? '' : defaultValue };

  return (
    <span className="relative flex w-full items-center">
      <select
        ref={ref}
        disabled={disabled}
        {...valueProps}
        className={cn(
          'w-full appearance-none rounded-lg border border-outline bg-surface-container-low',
          'text-on-surface outline-none',
          'transition-[border-color,box-shadow] duration-[var(--sn-t-fast)] ease-[var(--sn-ease)]',
          'motion-reduce:transition-none',
          'cursor-pointer hover:border-on-surface-variant',
          'focus-visible:ring-2 focus-visible:ring-primary',
          'disabled:cursor-not-allowed disabled:opacity-50',
          SIZE_CLASS[size],
          className,
        )}
        {...rest}
      >
        {showPlaceholder ? (
          <option value="" disabled>
            {placeholder}
          </option>
        ) : null}
        {options.map((opt) => (
          <option key={opt.value} value={opt.value} disabled={opt.disabled}>
            {opt.label}
          </option>
        ))}
      </select>
      {suffix !== undefined && suffix !== null ? (
        <span className="pointer-events-none absolute right-9 flex items-center text-on-surface-variant text-xs">
          {suffix}
        </span>
      ) : null}
      {/* 箭头用 currentColor，随主题文本色走 */}
      <svg
        className={cn('pointer-events-none absolute text-on-surface-variant', CHEVRON_CLASS[size])}
        viewBox="0 0 16 16"
        fill="none"
        stroke="currentColor"
        strokeWidth={1.6}
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden="true"
      >
        <path d="M4 6.5 8 10.5 12 6.5" />
      </svg>
    </span>
  );
});

Select.displayName = 'Select';
