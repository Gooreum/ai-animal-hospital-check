import assert from 'node:assert/strict';
import { pathToFileURL } from 'node:url';
import { resolve } from 'node:path';
import { readFile } from 'node:fs/promises';
import { playwright, serve, go, ready, chooseData, assertCleanPage, assertSceneChrome, webRoot, readData } from './test-support.mjs';
import { sceneCases } from './test-scene-cases.mjs';

const baseArg = process.argv.slice(2).find((arg) => /^https?:\/\//.test(arg));
const local = baseArg ? null : await serve();
const base = baseArg || local.url;
const origin = new URL(base).origin;
let browser, context, page;
let region, active, hospital, index;
const runtimeErrors = [];
const consoleErrors = [];
const externalRequests = [];
const bundleRequests = [];
const watch = (target, includeConsole = true) => {
  target.on('pageerror', (error) => runtimeErrors.push(error.message));
  if (includeConsole) target.on('console', (message) => { if (message.type() === 'error') consoleErrors.push(message.text()); });
  target.on('request', (request) => {
    if (request.url().endsWith('/data-bundle.js')) bundleRequests.push(request.url());
    if (/^https?:/.test(request.url()) && new URL(request.url()).origin !== origin) externalRequests.push(request.url());
  });
};
let passed = 0;
async function test(name, run) {
  await run();
  passed += 1;
  console.log(`통과 ${passed}: ${name}`);
}
async function checkResult(target = page) {
  await target.waitForSelector('#check-result');
  await target.waitForFunction(() => document.querySelector('#check-result')?.textContent.trim().length > 0);
}
try {
  ({ region, active, hospital, index } = await chooseData());
  browser = await playwright().chromium.launch({ headless: true });
  context = await browser.newContext({ viewport: { width: 390, height: 844 }, reducedMotion: 'reduce', locale: 'ko-KR' });
  page = await context.newPage();
  watch(page);
  await test('첫 화면의 확인 필요 지역 네 곳', async () => {
    await go(page, base, '#/');
    const expected = index.regions.filter(row => row.check > 0 && !row.unavailable).sort((a, b) => b.check - a.check).slice(0, 4);
    assert.deepEqual(await page.locator('#region-results [data-region]').evaluateAll(items => items.map(item => item.dataset.region)), expected.map(row => row.slug));
    for (const row of expected) assert.ok((await page.locator(`[data-region="${row.slug}"]`).innerText()).includes(`꼭 확인 ${row.check.toLocaleString('ko-KR')}곳`));
  });
  await test('첫 화면에서 지역 선택', async () => {
    await go(page, base, '#/');
    assert.equal(await page.locator('html').getAttribute('lang'), 'ko');
    await page.locator('#location-search').fill(region.name);
    await page.locator(`[data-region="${region.slug}"]`).first().click();
    await ready(page);
    assert.ok(page.url().includes(`#/r/${region.slug}`));
    assert.ok((await page.locator('#main').innerText()).includes(region.name));
    assert.ok(await page.locator('[data-hospital]').count() > 0);
    await assertCleanPage(page);
  });
  await test('판정별 병원 거르기와 검색', async () => {
    await page.locator('[data-filter="check"]').click();
    await ready(page);
    assert.equal(await page.locator('[data-filter="check"]').getAttribute('aria-pressed'), 'true');
    assert.equal(await page.locator('[data-filter="all"]').getAttribute('aria-pressed'), 'false');
    const ids = await page.locator('[data-hospital]').evaluateAll((items) => items.map((item) => item.dataset.hospital));
    assert.deepEqual(ids.sort(), region.hospitals.filter((row) => row.verdict === 'check').map((row) => row.id).sort());
    await page.locator('[data-filter="all"]').click();
    await page.locator('#hospital-search').fill(hospital.name);
    assert.ok((await page.locator('[data-hospital]').count()) >= 1);
    await page.locator(`[data-hospital="${hospital.id}"]`).first().click();
    await ready(page);
  });
  await test('상세의 병원 정보와 두 출처', async () => {
    const body = await page.locator('body').innerText();
    assert.ok(body.includes(hospital.name));
    assert.ok(body.includes('출처: GenRank.com'));
    assert.ok(body.includes('출처: 행정안전부 지방행정 인허가 데이터(동물병원)'));
    assert.ok(body.includes('AI가 한 말') || body.includes('AI 가 한 말'));
    assert.ok(body.includes('정부 인허가 기록'));
    assert.ok(body.includes('이 서비스가'));
    if (hospital.ledger?.phone) assert.ok(body.includes(hospital.ledger.phone));
    await assertCleanPage(page);
  });
  await test('뒤로가기와 새로고침', async () => {
    await page.goBack();
    await ready(page);
    assert.ok(page.url().endsWith(`#/r/${region.slug}`));
    await page.reload({ waitUntil: 'domcontentloaded' });
    await ready(page);
    assert.ok((await page.locator('#main').innerText()).includes(region.name));
  });
  await test('병원 이름과 번호 직접 확인', async () => {
    assert.ok(active, '대조할 영업 기록이 필요해요.');
    await go(page, base, `#/r/${region.slug}/check`);
    await page.locator('#check-form [name="name"]').fill(active.name);
    if (active.phone) await page.locator('#check-form [name="phone"]').fill(active.phone);
    await page.locator('#check-form [name="address"]').fill(active.address);
    await page.locator('#check-form button[type="submit"]').click();
    await checkResult();
    const text = await page.locator('#check-result').innerText();
    assert.ok(text.includes(active.name));
    assert.ok(text.includes(active.address));
    if (active.phone) assert.ok(text.includes(active.phone));
    const stored = await page.evaluate(() => Object.values(localStorage).join('\n'));
    assert.ok(!stored.includes(active.name));
    assert.ok(!active.phone || !stored.includes(active.phone));
    await assertCleanPage(page);
  });
  await test('없는 병원 이름 안내', async () => {
    await page.locator('#check-form [name="name"]').fill('이름확인시험전용없는병원');
    await page.locator('#check-form button[type="submit"]').click();
    await checkResult();
    await page.waitForFunction(() => /찾지 못|찾을 수 없/.test(document.querySelector('#check-result')?.textContent || ''));
    await assertCleanPage(page);
  });
  await test('다른 AI 번호와 폐업 기록에는 전화 버튼 없음', async () => {
    // 두 사례가 한 지역에 함께 나오지 않는 주도 있어서 지역 전체에서 찾고, 그 주에 없는 사례는 건너뛴다.
    const findCase = async (code) => {
      for (const entry of index.regions.filter(row => !row.unavailable)) {
        const data = entry.slug === region.slug ? region : await readData(`regions/${entry.slug}.json`);
        const row = data.hospitals.find(item => item.signals.some(signal => signal.code === code));
        if (row) return { slug: data.slug, row };
      }
      return null;
    };
    const different = await findCase('phone_differs');
    if (different) {
      await go(page, base, `#/r/${different.slug}/h/${different.row.id}`);
      assert.equal(await page.locator('.ai-phones a[href^="tel:"]').count(), 0);
      assert.ok((await page.locator('.ai-phones').innerText()).includes('정부 기록과 다른 번호예요'));
    }
    const closed = await findCase('closed');
    if (closed) {
      await go(page, base, `#/r/${closed.slug}/h/${closed.row.id}`);
      assert.equal(await page.locator('.comparison .record a[href^="tel:"]').count(), 0);
      if (closed.row.ledger?.phone) assert.ok((await page.locator('.comparison .record').innerText()).includes('폐업 기록의 번호예요'));
      if (closed.row.successor?.phone) assert.ok(await page.locator('a[href^="tel:"]').count() > 0);
    }
    const ledger = await readData(`ledger/${region.slug}.json`);
    const closedRow = ledger.find(row => /폐업/.test(row.status) && row.phone && ledger.filter(other => other.name === row.name).length === 1);
    assert.ok(closedRow);
    await go(page, base, `#/r/${region.slug}/check`);
    await page.locator('#check-name').fill(closedRow.name);
    await page.locator('#check-form button[type="submit"]').click();
    await checkResult();
    assert.equal(await page.locator('#check-result a[href^="tel:"]').count(), 0);
    assert.ok((await page.locator('#check-result').innerText()).includes('폐업 기록의 번호예요'));
  });
  const recordRows = await readData(`ledger/${region.slug}.json`);
  const contactRecord = recordRows.find(row => row.phone && !row.closed_on && ['영업/정상', '영업', '정상', '영업중'].includes(row.status.replaceAll(' ', '')));
  assert.ok(contactRecord, '전화번호가 있는 영업 기록이 필요해요.');
  const recordCases = [
    { name: '같은 영업 기록은 구역과 전화 버튼 하나', address: true, successor: true, count: 1 },
    { name: '전화번호만 다른 기록은 한 번 표시', address: true, successor: true, key: 'phone', count: 1 },
    ...['name', 'address', 'licensed_on'].map(key => ({ name: `${key}만 다른 영업 기록은 두 번 표시`, address: true, successor: true, key, count: 2 })),
    { name: '주소로 찾은 기록만 있으면 한 번 표시', address: true, successor: false, count: 1 },
    { name: '후속 영업 기록만 있으면 한 번 표시', address: false, successor: true, count: 1 },
  ];
  for (const fixture of recordCases) await test(fixture.name, async () => {
    const data = structuredClone(region), row = data.hospitals.find(item => item.id === hospital.id);
    row.ledger = null;
    row.address_record = fixture.address ? structuredClone(contactRecord) : null;
    row.successor = fixture.successor ? structuredClone(contactRecord) : null;
    if (fixture.key) {
      const different = recordRows.find(record => record[fixture.key] && record[fixture.key] !== contactRecord[fixture.key]);
      assert.ok(different, `${fixture.key} 값이 다른 기록이 필요해요.`);
      row.successor[fixture.key] = different[fixture.key];
    }
    const fixturePage = await context.newPage();
    watch(fixturePage);
    try {
      await fixturePage.route(`**/data/regions/${data.slug}.json`, route => route.fulfill({ json: data }));
      await go(fixturePage, base, `#/r/${data.slug}/h/${row.id}`);
      assert.equal(await fixturePage.getByRole('heading', { name: '같은 주소에서 영업 중인 병원', exact: true }).count(), fixture.count);
      assert.equal(await fixturePage.locator('main a[href^="tel:"]').count(), fixture.count);
      await assertCleanPage(fixturePage);
    } finally {
      await fixturePage.close();
    }
  });
  await test('생략한 구절에는 이름 언급 안내 표시', async () => {
    const data = structuredClone(region), row = data.hospitals.find(item => item.id === hospital.id);
    assert.ok(row.mentions.length);
    row.mentions = [{ ...row.mentions[0], snippet: null }];
    const fixturePage = await context.newPage();
    watch(fixturePage);
    try {
      await fixturePage.route(`**/data/regions/${data.slug}.json`, route => route.fulfill({ json: data }));
      await go(fixturePage, base, `#/r/${data.slug}/h/${row.id}`);
      assert.equal(await fixturePage.locator('.quote').innerText(), '답변 문장은 싣지 않고, 이름을 언급한 사실만 보여 드려요.');
      await assertCleanPage(fixturePage);
    } finally {
      await fixturePage.close();
    }
  });
  await test('근거 글 중복 합치기와 더 보기', async () => {
    const cited = region.hospitals.find(row => new Set(row.citations?.map(c => c.url)).size > 5);
    assert.ok(cited);
    await go(page, base, `#/r/${region.slug}/h/${cited.id}`);
    const urls = await page.locator('.citation').evaluateAll(items => items.map(item => item.href));
    assert.equal(urls.length, new Set(urls).size);
    assert.equal(await page.locator('.citation:visible').count(), 5);
    assert.equal(await page.locator('.more-citations').getAttribute('open'), null);
    assert.doesNotMatch(await page.locator('.citations').innerText(), /새 창/);
    for (const link of await page.locator('.citation').all()) assert.match(await link.getAttribute('aria-label'), /새 창/);
    await page.locator('.more-citations summary').click();
    assert.equal(await page.locator('.citation:visible').count(), urls.length);
  });
  await test('이번 주 측정 AI와 이전 AI 기록 구분', async () => {
    const withHistory = region.hospitals.find(row => row.weeks?.by_model?.some(item => !region.models.some(model => model.id === item.model)));
    assert.ok(withHistory);
    await go(page, base, `#/r/${region.slug}/h/${withHistory.id}`);
    const ids = new Set(region.models.map(model => model.id));
    const current = withHistory.weeks.by_model.filter(row => ids.has(row.model));
    const previous = withHistory.weeks.by_model.filter(row => !ids.has(row.model));
    assert.equal(await page.locator('.history > table tbody tr').count(), current.length);
    assert.equal(await page.locator('.previous-models').getAttribute('open'), null);
    assert.equal(await page.locator('.previous-models tbody tr:visible').count(), 0);
    await page.locator('.previous-models summary').click();
    assert.equal(await page.locator('.previous-models tbody tr:visible').count(), previous.length);
  });
  await test('화면 이동 초점과 건너뛰기 링크', async () => {
    await go(page, base, '#/about');
    assert.equal(await page.evaluate(() => document.activeElement?.tagName), 'H1');
    await page.locator('.brand').click();
    await ready(page);
    assert.equal(await page.evaluate(() => document.activeElement?.tagName), 'H1');
    await assertCleanPage(page);
    await page.locator('.skip-link').focus();
    await page.keyboard.press('Enter');
    assert.equal(await page.evaluate(() => document.activeElement?.id), 'main');
    assert.ok(page.url().endsWith('#/'));
    await page.locator('.appbar .icon-button').click();
    await ready(page);
    await assertCleanPage(page);
  });
  await test('정부 기록 CSV 내용과 입력값 제외', async () => {
    await go(page, base, `#/r/${region.slug}/check`);
    await page.locator('#check-name').fill(active.name);
    await page.locator('#check-phone').fill('010-0000-0000');
    await page.locator('#check-form button[type="submit"]').click();
    await checkResult();
    const pending = page.waitForEvent('download');
    await page.locator('[data-action="export-record"]').click();
    const download = await pending;
    const csv = await readFile(await download.path(), 'utf8');
    assert.ok(csv.includes(active.name));
    assert.ok(csv.includes('항목'));
    assert.ok(!csv.includes('010-0000-0000'));
    assert.doesNotMatch(csv, /\b(?:undefined|NaN|null)\b|\[object\s|\{"/);
    assert.match(await page.locator('.record-export').innerText(), /CSV/);
  });
  await test('없는 지역과 병원 주소 안내', async () => {
    for (const hash of ['#/r/not-a-region', `#/r/${region.slug}/h/not-a-hospital`]) {
      await go(page, base, hash);
      const text = await page.locator('#main').innerText();
      assert.match(text, /없|못|찾/);
      await assertCleanPage(page);
    }
  });
  await test('측정하지 않는 지역 검색', async () => {
    await go(page, base, '#/');
    await page.locator('#location-search').fill('존재하지않는동네');
    await page.waitForFunction(() => document.querySelector('#main')?.textContent.includes('아직 확인할 수 없어요'));
    await assertCleanPage(page);
  });
  await test('자료 불러오기 실패와 다시 시도', async () => {
    const errorPage = await context.newPage();
    watch(errorPage, false);
    await errorPage.route('**/data/index.json', (route) => route.abort());
    await go(errorPage, base, '#/');
    const retry = errorPage.locator('[data-action="retry"]');
    await retry.waitFor();
    assert.match(await errorPage.locator('#main').innerText(), /자료|불러|연결/);
    await errorPage.unroute('**/data/index.json');
    await retry.click();
    await errorPage.locator('#location-search').waitFor();
    await ready(errorPage);
    await assertCleanPage(errorPage);
    await errorPage.close();
  });
  await test('지난 자료와 답 없는 AI 안내', async () => {
    const stalePage = await context.newPage();
    watch(stalePage);
    const stale = structuredClone(region);
    stale.stale = true;
    stale.models[0].status = 'unavailable';
    await stalePage.route(`**/data/regions/${region.slug}.json`, (route) => route.fulfill({ json: stale }));
    await go(stalePage, base, `#/r/${region.slug}`);
    const text = await stalePage.locator('body').innerText();
    assert.match(text, /지난 주|지난주/);
    assert.ok(text.includes('이번 주 답 없음'));
    await assertCleanPage(stalePage);
    await stalePage.close();
  });
  await test('6개 장면과 설명 화면의 두 화면 크기', async () => {
    for (const viewport of [{ width: 390, height: 844 }, { width: 1280, height: 800 }]) {
      await page.setViewportSize(viewport);
      for (const hash of ['#/', ...Array.from({ length: 6 }, (_, n) => `#scene-${n + 1}`), '#/about']) {
        await go(page, base, hash);
        await assertCleanPage(page);
        await assertSceneChrome(page);
        const text = await page.locator('body').innerText();
        assert.ok(text.includes('출처: GenRank.com'));
        assert.ok(text.includes('출처: 행정안전부 지방행정 인허가 데이터(동물병원)'));
      }
    }
  });
  for (const fixture of sceneCases(region, active)) await test(fixture.name, async () => {
    const fixturePage = await context.newPage();
    watch(fixturePage);
    const data = fixture.region;
    await fixturePage.route('**/data/index.json', route => route.fulfill({ json: {
      ...index, regions: [{ ...index.regions.find(row => row.slug === data.slug), check: fixture.check ?? 1, hospitals: data.hospitals.length }]
    } }));
    await fixturePage.route(`**/data/regions/${data.slug}.json`, route => route.fulfill({ json: data }));
    await fixturePage.route(`**/data/ledger/${data.slug}.json`, route => route.fulfill({ json: fixture.ledger || [active] }));
    await go(fixturePage, base, `#scene-${fixture.scene}`);
    await fixturePage.evaluate(() => {
      for (const details of document.querySelectorAll('main details')) details.open = true;
    });
    const text = await fixturePage.locator('#scene-panel').innerText();
    for (const phrase of fixture.include) assert.ok(text.includes(phrase), fixture.name + ': ' + phrase);
    for (const phrase of fixture.exclude || []) assert.ok(!text.includes(phrase), fixture.name + ': ' + phrase);
    for (const phrase of fixture.mainIncludes || []) assert.ok((await fixturePage.locator('main').innerText()).includes(phrase));
    if (fixture.heading) assert.equal(await fixturePage.locator('main h1').innerText(), fixture.heading);
    for (const value of fixture.underlines || []) {
      assert.ok((await fixturePage.locator('.quote .diff').allTextContents()).includes(value));
      assert.ok((await fixturePage.locator('.data-list .diff').allTextContents()).includes(value));
    }
    for (const value of fixture.quoteUnderlines || []) assert.ok((await fixturePage.locator('.quote .diff').allTextContents()).includes(value));
    if (fixture.omitted) assert.ok((await fixturePage.locator('.quote').allTextContents()).some(text => text.includes('답변 문장은 싣지 않고')));
    await assertCleanPage(fixturePage);
    await fixturePage.close();
  });
  await test('일반 화면의 장면 안내 숨김', async () => {
    await go(page, base, '#/');
    const text = await page.locator('body').innerText();
    assert.doesNotMatch(text, /장면\s*\d\s*\/|둘러보기\s*\d\s*\//);
  });
  await test('넓은 화면의 확인표 두 열', async () => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await go(page, base, `#/r/${region.slug}`);
    const boxes = await page.locator('[data-hospital]').evaluateAll(items => items.slice(0, 2).map(item => ({ x: item.getBoundingClientRect().x, y: item.getBoundingClientRect().y })));
    assert.equal(boxes[0].y, boxes[1].y);
    assert.ok(boxes[1].x > boxes[0].x);
    await assertCleanPage(page);
  });
  await test('웹에서 자료 묶음 요청 없음', async () => assert.deepEqual(bundleRequests, []));
  if (!baseArg) await test('파일로 열면 웹 서버 실행 안내', async () => {
    const filePage = await context.newPage();
    await filePage.route('**/data-bundle.js', route => route.abort());
    await filePage.goto(pathToFileURL(resolve(webRoot, 'index.html')).href);
    await ready(filePage);
    assert.ok((await filePage.locator('#main').innerText()).includes('이 화면은 웹 서버로 열어야 해요'));
    assert.ok((await filePage.locator('code').innerText()).includes('python3 -m http.server'));
    await assertCleanPage(filePage);
    await filePage.close();
  });
  await test('외부 요청과 브라우저 오류', async () => {
    assert.deepEqual(externalRequests, []);
    assert.deepEqual(runtimeErrors, []);
    assert.deepEqual(consoleErrors, []);
  });
  console.log(`웹 시험 통과: ${passed}개, ${index.totals.regions}개 지역 자료 사용`);
} finally {
  try {
    await context?.close();
  } finally {
    try { await browser?.close(); } finally { await local?.close(); }
  }
}
