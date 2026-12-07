/* ============================================================================
 * TableRow · 数据行（组 B）
 *
 * 方案定的是「不做 modal 看详情」，所以详情就在行内展开：
 *   外层 grid 用 grid-template-rows 0fr → 1fr 过渡（只动这一条轨道，
 *   不测量高度、不引动画库、不跳帧）；reduced-motion 下过渡关掉，
 *   变成瞬时切换。
 *
 * 行本体是 flex：[展开按钮] + [columns 网格]。
 * 网格列数来自 columns.length，通过 CSS 变量 --cols 传进去
 * （不写内联 gridTemplateColumns，避免每个格子数字不同就新写一条 style）。
 *
 * 数字单元格自动加 font-mono tabular-nums，并对齐到右侧——这是表格默认值，
 * 想让某列靠左就在 align 里显式指定。
 *
 * 语义：外层是无角色的分组容器，真正的行是内层 role="row"，
 * 展开区是它的兄弟（role="region"），不塞进 row 里面。
 * ========================================================================== */

import { forwardRef, useId } from 'react';
import type { CSSProperties, HTMLAttributes, ReactNode } from 'react';

import { cn } from './cn';

export interface TableRowProps
  extends Omit<HTMLAttributes<HTMLDivElement>, 'children' | 'onToggle'> {
  /** 与表头对齐的单元格内容，长度固定 */
  columns: ReactNode[];
  /** 每列对齐；未指定时数字列 right、其余 left */
  align?: ('left' | 'right' | 'center')[];
  selected?: boolean;
  expandable?: boolean;
  expanded?: boolean;
  onToggle?: () => void;
  /** 行内展开区的内容（不传则不渲染面板） */
  children?: ReactNode;
}

const ALIGN: Record<'left' | 'right' | 'center', string> = {
  left: 'text-left',
  right: 'text-right',
  center: 'text-center',
};

/** 千分位 / 小数 / 百分号的纯文本也算数字 */
const NUMERIC_TEXT = /^[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?%?$/;

function isNumericCell(value: ReactNode): boolean {
  if (typeof value === 'number') return Number.isFinite(value);
  if (typeof value === 'string') return NUMERIC_TEXT.test(value.trim());
  return false;
}

export const TableRow = forwardRef<HTMLDivElement, TableRowProps>(function TableRow(props, ref) {
  const {
    columns,
    align,
    selected = false,
    expandable = false,
    expanded = false,
    onToggle,
    className,
    children,
    ...rest
  } = props;

  const panelId = useId();
  const cols = Math.max(columns.length, 1);
  const colsStyle = { '--cols': String(cols) } as CSSProperties;

  return (
    <div
      ref={ref}
      data-selected={selected ? 'true' : 'false'}
      data-expanded={expanded ? 'true' : 'false'}
      className={cn(
        'border-b border-outline-variant/70 transition-colors duration-[var(--sn-t-fast)]',
        'hover:bg-surface-container-high/50',
        selected && 'bg-primary/10',
        className,
      )}
      {...rest}
    >
      <div role="row" aria-selected={selected} className="flex items-stretch gap-1">
        <div className="flex w-9 shrink-0 items-center justify-center">
          {expandable ? (
            <button
              type="button"
              onClick={onToggle}
              aria-expanded={expanded}
              aria-controls={panelId}
              aria-label={expanded ? '收起详情' : '展开详情'}
              className={cn(
                'flex h-6 w-6 items-center justify-center rounded-md border border-transparent',
                'text-on-surface-variant hover:border-outline-variant hover:text-on-surface',
                'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/60',
                'transition-colors duration-[var(--sn-t-fast)]',
              )}
            >
              <svg
                viewBox="0 0 16 16"
                width="12"
                height="12"
                aria-hidden="true"
                className={cn(
                  'transition-transform duration-[var(--sn-t-fast)] ease-[var(--sn-ease)]',
                  'motion-reduce:transition-none',
                  expanded && 'rotate-90',
                )}
              >
                <path
                  d="M6 4l4 4-4 4"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.6"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
              </svg>
            </button>
          ) : null}
        </div>

        <div
          style={colsStyle}
          className="grid flex-1 grid-cols-[repeat(var(--cols),minmax(0,1fr))] items-center gap-3 py-2.5 pr-3"
        >
          {columns.map((cell, index) => {
            const numeric = isNumericCell(cell);
            const cellAlign = align?.[index] ?? (numeric ? 'right' : 'left');
            return (
              <div
                key={index}
                className={cn(
                  'min-w-0 truncate text-sm text-on-surface',
                  ALIGN[cellAlign],
                  numeric && 'font-mono tabular-nums',
                )}
              >
                {cell}
              </div>
            );
          })}
        </div>
      </div>

      {expandable ? (
        <div
          id={panelId}
          role="region"
          aria-label="行详情"
          className={cn(
            'grid overflow-hidden transition-[grid-template-rows]',
            'duration-[var(--sn-t-base)] ease-[var(--sn-ease)] motion-reduce:transition-none',
            expanded ? 'grid-rows-[1fr]' : 'grid-rows-[0fr]',
          )}
        >
          <div className="min-h-0 overflow-hidden">
            <div className="px-4 pb-4 pt-1">{children}</div>
          </div>
        </div>
      ) : null}
    </div>
  );
});

TableRow.displayName = 'TableRow';
