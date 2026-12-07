import {
  createContext,
  forwardRef,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import { createPortal } from 'react-dom';
import type { HTMLAttributes, ReactNode } from 'react';

import { cn } from './cn';

export type ToastType = 'success' | 'error' | 'info';

export interface ToastOptions {
  type?: ToastType;
  duration?: number;
}

export interface ToastItem {
  id: number;
  message: string;
  type: ToastType;
  duration: number;
}

export interface ToastApi {
  show: (message: string, opts?: ToastOptions) => number;
  dismiss: (id: number) => void;
}

export interface ToastProps extends HTMLAttributes<HTMLDivElement> {
  /** 正文；与 children 二选一，children 优先。 */
  message?: ReactNode;
  type?: ToastType;
  /** 毫秒，<=0 表示不自动消失。默认 4000。 */
  duration?: number;
  /** 关闭回调：有关闭按钮和自动消失都需要它。 */
  onClose?: () => void;
}

const DEFAULT_DURATION = 4000;
const MAX_VISIBLE = 3;

/** 状态用「文字 + 色点」，不靠颜色单独表达。 */
const TYPE_META: Record<ToastType, { label: string; dot: string; text: string }> = {
  success: { label: '成功', dot: 'bg-primary', text: 'text-primary' },
  error: { label: '错误', dot: 'bg-error', text: 'text-error' },
  info: { label: '提示', dot: 'bg-outline', text: 'text-on-surface-variant' },
};

const ToastContext = createContext<ToastApi | null>(null);

/* ------------------------------------------------------------------ 单条 ---- */

/**
 * 单条 Toast。自动消失与 hover 暂停都收敛在这里，所以它脱离 Provider 也能单独渲染。
 * 计时用 ref 存「剩余毫秒」：暂停时不是简单 clearTimeout，恢复后接着走剩余时间。
 */
export const Toast = forwardRef<HTMLDivElement, ToastProps>(function Toast(props, ref) {
  const { message, type = 'info', duration = DEFAULT_DURATION, onClose, className, children, ...rest } = props;

  const meta = TYPE_META[type] ?? TYPE_META.info;
  const remaining = useRef(duration);
  const startedAt = useRef(0);
  const timer = useRef<number | null>(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  const clearTimer = useCallback((): void => {
    if (timer.current !== null) {
      window.clearTimeout(timer.current);
      timer.current = null;
    }
  }, []);

  const startTimer = useCallback((): void => {
    if (remaining.current <= 0 || !onCloseRef.current) return;
    startedAt.current = Date.now();
    timer.current = window.setTimeout(() => {
      timer.current = null;
      onCloseRef.current?.();
    }, remaining.current);
  }, []);

  useEffect(() => {
    remaining.current = duration;
    startTimer();
    return clearTimer;
  }, [duration, startTimer, clearTimer]);

  const pause = (): void => {
    if (timer.current === null) return;
    clearTimer();
    remaining.current = Math.max(0, remaining.current - (Date.now() - startedAt.current));
  };

  return (
    <div
      ref={ref}
      data-toast-type={type}
      onMouseEnter={pause}
      onMouseLeave={startTimer}
      className={cn(
        'pointer-events-auto flex w-full items-start gap-2.5 rounded-lg border border-outline-variant bg-surface-container-high px-3 py-2.5',
        'text-sm text-on-surface shadow-lg',
        className,
      )}
      {...rest}
    >
      <span aria-hidden="true" className={cn('mt-1.5 h-2 w-2 shrink-0 rounded-full', meta.dot)} />
      <div className="min-w-0 flex-1">
        <p className={cn('font-mono text-[10px] uppercase leading-4 tracking-wider', meta.text)}>
          {meta.label}
        </p>
        <p className="mt-0.5 break-words leading-snug">{children ?? message}</p>
      </div>
      {onClose ? (
        <button
          type="button"
          aria-label="关闭提示"
          onClick={onClose}
          className={cn(
            'ml-1 -mr-1 -mt-0.5 grid h-6 w-6 shrink-0 place-items-center rounded-md text-base leading-none',
            'text-on-surface-variant transition-colors motion-reduce:transition-none hover:bg-on-surface/10 hover:text-on-surface',
            'outline-none focus-visible:ring-2 focus-visible:ring-primary',
          )}
        >
          <span aria-hidden="true">×</span>
        </button>
      ) : null}
    </div>
  );
});

Toast.displayName = 'Toast';

/* -------------------------------------------------------------- Provider ---- */

export interface ToastProviderProps {
  children?: ReactNode;
  /** 挂载点，默认 document.body。 */
  container?: HTMLElement | null;
}

export function ToastProvider({ children, container }: ToastProviderProps) {
  const [items, setItems] = useState<ToastItem[]>([]);
  const seq = useRef(0);

  const dismiss = useCallback((id: number): void => {
    setItems((prev) => prev.filter((item) => item.id !== id));
  }, []);

  const show = useCallback((message: string, opts: ToastOptions = {}): number => {
    seq.current += 1;
    const id = seq.current;
    const next: ToastItem = {
      id,
      message,
      type: opts.type ?? 'info',
      duration: opts.duration ?? DEFAULT_DURATION,
    };
    // 同屏最多 3 条：超出从最旧的一条开始挤掉
    setItems((prev) => [...prev, next].slice(-MAX_VISIBLE));
    return id;
  }, []);

  const api = useMemo<ToastApi>(() => ({ show, dismiss }), [show, dismiss]);

  const host = container ?? (typeof document === 'undefined' ? null : document.body);

  return (
    <ToastContext.Provider value={api}>
      {children}
      {host
        ? createPortal(
            <div
              role="status"
              aria-live="polite"
              className="pointer-events-none fixed bottom-4 right-4 z-[var(--sn-z-toast)] flex w-[min(22rem,calc(100vw-2rem))] flex-col items-stretch gap-2"
            >
              {items.map((item) => (
                <Toast
                  key={item.id}
                  message={item.message}
                  type={item.type}
                  duration={item.duration}
                  onClose={() => dismiss(item.id)}
                />
              ))}
            </div>,
            host,
          )
        : null}
    </ToastContext.Provider>
  );
}

ToastProvider.displayName = 'ToastProvider';

/** 取 show / dismiss。必须位于 <ToastProvider> 内。 */
export function useToast(): ToastApi {
  const api = useContext(ToastContext);
  if (!api) throw new Error('useToast 必须在 <ToastProvider> 内使用');
  return api;
}
