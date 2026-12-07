import { useCallback, useEffect, useRef, useState } from 'react';
import type { FocusEvent as ReactFocusEvent, KeyboardEvent as ReactKeyboardEvent } from 'react';

/**
 * 三主题切换器（01 酸性金属 / 02 弥散光影 / 03 东方侘寂）。
 *
 * 主题标识与 tokens.css 的 [data-theme="01|02|03"] 一一对应；02 另外挂了
 * 4 套 colorway（[data-theme="02"][data-colorway="tide|ember|silver|moss"]）。
 * 这里只负责改写 document.documentElement 上的属性 + 持久化，颜色全部来自
 * --sn-* 令牌（色点通过给色点元素本身加 data-theme 取到该主题的令牌）。
 */

type ThemeId = '01' | '02' | '03';
type ColorwayId = 'tide' | 'ember' | 'silver' | 'moss';

/**
 * 默认主题（存储无值 / 值非法时的回落值）。
 *
 * 现在取 '03' 是排期决定：legacy.css 里还有 25 条局部浅底阻断（对话页 13 条、
 * 设置页 8 条等），02 深色默认会让这些位置从「可读但难看」直接变成不可读。
 * **M13 逐页视觉替换完成后，把这里改成 '02'（方案定稿的默认主题），只需改这一行。**
 * index.html 的静态 data-theme 与预渲染脚本的回落值必须与它保持一致。
 */
const DEFAULT_THEME: ThemeId = '03';

// Keep these keys in sync with the pre-paint script in index.html.
const THEME_KEY = 'easel_theme';
const COLORWAY_KEY = 'easel_colorway';

const THEMES: { id: ThemeId; name: string; scheme: 'dark' | 'light' }[] = [
  { id: '01', name: '酸性金属', scheme: 'dark' },
  { id: '02', name: '弥散光影', scheme: 'dark' },
  { id: '03', name: '东方侘寂', scheme: 'light' },
];

const COLORWAYS: { id: ColorwayId | null; name: string }[] = [
  { id: null, name: '默认' },
  { id: 'tide', name: '潮汐' },
  { id: 'ember', name: '琥珀' },
  { id: 'silver', name: '银灰' },
  { id: 'moss', name: '苔绿' },
];

function readTheme(): ThemeId {
  const current = document.documentElement.dataset.theme;
  return current === '01' || current === '02' || current === '03' ? current : DEFAULT_THEME;
}

function isColorway(value: string | null | undefined): value is ColorwayId {
  return value === 'tide' || value === 'ember' || value === 'silver' || value === 'moss';
}

function readStoredColorway(): ColorwayId | null {
  try {
    const stored = localStorage.getItem(COLORWAY_KEY);
    return isColorway(stored) ? stored : null;
  } catch {
    return null;
  }
}

function readColorway(theme: ThemeId): ColorwayId | null {
  if (theme !== '02') return null;
  const current = document.documentElement.dataset.colorway;
  if (isColorway(current)) return current;
  return readStoredColorway();
}

function schemeOf(theme: ThemeId): 'dark' | 'light' {
  return THEMES.find((item) => item.id === theme)?.scheme ?? 'dark';
}

/** 生效主题：写 dataset（colorway 一律 removeAttribute 而不是空串）+ colorScheme + 存储。 */
function applyTheme(theme: ThemeId, colorway: ColorwayId | null): void {
  const root = document.documentElement;
  root.dataset.theme = theme;
  if (theme === '02' && colorway) root.dataset.colorway = colorway;
  else root.removeAttribute('data-colorway');
  root.style.colorScheme = schemeOf(theme);
  try {
    localStorage.setItem(THEME_KEY, theme);
    // 切到 01/03 时保留存储里的 colorway，回到 02 还能恢复；只有用户选「默认」才清掉。
    if (theme === '02') {
      if (colorway) localStorage.setItem(COLORWAY_KEY, colorway);
      else localStorage.removeItem(COLORWAY_KEY);
    }
  } catch {
    /* 存储不可用时本次访问仍然生效。 */
  }
}

