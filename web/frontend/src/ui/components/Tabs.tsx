import { forwardRef, useRef } from 'react';
import type { HTMLAttributes, KeyboardEvent, ReactNode } from 'react';

import { cn } from './cn';

export interface TabItem {
  value: string;
  label: ReactNode;
  badge?: ReactNode;
}

export interface TabsProps extends Omit<HTMLAttributes<HTMLDivElement>, 'onChange'> {
  items: readonly TabItem[];
  value: string;
  onChange: (value: string) => void;
  variant?: 'line' | 'pill';
}

/* 徽标用 currentColor 派生底色：未选中（ink-3 字）/ 选中（on-primary 字）两种状态共用一套类。 */
const BADGE_CLASS =
  'ml-1 inline-flex min-w-5 items-center justify-center rounded-full bg-current/15 px-1 font-mono text-[10px] tabular-nums leading-4';

const FOCUS_CLASS =
  'outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2 focus-visible:ring-offset-background';

const ITEM_BASE =
  'relative inline-flex select-none items-center whitespace-nowrap text-sm transition-colors motion-reduce:transition-none disabled:pointer-events-none disabled:opacity-50';

const LINE_CONTAINER = 'flex items-stretch gap-1 border-b border-outline-variant';
const PILL_CONTAINER = 'inline-flex items-center gap-1 rounded-full bg-surface-container p-1';

/** 线型：底部 2px 色条压在容器描边上（-mb-px 让两条线重合）。 */
function lineClass(selected: boolean): string {
  return cn(
    'px-3 py-2',
    selected
      ? '-mb-px border-b-2 border-primary text-on-surface'
      : '-mb-px border-b-2 border-transparent text-on-surface-variant hover:text-on-surface',
  );
}

function pillClass(selected: boolean): string {
  return cn(
    'rounded-full px-3 py-1.5',
    selected
      ? 'bg-primary text-on-primary'
      : 'text-on-surface-variant hover:bg-surface-container-high hover:text-on-surface',
  );
}

export const Tabs = forwardRef<HTMLDivElement, TabsProps>(function Tabs(props, ref) {
  const {
    items,
    value,
    onChange,
    variant = 'line',
    className,
    onKeyDown,
    ...rest
  } = props;

  const tabRefs = useRef<Array<HTMLButtonElement | null>>([]);

  const selectedIndex = items.findIndex((item) => item.value === value);
  const isPill = variant === 'pill';

  const handleKeyDown = (event: KeyboardEvent<HTMLDivElement>): void => {
    onKeyDown?.(event);
    if (event.defaultPrevented || items.length === 0) return;

    const from = selectedIndex < 0 ? 0 : selectedIndex;
    let next = -1;
    if (event.key === 'ArrowRight') next = (from + 1) % items.length;
    else if (event.key === 'ArrowLeft') next = (from - 1 + items.length) % items.length;
    else if (event.key === 'Home') next = 0;
    else if (event.key === 'End') next = items.length - 1;
    if (next < 0) return;

    const target = items[next];
    if (!target) return;

    event.preventDefault();
    onChange(target.value);
    tabRefs.current[next]?.focus();
  };

  return (
    <div
      ref={ref}
      role="tablist"
      aria-orientation="horizontal"
      onKeyDown={handleKeyDown}
      className={cn(isPill ? PILL_CONTAINER : LINE_CONTAINER, className)}
      {...rest}
    >
      {items.map((item, index) => {
        const selected = item.value === value;
        return (
          <button
            key={item.value}
            ref={(node) => {
              tabRefs.current[index] = node;
            }}
            type="button"
            role="tab"
            id={`sn-tab-${item.value}`}
            aria-selected={selected}
            aria-controls={`sn-tabpanel-${item.value}`}
            tabIndex={selected ? 0 : -1}
            onClick={() => {
              if (!selected) onChange(item.value);
            }}
            className={cn(ITEM_BASE, FOCUS_CLASS, isPill ? pillClass(selected) : lineClass(selected))}
          >
            {item.label}
            {item.badge !== undefined && item.badge !== null && item.badge !== '' ? (
              <span className={BADGE_CLASS}>{item.badge}</span>
            ) : null}
          </button>
        );
      })}
    </div>
  );
});

Tabs.displayName = 'Tabs';
