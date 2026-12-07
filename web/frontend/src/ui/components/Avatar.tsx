/* Avatar —— 组 A · 基础交互
 *
 * 契约：size xs/sm/md/lg = 20/24/32/40；无图时用 name 首字，底色
 * bg-surface-container-high、字色 text-on-surface-variant；
 * status 用右下角色点：online bg-primary / offline bg-outline / busy bg-secondary。
 * 状态不只靠颜色：外层 aria-label 里带上状态文字（读屏可读），色点本身只是视觉提示。
 */
import { forwardRef, useEffect, useState } from 'react';
import type { HTMLAttributes } from 'react';
import { cn } from './cn';

export type AvatarSize = 'xs' | 'sm' | 'md' | 'lg';
export type AvatarStatus = 'online' | 'offline' | 'busy';

export interface AvatarProps extends Omit<HTMLAttributes<HTMLSpanElement>, 'children'> {
  /** 默认 sm */
  size?: AvatarSize;
  src?: string;
  name: string;
  status?: AvatarStatus;
}

const SIZE_CLASS: Record<AvatarSize, string> = {
  xs: 'size-5',
  sm: 'size-6',
  md: 'size-8',
  lg: 'size-10',
};

const TEXT_CLASS: Record<AvatarSize, string> = {
  xs: 'text-[10px]',
  sm: 'text-[11px]',
  md: 'text-xs',
  lg: 'text-sm',
};

const DOT_SIZE_CLASS: Record<AvatarSize, string> = {
  xs: 'size-1.5',
  sm: 'size-1.5',
  md: 'size-2',
  lg: 'size-2.5',
};

const DOT_TONE_CLASS: Record<AvatarStatus, string> = {
  online: 'bg-primary',
  offline: 'bg-outline',
  busy: 'bg-secondary',
};

const STATUS_TEXT: Record<AvatarStatus, string> = {
  online: '在线',
  offline: '离线',
  busy: '忙碌',
};

export const Avatar = forwardRef<HTMLSpanElement, AvatarProps>(function Avatar(
  { size = 'sm', src, name, status, className, ...rest },
  ref,
) {
  /* 图片 404 / 解码失败时退回首字，不让头像位留白 */
  const [imgFailed, setImgFailed] = useState(false);
  useEffect(() => {
    setImgFailed(false);
  }, [src]);

  const showImage = Boolean(src) && !imgFailed;
  const initial = Array.from(name.trim())[0] ?? '?';

  return (
    <span
      ref={ref}
      role="img"
      aria-label={status ? `${name}（${STATUS_TEXT[status]}）` : name}
      className={cn(
        'relative inline-flex shrink-0 select-none items-center justify-center rounded-full',
        SIZE_CLASS[size],
        showImage ? 'bg-surface-container-high' : 'bg-surface-container-high text-on-surface-variant',
        TEXT_CLASS[size],
        'font-medium leading-none',
        className,
      )}
      {...rest}
    >
      {showImage ? (
        <img
          src={src}
          alt={name}
          draggable={false}
          onError={() => setImgFailed(true)}
          className="size-full rounded-full object-cover"
        />
      ) : (
        <span aria-hidden="true" className="uppercase">
          {initial}
        </span>
      )}
      {status ? (
        <span
          aria-hidden="true"
          className={cn(
            'absolute bottom-0 right-0 rounded-full',
            'ring-2 ring-surface',
            DOT_SIZE_CLASS[size],
            DOT_TONE_CLASS[status],
          )}
        />
      ) : null}
    </span>
  );
});

Avatar.displayName = 'Avatar';
