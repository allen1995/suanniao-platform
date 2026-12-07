/**
 * suanniao-gif.js —— IP 帧序列播放器（零依赖）
 *
 * 为什么不用 <img src="x.gif">：
 *   1) GIF 只支持 1-bit alpha，粉青边光会秃；
 *   2) GIF 的帧时长和视频 fps 不同步，录屏会跳帧；
 *   3) 需要"暂停在第 N 帧""乒乓""按状态切换不跳位"时，GIF 里做不到。
 *
 * 数据来源：scripts/ip_gif.py cutout 产出的 png-cutout/<state>/fNN.png
 *          或 sprite 产出的 atlas.png + atlas.json
 *
 * 用法：
 *   const ip = await SuanniaoIP.load({ state: 'ip-chirp', base: '/assets/ip/png-cutout' });
 *   ip.mount(document.querySelector('#stage'), { width: 220 });
 *   ip.play({ loop: 'pingpong' });          // 或 'loop' | 'once' | 'hold'
 *   ip.seek(0.42);                           // 秒；便于和视频时间轴对齐
 *   ip.setParallax({ y: 6, deg: 3 });        // 呼吸/轻微摇摆（可选）
 */
export class SuanniaoIP {
  constructor(state, frames, durations) {
    this.state = state;
    this.frames = frames;          // HTMLImageElement[]
    this.durations = durations;    // ms[]
    this.total = durations.reduce((a, b) => a + b, 0);
    this.el = null;
    this.ctx = null;
    this.raf = null;
    this.t0 = 0;
    this.loop = 'loop';
    this.offset = 0;
    this.parallax = { y: 0, deg: 0 };
  }

  /**
   * @param {{state:string, base:string, fps?:number, ext?:string}} opt
   *   base 下应有 <base>/<state>/f00.png, f01.png ...
   */
  static async load({ state, base, ext = 'png', durations = null }) {
    const name = state.startsWith('ip-') ? state : 'ip-' + state;
    const frames = [];
    const durs = durations ? [...durations] : [];
    for (let i = 0; ; i++) {
      const src = `${base}/${name}/f${String(i).padStart(2, '0')}.${ext}`;
      const img = await new Promise((res) => {
        const im = new Image();
        im.onload = () => res(im);
        im.onerror = () => res(null);
        im.src = src;
      });
      if (!img) break;
      frames.push(img);
      if (!durations) durs.push(180);
    }
    if (!frames.length) throw new Error(`加载不到帧：${base}/${name}`);
    return new SuanniaoIP(name, frames, durs);
  }

  /** 挂到容器（canvas，保证 alpha 正确） */
  mount(host, { width = 0, pixelRatio = window.devicePixelRatio || 1 } = {}) {
    const f = this.frames[0];
    const w = width || f.naturalWidth;
    const h = Math.round((w / f.naturalWidth) * f.naturalHeight);
    const cv = document.createElement('canvas');
    cv.width = Math.round(w * pixelRatio);
    cv.height = Math.round(h * pixelRatio);
    cv.style.width = w + 'px';
    cv.style.height = h + 'px';
    cv.style.display = 'block';
    host.appendChild(cv);
    this.el = cv;
    this.ctx = cv.getContext('2d');
    this.ctx.imageSmoothingQuality = 'high';
    this.pixelRatio = pixelRatio;
    this.draw(0);
    return cv;
  }

  /** 帧序号：按真实帧时长累计，不假设均匀 */
  frameAt(tSec) {
    const T = this.total / 1000;
    let t = tSec;
    if (this.loop === 'pingpong') {
      const period = T * 2;
      t = ((t % period) + period) % period;
      if (t > T) t = period - t;
    } else if (this.loop === 'loop') {
      t = ((t % T) + T) % T;
    } else {
      t = Math.min(Math.max(t, 0), T - 1e-4);
    }
    let acc = 0;
    for (let i = 0; i < this.frames.length; i++) {
      acc += this.durations[i] / 1000;
      if (t < acc) return i;
    }
    return this.frames.length - 1;
  }

  draw(tSec) {
    if (!this.ctx) return;
    const i = this.frameAt(tSec);
    const { y, deg } = this.parallax;
    const cv = this.el;
    const ctx = this.ctx;
    const pr = this.pixelRatio;
    ctx.clearRect(0, 0, cv.width, cv.height);
    ctx.save();
    const bob = y ? Math.sin(tSec * 2.2) * y * pr : 0;
    const tilt = deg ? Math.cos(tSec * 1.6) * deg : 0;
    ctx.translate(cv.width / 2, cv.height / 2 + bob);
    ctx.rotate((tilt * Math.PI) / 180);
    ctx.translate(-cv.width / 2, -cv.height / 2);
    ctx.drawImage(this.frames[i], 0, 0, cv.width, cv.height);
    ctx.restore();
    return i;
  }

  /** 手动 seek（与视频时间轴对齐时用这个，别用 play） */
  seek(tSec) {
    this.offset = tSec;
    return this.draw(tSec);
  }

  play({ loop = 'loop', from = 0 } = {}) {
    this.loop = loop;
    this.t0 = performance.now();
    this.offset = from;
    const tick = (now) => {
      const t = this.offset + (now - this.t0) / 1000;
      this.draw(t);
      if (loop === 'once' && t > this.total / 1000) return;
      this.raf = requestAnimationFrame(tick);
    };
    cancelAnimationFrame(this.raf);
    this.raf = requestAnimationFrame(tick);
  }

  stop() {
    cancelAnimationFrame(this.raf);
    this.raf = null;
  }

  setParallax({ y = 0, deg = 0 } = {}) {
    this.parallax = { y, deg };
  }

  /** 换状态但保持同一画布尺寸与位置（需要同 --canvas/--ref 导出的帧） */
  async swap(state, base) {
    const next = await SuanniaoIP.load({ state, base, durations: this.durations });
    this.state = next.state;
    this.frames = next.frames;
    this.durations = next.durations;
    this.total = next.total;
    return this;
  }
}

export default SuanniaoIP;
