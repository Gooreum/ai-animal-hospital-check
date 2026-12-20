'use strict';
(() => {
  const $ = selector => document.querySelector(selector);
  const main = $('#main');
  const verdicts = {
    check: ['가기 전에 꼭 확인하세요', '기록과 다른 점이 둘 이상 있어요', '꼭 확인'],
    hold: ['기록만으로는 알 수 없어요', '다른 점이 있지만 판정하기엔 근거가 모자라요', '판정 미룸'],
    unknown: ['기록에서 찾지 못했어요', '이름 표기가 달라서일 수 있어요', '못 찾음'],
    match: ['기록과 맞아요', '정부 인허가 기록에 영업 중으로 나와요', '기록과 맞음']
  };
  const paths = {
    check: '<path d="m5 12 4 4L19 6"/>',
    info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v6m0-10h.01"/>',
    alert: '<path d="m12 3 10 18H2Z"/><path d="M12 9v5m0 3h.01"/>',
    search: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',
    pin: '<path d="M19 10c0 5-7 11-7 11S5 15 5 10a7 7 0 1 1 14 0Z"/><circle cx="12" cy="10" r="2.5"/>',
    chevron: '<path d="m9 5 7 7-7 7"/>',
    back: '<path d="m14 5-7 7 7 7"/>',
    phone: '<path d="m5 3 4 1 1 5-3 2a15 15 0 0 0 6 6l2-3 5 1 1 4c-9 5-23-9-16-16Z"/>',
    document: '<path d="M6 3h9l4 4v14H6Z"/><path d="M14 3v5h5M9 12h7m-7 4h5"/>',
    home: '<path d="m3 11 9-8 9 8M5 10v11h14V10M10 21v-7h4v7"/>',
    external: '<path d="M14 3h7v7m0-7L10 14M10 3H3v18h18v-7"/>',
    clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    chat: '<path d="M21 4H3v14h4l3 4v-4h11Z"/><path d="M7 9h10m-10 4h7"/>',
    download: '<path d="M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5"/>'
  };
  const icon = (name, cls = '') => '<svg class="' + cls + '" viewBox="0 0 24 24" aria-hidden="true">' + (paths[name] || paths.info) + '</svg>';
  const esc = value => String(value ?? '').replace(/[&<>"']/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[char]));
  const count = value => Number.isFinite(Number(value)) ? Number(value).toLocaleString('ko-KR') : '미집계';
  const date = value => /^\d{4}-\d{2}-\d{2}$/.test(value || '') ? value.replace(/^(\d{4})-0?(\d+)-0?(\d+)$/, '$1년 $2월 $3일') : '날짜 미기재';
  const cleanText = value => String(value || '').replace(/<!--.*?-->/g, '').replace(/\*\*/g, '').trim();
  function phone(value) {
    if (!value) return '전화번호 미기재';
    const digits = String(value).replace(/\D/g, '');
    if (/^1[568]\d{6}$/.test(digits)) return digits.slice(0, 4) + '-' + digits.slice(4);
    const prefix = digits.startsWith('0507') ? 4 : digits.startsWith('02') ? 2 : 3;
    if (/^0\d{8,11}$/.test(digits)) return [digits.slice(0, prefix), digits.slice(prefix, -4), digits.slice(-4)].join('-');
    return String(value);
  }
  const tel = value => String(value || '').replace(/[^\d+]/g, '');
  const safeURL = value => { try { const u = new URL(value); return /^https?:$/.test(u.protocol) ? u.href : ''; } catch { return ''; } };
  const hospitalURL = (region, h) => '#/r/' + encodeURIComponent(region.slug) + '/h/' + encodeURIComponent(h.id);
  const regionURL = region => '#/r/' + encodeURIComponent(region.slug);
  const modelNames = new Map([
    ['serpapi/google-ai-overview', '구글 AI 개요'], ['serpapi/naver-ai-mode', '네이버 AI탭'],
    ['serpapi/naver-ai-overview', '네이버 AI 브리핑'], ['serpapi/google-ai-mode', '구글 AI 모드'],
    ['serpapi/bing-copilot', 'Bing Copilot']
  ]);
  // 신호 문장에 들어 있는 AI의 영문 이름을 화면 표기와 같게 바꾼다.
  function signalText(signal, region) {
    let text = String(signal?.text || '');
    for (const model of region?.models || []) {
      const shown = modelNames.get(model.id);
      if (shown && model.name) text = text.split(model.name).join(shown);
    }
    return text;
  }
  function modelName(id, region) { return modelNames.get(id) || region.models.find(model => model.id === id)?.name || '이전 측정 AI'; }
  const state = { index: null, region: null, filter: 'all', search: '', expanded: false, scene: 0, direct: null, candidates: [], lastRoute: '', token: 0 };
  const cache = new Map();
  let offlinePromise, toastTimer;
  function recent() { try { return localStorage.getItem('last-region') || ''; } catch { return ''; } }
  function remember(slug) { try { localStorage.setItem('last-region', slug); } catch { /* 저장이 제한된 브라우저에서는 현재 화면만 유지한다. */ } }
  function offlineData() {
    if (!offlinePromise) offlinePromise = new Promise((resolve, reject) => {
      const script = document.createElement('script');
      script.src = 'data-bundle.js'; script.onload = () => resolve(window.OFFLINE_DATA); script.onerror = reject;
      document.head.append(script);
    });
    return offlinePromise;
  }
  async function load(path) {
    if (cache.has(path)) return cache.get(path);
    let result;
    if (location.protocol === 'file:') {
      const data = await offlineData(); result = data?.[path];
      if (!result) throw new Error('자료 없음');
    } else {
      const abort = new AbortController();
      const timer = setTimeout(() => abort.abort(), 8000);
      try {
        const response = await fetch('data/' + path, { signal: abort.signal, cache: 'no-cache' });
        if (!response.ok) throw new Error('자료 응답 없음');
        result = await response.json();
      } finally { clearTimeout(timer); }
    }
    cache.set(path, result);
    return result;
  }
  function badge(code, long = false) {
    const info = verdicts[code] || verdicts.unknown;
    return '<span class="badge ' + esc(code) + '">' + icon(code === 'match' ? 'check' : code === 'check' ? 'alert' : 'info') + esc(info[long ? 0 : 2]) + '</span>';
  }
  function explanation() { return '<p class="caption">판정은 이 서비스가 두 자료를 맞대어 계산한 값입니다.</p>'; }
  function empty(title, body, action = '') {
    return '<div class="empty">' + icon('search') + '<h2>' + esc(title) + '</h2><p>' + esc(body) + '</p>' + action + '</div>';
  }
  function back(region) { return '<a class="back" href="' + (region ? regionURL(region) : '#/') + '">' + icon('back') + (region ? esc(region.name) + ' 확인표' : '동네 고르기') + '</a>'; }
  const motion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth';
  function toast(message) {
    $('#toast').textContent = message; $('#toast').classList.add('visible');
    clearTimeout(toastTimer); toastTimer = setTimeout(() => $('#toast').classList.remove('visible'), 3200);
  }
  function sources(region = null) {
    const index = state.index;
    $('#sources').innerHTML = '<div><p>출처: GenRank.com<br>측정 주: ' + date(region?.week_start || index?.week_start) + ' 시작</p><p>출처: 행정안전부 지방행정 인허가 데이터(동물병원)<br>갱신일: ' + date(region?.ledger_updated || index?.ledger_updated) + '</p><p>병원의 진료 실력이나 친절을 평가하지 않아요.<br>방문 전 진료 여부를 병원에 확인하세요.</p></div>';
  }
  function navigation(region, view) {
    const chosen = region || state.index?.regions.find(r => r.slug === recent());
    $('#bottom-nav').innerHTML =
      '<a href="#/"' + (view === 'home' ? ' aria-current="page"' : '') + '>' + icon('pin') + '동네 고르기</a>' +
      '<a href="' + (chosen ? regionURL(chosen) + '/check' : '#/') + '"' + (view === 'direct' ? ' aria-current="page"' : '') + '>' + icon('search') + '직접 확인</a>' +
      '<a href="#/about"' + (view === 'about' ? ' aria-current="page"' : '') + '>' + icon('document') + '확인 방법</a>';
  }
  function staleNotice(region) {
    return (region.stale ? '<div class="callout warn">' + icon('clock') + '<p>지난 주(' + date(region.week_start) + ') 자료예요. 이번 주 수집이 끝나면 바뀌어요.</p></div>' : '') +
      (region.ledger_stale || state.index?.ledger_stale ? '<div class="callout warn">' + icon('info') + '<p>정부 기록 갱신이 늦어져 ' + date(region.ledger_updated || state.index.ledger_updated) + ' 자료로 확인했어요.</p></div>' : '');
  }
  function regionLink(region, isRecent = false, showCheck = false) {
    return '<a class="region-link' + (isRecent ? ' recent' : '') + '" href="' + regionURL(region) + '" data-region="' + esc(region.slug) + '"><span><small>' + (isRecent ? '최근에 본 동네' : esc(region.parent || '광역 지역')) + '</small><strong>' + esc(region.name) + '</strong>' + (showCheck ? '<small>꼭 확인 ' + count(region.check) + '곳</small>' : '') + '</span>' + icon('chevron') + '</a>';
  }
  function regionResults(query = '', showAll = false) {
    const key = HospitalMatch.compact(query);
    const regions = state.index.regions;
    const results = regions.filter(region => HospitalMatch.compact([region.parent, region.name, ...(region.aliases || [])].join(' ')).includes(key));
    if (!results.length) {
      return '<div class="full">' + empty('이 동네는 아직 확인할 수 없어요', '목록에 있는 가까운 지역을 골라 주세요. 측정하지 않는 동네는 이름과 번호를 직접 확인할 수 없어요.', '<button class="button secondary" data-action="clear-location">다른 동네 찾기</button>') + '</div>';
    }
    if (!key && !showAll) {
      const last = regions.find(region => region.slug === recent());
      const checks = regions.filter(region => region.check > 0 && !region.unavailable).sort((a, b) => b.check - a.check).slice(0, 4);
      return (last ? '<div class="full">' + regionLink(last, true) + '</div>' : '') +
        (checks.length ? '<h3 class="full suggested-title">꼭 확인할 곳이 있는 동네</h3>' + checks.map(region => regionLink(region, false, true)).join('') : '') +
        '<button class="text-button full" data-action="all-regions">전체 ' + count(regions.length) + '개 지역 보기</button>';
    }
    return [...results].sort((a, b) => (b.slug === recent()) - (a.slug === recent())).map(region => regionLink(region, region.slug === recent())).join('');
  }
  async function findCase(predicate, preference = '마포구') {
    const regions = [...state.index.regions].filter(r => !r.unavailable);
    regions.sort((a, b) => Number(b.name === preference) - Number(a.name === preference));
    for (const entry of regions) {
      const region = await load('regions/' + entry.slug + '.json');
      const hospital = region.hospitals.find(predicate);
      if (hospital) return { region, hospital };
    }
    return null;
  }
  function featureHTML(example) {
    if (!example) return '';
    const { region, hospital: h } = example;
    const signal = h.signals.find(s => s.code === 'phone_differs' || s.code === 'address_differs');
    const mention = h.mentions.find(m => m.model === signal?.model) || h.mentions[0];
    return '<section class="section"><div class="section-title"><h2>가기 전에 살펴볼 기록</h2><span class="caption">' + esc(region.name) + '</span></div><a class="feature" href="' + hospitalURL(region, h) + '">' +
      badge(h.verdict, true) + '<h3>' + esc(h.name) + '</h3>' +
      (signal ? '<p class="caption">AI가 안내한 연락처를 정부 기록과 비교해 보세요.</p><div class="mini-compare"><div><small>AI가 적은 번호</small><b class="diff">' + esc(phone(mention?.phone)) + '</b><small>' + esc(mention?.address || '주소 미기재') + '</small></div><div><small>정부 기록의 번호</small><b>' + esc(phone(h.ledger?.phone)) + '</b><small>' + esc(h.ledger?.address || '주소 미기재') + '</small></div></div>' :
        '<p class="caption">' + esc(signalText(h.signals[0], region) || verdicts[h.verdict][1]) + '</p>') +
      '<div class="row between caption"><span>두 자료 나란히 보기</span>' + icon('chevron') + '</div></a></section>';
  }
  async function home() {
    const index = state.index, totals = index.totals;
    main.innerHTML = '<section class="hero"><div class="hero-rule"></div><h1>AI가 알려 준 동물병원,<br>가기 전에 정부 기록과<br>맞춰 보세요.</h1><p class="caption">병원 이름을 찾고, 전화번호와 주소를 확인하세요.</p></section>' +
      '<section class="panel location-panel" aria-labelledby="location-title"><div class="section-title"><h2 id="location-title">어느 동네에서 찾으세요?</h2>' + icon('pin') + '</div><label class="search-label" for="location-search">지역 이름으로 찾아요</label><div class="search">' + icon('search') + '<input id="location-search" type="search" placeholder="시, 구, 동 이름을 입력하세요" autocomplete="off"></div><div id="region-results" class="region-list">' + regionResults() + '</div>' +
      '<button class="direct-link" data-action="direct-help">' + icon('search') + '<span><strong>추천받은 병원 직접 확인</strong><small>먼저 동네를 골라 주세요</small></span>' + icon('chevron') + '</button></section>' +
      '<div id="featured-case"></div><section class="section"><div class="section-title"><h2>이번 주 확인 결과</h2></div><p class="caption">' + date(index.week_start) + ' 시작</p><p class="summary-total"><strong>꼭 확인 ' + count(totals.check) + '건</strong><span class="caption">지역별 병원 항목 ' + count(totals.hospitals) + '건 가운데' + (totals.check_closed ? ' · 폐업 기록 ' + count(totals.check_closed) + '건' : '') + '</span></p><dl class="stats">' +
      ['check', 'hold', 'unknown', 'match'].map(code => '<div><dt>' + verdicts[code][2] + '</dt><dd>' + count(totals[code]) + '</dd></div>').join('') +
      '</dl><p class="caption" style="margin-top:var(--space-3)">꼭 확인할 곳이 있는 동네는 ' + count(index.regions.filter(r => r.check > 0).length) + '곳이에요. 같은 병원이 여러 지역에 포함될 수 있어요.</p>' + explanation() + '</section>' +
      '<section class="section"><details><summary>어떻게 확인하나요?</summary><div><p>GenRank.com이 매주 수집한 AI 답변을 정부 인허가 기록과 맞춰요.</p><p>병원 이름을 찾은 뒤 전화번호와 주소가 같은지 확인해요.</p><p>기록 갱신이 늦을 수 있어요. 지금 진료하는지는 병원에 확인하세요.</p><a class="text-button" href="#/about">확인 방법 자세히 보기</a></div></details></section>';
    sources(); navigation(null, 'home');
    const token = state.token;
    try {
      const closed = h => h.verdict === 'check' && h.signals.some(s => s.code === 'closed');
      const example = await findCase(closed) || await findCase(h => h.verdict === 'check' && h.signals.some(s => ['phone_differs', 'address_differs'].includes(s.code)));
      if (token === state.token && $('#featured-case')) $('#featured-case').innerHTML = featureHTML(example);
    } catch { if ($('#featured-case')) $('#featured-case').innerHTML = ''; }
  }
  function historyLabel(h) {
    const rows = h.weeks?.by_model || [];
    const max = Math.max(0, ...rows.map(row => row.mentions || 0));
    return max ? '지난 4주 동안 한 AI가 많게는 ' + count(max) + '번 언급' : '최근 4주 기록 없음';
  }
  function checkedText(h) {
    const fields = h.checked || [];
    if (fields.includes('phone') && fields.includes('address')) return '이름, 전화번호, 주소를 대조했어요';
    if (fields.includes('phone')) return '이름과 전화번호를 대조했어요';
    if (fields.includes('address')) return '이름과 주소를 대조했어요';
    return '이름만 확인했어요. 연락처는 확인이 필요해요';
  }
  function orderedSignals(h) {
    const weights = { strong: 0, medium: 1, weak: 2, note: 3 };
    return [...(h.signals || [])].sort((a, b) => (weights[a.weight] ?? 1) - (weights[b.weight] ?? 1));
  }
  function hospitalCard(h, region) {
    return '<a class="hospital-card" href="' + hospitalURL(region, h) + '" data-hospital="' + esc(h.id) + '">' +
      '<div class="row between">' + badge(h.verdict, true) + icon('chevron', 'chevron') + '</div><h3>' + esc(h.name) + '</h3><p>' + esc(signalText(orderedSignals(h).find(s => s.weight !== 'note'), state.region) || verdicts[h.verdict]?.[1] || verdicts.unknown[1]) + '</p>' +
      '<div class="caption">AI ' + count(region.models.length) + '곳 중 ' + count(new Set(h.mentions.map(m => m.model)).size) + '곳이 언급</div><div class="caption">' + historyLabel(h) + '</div>' +
      (h.verdict === 'match' ? '<div class="caption">' + checkedText(h) + '</div>' : '') + '</a>';
  }
  function refreshHospitals() {
    const region = state.region;
    const search = HospitalMatch.compact(state.search);
    const filtered = region.hospitals.filter(h => (state.filter === 'all' || h.verdict === state.filter) && HospitalMatch.compact(h.name).includes(search));
    let matched = 0;
    const visible = filtered.filter(h => state.expanded || search || h.verdict !== 'match' || ++matched <= 5);
    $('#hospital-results').innerHTML = visible.length ? visible.map(h => hospitalCard(h, region)).join('') :
      empty('찾는 병원이 없어요', '다른 이름으로 검색하거나 추천받은 병원 이름을 직접 확인해 보세요.', '<a class="button secondary" href="' + regionURL(region) + '/check">직접 확인하기</a>');
    $('#result-count').textContent = count(filtered.length) + '곳';
    $('#load-more').innerHTML = filtered.length > visible.length ? '<button class="button secondary wide" data-action="more-hospitals">기록과 맞는 병원 ' + count(filtered.length - visible.length) + '곳 더 보기</button>' : '';
    document.querySelectorAll('[data-filter]').forEach(button => button.setAttribute('aria-pressed', String(button.dataset.filter === state.filter)));
  }
  function modelSummary(region) {
    return '<section class="section"><div class="section-title"><h2>AI마다 답이 달라요</h2><span class="caption">이번 주</span></div>' + region.models.map(model => {
      const hospitals = region.hospitals.filter(h => h.mentions.some(m => m.model === model.id));
      const checks = hospitals.filter(h => h.verdict === 'check').length;
      const holds = hospitals.filter(h => h.verdict === 'hold').length;
      return '<div class="model-row"><div class="row between"><span class="model-name">' + esc(modelName(model.id, region)) + '</span><span class="caption">' + (model.status === 'ok' ? count(model.named) + '곳 언급' : '이번 주 답 없음') + '</span></div>' +
        (model.status === 'ok' ? '<div class="meter" aria-hidden="true"><span style="--fill:' + Math.min(100, hospitals.length / Math.max(1, region.hospitals.length) * 100) + '%"></span></div><p class="model-caption">꼭 확인 ' + checks + '곳 / 판정 미룸 ' + holds + '곳</p>' : '') + '</div>';
    }).join('') + '</section>';
  }
  function renderRegion(region) {
    state.region = region;
    document.body.classList.add('region-view');
    const total = code => region.hospitals.filter(h => h.verdict === code).length;
    main.innerHTML = back() + '<section class="page-intro"><p class="eyebrow">' + icon('pin') + esc(region.parent || '지역 확인표') + '</p><div class="row between"><h1>' + esc(region.name) + ' 확인표</h1><a class="text-button" href="#/">동네 변경</a></div><p>AI ' + count(region.models.length) + '곳이 이번 주에 언급한<br>동물병원 ' + count(region.hospitals.length) + '곳을 확인했어요.</p><blockquote class="question">' + esc(region.question) + '</blockquote><p class="caption">' + date(region.week_start) + ' 시작</p></section>' + staleNotice(region) +
      (total('check') === 0 ? '<div class="callout">' + icon('check') + '<div><strong>이번 주는 가기 전에 꼭 확인할 곳이 없어요</strong><p>' + count(region.hospitals.length) + '곳을 확인했어요. 판정을 미루거나 찾지 못한 기록도 살펴보세요.</p></div></div>' : '') +
      (region.ledger_missing ? '<div class="callout warn">' + icon('info') + '<p>이 지역의 정부 기록을 준비하지 못했어요. 지금은 이름을 직접 확인할 수 없어요.</p></div>' : '') +
      '<div class="filter-grid" aria-label="판정으로 거르기">' + ['check', 'hold', 'unknown', 'match'].map(code => '<button class="filter" data-filter="' + code + '" aria-pressed="false"><strong>' + count(total(code)) + '</strong><span>' + verdicts[code][2] + '</span></button>').join('') +
      '</div>' + explanation() + '<div class="section"><label class="search-label" for="hospital-search">AI가 알려 준 병원을 찾아보세요</label><div class="search">' + icon('search') + '<input id="hospital-search" type="search" autocomplete="off" placeholder="병원 이름을 입력하세요"></div></div>' +
      '<div class="list-meta"><span id="result-count"></span><button class="text-button" data-filter="all" aria-pressed="true">전체 보기</button></div><div id="hospital-results" class="hospital-list"></div><div id="load-more" class="section"></div>' +
      '<a class="button primary wide section" href="' + regionURL(region) + '/check">' + icon('search') + '내가 추천받은 병원 직접 확인</a>' + modelSummary(region) +
      (state.scene === 6 ? '<section class="section panel"><h2>다른 동네도 찾고 있나요?</h2><p class="caption">목록에 없는 지역의 안내도 확인해 보세요.</p><a class="button secondary wide" href="#/">동네 검색하기</a></section>' : '');
    refreshHospitals(); sources(region); navigation(region, 'region');
  }
  function field(label, value, difference = false, cls = '') {
    return '<div><dt>' + esc(label) + '</dt><dd class="' + (difference ? 'diff ' : '') + cls + '">' + esc(value || '미기재') + '</dd></div>';
  }
  function callButton(value, primary = false, label = '이 번호로 전화') {
    return value && tel(value).length >= 7 ? '<a class="button ' + (primary ? 'primary' : 'secondary') + ' wide" href="tel:' + esc(tel(value)) + '">' + icon('phone') + label + '</a>' : '';
  }
  function recordPhoneAction(record) {
    if (!record.phone) return '';
    const closed = Boolean(record.closed_on) || /폐업/.test(record.status || '');
    return '<div class="phone-action"><small>' + (closed ? '폐업 기록의 번호예요' : '정부 기록에 적힌 번호예요') + '</small>' +
      (!closed && HospitalMatch.active(record) ? callButton(record.phone, true) : '') + '</div>';
  }
  function recordHTML(record, h = {}, title = '정부 인허가 기록') {
    if (!record) return '<section class="compare-panel record"><h2 class="compare-header">' + icon('document') + title + '</h2><div class="compare-body">' + empty('기록에서 찾지 못했어요', '이름 표기가 달라서일 수 있어요.') + '</div></section>';
    const changed = key => (h.signals || []).some(s => s.field === key && (s.code.includes('differs') || s.code === 'dong_elsewhere'));
    return '<section class="compare-panel record"><h2 class="compare-header">' + icon('document') + esc(title) + '</h2><div class="compare-body"><dl class="data-list">' +
      field('기록의 이름', record.name) + field('영업 상태', record.status) +
      field('전화번호', record.phone ? phone(record.phone) : '기록에 전화번호가 없어요', changed('phone'), 'phone-value') +
      field('주소', record.address, changed('address')) + field('인허가일', date(record.licensed_on)) +
      (record.closed_on ? field('폐업일', date(record.closed_on)) : '') + '</dl>' +
      recordPhoneAction(record) +
      '<p class="note">기록이 늦게 고쳐질 수 있어요. 현재 진료 여부는 전화로 확인하세요.</p></div></section>';
  }
  function mentionHTML(m, region, h) {
    const changed = key => h.signals.some(s => s.field === key && (s.model === m.model || s.models?.includes(m.model)) && s.code !== 'others_agree_with_ledger');
    const snippet = cleanText(m.snippet);
    const spans = ['phone', 'address'].flatMap(key => {
      const value = m[key];
      if (!value || !changed(key)) return [];
      const exact = snippet.indexOf(value);
      if (exact >= 0) return [{ start: exact, end: exact + value.length }];
      const escapePattern = text => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
      const pattern = key === 'phone' ? String(value).replace(/\D/g, '').split('').join('[\\s.()\\-]*') :
        String(value).split(/[\s,()]+/).filter(Boolean).map(escapePattern).join('[\\s,()]*');
      if (!pattern) return [];
      const match = new RegExp(pattern).exec(snippet);
      return match ? [{ start: match.index, end: match.index + match[0].length }] : [];
    }).sort((a, b) => a.start - b.start);
    let quote = '', end = 0;
    for (const span of spans) {
      if (span.start < end) continue;
      quote += esc(snippet.slice(end, span.start)) + '<span class="diff">' + esc(snippet.slice(span.start, span.end)) + '</span>';
      end = span.end;
    }
    quote += esc(snippet.slice(end));
    return '<article class="mention"><div class="row between"><h3>' + esc(modelName(m.model, region)) + '</h3><small class="muted">' + (Number.isFinite(m.rank) ? m.rank + '번째 언급' : '') + '</small></div>' +
      '<blockquote class="quote">' + (quote || '답변 문장은 싣지 않고, 이름을 언급한 사실만 보여 드려요.') + '</blockquote><dl class="data-list">' +
      field('AI가 적은 번호', m.phone ? phone(m.phone) : '번호를 적지 않았어요', changed('phone')) +
      field('AI가 적은 주소', m.address || '주소를 적지 않았어요', changed('address')) + '</dl>' +
      '</article>';
  }
  function citationHTML(region, citations) {
    const grouped = new Map();
    for (const citation of citations || []) {
      const url = safeURL(citation.url);
      if (!url) continue;
      if (!grouped.has(url)) grouped.set(url, { ...citation, url, models: new Set() });
      grouped.get(url).models.add(modelName(citation.model, region));
    }
    const links = [...grouped.values()];
    if (!links.length) return '';
    const row = c => {
      const title = cleanText(c.title) || c.domain || '근거 글 열기';
      const models = [...c.models].join(', ');
      return '<a class="citation" href="' + esc(c.url) + '" target="_blank" rel="noopener noreferrer" aria-label="' + esc(title + ', ' + models + ', 새 창') + '"><span><strong>' + esc(title) + '</strong><small>' + esc(c.domain || new URL(c.url).hostname) + '</small><small>' + esc(models) + '</small></span>' + icon('external') + '</a>';
    };
    return '<section class="section citations"><h2>AI가 근거로 든 글</h2><p class="caption">AI가 이 답에서 근거로 든 글이에요. 글 안에 이 병원의 번호나 주소가 있는지는 확인하지 않았어요.</p>' +
      links.slice(0, 5).map(row).join('') + (links.length > 5 ? '<details class="more-citations"><summary>근거 글 ' + count(links.length - 5) + '개 더 보기</summary><div>' + links.slice(5).map(row).join('') + '</div></details>' : '') + '</section>';
  }
  function aiPhonesHTML(region, h) {
    const numbers = new Map();
    for (const m of h.mentions.filter(m => m.phone)) {
      const key = tel(m.phone);
      if (!numbers.has(key)) numbers.set(key, { phone: m.phone, models: new Set() });
      numbers.get(key).models.add(modelName(m.model, region));
    }
    if (!numbers.size) return '';
    return '<section class="section ai-phones"><h3>AI가 적은 번호</h3><div class="stack">' + [...numbers.values()].map(m => {
      const same = tel(m.phone) === tel(h.ledger?.phone);
      const note = !h.ledger?.phone ? '정부 기록의 번호가 없어 비교할 수 없어요' : same ? '정부 기록과 같은 번호예요' : '정부 기록과 다른 번호예요';
      return '<div class="phone-action"><small>' + esc([...m.models].join(', ')) + '</small><p class="phone-value' + (!same && h.ledger?.phone ? ' diff' : '') + '">' + esc(phone(m.phone)) + '</p><p class="caption">' + note + '</p></div>';
    }).join('') + '</div></section>';
  }
  function exportHTML() {
    return '<div class="record-export"><button class="text-button" data-action="export-record">' + icon('download') + '정부 기록 내려받기</button><p class="caption">이 병원의 이름, 영업 상태, 주소, 전화번호를 표로 내려받아요. 파일 형식은 CSV예요. 입력한 내용은 포함하지 않아요.</p></div>';
  }
  function sameRecord(a, b) {
    return !!(a && b && a.name === b.name && a.address === b.address && a.licensed_on === b.licensed_on);
  }
  function renderDetail(region, h) {
    state.region = region;
    const signals = orderedSignals(h);
    const mainSignals = signals.filter(s => s.weight !== 'note');
    const notes = signals.filter(s => s.weight === 'note');
    const firstDifferent = h.mentions.find(m => h.signals.some(s => ['phone_differs', 'address_differs', 'dong_elsewhere'].includes(s.code) && (s.model === m.model || s.models?.includes(m.model)))) || h.mentions[0];
    const others = h.mentions.filter(m => m !== firstDifferent);
    main.innerHTML = back(region) + '<div class="page-intro"><p class="eyebrow">' + icon('pin') + esc(region.name) + '</p><h1>' + esc(h.name) + '</h1><p class="caption">AI ' + count(new Set(h.mentions.map(m => m.model)).size) + '곳이 이번 주에 언급했어요.</p></div>' + staleNotice(region) +
      '<section class="verdict-box ' + esc(h.verdict) + '"><h2>' + icon(h.verdict === 'check' ? 'alert' : h.verdict === 'match' ? 'check' : 'info') + esc(verdicts[h.verdict]?.[0] || verdicts.unknown[0]) + '</h2>' +
      (mainSignals.length ? '<ul>' + mainSignals.map(s => '<li>' + esc(signalText(s, state.region)) + '</li>').join('') + '</ul>' : '<p>' + esc(verdicts[h.verdict]?.[1] || verdicts.unknown[1]) + '</p>') + explanation() + '</section>' +
      '<div class="section-title"><h2>두 자료를 나란히 보세요</h2></div><div class="comparison"><section class="compare-panel"><h2 class="compare-header">' + icon('chat') + 'AI가 한 말</h2><div class="compare-body">' +
      (firstDifferent ? mentionHTML(firstDifferent, region, h) : '<p class="caption">이번 주 답변 내용이 없어요.</p>') +
      (others.length ? '<details class="section"><summary>다른 AI ' + others.length + '곳의 답 보기</summary><div>' + others.map(m => mentionHTML(m, region, h)).join('') + '</div></details>' : '') + '</div></section>' + recordHTML(h.ledger, h) + '</div>' +
      aiPhonesHTML(region, h) +
      (h.address_record ? '<section class="section"><div class="section-title"><h2>같은 주소에서 영업 중인 병원</h2></div><p class="caption">AI가 적은 주소에 다른 이름의 영업 기록이 있어요.</p>' + recordHTML(h.address_record, {}, '주소로 찾은 정부 기록') + '</section>' : '') +
      (h.successor && !sameRecord(h.address_record, h.successor) ? '<section class="section"><div class="section-title"><h2>같은 주소에서 영업 중인 병원</h2></div>' + recordHTML(h.successor, {}, '같은 주소의 영업 기록') + '</section>' : '') +
      (notes.length ? '<section class="note"><strong>참고</strong>' + notes.map(s => '<p>' + esc(signalText(s, state.region)) + '</p>').join('') + '</section>' : '') +
      citationHTML(region, h.citations) +
      historyTable(region, h) + '<div class="stack section"><a class="button primary wide" href="' + regionURL(region) + '">이 동네 다른 병원 보기</a><a class="button secondary wide" href="https://map.naver.com/p/search/' + encodeURIComponent(region.name + ' ' + h.name) + '" target="_blank" rel="noopener noreferrer">지도에서 이름으로 찾기' + icon('external') + '</a>' + (h.ledger || h.address_record || h.successor ? exportHTML() : '') + '</div>';
    state.direct = { region, record: h.ledger || h.address_record || h.successor, hospital: h };
    sources(region); navigation(region, 'detail');
  }
  function historyTable(region, h) {
    const history = h.weeks;
    if (!history?.by_model?.length) return '';
    const currentIds = new Set(region.models.map(model => model.id));
    const current = history.by_model.filter(row => currentIds.has(row.model));
    const previous = history.by_model.filter(row => !currentIds.has(row.model));
    const table = (rows, label) => '<table><caption class="caption">' + label + '</caption><thead><tr><th scope="col">AI</th><th scope="col">언급 / 측정</th></tr></thead><tbody>' + rows.map(row =>
      '<tr><td>' + esc(modelName(row.model, region)) + '</td><td>' + count(row.mentions) + ' / ' + count(row.trials) + '회<span class="history-dots" aria-hidden="true">' + Array.from({ length: Math.min(4, row.trials || 0) }, (_, i) => '<i class="' + (i < row.mentions ? 'filled' : '') + '"></i>').join('') + '</span></td></tr>').join('') + '</tbody></table>';
    return '<section class="section history"><div class="section-title"><h2>최근 4주 기록</h2>' + icon('clock') + '</div><p class="caption">' + date(history.from) + '에 시작한 주부터 ' + date(history.to) + '에 시작한 주까지</p>' +
      table(current, '이번 주 측정 AI의 언급 횟수와 측정 횟수') +
      (previous.length ? '<details class="previous-models"><summary>이번 주에는 측정하지 않은 AI</summary><div>' + table(previous, '이전 측정 AI의 언급 횟수와 측정 횟수') + '</div></details>' : '') +
      '<p class="note">점은 언급 횟수예요. 어느 주에 언급했는지를 뜻하지 않아요.</p></section>';
  }
  async function renderDirect(region, prefill = null) {
    const token = state.token;
    state.region = region; state.direct = null;
    if (region.ledger_missing) {
      main.innerHTML = back(region) + empty('정부 기록을 준비하지 못했어요', '이 동네의 기록이 없어서 지금은 직접 확인할 수 없어요.', '<a class="button primary" href="#/">다른 동네 고르기</a>');
      sources(region); navigation(region, 'direct'); return;
    }
    const rows = await load('ledger/' + region.slug + '.json');
    if (token !== state.token) return;
    if (!rows.length) {
      main.innerHTML = back(region) + empty('정부 기록을 준비하지 못했어요', '이 동네의 기록이 없어서 지금은 직접 확인할 수 없어요.', '<a class="button primary" href="#/">다른 동네 고르기</a>');
      sources(region); navigation(region, 'direct'); return;
    }
    const matching = await load('matching.json');
    if (token !== state.token) return;
    HospitalMatch.configure(matching.decorations);
    main.innerHTML = back(region) + '<section class="page-intro"><p class="eyebrow">' + icon('pin') + esc(region.name) + '</p><h1>추천받은 병원을<br>직접 확인해 보세요</h1><p class="caption">병원 이름은 꼭 적어 주세요.<br>번호와 주소도 넣으면 함께 비교할 수 있어요.</p></section>' +
      '<div class="callout">' + icon('check') + '<p>입력한 내용은 이 휴대폰 밖으로 나가지 않아요. 따로 저장하지 않으며, 화면을 나가면 지워져요.</p></div>' +
      '<form id="check-form" class="section" autocomplete="off"><div class="form-field"><label for="check-name">병원 이름<span>필수</span></label><input id="check-name" name="name" required maxlength="120" placeholder="AI가 알려 준 병원 이름"></div><div class="form-field"><label for="check-phone">전화번호<span>선택</span></label><input id="check-phone" name="phone" type="tel" inputmode="tel" maxlength="24" placeholder="지역번호부터 입력하세요"></div><div class="form-field"><label for="check-address">주소<span>선택</span></label><input id="check-address" name="address" maxlength="200" placeholder="도로명과 건물번호"><p class="form-help">도로명과 건물 본번을 비교해요. 층과 호수는 비교하지 않아요.</p></div><div class="form-actions"><button type="submit" class="button primary">확인</button><button type="reset" class="button secondary">지우기</button></div></form><section id="check-result" tabindex="-1" aria-live="polite"></section>';
    const form = $('#check-form');
    form.addEventListener('submit', event => {
      event.preventDefault();
      const values = Object.fromEntries(new FormData(form));
      values.name = values.name.trim(); values.phone = values.phone.trim(); values.address = values.address.trim();
      if (!values.name) { $('#check-name').setCustomValidity('병원 이름을 적어 주세요.'); $('#check-name').reportValidity(); return; }
      $('#check-name').setCustomValidity('');
      const regionNames = [region.name, ...(state.index.regions.find(r => r.slug === region.slug)?.aliases || [])].filter(Boolean);
      const found = HospitalMatch.find(values.name, rows, values.address, regionNames);
      state.direct = { region, rows, values };
      state.candidates = found;
      if (found.length === 1) directResult(found[0]);
      else if (found.length > 1) {
        $('#check-result').innerHTML = '<h2>주소를 보고 병원을 골라 주세요</h2><p class="caption">같은 이름의 기록이 여러 곳 있어요.</p>' + found.map((row, i) => candidateHTML(row, i)).join('');
      } else {
        const suggestions = HospitalMatch.similar(values.name, rows, regionNames);
        state.candidates = suggestions;
        $('#check-result').innerHTML = empty('기록에서 찾지 못했어요', '이름 표기가 달라서일 수 있어요. 띄어쓰기나 병원 이름을 다시 확인해 주세요.') +
          (suggestions.length ? '<h3>비슷한 이름을 찾아봤어요</h3><p class="caption">같은 병원인지 주소를 확인한 뒤 골라 주세요.</p>' + suggestions.map(candidateHTML).join('') : '') +
          '<p class="note">지금은 ' + esc(region.name) + ' 정부 기록 안에서만 찾았어요.</p>';
      }
      if (!prefill) {
        $('#check-result').scrollIntoView({ behavior: motion(), block: 'start' });
        $('#check-result').focus({ preventScroll: true });
      }
    });
    $('#check-name').addEventListener('input', () => $('#check-name').setCustomValidity(''));
    form.addEventListener('reset', () => { $('#check-result').innerHTML = ''; state.direct = null; state.candidates = []; toast('입력한 내용을 지웠어요.'); });
    sources(region); navigation(region, 'direct');
    if (prefill) {
      form.elements.name.value = prefill.name || '';
      form.elements.phone.value = prefill.phone || '';
      form.elements.address.value = prefill.address || '';
      form.requestSubmit();
      prefill = null;
    }
  }
  function candidateHTML(row, index) {
    return '<button class="hospital-card wide" style="text-align:left" data-candidate="' + index + '"><strong>' + esc(row.name) + '</strong><p>' + esc(row.address || '주소 미기재') + '</p><span class="caption">' + esc(row.status || '영업 상태 미기재') + '</span></button>';
  }
  function directResult(record) {
    const { region, values } = state.direct;
    state.direct.record = record;
    const compare = (label, input, recorded, status) => {
      const labels = { same: '같아요', different: '달라요', blank: '기록에 값이 없어요', unavailable: '비교하기 어려워요' };
      return '<div class="result-row"><div class="row between"><strong>' + label + '</strong><span class="badge ' + (status === 'same' ? 'match' : status === 'different' ? 'check' : 'hold') + '">' + icon(status === 'same' ? 'check' : 'info') + labels[status] + '</span></div><dl><dt>입력한 값</dt><dd>' + esc(input) + '</dd><dt>정부 기록</dt><dd>' + esc(recorded || '미기재') + '</dd></dl>' +
        (status === 'unavailable' ? '<p class="caption">' + (label === '전화번호' ? '안심번호나 대표번호는 같은 번호인지 판단하지 않아요.' : '도로명과 건물번호가 있어야 비교할 수 있어요.') + '</p>' : '') + '</div>';
    };
    const weekly = region.hospitals.find(h => h.ledger?.name === record.name && h.ledger?.address === record.address);
    $('#check-result').innerHTML = '<div class="section-title"><h2>정부 기록에서 찾았어요</h2>' + icon('check') + '</div>' +
      '<p class="caption">입력한 내용과 기록을 나란히 확인하세요.</p>' + explanation() +
      '<div class="result-row"><div class="row between"><strong>' + esc(record.name) + '</strong><span class="badge">' + esc(record.status || '상태 미기재') + '</span></div><p class="caption">' + esc(record.address || '주소 미기재') + '</p><p>' + esc(record.phone ? phone(record.phone) : '기록에 전화번호가 없어요') + '</p>' +
      (record.closed_on ? '<p class="caption">폐업일: ' + date(record.closed_on) + '</p>' : '') + '</div>' +
      (values.phone ? compare('전화번호', phone(values.phone), record.phone ? phone(record.phone) : '', HospitalMatch.comparePhone(values.phone, record.phone)) : '') +
      (values.address ? compare('주소', values.address, record.address, HospitalMatch.compareAddress(values.address, record.address)) : '') +
      (!values.phone && !values.address ? '<p class="note">이름으로만 찾았어요. 번호와 주소를 넣으면 값이 같은지 비교할 수 있어요.</p>' : '') +
      '<p class="note">기록이 늦게 고쳐질 수 있어요. 어느 값이 지금 맞는지는 전화로 확인하세요.</p>' +
      recordPhoneAction(record) +
      (weekly ? '<a class="text-button" href="' + hospitalURL(region, weekly) + '">이번 주 AI ' + new Set(weekly.mentions.map(m => m.model)).size + '곳도 이 병원을 언급했어요</a>' : '') +
      exportHTML();
  }
  function about() {
    main.innerHTML = back() + '<section class="page-intro"><p class="eyebrow">' + icon('document') + '확인 방법</p><h1>어떤 기록을<br>비교하나요?</h1><p class="caption">AI의 답과 정부 인허가 기록에서<br>이름, 전화번호, 주소를 확인해요.</p></section>' +
      '<section class="about-section"><h2>두 자료를 함께 봐요</h2><p><strong>GenRank.com</strong>이 같은 지역 질문을 여러 AI에 하고 매주 수집한 답변을 사용해요. 답변 일부와 인용 글, 최근 4주 언급 횟수를 확인할 수 있어요.</p><p><strong>행정안전부 지방행정 인허가 데이터</strong>에서 동물병원의 이름, 영업 상태, 주소, 전화번호를 찾아요.</p><p>GenRank.com이 병원을 추천하거나 보증하는 것은 아니에요.</p></section>' +
      '<section class="about-section"><h2>판정은 네 가지예요</h2>' + explanation() + '<div class="verdict-explainer">' +
      ['check', 'hold', 'unknown', 'match'].map(code => '<div>' + badge(code, true) + '<p>' + verdicts[code][1] + '</p></div>').join('') +
      '</div><p class="note">기록과 맞더라도 이름만 확인한 병원이 있어요. 확인표에서 대조한 항목을 함께 보세요.</p></section>' +
      '<section class="about-section"><h2>이렇게 맞춰요</h2><p>이름의 띄어쓰기와 괄호, “동물병원” 같은 말을 정리한 뒤 정부 기록에서 찾아요. 같은 이름이 여럿이면 주소로 구분하고, 구분하기 어려우면 판정을 미뤄요.</p><p>전화번호는 지역번호를 뺀 뒷자리를 비교해요. 안심번호와 대표번호는 비교하지 않아요. 주소는 도로명과 건물 본번을 비교해요.</p><p>직접 확인에서는 선택한 동네의 정부 기록 안에서만 찾아요.</p></section>' +
      '<section class="about-section"><h2>이것까지는 알 수 없어요</h2><p>정부 기록은 늦게 고쳐질 수 있어요. 지금 영업 중인지, 어느 번호가 맞는지는 병원에 확인해야 해요.</p><p>AI의 답은 질문한 사람과 시점에 따라 달라요. 여기에는 GenRank.com이 해당 주에 수집한 답만 있어요.</p><p>병원의 진료 실력이나 친절을 평가하지 않아요. 인용 글에 해당 값이 있는지도 따로 확인해야 해요.</p></section>' +
      '<section class="about-section"><h2>입력 내용은 저장하지 않아요</h2><p>병원 이름, 번호, 주소는 브라우저 안에서만 비교해요. 서버로 보내거나 따로 저장하지 않아요. 화면을 나가면 지워져요.</p><p>마지막으로 본 동네만 이 기기에 저장해요. 아래 버튼으로 언제든 지울 수 있어요.</p><button class="text-button" data-action="forget-region">기억한 동네 지우기</button></section>' +
      (safeURL(window.APP_CONFIG.issueUrl) ? '<section class="about-section"><h2>고칠 점이 있나요?</h2><a class="button secondary" href="' + esc(safeURL(window.APP_CONFIG.issueUrl)) + '" target="_blank" rel="noopener noreferrer">문의하기' + icon('external') + '</a></section>' : '');
    sources(); navigation(null, 'about');
  }
  const scenes = [
    ['추천받은 병원에 폐업 기록이 있어요', 'AI가 든 병원 이름과 폐업일을 함께 확인하세요.', '정부 기록의 폐업일을 볼 수 있어요.'],
    ['AI가 적은 번호나 주소가 정부 기록과 달라요', '밑줄 친 두 값을 비교하세요.', 'AI가 적은 값과 정부 기록의 값을 나란히 볼 수 있어요.'],
    ['같은 주소에 다른 이름의 병원이 있어요', '주소로 찾은 기록을 살펴보세요.', '주소로 찾은 정부 기록의 이름을 볼 수 있어요.'],
    ['옆 지역 병원을 소개받았어요', '정부 기록의 주소를 확인하세요.', '질문한 동네와 정부 기록의 주소를 비교할 수 있어요.'],
    ['받은 이름과 번호를 직접 확인해요', '입력을 바꾸고 확인을 눌러 보세요.', '입력한 내용과 정부 기록을 비교할 수 있어요.'],
    ['꼭 확인할 곳이 없는 동네예요', '확인표를 보고 다른 동네도 검색하세요.', '이 동네에서 확인한 병원 수를 볼 수 있어요. 다른 동네는 첫 화면에서 검색해 보세요.']
  ];
  function sceneChrome(n, details = {}) {
    document.body.classList.toggle('scene-mode', !!n);
    if (!n) { $('#scene-bar').innerHTML = ''; $('#scene-panel').innerHTML = ''; return; }
    let [story, action, success] = scenes[n - 1];
    if (details.pending) {
      action = '이번 주 사례를 불러오고 있어요.';
      success = '자료를 불러온 뒤 확인할 내용을 안내해요.';
    } else if (details.unavailable) {
      story = '이번 주에는 이런 사례가 없어요';
      action = '다음 장면이나 다른 동네를 살펴보세요.';
      success = '다른 동네의 확인표는 서비스 첫 화면에서 열 수 있어요.';
    } else if (details.failed) {
      story = '자료를 불러오지 못했어요';
      action = '인터넷 연결을 확인하고 다시 시도하세요.';
      success = '자료를 불러온 뒤 확인할 내용을 안내해요.';
    } else if (details.hospital) {
      const h = details.hospital;
      if (n === 1) {
        if (!h.ledger?.closed_on) {
          action = 'AI가 든 병원 이름과 정부 기록의 영업 상태를 확인하세요.';
          success = '정부 기록의 영업 상태를 볼 수 있어요. 폐업일은 적혀 있지 않아요.';
        } else if (h.successor) success = '정부 기록의 폐업일과 같은 주소의 영업 기록을 볼 수 있어요.';
      }
      if (n === 2 && h.citations?.some(c => safeURL(c.url))) success += ' AI가 근거로 든 글도 살펴볼 수 있어요.';
      if (n === 3 && !h.address_record) {
        action = '판정 이유와 정부 기록을 살펴보세요.';
        success = '같은 주소에 다른 이름이 있다는 판정 근거를 볼 수 있어요.';
      }
      if (n === 5) {
        const result = state.direct;
        if (!$('#check-form')) {
          story = '정부 기록을 준비하지 못했어요';
          action = '다른 동네의 확인표를 살펴보세요.';
          success = '이 동네는 지금 직접 확인할 수 없어요.';
        } else if (result?.record) {
          const fields = [result.values.phone && '번호', result.values.address && '주소'].filter(Boolean);
          success = fields.length ? '입력한 ' + fields.join('와 ') + '를 정부 기록과 비교한 결과를 볼 수 있어요.' : '이름으로 찾은 정부 기록을 볼 수 있어요.';
        } else {
          success = '입력한 이름을 이 동네의 정부 기록에서 찾은 결과를 볼 수 있어요.';
        }
      }
    }
    $('#scene-bar').innerHTML = '<div class="scene-bar"><div><strong>둘러보기 ' + n + '/6</strong><small>' + action + '</small></div><a href="' + (n === 6 ? '#/' : '#scene-' + (n + 1)) + '">' + (n === 6 ? '처음' : '다음') + '</a></div>';
    $('#scene-panel').innerHTML = '<div class="scene-note"><p>둘러보기 ' + n + ' / 6</p><h2>' + story + '</h2><dl><div><dt>지금 할 일</dt><dd>' + action + '</dd></div><div><dt>확인할 내용</dt><dd>' + success + '</dd></div></dl><a class="text-button" href="#/">서비스 첫 화면으로</a></div>';
  }
  async function scene(n) {
    const token = state.token;
    if (n === 6) {
      const entry = state.index.regions.find(r => !r.unavailable && r.check === 0 && r.hospitals > 0);
      if (entry) {
        const region = await load('regions/' + entry.slug + '.json');
        if (token === state.token) { sceneChrome(n); return renderRegion(region); }
        return;
      }
    } else {
      const codes = { 1: ['closed'], 2: ['phone_differs', 'address_differs'], 3: ['renamed_at_address'], 4: ['other_region'], 5: ['phone_differs'] };
      const matches = h => h.signals.some(s => codes[n].includes(s.code));
      const found = (n === 1 ? await findCase(h => matches(h) && h.successor) : null) ||
        await findCase(matches, n === 4 ? '전주시' : '마포구');
      if (token !== state.token) return;
      if (found) {
        if (n === 5) {
          const h = found.hospital;
          const m = h.mentions.find(m => m.phone && h.signals.some(s => s.code === 'phone_differs' && (s.model === m.model || s.models?.includes(m.model)))) || h.mentions.find(m => m.phone) || h.mentions[0];
          await renderDirect(found.region, { name: h.name, phone: m?.phone, address: m?.address });
          if (token === state.token) sceneChrome(n, found);
          return;
        }
        sceneChrome(n, found);
        return renderDetail(found.region, found.hospital);
      }
    }
    sceneChrome(n, { unavailable: true });
    main.innerHTML = empty('이번 주에는 이런 사례가 없어요', '다음 장면이나 다른 동네의 확인표를 살펴보세요.', '<a class="button primary" href="#/">동네 고르기</a>');
    sources(); navigation(null, 'home');
  }
  function downloadRecord() {
    const item = state.direct;
    if (!item?.record) { toast('내려받을 정부 기록이 없어요.'); return; }
    const row = item.record;
    const lines = [
      ['항목', '값', '단위', '근거'], ['병원 이름', row.name, '', '정부 인허가 기록'],
      ['영업 상태', row.status || '미기재', '', '정부 인허가 기록'], ['전화번호', row.phone ? phone(row.phone) : '미기재', '', '정부 인허가 기록'],
      ['주소', row.address || '미기재', '', '정부 인허가 기록'], ['인허가일', date(row.licensed_on), '', '정부 인허가 기록'],
      ['폐업일', row.closed_on ? date(row.closed_on) : '미기재', '', '정부 인허가 기록'],
      ['갱신일', date(item.region.ledger_updated || state.index.ledger_updated), '', '행정안전부 지방행정 인허가 데이터(동물병원)'],
      ['측정 주', date(item.region.week_start), '', 'GenRank.com'], ['안내', '기록이 늦게 고쳐질 수 있어요. 방문 전 병원에 확인하세요.', '', '']
    ];
    const csvCell = value => '"' + String(value ?? '').replace(/^[=+@-]/, match => "'" + match).replace(/"/g, '""') + '"';
    const blob = new Blob(['\uFEFF' + lines.map(line => line.map(csvCell).join(',')).join('\r\n')], { type: 'text/csv;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a'); link.href = url; link.download = '동물병원-정부기록.csv'; link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000); toast('정부 기록을 내려받았어요. 입력한 내용은 포함하지 않아요.');
  }
  function notFound(message) {
    main.innerHTML = empty(message, '주소가 바뀌었거나 이번 주 자료에 없어요. 동네를 다시 골라 주세요.', '<a class="button primary" href="#/">동네 고르기</a>');
    sources(); navigation(null, 'home');
  }
  async function route() {
    const token = ++state.token;
    document.body.dataset.ready = 'false';
    document.body.classList.remove('region-view');
    const hash = location.hash || '#/';
    if (hash === '#main') { main.focus(); document.body.dataset.ready = 'true'; return; }
    state.scene = Number(hash.match(/^#scene-([1-6])$/)?.[1] || 0);
    state.region = null; state.direct = null; state.candidates = []; state.filter = 'all'; state.search = ''; state.expanded = false;
    sceneChrome(state.scene, { pending: true });
    main.innerHTML = '<div class="skeleton" role="status" aria-label="자료를 불러오고 있어요"><div></div><div></div><div></div></div>';
    sources();
    try {
      state.index = await load('index.json');
      if (!Array.isArray(state.index.regions) || !state.index.totals) throw new Error('자료 형식 확인 필요');
      if (token !== state.token) return;
      if (state.scene) await scene(state.scene);
      else if (hash === '#/' || hash === '') await home();
      else if (hash === '#/about') about();
      else {
        const parts = hash.slice(2).split('/').map(decodeURIComponent);
        if (parts[0] !== 'r') notFound('이 화면을 찾지 못했어요');
        else {
          const entry = state.index.regions.find(r => r.slug === parts[1]);
          if (!entry) notFound('이 동네는 아직 자료가 없어요');
          else if (entry.unavailable) notFound('이 동네 자료를 아직 받지 못했어요');
          else {
            const region = await load('regions/' + entry.slug + '.json');
            if (token !== state.token) return;
            remember(entry.slug);
            if (parts.length === 2) renderRegion(region);
            else if (parts.length === 3 && parts[2] === 'check') await renderDirect(region);
            else if (parts.length === 4 && parts[2] === 'h') {
              const h = region.hospitals.find(h => h.id === parts[3]);
              if (h) renderDetail(region, h); else notFound('이 병원 기록을 찾지 못했어요');
            } else notFound('이 화면을 찾지 못했어요');
          }
        }
      }
      if (token !== state.token) return;
      const heading = main.querySelector('h1')?.textContent || '동물병원 확인';
      document.title = heading.replace(/\s+/g, ' ') + ' | 가기 전에 확인';
      window.scrollTo(0, 0);
      state.lastRoute = hash;
      if (state.scene === 5 && $('#check-result')) $('#check-result').scrollIntoView({ block: 'start', behavior: 'auto' });
    } catch {
      if (token !== state.token) return;
      sceneChrome(state.scene, { failed: true });
      main.innerHTML = location.protocol === 'file:' ? empty('이 화면은 웹 서버로 열어야 해요', '프로젝트 폴더에서 아래 명령을 실행한 뒤 http://localhost:8000을 열어 주세요.', '<code class="server-command">python3 -m http.server 8000 --directory web</code>') : empty('자료를 불러오지 못했어요', '인터넷 연결을 확인한 뒤 다시 시도해 주세요.', '<button class="button primary" data-action="retry">다시 시도</button>');
      sources(); navigation(null, 'error');
    } finally {
      if (token === state.token) {
        let heading = main.querySelector('h1');
        if (!heading) {
          const title = main.querySelector('h2');
          if (title) { heading = document.createElement('h1'); heading.textContent = title.textContent; title.replaceWith(heading); }
        }
        if (heading) { heading.tabIndex = -1; heading.focus({ preventScroll: true }); }
        document.body.dataset.ready = 'true';
      }
    }
  }
  document.addEventListener('input', event => {
    if (event.target.id === 'location-search') $('#region-results').innerHTML = regionResults(event.target.value);
    if (event.target.id === 'hospital-search') { state.search = event.target.value; refreshHospitals(); }
  });
  document.addEventListener('click', event => {
    if (event.target.closest('.skip-link')) { event.preventDefault(); main.focus(); return; }
    const target = event.target.closest('[data-action],[data-filter],[data-candidate]');
    if (!target) return;
    if (target.dataset.filter) { state.filter = target.dataset.filter; state.expanded = false; refreshHospitals(); return; }
    if (target.dataset.candidate !== undefined) {
      const record = state.candidates[Number(target.dataset.candidate)];
      if (record) directResult(record);
      return;
    }
    switch (target.dataset.action) {
      case 'all-regions': $('#region-results').innerHTML = regionResults('', true); break;
      case 'clear-location': $('#location-search').value = ''; $('#region-results').innerHTML = regionResults(); $('#location-search').focus(); break;
      case 'more-hospitals': state.expanded = true; refreshHospitals(); break;
      case 'retry': cache.clear(); offlinePromise = null; route(); break;
      case 'forget-region': try { localStorage.removeItem('last-region'); } catch { /* 저장이 제한되어 있으면 지울 값도 없다. */ } toast('기억한 동네를 지웠어요.'); navigation(null, 'about'); break;
      case 'export-record': downloadRecord(); break;
      case 'direct-help': {
        const chosen = state.index.regions.find(r => r.slug === recent());
        if (chosen) { location.hash = regionURL(chosen) + '/check'; break; }
        $('#sheet').innerHTML = '<div class="row between"><h2 id="sheet-title">먼저 동네를 골라 주세요</h2><button class="icon-button" data-action="close-sheet" aria-label="닫기">×</button></div><p class="caption">그 동네의 정부 기록에서 추천받은 병원을 찾아볼게요. 목록에 없는 지역은 아직 확인할 수 없어요.</p><button class="button primary wide" data-action="choose-location">동네 고르기</button>';
        $('#sheet').showModal(); break;
      }
      case 'close-sheet': $('#sheet').close(); break;
      case 'choose-location': $('#sheet').close(); $('#location-search').focus(); $('#location-search').scrollIntoView({ block: 'center', behavior: motion() }); break;
    }
  });
  $('#sheet').addEventListener('click', event => { if (event.target === $('#sheet')) $('#sheet').close(); });
  $('.skip-link').addEventListener('click', event => {
    event.preventDefault(); main.focus(); main.scrollIntoView({ block: 'start', behavior: 'auto' });
  });
  window.addEventListener('hashchange', route);
  window.addEventListener('pageshow', event => { if (event.persisted) route(); });
  route();
})();
