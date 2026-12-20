import { createServer } from 'node:http';
import { readFile, stat } from 'node:fs/promises';
import { dirname, resolve, extname, sep } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createRequire } from 'node:module';

export const webRoot = dirname(fileURLToPath(import.meta.url));
export const projectRoot = resolve(webRoot, '../..');
export const readData = async (path) => JSON.parse(await readFile(resolve(webRoot, 'data', path), 'utf8'));

export function playwright() {
  if (!process.env.PW_ROOT) throw new Error('PW_ROOT에 Playwright가 설치된 폴더를 지정하세요.');
  return createRequire(resolve(process.env.PW_ROOT) + '/')('playwright');
}

export async function serve() {
  const types = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8', '.json': 'application/json; charset=utf-8', '.woff2': 'font/woff2', '.svg': 'image/svg+xml', '.png': 'image/png', '.txt': 'text/plain; charset=utf-8' };
  const server = createServer(async (request, response) => {
    try {
      const pathname = decodeURIComponent(new URL(request.url, 'http://localhost').pathname);
      const target = resolve(webRoot, '.' + pathname + (pathname.endsWith('/') ? 'index.html' : ''));
      if (target !== webRoot && !target.startsWith(webRoot + sep)) {
        response.writeHead(403).end();
        return;
      }
      if (!(await stat(target)).isFile()) throw new Error('파일 없음');
      const data = await readFile(target);
      response.writeHead(200, { 'Content-Type': types[extname(target)] || 'application/octet-stream', 'Cache-Control': 'no-store' });
      response.end(data);
    } catch {
      response.writeHead(404, { 'Content-Type': 'text/plain; charset=utf-8' }).end('파일을 찾지 못했어요.');
    }
  });
  await new Promise((resolveListen, reject) => {
    server.once('error', reject);
    server.listen(0, '127.0.0.1', resolveListen);
  });
  return {
    url: `http://127.0.0.1:${server.address().port}/`,
    close: () => new Promise((resolveClose) => { server.close(resolveClose); server.closeAllConnections?.(); })
  };
}

export async function ready(page) {
  await page.waitForTimeout(60);
  await page.waitForSelector('body[data-ready="true"]', { timeout: 15000 });
  await page.evaluate(() => document.fonts.ready);
}

export async function go(page, base, hash) {
  const url = new URL(base);
  url.hash = hash;
  await page.goto(url.href, { waitUntil: 'domcontentloaded' });
  await ready(page);
}

export async function chooseData() {
  const index = await readData('index.json');
  let selected;
  for (const region of index.regions.filter((row) => row.check > 0 && !row.unavailable)) {
    const data = await readData(`regions/${region.slug}.json`);
    if (data.hospitals.some((hospital) => hospital.signals.some((signal) => signal.code === 'phone_differs'))) {
      selected = data;
      if (data.hospitals.some((hospital) => hospital.signals.some((signal) => signal.code === 'closed'))) break;
    }
  }
  if (!selected) selected = await readData(`regions/${index.regions.find((row) => !row.unavailable).slug}.json`);
  const ledger = await readData(`ledger/${selected.slug}.json`);
  const active = ledger.find((row) => ['영업/정상', '영업', '정상', '영업중'].includes(row.status.replaceAll(' ', '')) && ledger.filter((other) => other.name === row.name).length === 1);
  return { index, region: selected, ledger, active, hospital: selected.hospitals.find((row) => row.verdict === 'check') || selected.hospitals[0] };
}

export async function assertCleanPage(page) {
  const text = await page.locator('body').innerText();
  if (/\b(?:undefined|NaN|null)\b|\[object\s|\{"/.test(text)) throw new Error('화면에 정리되지 않은 데이터가 있어요.');
  const overflow = await page.evaluate(() => ({ width: innerWidth, page: document.documentElement.scrollWidth, body: document.body.scrollWidth }));
  if (Math.max(overflow.page, overflow.body) > overflow.width + 1) throw new Error(`가로 넘침: 화면 ${overflow.width}px, 문서 ${Math.max(overflow.page, overflow.body)}px`);
  const skipVisible = await page.locator('.skip-link').evaluate(node => {
    const rect = node.getBoundingClientRect();
    return rect.bottom > 0 && rect.top < innerHeight && rect.right > 0 && rect.left < innerWidth;
  });
  if (skipVisible) throw new Error('화면 이동 후 건너뛰기 링크가 본문 위에 보여요.');
}

export async function assertSceneChrome(page) {
  if (!(await page.locator('body').getAttribute('class') || '').includes('scene-mode')) return;
  const overlap = await page.evaluate(() => {
    const bar = document.querySelector('#scene-bar').getBoundingClientRect();
    const target = location.hash === '#scene-5' ? document.querySelector('#check-result') : document.querySelector('main h1');
    if (!target) return false;
    const content = target.getBoundingClientRect();
    return content.top < bar.bottom && content.bottom > bar.top;
  });
  if (overlap) throw new Error('장면 안내 띠가 본문을 가려요.');
}