export default function ThemeToggle() {
  const [theme, setTheme] = useState<ThemeId>(readTheme);
  const [colorway, setColorway] = useState<ColorwayId | null>(() => readColorway(readTheme()));
  const [open, setOpen] = useState(false);
  const wrapRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);

  const close = useCallback((returnFocus: boolean) => {
    setOpen(false);
    if (returnFocus) buttonRef.current?.focus();
  }, []);

  // 点浮层外部关闭（pointerdown 覆盖鼠标与触屏）。
  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: PointerEvent) => {
      const target = event.target;
      if (target instanceof Node && !wrapRef.current?.contains(target)) close(false);
    };
    document.addEventListener('pointerdown', onPointerDown);
    return () => document.removeEventListener('pointerdown', onPointerDown);
  }, [open, close]);

  // 打开后把焦点交给当前选中项，菜单语义里焦点应该落在 menu 内部。
  useEffect(() => {
    if (!open) return;
    const active = menuRef.current?.querySelector<HTMLElement>('[aria-checked="true"]');
    active?.focus();
  }, [open]);

  const chooseTheme = (next: ThemeId) => {
    const nextColorway = next === '02' ? (colorway ?? readStoredColorway()) : null;
    applyTheme(next, nextColorway);
    setTheme(next);
    setColorway(nextColorway);
    close(true);
  };

  const chooseColorway = (next: ColorwayId | null) => {
    applyTheme('02', next);
    setTheme('02');
    setColorway(next);
    close(true);
  };

  const onMenuKeyDown = (event: ReactKeyboardEvent<HTMLDivElement>) => {
    if (event.key !== 'Escape') return;
    event.stopPropagation();
    close(true);
  };

  // Tab 离开浮层时一并收起，避免菜单悬在别处还张着。
  const onBlurCapture = (event: ReactFocusEvent<HTMLDivElement>) => {
    const next = event.relatedTarget;
    if (next instanceof Node && !wrapRef.current?.contains(next)) close(false);
  };

  return (
    <div className="theme-switcher" ref={wrapRef}>
      <button
        ref={buttonRef}
        type="button"
        className="theme-toggle"
        aria-label="选择主题"
        title="选择主题"
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
      >
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M12 3a9 9 0 1 0 0 18h1.2a1.8 1.8 0 0 0 1.4-2.9 1.8 1.8 0 0 1 1.4-2.9H18a3 3 0 0 0 3-3A9 9 0 0 0 12 3Z" />
          <circle cx="8" cy="10" r="1" fill="currentColor" stroke="none" />
          <circle cx="12" cy="7.5" r="1" fill="currentColor" stroke="none" />
          <circle cx="16" cy="10" r="1" fill="currentColor" stroke="none" />
        </svg>
      </button>

      {open && (
        <div
          ref={menuRef}
          className="theme-menu"
          role="menu"
          aria-label="选择主题"
          onKeyDown={onMenuKeyDown}
          onBlur={onBlurCapture}
        >
          <div className="theme-menu__label" aria-hidden="true">主题</div>
          {THEMES.map((item) => (
            <button
              key={item.id}
              type="button"
              role="menuitemradio"
              aria-checked={theme === item.id}
              className="theme-option"
              onClick={() => chooseTheme(item.id)}
            >
              <span className="theme-option__swatch" data-theme={item.id} aria-hidden="true" />
              <span className="theme-option__name">{item.name}</span>
              <span className="theme-option__check" aria-hidden="true">{theme === item.id ? '✓' : ''}</span>
            </button>
          ))}

          {theme === '02' && (
            <div className="theme-menu__way" role="group" aria-label="配色">
              <div className="theme-menu__label" aria-hidden="true">配色</div>
              <div className="theme-way-row">
                {COLORWAYS.map((item) => (
                  <button
                    key={item.id ?? 'default'}
                    type="button"
                    role="menuitemradio"
                    aria-checked={(colorway ?? null) === item.id}
                    aria-label={item.name}
                    title={item.name}
                    className="theme-way"
                    onClick={() => chooseColorway(item.id)}
                  >
                    <span
                      className="theme-way__dot"
                      data-theme="02"
                      data-colorway={item.id ?? undefined}
                      aria-hidden="true"
                    />
                    <span className="theme-way__name">{item.name}</span>
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
