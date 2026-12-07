import React from 'react';
import { Img, staticFile, useCurrentFrame, useVideoConfig } from 'remotion';

/**
 * SuanniaoGif —— 蒜鸟 IP 的帧序列组件（GIF 驱动，但不用 GIF 解码）
 *
 * 为什么不用 Remotion 的 <Gif>：
 *   并发渲染时 GIF 解码器只有一份状态，多线程会互相错帧；
 *   而且 GIF 只带 1-bit alpha，粉青边光会被啃掉。
 * 这里改成「按帧号取 PNG」，完全确定性：同一帧号永远同一张图。
 *
 * 用法：
 *   <SuanniaoGif state="ip-chirp" base="assets/ip/png-cutout" fps={24} loop="pingpong" />
 *   // 素材：scripts/ip_gif.py cutout 产出的 f00.png…fNN.png（同一 --canvas/--ref 导出）
 *
 * 帧时长不是均匀的（ip-think 300ms/帧、ip-blink 180ms/帧），
 * 所以 durations 要么显式传，要么用默认 180ms 并在合成里对齐。
 */

export type SuanniaoLoop = 'once' | 'loop' | 'pingpong';

export const SUANNIAO_STATES = [
  'ip-chirp',
  'ip-blink',
  'ip-smile',
  'ip-shock',
  'ip-wave',
  'ip-sweat',
  'ip-think',
] as const;

export type SuanniaoState = (typeof SUANNIAO_STATES)[number];

export const SuanniaoGif: React.FC<{
  state: SuanniaoState | string;
  base?: string;                 // 默认 assets/ip/png-cutout
  frameCount?: number;           // 不传就按 state 的内置帧数
  durations?: number[];          // ms，逐帧；不传用内置
  fps?: number;                  // 时间线 fps，默认取 useVideoConfig
  loop?: SuanniaoLoop;
  startFrame?: number;           // 从时间线第几帧开始播
  width?: number;
  style?: React.CSSProperties;
}> = ({
  state,
  base = 'assets/ip/png-cutout',
  frameCount,
  durations,
  fps,
  loop = 'pingpong',
  startFrame = 0,
  width = 320,
  style,
}) => {
  const frame = useCurrentFrame();
  const cfg = useVideoConfig();
  const timelineFps = fps ?? cfg.fps;

  const name = state.startsWith('ip-') ? state : `ip-${state}`;
  const builtin: Record<string, { n: number; dur: number }> = {
    'ip-chirp': { n: 8, dur: 180 },
    'ip-blink': { n: 8, dur: 180 },
    'ip-smile': { n: 8, dur: 200 },
    'ip-shock': { n: 9, dur: 220 },
    'ip-wave': { n: 9, dur: 180 },
    'ip-sweat': { n: 8, dur: 220 },
    'ip-think': { n: 8, dur: 300 },
  };
  const b = builtin[name] ?? { n: 8, dur: 200 };
  const n = frameCount ?? b.n;
  const durs = durations ?? Array(n).fill(b.dur);
  const totalMs = durs.reduce((a, c) => a + c, 0);

  // 真实时间（秒）→ 按逐帧时长取帧号
  const localSec = Math.max(0, (frame - startFrame) / timelineFps);
  const T = totalMs / 1000;
  let t = localSec;
  if (loop === 'pingpong') {
    const period = T * 2;
    t = ((t % period) + period) % period;
    if (t > T) t = period - t;
  } else if (loop === 'loop') {
    t = ((t % T) + T) % T;
  } else {
    t = Math.min(t, T - 1e-4);
  }
  let acc = 0;
  let idx = n - 1;
  for (let i = 0; i < n; i++) {
    acc += durs[i] / 1000;
    if (t < acc) {
      idx = i;
      break;
    }
  }

  const src = staticFile(`${base}/${name}/f${String(idx).padStart(2, '0')}.png`);

  return (
    <Img
      src={src}
      style={{
        width,
        height: 'auto',
        display: 'block',
        // 帧序列已在 ip_gif.py 里做过统一基准，这里不要再改尺寸/位置，
        // 否则换状态会跳。需要位移请包一层容器。
        ...style,
      }}
    />
  );
};

export default SuanniaoGif;
