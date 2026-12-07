import React from 'react';
import { interpolate, spring, useCurrentFrame, useVideoConfig } from 'remotion';

export const SUANNIAO_COLORS = {
  bgMist: '#ECEEF3',
  bgMoon: '#181528',
  bgTeal: '#0F222E',
  bgWarm: '#FDF5EA',
  bodyWhite: '#F7F8FC',
  beakOrange: '#F59E2D',
  blushPink: '#FF8FA3',
  rimCyan: '#7DF9FF',
  rimLilac: '#E8A8FF',
  textDark: '#1E1B2E',
  textLight: '#FAF8FF',
};

/**
 * 1. 蒜鸟 3D 挤压标题组件（带青紫双色边缘光）
 */
export const SuanniaoTitle3D: React.FC<{
  text: string;
  accentColor?: string;
  fontSize?: number;
}> = ({ text, accentColor = SUANNIAO_COLORS.beakOrange, fontSize = 112 }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const pop = spring({
    frame,
    fps,
    config: { damping: 11, stiffness: 160, mass: 0.85 },
  });

  const scaleX = interpolate(pop, [0, 0.6, 1], [0.4, 1.12, 1]);
  const scaleY = interpolate(pop, [0, 0.6, 1], [1.35, 0.88, 1]);
  const rotateX = interpolate(pop, [0, 1], [-55, 0]);
  const opacity = interpolate(frame, [0, 6], [0, 1], { extrapolateRight: 'clamp' });

  return (
    <div
      style={{
        perspective: 1100,
        opacity,
        transform: `perspective(1100px) rotateX(${rotateX}deg) scale(${scaleX}, ${scaleY})`,
        fontSize,
        fontWeight: 900,
        color: '#FFFFFF',
        textAlign: 'center',
        textShadow: `
          0 2px 0 #DCE1EE,
          0 4px 0 #C2CBE0,
          0 6px 0 #A5B2D1,
          0 12px 24px rgba(24,21,40,0.45),
          -4px 0 18px ${SUANNIAO_COLORS.rimLilac},
          4px 0 18px ${SUANNIAO_COLORS.rimCyan}
        `,
      }}
    >
      {text}
      <div
        style={{
          height: 8,
          width: `${interpolate(pop, [0, 1], [0, 100])}%`,
          margin: '14px auto 0',
          borderRadius: 99,
          background: `linear-gradient(90deg, ${SUANNIAO_COLORS.rimLilac}, ${accentColor}, ${SUANNIAO_COLORS.rimCyan})`,
        }}
      />
    </div>
  );
};

/**
 * 2. 蒜鸟 3D 粘土/磨砂玻璃文字卡片
 */
export const SuanniaoClayCard3D: React.FC<{
  badge: string;
  title: string;
  body: string;
  variant?: 'clay' | 'glass';
}> = ({ badge, title, body, variant = 'clay' }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const enter = spring({
    frame,
    fps,
    config: { damping: 13, stiffness: 130, mass: 0.9 },
  });

  const swayY = Math.sin(frame / 22) * 5;
  const swayX = Math.cos(frame / 28) * 3;
  const rotateY = interpolate(enter, [0, 1], [-26, swayY]);
  const rotateX = interpolate(enter, [0, 1], [14, swayX]);
  const translateY = interpolate(enter, [0, 1], [80, 0]);

  const isClay = variant === 'clay';

  return (
    <div
      style={{
        perspective: 1100,
        transform: `perspective(1100px) translateY(${translateY}px) rotateY(${rotateY}deg) rotateX(${rotateX}deg)`,
        width: 760,
        padding: '44px 52px',
        borderRadius: 32,
        background: isClay
          ? 'linear-gradient(145deg, #FFFFFF 0%, #EEF1F8 100%)'
          : 'rgba(24, 21, 40, 0.68)',
        color: isClay ? SUANNIAO_COLORS.textDark : SUANNIAO_COLORS.textLight,
        border: isClay ? '2px solid #FFFFFF' : '1.5px solid rgba(255,255,255,0.22)',
        boxShadow: isClay
          ? '0 28px 54px rgba(24,21,40,0.24), inset 0 6px 14px rgba(255,255,255,0.9), -6px 0 24px rgba(232,168,255,0.35), 6px 0 24px rgba(125,249,255,0.35)'
          : '0 28px 54px rgba(0,0,0,0.45), -6px 0 24px rgba(232,168,255,0.28), 6px 0 24px rgba(125,249,255,0.28)',
      }}
    >
      <div
        style={{
          display: 'inline-block',
          padding: '8px 20px',
          borderRadius: 999,
          fontSize: 26,
          fontWeight: 800,
          background: SUANNIAO_COLORS.beakOrange,
          color: '#FFFFFF',
          marginBottom: 20,
        }}
      >
        {badge}
      </div>
      <div style={{ fontSize: 48, fontWeight: 900, lineHeight: 1.25, marginBottom: 16 }}>
        {title}
      </div>
      <div style={{ fontSize: 34, fontWeight: 500, lineHeight: 1.55, opacity: 0.88 }}>
        {body}
      </div>
    </div>
  );
};
