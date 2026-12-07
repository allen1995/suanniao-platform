/* ============================================================================
   蒜鸟 · v3 原型 FX 层（动效 / 灯光运行时）
   主题由 <html data-fx="02|01|03"> 指定，配色由 data-fx-* 传入。
   实现移植自用户参考页 60fps.html。
   ========================================================================== */
(() => {
  const root = document.documentElement;
  const THEME = root.dataset.fx;
  if (!THEME) return;

  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const hex = (v, fb) => (/^#[0-9a-f]{6}$/i.test(v || "") ? v : fb);
  const CFG = {
    bg: hex(root.dataset.fxBg, "#0f0c29"),
    accent: hex(root.dataset.fxAccent, "#caf300"),
    cols: (root.dataset.fxCols || "")
      .split(",")
      .map((s) => s.trim())
      .filter((s) => /^#[0-9a-f]{6}$/i.test(s)),
  };
  if (CFG.cols.length < 4) CFG.cols = ["#6d28d9", "#ff4d8d", "#38bdf8", "#4f46e5"];

  const rgb = (h) => {
    const n = parseInt(h.slice(1), 16);
    return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  };
  const pointer = { x: window.innerWidth / 2, y: window.innerHeight / 2, moved: false };
  window.addEventListener(
    "pointermove",
    (e) => {
      pointer.x = e.clientX;
      pointer.y = e.clientY;
      pointer.moved = true;
    },
    { passive: true }
  );

  /* ------------------------------------------------------------------ 画布 */
  let canvas = null;
  let ctx = null;
  function mountCanvas() {
    canvas = document.createElement("canvas");
    canvas.id = "fx-canvas";
    canvas.setAttribute("aria-hidden", "true");
    document.body.appendChild(canvas);
    ctx = canvas.getContext("2d");
    resize();
    window.addEventListener("resize", resize);
  }
  function resize() {
    if (!canvas) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.floor(window.innerWidth * dpr);
    canvas.height = Math.floor(window.innerHeight * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }

  /* ------------------------------------------------------- 02 · 极光流体 */
  let mt = 0;
  let mx = window.innerWidth / 2;
  let my = window.innerHeight * 0.42;
  function drawAurora() {
    const w = window.innerWidth;
    const h = window.innerHeight;
    ctx.clearRect(0, 0, w, h);
    ctx.globalCompositeOperation = "lighter";
    mt += reduce ? 0 : 0.007;

    const R = Math.max(w, h);
    const orbs = [
      { x: w * (0.25 + 0.18 * Math.sin(mt)), y: h * (0.3 + 0.16 * Math.cos(mt * 0.8)), r: R * 0.42, c: CFG.cols[0] },
      { x: w * (0.75 + 0.16 * Math.cos(mt * 0.9)), y: h * (0.28 + 0.18 * Math.sin(mt * 1.1)), r: R * 0.38, c: CFG.cols[1] },
      { x: w * (0.55 + 0.2 * Math.sin(mt * 0.7 + 2)), y: h * (0.75 + 0.14 * Math.cos(mt)), r: R * 0.44, c: CFG.cols[2] },
      { x: w * (0.2 + 0.15 * Math.cos(mt * 1.2)), y: h * (0.78 + 0.12 * Math.sin(mt * 0.9)), r: R * 0.36, c: CFG.cols[3] },
    ];
    for (const o of orbs) {
      const g = ctx.createRadialGradient(o.x, o.y, 0, o.x, o.y, o.r);
      g.addColorStop(0, o.c + "45");
      g.addColorStop(0.5, o.c + "15");
      g.addColorStop(1, "rgba(0,0,0,0)");
      ctx.fillStyle = g;
      ctx.beginPath();
      ctx.arc(o.x, o.y, o.r, 0, Math.PI * 2);
      ctx.fill();
    }
    // 跟随鼠标的柔光晕
    mx += (pointer.x - mx) * 0.1;
    my += (pointer.y - my) * 0.1;
    const mg = ctx.createRadialGradient(mx, my, 0, mx, my, 270);
    mg.addColorStop(0, CFG.cols[2] + "3d");
    mg.addColorStop(0.55, CFG.cols[1] + "14");
    mg.addColorStop(1, "rgba(0,0,0,0)");
    ctx.fillStyle = mg;
    ctx.beginPath();
    ctx.arc(mx, my, 270, 0, Math.PI * 2);
    ctx.fill();
    ctx.globalCompositeOperation = "source-over";
  }

  /* ------------------------------------------------- 01 · 矢量场准星背景 */
  let nodes = [];
  function buildNodes() {
    nodes = [];
    const spacing = window.innerWidth < 640 ? 48 : 54;
    for (let y = spacing / 2; y < window.innerHeight; y += spacing) {
      for (let x = spacing / 2; x < window.innerWidth; x += spacing) {
        nodes.push({ x, y, angle: 0, glow: 0 });
      }
    }
  }
  function drawVectorField() {
    const [ar, ag, ab] = rgb(CFG.accent);
    ctx.clearRect(0, 0, window.innerWidth, window.innerHeight);

    // 光标处的酸性黄光池
    if (pointer.moved) {
      const pg = ctx.createRadialGradient(pointer.x, pointer.y, 0, pointer.x, pointer.y, 280);
      pg.addColorStop(0, `rgba(${ar},${ag},${ab},0.15)`);
      pg.addColorStop(0.45, `rgba(${ar},${ag},${ab},0.05)`);
      pg.addColorStop(1, "rgba(0,0,0,0)");
      ctx.fillStyle = pg;
      ctx.beginPath();
      ctx.arc(pointer.x, pointer.y, 280, 0, Math.PI * 2);
      ctx.fill();
    }

    const radiusSq = 210 * 210;
    for (const n of nodes) {
      const dx = pointer.x - n.x;
      const dy = pointer.y - n.y;
      const d2 = dx * dx + dy * dy;
      if (d2 < radiusSq) {
        const target = Math.atan2(dy, dx);
        let diff = target - n.angle;
        while (diff > Math.PI) diff -= Math.PI * 2;
        while (diff < -Math.PI) diff += Math.PI * 2;
        n.angle += diff * 0.38;
        n.glow += (1 - Math.sqrt(d2) / 210 - n.glow) * 0.35;
      } else {
        n.angle += (0 - n.angle) * 0.14;
        n.glow += (0 - n.glow) * 0.14;
      }
      ctx.save();
      ctx.translate(n.x, n.y);
      ctx.rotate(n.angle);
      if (n.glow > 0.04) {
        ctx.strokeStyle = `rgba(${ar},${ag},${ab},${0.3 + n.glow * 0.7})`;
        ctx.lineWidth = 1 + n.glow * 1.1;
        const len = 6 + n.glow * 7;
        ctx.beginPath();
        ctx.moveTo(-len, 0);
        ctx.lineTo(len, 0);
        ctx.moveTo(0, -4);
        ctx.lineTo(0, 4);
        ctx.stroke();
      } else {
        ctx.strokeStyle = "rgba(255,255,255,0.11)";
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(-4, 0);
        ctx.lineTo(4, 0);
        ctx.moveTo(0, -4);
        ctx.lineTo(0, 4);
        ctx.stroke();
      }
      ctx.restore();
    }
  }

  /* -------------------------------------------------- 02 · 聚光灯 / 流光 */
  const SPOT_SEL = [
    ".glass-card",
    ".aurora-glass-card",
    ".glass-card-subtle",
    ".glass-panel",
    ".topic-card",
  ].join(",");

  /* ---------------------------------------------- 02 · 压低页面自带静态光晕 */
  // 账户页自带 4 个 -z-10 的模糊光球，与动态极光叠加会过曝，降一半不透明度
  function dimStaticOrbs() {
    document.querySelectorAll("body > div").forEach((d) => {
      const cs = getComputedStyle(d);
      const z = parseInt(cs.zIndex, 10);
      if (cs.position === "fixed" && cs.pointerEvents === "none" && z < 0) {
        d.style.opacity = "0.45";
      }
    });
  }

  function initSpotlight() {    const cards = [];
    document.querySelectorAll(SPOT_SEL).forEach((el) => {
      if (cards.some((c) => c.contains(el))) return;
      el.classList.add("fx-spot");
      cards.push(el);
    });
    if (!cards.length) return;
    document.addEventListener(
      "pointermove",
      () => {
        for (const card of cards) {
          const r = card.getBoundingClientRect();
          card.style.setProperty("--sx", `${pointer.x - r.left}px`);
          card.style.setProperty("--sy", `${pointer.y - r.top}px`);
        }
      },
      { passive: true }
    );
    document.addEventListener("pointerleave", () => {
      cards.forEach((c) => {
        c.style.setProperty("--sx", "-600px");
        c.style.setProperty("--sy", "-600px");
      });
    });
  }

  function initGlassGlow() {
    document.querySelectorAll("button, a").forEach((el) => {
      const st = el.getAttribute("style") || "";
      const cls = typeof el.className === "string" ? el.className : "";
      const isGradient = /linear-gradient|radial-gradient/.test(st);
      const isPrimary = /primary-container|bg-primary/.test(cls);
      if (!isGradient && !isPrimary) return;
      const r = el.getBoundingClientRect();
      if (r.width < 80 || r.height < 30) return;
      el.classList.add("fx-glow");
      el.addEventListener("pointermove", (e) => {
        const rect = el.getBoundingClientRect();
        el.style.setProperty("--bx", `${e.clientX - rect.left}px`);
        el.style.setProperty("--by", `${e.clientY - rect.top}px`);
      });
    });
  }

  function initPrism() {
    const orb = document.querySelector(".prism-sphere");
    if (!orb) return;
    const host = orb.closest("section, div");
    if (!host) return;
    host.addEventListener("pointermove", (e) => {
      const r = host.getBoundingClientRect();
      const dx = e.clientX - (r.left + r.width / 2);
      const dy = e.clientY - (r.top + r.height / 2);
      const angle = (Math.atan2(dy, dx) * 180) / Math.PI + 180;
      orb.style.setProperty("--orb-angle", `${angle.toFixed(1)}deg`);
      orb.style.transform = `translate3d(${(dx * 0.03).toFixed(1)}px, ${(dy * 0.03).toFixed(1)}px, 0)`;
    });
    host.addEventListener("pointerleave", () => {
      orb.style.transform = "translate3d(0,0,0)";
    });
  }

  /* ------------------------------------------------ 01 · 色散 / 磁吸 / 行 */
  function splitChars(el) {
    if (!el || el.dataset.fxSplit === "1") return;
    el.dataset.fxSplit = "1";
    const walk = (node) => {
      const kids = Array.from(node.childNodes);
      for (const child of kids) {
        if (child.nodeType === 3) {
          const frag = document.createDocumentFragment();
          for (const ch of child.nodeValue) {
            if (/\s/.test(ch)) {
              frag.appendChild(document.createTextNode(ch));
            } else {
              const s = document.createElement("span");
              s.className = "fx-char";
              s.textContent = ch;
              frag.appendChild(s);
            }
          }
          node.replaceChild(frag, child);
        } else if (child.nodeType === 1 && !child.classList.contains("fx-char")) {
          walk(child);
        }
      }
    };
    walk(el);
  }

  function initChars() {
    document.querySelectorAll("h1, h2").forEach(splitChars);
  }

  function initMagnets() {
    document.querySelectorAll("button, a").forEach((el) => {
      const st = el.getAttribute("style") || "";
      const cls = el.className || "";
      if (!/linear-gradient/.test(st) && !/primary-container/.test(cls)) return;
      const r = el.getBoundingClientRect();
      if (r.width < 90 || r.height < 30) return;
      el.classList.add("fx-magnet");
      el.addEventListener("pointermove", (e) => {
        const rect = el.getBoundingClientRect();
        const dx = (e.clientX - rect.left - rect.width / 2) * 0.2;
        const dy = (e.clientY - rect.top - rect.height / 2) * 0.2;
        el.style.translate = `${dx.toFixed(1)}px ${dy.toFixed(1)}px`;
      });
      el.addEventListener("pointerleave", () => {
        el.style.translate = "0px 0px";
      });
    });
  }

  function initAcidRows() {
    document.querySelectorAll(".topic-card").forEach((el) => el.classList.add("fx-acid-row"));
  }

  /* ---------------------------------------------------- 03 · 宣纸 / 揭幕 */
  function initGrain() {
    if (document.getElementById("fx-grain")) return;
    const d = document.createElement("div");
    d.id = "fx-grain";
    d.setAttribute("aria-hidden", "true");
    document.body.appendChild(d);
  }

  function initReveal() {
    const targets = [];
    document.querySelectorAll(".pipeline-row, .topic-card, main > section, main > div > section").forEach((el) => {
      if (targets.some((t) => t.contains(el))) return;
      targets.push(el);
    });
    targets.slice(0, 14).forEach((el, i) => {
      el.classList.add("fx-reveal");
      el.style.transitionDelay = `${Math.min(i * 55, 480)}ms`;
    });
    requestAnimationFrame(() => {
      targets.forEach((el) => el.classList.add("fx-in"));
    });
    // 兜底：无论如何 1.6s 后全部显形
    setTimeout(() => targets.forEach((el) => el.classList.add("fx-in")), 1600);
  }

  /* ------------------------------------------------------- 02 · 入场上升 */
  function initRise() {
    const els = [];
    document.querySelectorAll("section").forEach((el) => {
      if (el.closest("header")) return;
      els.push(el);
    });
    els.slice(0, 6).forEach((el, i) => {
      el.classList.add("fx-rise");
      el.style.animationDelay = `${i * 70}ms`;
    });
    setTimeout(() => {
      els.slice(0, 6).forEach((el) => {
        el.classList.remove("fx-rise");
        el.style.opacity = "1";
        el.style.transform = "none";
      });
    }, 1500);
  }

  /* ------------------------------------------------------------------ 启动 */
  function boot() {
    if (THEME === "02") {
      mountCanvas();
      dimStaticOrbs();
      initSpotlight();
      initGlassGlow();
      initPrism();
      if (!reduce) initRise();
      if (reduce) {
        drawAurora();
      } else {
        const loop = () => {
          drawAurora();
          requestAnimationFrame(loop);
        };
        loop();
      }
    } else if (THEME === "01") {
      mountCanvas();
      buildNodes();
      initChars();
      initMagnets();
      initAcidRows();
      window.addEventListener("resize", buildNodes);
      if (reduce) {
        drawVectorField();
      } else {
        const loop = () => {
          drawVectorField();
          requestAnimationFrame(loop);
        };
        loop();
      }
    } else if (THEME === "03") {
      initGrain();
      initReveal();
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
})();
