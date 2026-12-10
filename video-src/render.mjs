// Render scenes.html to an MP4, frame by frame, with the narration track.
//
//   node video-src/render.mjs --lang fr --audio <narration-fr.wav> --out videos/kids-fr.mp4
//   node video-src/render.mjs --lang fr --stills 3,20,45 --outdir <folder>     (PNG stills only)
//
// Needs: npm i playwright-core (any folder on NODE_PATH or next to this file),
//        a Chromium (CHROME env var, or the Playwright one in %LOCALAPPDATA%\ms-playwright), ffmpeg on PATH.
import { spawn } from 'node:child_process';
import { createRequire } from 'node:module';
import path from 'node:path';
import fs from 'node:fs';
import url from 'node:url';

const here = path.dirname(url.fileURLToPath(import.meta.url));
const args = Object.fromEntries(process.argv.slice(2).reduce((a, v, i, all) => (v.startsWith('--') ? a.push([v.slice(2), all[i + 1]]) : 0, a), []));
const lang = args.lang || 'fr', fps = +(args.fps || 30);

const req = createRequire(path.join(process.env.PW_DIR || here, 'x.js'));
const { chromium } = req('playwright-core');
function findChrome() {
  if (process.env.CHROME) return process.env.CHROME;
  const base = path.join(process.env.LOCALAPPDATA || '', 'ms-playwright');
  const dirs = fs.existsSync(base) ? fs.readdirSync(base).filter(d => /^chromium-\d+$/.test(d)).sort().reverse() : [];
  for (const d of dirs) { const p = path.join(base, d, 'chrome-win64', 'chrome.exe'); if (fs.existsSync(p)) return p; }
  throw new Error('No Chromium found: set CHROME');
}

const browser = await chromium.launch({ executablePath: findChrome() });
const page = await browser.newPage({ viewport: { width: 1920, height: 1080 }, deviceScaleFactor: 1 });
await page.addInitScript(() => { window.CAPTURE = true; });
await page.goto(url.pathToFileURL(path.join(here, 'scenes.html')).href + '?lang=' + lang);
await page.evaluate(async () => { await document.fonts.ready; });
await page.evaluate(() => document.fonts.load('800 80px "Baloo Bhaijaan 2"'));
const total = await page.evaluate(() => window.TOTAL);
const stage = await page.$('#stage');

if (args.stills) {
  const outdir = args.outdir || '.'; fs.mkdirSync(outdir, { recursive: true });
  for (const s of args.stills.split(',')) {
    await page.evaluate(t => window.render(t), +s);
    await stage.screenshot({ path: path.join(outdir, `still-${String(s).padStart(6, '0')}.png`) });
  }
  const missing = await page.evaluate(() => [...new Set(window.__missing)]);
  if (missing.length) console.log('missing cues:', missing.join(' '));
  const untr = await page.evaluate(() => [...new Set(window.__untranslated)]);
  if (untr.length) console.log('untranslated:', JSON.stringify(untr));
  await browser.close();
  process.exit(0);
}

const out = args.out || path.join(here, '..', 'videos', `kids-${lang}.mp4`);
const frames = Math.ceil(total * fps);
const ff = spawn('ffmpeg', ['-v', 'error', '-y',
  '-f', 'image2pipe', '-framerate', String(fps), '-c:v', 'mjpeg', '-i', '-',
  ...(args.audio ? ['-i', args.audio] : []),
  '-c:v', 'libx264', '-preset', 'medium', '-crf', '20', '-pix_fmt', 'yuv420p', '-r', String(fps),
  ...(args.audio ? ['-c:a', 'aac', '-b:a', '160k', '-ar', '44100', '-af', 'loudnorm=I=-18:TP=-1.5:LRA=11', '-shortest'] : []),
  '-movflags', '+faststart', out], { stdio: ['pipe', 'inherit', 'inherit'] });

const t0 = Date.now();
for (let f = 0; f < frames; f++) {
  await page.evaluate(t => window.render(t), f / fps);
  const buf = await stage.screenshot({ type: 'jpeg', quality: 92 });
  if (!ff.stdin.write(buf)) await new Promise(r => ff.stdin.once('drain', r));
  if (f % 300 === 0) console.log(`frame ${f}/${frames}  ${((Date.now() - t0) / 1000).toFixed(0)} s`);
}
ff.stdin.end();
await new Promise((res, rej) => ff.on('close', c => (c ? rej(new Error('ffmpeg ' + c)) : res())));
const missing = await page.evaluate(() => [...new Set(window.__missing)]);
if (missing.length) console.log('missing cues:', missing.join(' '));
await browser.close();
console.log('wrote', out);
