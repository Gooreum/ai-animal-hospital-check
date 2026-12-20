'use strict';
const HospitalMatch = (() => {
  let decorations = [];
  const compact = value => String(value || '').toLowerCase().replace(/[^가-힣a-z0-9]/g, '');
  function baseName(name) {
    let value = String(name || '').toLowerCase();
    while (/\([^()]*\)/.test(value)) value = value.replace(/\([^()]*\)/g, '');
    value = compact(value);
    for (const word of [...decorations].sort((a, b) => b.length - a.length)) value = value.split(word).join('');
    return value.replace(/^24/, '');
  }
  function normalize(name, regions = []) {
    let value = baseName(name);
    const words = [...new Set(regions.map(compact).filter(Boolean))].sort((a, b) => b.length - a.length || a.localeCompare(b));
    for (const word of words) {
      if (value.startsWith(word)) value = value.slice(word.length);
      else if (value.endsWith(word)) value = value.slice(0, -word.length);
    }
    return value;
  }
  function variants(name, regions) {
    const norm = normalize(name, regions);
    return [...new Set([norm, ...(norm.length <= 1 ? [baseName(name)] : [])])].filter(Boolean);
  }
  const active = row => ['영업/정상', '영업', '정상', '영업중'].includes(String(row.status || '').replace(/\s/g, ''));
  const road = value => String(value || '').match(/([가-힣0-9]+(?:로|길))\s*(\d+)(?:-\d+)?(?![-\d가-힣])/);
  const hints = value => [...String(value || '').matchAll(/(?<![가-힣a-zA-Z0-9])[가-힣]+\d?동(?:\d?가)?(?![가-힣a-zA-Z0-9])|[가-힣0-9]+(?:로|길)/g)].map(m => m[0]);
  function buildingKey(row) {
    const m = road(row.address);
    return m ? String(row.address).slice(0, m.index).trim().replace(/\s+/g, ' ') + '|' + m[0].replace(/\s/g, '') : '';
  }
  function select(candidates, hintWords, name) {
    const opened = candidates.filter(active);
    let preferred = opened.length ? opened : candidates;
    if (preferred.length > 1 && hintWords.length) {
      const scores = preferred.map(row => hintWords.filter(h => [row.address, row.parcel_address].join(' ').includes(h)).length);
      const max = Math.max(...scores);
      if (max) preferred = preferred.filter((_, i) => scores[i] === max);
    }
    if (preferred.length > 1 && opened.length) {
      const keys = new Set(preferred.map(buildingKey));
      if (keys.size === 1 && !keys.has('')) {
        const exact = preferred.filter(row => compact(row.name) === compact(name));
        preferred = [...(exact.length ? exact : preferred)].sort((a, b) => String(b.licensed_on || '').localeCompare(String(a.licensed_on || '')) || b.name.localeCompare(a.name)).slice(0, 1);
      }
    }
    return preferred;
  }
  function find(name, rows, address = '', regions = []) {
    const targets = variants(name, regions);
    if (!targets.length) return [];
    const hintWords = [...new Set(hints(name + ' ' + address))];
    const full = rows.filter(row => compact(row.name) === compact(name));
    if (full.some(active)) return select(full, hintWords, name);
    const base = rows.filter(row => baseName(row.name) === baseName(name));
    if (base.some(active)) return select(base, hintWords, name);
    const exact = rows.filter(row => variants(row.name, regions).some(v => targets.includes(v)));
    if (exact.length) return select(full.length && !exact.some(active) ? full : exact, hintWords, name);
    if (normalize(name, regions).length <= 1) return [];
    const partial = rows.filter(row => active(row) && variants(row.name, regions).some(v => targets.some(t =>
      t.length >= 2 && v.length >= 2 && (t.startsWith(v) || t.endsWith(v) || v.startsWith(t) || v.endsWith(t)))));
    return select(partial, [], name);
  }
  function phoneKey(value) {
    let digits = String(value || '').replace(/\D/g, '');
    if (!digits || /^(050|15|16|18)/.test(digits)) return '';
    if (digits.startsWith('02') && [9, 10].includes(digits.length)) digits = digits.slice(2);
    else if (digits.startsWith('0') && [10, 11].includes(digits.length)) digits = digits.slice(3);
    return digits.length >= 7 ? digits.slice(-8) : '';
  }
  function comparePhone(a, b) {
    if (!b) return 'blank';
    const first = phoneKey(a), second = phoneKey(b);
    if (!first || !second) return 'unavailable';
    const length = Math.min(8, first.length, second.length);
    return first.slice(-length) === second.slice(-length) ? 'same' : 'different';
  }
  function compareAddress(a, b) {
    if (!b) return 'blank';
    const first = road(a), second = road(b);
    if (!first || !second) return 'unavailable';
    return first[1] === second[1] && Number(first[2]) === Number(second[2]) ? 'same' : 'different';
  }
  function similar(name, rows, regions) {
    const target = normalize(name, regions);
    if (!target) return [];
    const bigrams = s => new Set([...s].map((_, i) => s.slice(i, i + 2)));
    const a = bigrams(target);
    return rows.map(row => {
      const b = bigrams(normalize(row.name, regions));
      const score = [...a].filter(v => b.has(v)).length / Math.max(a.size, b.size, 1);
      return { row, score };
    }).filter(item => item.score > 0).sort((a, b) => b.score - a.score).slice(0, 3).map(item => item.row);
  }
  return { configure: words => { decorations = words; }, compact, normalize, find, active, comparePhone, compareAddress, similar };
})();
if (typeof module !== 'undefined') module.exports = HospitalMatch;
