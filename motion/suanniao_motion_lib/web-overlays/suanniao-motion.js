/**
 * SuanniaoMotion - 蒜鸟 IP 视频动效驱动库 (零依赖浏览器端 / Playwright 视频渲染适用)
 */
export class SuanniaoMotion {
  /**
   * 将文本拆分为逐字波浪动画 span
   * @param {HTMLElement} el
   * @param {number} staggerMs 每个字延迟毫秒数（建议 45ms ~ 65ms 匹配蒜鸟慢半拍语速）
   */
  static splitWaveText(el, staggerMs = 55) {
    const text = el.textContent || '';
    el.innerHTML = '';
    [...text].forEach((ch, idx) => {
      const span = document.createElement('span');
      span.className = 'sn-anim-wave-char';
      span.textContent = ch === ' ' ? '\u00A0' : ch;
      span.style.animationDelay = `${idx * staggerMs}ms`;
      el.appendChild(span);
    });
  }

  /**
   * 重点词高亮混排字幕：用 **词** 包裹需要放大的重点字
   * @param {HTMLElement} el
   * @param {string} rawText 例如: "今天蒜鸟教你**不内耗**的秘诀"
   * @param {'orange'|'pink'|'cyan'} accent
   */
  static renderEmphasisSubtitle(el, rawText, accent = 'orange') {
    const colorMap = {
      orange: '#FF9829',
      pink: '#FF7AA2',
      cyan: '#38D9E8'
    };
    const accentColor = colorMap[accent] || colorMap.orange;
    const html = rawText.replace(/\*\*(.+?)\*\*/g, (_, word) => {
      return `<span class="sn-anim-jelly" style="display:inline-block;font-size:1.28em;font-weight:900;color:${accentColor};margin:0 4px;text-shadow:0 4px 14px rgba(0,0,0,0.35);">${word}</span>`;
    });
    el.innerHTML = html;
  }

  /**
   * 3D 卡片自动呼吸视差倾斜（无鼠标时也适合视频录制）
   * @param {HTMLElement} cardEl
   * @param {number} maxDeg 最大倾斜角度
   */
  static startAutoTilt3D(cardEl, maxDeg = 8) {
    let rafId = null;
    const start = performance.now();
    const tick = (now) => {
      const t = (now - start) / 1000;
      const rx = Math.sin(t * 1.3) * (maxDeg * 0.65);
      const ry = Math.cos(t * 0.95) * maxDeg;
      const ty = Math.sin(t * 1.7) * 6;
      cardEl.style.transform = `perspective(1100px) rotateX(${rx.toFixed(2)}deg) rotateY(${ry.toFixed(2)}deg) translateY(${ty.toFixed(2)}px)`;
      rafId = requestAnimationFrame(tick);
    };
    rafId = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(rafId);
  }
}
