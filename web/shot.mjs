import { mkdir } from 'node:fs/promises';
import { resolve } from 'node:path';
import { playwright, serve, go, chooseData, projectRoot, assertCleanPage, assertSceneChrome } from './test-support.mjs';

const baseArg = process.argv.slice(2).find((arg) => /^https?:\/\//.test(arg));
const round = process.env.ROUND || '2';
if (!/^\d+$/.test(round)) throw new Error('ROUND는 숫자로 지정하세요.');
const output = resolve(projectRoot, '_codex/shots', `demo-${round}`);
await mkdir(output, { recursive: true });
const local = baseArg ? null : await serve();
const base = baseArg || local.url;
let browser;
let count = 0;
try {
  browser = await playwright().chromium.launch({ headless: true });
  const { region } = await chooseData();
  const routes = [
  ...Array.from({ length: 6 }, (_, i) => [`scene-${i + 1}`, `#scene-${i + 1}`]),
  ['home', '#/'], ['region', `#/r/${region.slug}`], ['about', '#/about']
];
  for (const viewport of [{ width: 390, height: 844 }, { width: 1280, height: 800 }]) {
    const context = await browser.newContext({ viewport, deviceScaleFactor: 1, reducedMotion: 'reduce', locale: 'ko-KR' });
    const page = await context.newPage();
    for (const [name, hash] of routes) {
      await go(page, base, hash);
      await assertCleanPage(page);
      await assertSceneChrome(page);
      await page.screenshot({ path: resolve(output, `${name}-${viewport.width}x${viewport.height}.png`), fullPage: false });
      count += 1;
      await page.evaluate(() => window.scrollTo({ top: 0, behavior: 'instant' }));
      await page.screenshot({ path: resolve(output, `${name}-${viewport.width}x${viewport.height}-full.png`), fullPage: true });
      count += 1;
      console.log(`촬영: ${name}, ${viewport.width}×${viewport.height}`);
    }
    await context.close();
  }
  console.log(`촬영 완료: ${count}장, ${output}`);
} finally {
  try { await browser?.close(); } finally { await local?.close(); }
}
