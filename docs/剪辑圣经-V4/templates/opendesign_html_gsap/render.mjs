import fs from 'node:fs';
import path from 'node:path';
import { spawn } from 'node:child_process';

const puppeteer = (await import('/tmp/om_render/node_modules/puppeteer-core/lib/puppeteer/puppeteer-core.js')).default;

const OM_DIR = '/working_dir/c_827e930a6b762a3c/artifacts/file_generation/ttl=63d/intermediate/opendesign_d16_10s';
const VO_MP3 = '/working_dir/c_827e930a6b762a3c/artifacts/file_generation/ttl=63d/intermediate/d16_elaaiun/vo-full.mp3';
const OUT_MP4 = '/working_dir/c_827e930a6b762a3c/artifacts/file_generation/ttl=63d/output/suanniao_d16_opendesign_v2_10s.mp4';

const meta = JSON.parse(fs.readFileSync(path.join(OM_DIR, 'assets/meta.json'), 'utf8'));
const htmlContent = fs.readFileSync(path.join(OM_DIR, 'index_v2_standalone.html'), 'utf8');

function toDataUrl(filePath, mime) {
  const b64 = fs.readFileSync(filePath).toString('base64');
  return `data:${mime};base64,${b64}`;
}
const pad4 = (n) => String(n).padStart(4, '0');
const pad3 = (n) => String(n).padStart(3, '0');

const blinkUrls = Array.from({ length: meta.n_blink }, (_, i) => toDataUrl(path.join(OM_DIR, `assets/gif_blink/${pad3(i)}.png`), 'image/png'));
const chirpUrls = Array.from({ length: meta.n_chirp }, (_, i) => toDataUrl(path.join(OM_DIR, `assets/gif_chirp/${pad3(i)}.png`), 'image/png'));

const browser = await puppeteer.launch({
  executablePath: '/usr/bin/chromium',
  headless: 'new',
  args: ['--no-sandbox', '--disable-setuid-sandbox', '--disable-dev-shm-usage']
});

const page = await browser.newPage();
await page.setViewport({ width: 1920, height: 1080, deviceScaleFactor: 1 });
await page.setContent(htmlContent, { waitUntil: 'load' });

const ff = spawn('ffmpeg', [
  '-y',
  '-f', 'image2pipe', '-vcodec', 'png', '-r', '30', '-i', '-',
  '-ss', '0', '-t', '10', '-i', VO_MP3,
  '-map', '0:v:0', '-map', '1:a:0',
  '-c:v', 'libx264', '-preset', 'fast', '-crf', '18',
  '-profile:v', 'main', '-level', '4.0', '-pix_fmt', 'yuv420p',
  '-c:a', 'aac', '-b:a', '192k',
  '-movflags', '+faststart',
  OUT_MP4
], { stdio: ['pipe', 'inherit', 'inherit'] });

const TOTAL_FRAMES = 300;
const sampleIndices = new Set([18, 60, 114, 156, 196, 219, 240, 282]);
const framesDir = path.join(OM_DIR, 'sample_frames_v2');
fs.mkdirSync(framesDir, { recursive: true });

for (let i = 0; i < TOTAL_FRAMES; i++) {
  const t = i / 30.0;
  const f1 = Math.min(160, Math.max(1, i + 1));
  const f2 = Math.min(160, Math.max(1, Math.floor(Math.max(0, t - 4.0) * 30) + 1));
  const f3 = Math.min(160, Math.max(1, Math.floor(Math.max(0, t - 6.5) * 30) + 1));
  const speaking = (meta.rms[i] || 0) > 0.18;
  const gf = Math.floor(i / 2) % (speaking ? meta.n_chirp : meta.n_blink);

  const media = {
    v01: t < 6.7 ? toDataUrl(path.join(OM_DIR, `assets/v01/${pad4(f1)}.jpg`), 'image/jpeg') : null,
    v02: t >= 3.2 ? toDataUrl(path.join(OM_DIR, `assets/v02_16x9/${pad4(f2)}.jpg`), 'image/jpeg') : null,
    v03: t >= 6.35 ? toDataUrl(path.join(OM_DIR, `assets/v03_16x9/${pad4(f3)}.jpg`), 'image/jpeg') : null,
    pip: speaking ? chirpUrls[gf] : blinkUrls[gf],
  };

  await page.evaluate((idx, m) => window.seekToFrame(idx, m), i, media);
  await page.evaluate(async () => {
    const imgs = Array.from(document.querySelectorAll('img')).filter((img) => img.src && img.src.startsWith('data:'));
    await Promise.all(imgs.map((img) => img.decode().catch(() => {})));
  });
  const buf = await page.screenshot({ type: 'png' });
  ff.stdin.write(buf);
  if (sampleIndices.has(i)) {
    fs.writeFileSync(path.join(framesDir, `f_${String(i).padStart(4, '0')}.png`), buf);
  }
  if (i % 60 === 0) console.log(`Rendered frame ${i}/${TOTAL_FRAMES}`);
}

ff.stdin.end();
await new Promise((resolve) => ff.on('close', resolve));
await browser.close();
console.log('Done:', OUT_MP4);
