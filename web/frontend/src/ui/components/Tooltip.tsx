import { forwardRef, useCallback, useEffect, useId, useRef, useState } from 'react';
import type { FocusEvent, HTMLAttributes, KeyboardEvent, PointerEvent, ReactNode } from 'react';

import { cn } from './cn';

export type TooltipPlacement = 'top' | 'bottom' | 'left' | 'right';

export interface TooltipProps extends Omit<HTMLAttributes<HTMLSpanElement>, 'content'> {
  content: ReactNode;
  placement?: TooltipPlacement;
  /** 显示前等待的毫秒，默认 300；0 表示立即。 */
  delay?: number;
}

/** 气泡定位：纯 CSS，靠 placement 类切换四条边。 */
const BUBBLE_BASE = cn(
  'pointer-events-none absolute z-[var(--sn-z-overlay)] whitespace-nowrap rounded-md bg-inverse-surface px-2 py-1',
  'text-xs leading-4 text-inverse-on-surface shadow-md',
);

const PLACEMENT_BUBBLE: Record<TooltipPlacement, string> = {
  top: 'bottom-full left-1/2 mb-2 -translate-x-1/2',
  bottom: 'top-full left-1/2 mt-2 -translate-x-1/2',
  left: 'right-full top-1/2 mr-2 -translate-y-1/2',
  right: 'left-full top-1/2 ml-2 -translate-y-1/2',
};

const ARROW_BASE = 'pointer-events-none absolute h-2 w-2 rotate-45 bg-inverse-surface';

const PLACEMENT_ARROW: Record<TooltipPlacement, string> = {
  top: 'left-1/2 top-full -ml-1 -mt-1',
  bottom: 'left-1/2 bottom-full -ml-1 -mb-1',
  left: 'left-full top-1/2 -ml-1 -mt-1',
  right: 'right-full top-1/2 -mr-1 -mt-1',
};

export const Tooltip = forwardRef<HTMLSpanElement, TooltipProps>(function Tooltip(props, ref) {
  const {
    content,
    placement = 'top',
    delay = 300,
    children,
    className,
    onPointerEnter,
    onPointerLeave,
    onFocus,
    onBlur,
    onKeyDown,
    ...rest
  } = props;

  const id = `sn-tooltip-${useId().replace(/:/g, '')}`;
  const [open, setOpen] = useState(false);
  const timer = useRef<number | null>(null);

  const clearTimer = useCallback((): void => {
    if (timer.current !== null) {
      window.clearTimeout(timer.current);
      timer.current = null;
    }
  }, []);

  const showNow = useCallback((): void => {
    clearTimer();
    setOpen(true);
  }, [clearTimer]);

  const scheduleShow = useCallback((): void => {
    clearTimer();
    if (delay <= 0) {
      setOpen(true);
      return;
    }
    timer.current = window.setTimeout(() => {
      timer.current = null;
      setOpen(true);
    }, delay);
  }, [clearTimer, delay]);

  const hide = useCallback((): void => {
    clearTimer();
    setOpen(false);
  }, [clearTimer]);

  // 卸载时清掉未触发的计时器
  useEffect(() => clearTimer, [clearTimer]);

  const handlePointerEnter = (event: PointerEvent<HTMLSpanElement>): void => {
    onPointerEnter?.(event);
    if (event.defaultPrevented) return;
    scheduleShow();
  };

  const handlePointerLeave = (event: PointerEvent<HTMLSpanElement>): void => {
    onPointerLeave?.(event);
    if (event.defaultPrevented) return;
    hide();
  };

  // 键盘可达：只有 :focus-visible（键盘聚焦）才弹，鼠标点出来的 focus 不弹
  const handleFocus = (event: FocusEvent<HTMLSpanElement>): void => {
    onFocus?.(event);
    if (event.defaultPrevented) return;
    const target = event.target;
    if (target instanceof Element && target.matches(':focus-visible')) showNow();
  };

  const handleBlur = (event: FocusEvent<HTMLSpanElement>): void => {
    onBlur?.(event);
    if (event.defaultPrevented) return;
    hide();
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLSpanElement>): void => {
    onKeyDown?.(event);
    if (event.defaultPrevented) return;
    if (event.key === 'Escape' && open) {
      event.preventDefault();
      hide();
    }
  };

  return (
    <span
      ref={ref}
      onPointerEnter={handlePointerEnter}
      onPointerLeave={handlePointerLeave}
      onFocus={handleFocus}
      onBlur={handleBlur}
      onKeyDown={handleKeyDown}
      aria-describedby={open ? id : undefined}
      className={cn('relative inline-flex items-center', className)}
      {...rest}
    >
      {children}
      {open ? (
        <span id={id} role="tooltip" className={cn(BUBBLE_BASE, PLACEMENT_BUBBLE[placement])}>
          {content}
          <span aria-hidden="true" className={cn(ARROW_BASE, PLACEMENT_ARROW[placement])} />
        </span>
      ) : null}
    </span>
  );
});

Tooltip.displayName = 'Tooltip';
