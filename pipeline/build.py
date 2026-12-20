"""답변과 대장을 대조해 화면에서 읽을 자료를 만든다."""

import argparse
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
import sys
from urllib.parse import urlsplit

from . import genrank, ledger
from .extract import extract_mentions, address_hints, PHONE_RE, ROAD_RE, administrative_hints, _name_patterns
from .names import normalize_name, match_name, DECORATIONS
from .verdict import classify
from .signals import make_signals, geography, public_record

ROOT = Path(__file__).resolve().parents[1]
VERDICTS = ('match', 'check', 'hold', 'unknown')
MATCH_COUNTS = ('match_name_only', 'match_with_contact', 'check_closed')
ORDER = {'check': 0, 'hold': 1, 'unknown': 2, 'match': 3}
# 좋은 평과 나쁜 평 모두 화면에 싣지 않는다.
COMPLAINT = re.compile(r'불만|비추|비판|폭탄|불친절|불안|엇갈|바가지|비싸|과잉\s*진료|후기|평점|평가|부정|추천|친절|저렴|별점|점\)')
LABELS = {'match': '기록과 맞음', 'check': '가기 전에 꼭 확인', 'hold': '판정 미룸', 'unknown': '기록에서 못 찾음'}


CLINIC_WORD = re.compile(r'병원|의료|메디컬|클리닉|진료|센터')


def _citations(responses, model_ids):
    result, seen = [], set()
    for response in responses:
        if response['model_id'] not in model_ids:
            continue
        for citation in response.get('citations') or []:
            url = citation.get('url')
            if not isinstance(url, str):
                continue
            try:
                parts = urlsplit(url)
                valid = parts.scheme in ('http', 'https') and parts.hostname and not parts.username and not parts.password
            except ValueError:
                valid = False
            if not valid or (response['model_id'], url) in seen:
                continue
            seen.add((response['model_id'], url))
            result.append({'model': response['model_id'], 'url': url, 'domain': parts.hostname,
                           'title': (citation.get('title') or parts.hostname)[:240]})
            if len(result) == 8:
                return result
    return result


def build_region(region, payload, rows, parent='', stale=False):
    slug = genrank.safe_slug(region['slug'])
    name = region.get('name_ko') or region.get('name')
    region_names = [name, *region.get('aliases', [])]
    local = ledger.slice_region(rows, region, parent)
    province = ledger.province_rows(rows, name if region['level'] == 'sido' else parent)
    geo = geography(province)
    updated = max((r.get('updated_at') for r in rows if r.get('updated_at')), default=None)
    responses = [r for r in payload.get('responses', []) if r.get('status') == 'ok']
    model_names = {m['model_id']: m['name'] for m in payload.get('models', [])}
    entities, mentions_by_id = {}, {}
    for response in responses:
        response_entities = response.get('entities') or []
        extracted = extract_mentions(response.get('response_text') or '', response_entities,
                                     known_roads=geo['roads'], known_districts=sorted(geo['districts']),
                                     known_neighborhoods=geo['neighborhoods'])
        seen = set()
        for entity in response_entities:
            entity_id = entity.get('id')
            if not entity_id or not entity.get('name') or entity_id in seen:
                continue
            seen.add(entity_id)
            entities.setdefault(entity_id, entity)
            bits = extracted.get(entity_id, {})
            mentions_by_id.setdefault(entity_id, []).append({
                'model': response['model_id'], 'rank': entity.get('rank'),
                'snippet': bits['snippet'][:160] if bits.get('snippet') else None,
                'phone': bits.get('phone'), 'address': bits.get('address'),
            })
    hospitals = []
    cells = payload.get('cells_4w') or {}
    for entity_id, entity in entities.items():
        mentions = mentions_by_id[entity_id]
        hints = [hint for m in mentions for hint in address_hints(m.get('address') or '')]
        match = match_name(entity['name'], local, province, rows, hints=hints, region_names=region_names)
        # 지도·예약 서비스처럼 병원이 아닌 이름은 기록에도 없으면 목록에 넣지 않는다.
        if not match['candidates'] and not CLINIC_WORD.search(entity['name']):
            continue
        signals, checked, replacement, successor = make_signals(
            match, mentions, province, local, entity['name'], region_names, model_names, geo, updated)
        record = match['record']
        verdict = classify(signals, matched=bool(match['candidates']), active=bool(record and ledger.is_active(record)),
                           ambiguous=match['status'] == 'ambiguous')
        trim_snippets(mentions, verdict, entity['name'])
        by_model = [{'model': cell['model_id'], 'trials': cell.get('trials'), 'mentions': cell.get('mentions')}
                    for cell in cells.get('cells', []) if cell.get('entity_id') == entity_id]
        item = {'id': entity_id, 'name': entity['name'], 'verdict': verdict, 'checked': checked,
                'signals': signals, 'ledger': public_record(record, region_names), 'mentions': mentions,
                'weeks': {'from': cells.get('from_week'), 'to': cells.get('to_week'),
                          'models_any': len({c['model'] for c in by_model if (c['mentions'] or 0) > 0}), 'by_model': by_model}}
        if match['status'] == 'ambiguous':
            item['candidates'] = [public_record(row, region_names) for row in match['candidates']]
        if replacement:
            item['address_record'] = public_record(replacement, region_names)
        if successor:
            item['successor'] = public_record(successor, region_names)
        if signals:
            item['citations'] = _citations(responses, {m['model'] for m in mentions})
        hospitals.append(item)
    hospitals.sort(key=lambda hospital: (ORDER[hospital['verdict']], -len(hospital['mentions']), hospital['name']))
    all_responses = {r['model_id']: r for r in payload.get('responses', [])}
    models = []
    for model in payload.get('models', []):
        response = all_responses.get(model['model_id'], {})
        models.append({'id': model['model_id'], 'name': model['name'], 'status': response.get('status', 'missing'),
                       'named': len({e['id'] for e in response.get('entities', [])}) if response.get('status') == 'ok' else 0})
    return {'slug': slug, 'name': name, 'parent': parent, 'level': region['level'],
            'week_start': genrank.response_week(payload), 'methodology_version': payload.get('meta', {}).get('methodology_version'),
            'question': (payload.get('question') or {}).get('text'), 'models': models,
            'hospitals': hospitals, 'stale': stale, 'ledger_missing': not bool(local)}


def trim_snippets(mentions, verdict, name=''):
    """번호나 주소가 있는 문장에서 이름과 값 사이만 남긴다."""
    for mention in mentions:
        snippet = mention.get('snippet') or ''
        mention['snippet'] = None
        phone, address = mention.get('phone'), mention.get('address')
        if not snippet or not (phone or address):
            continue
        spans = []
        if phone:
            digits = re.sub(r'\D', '', phone)
            spans.extend(match.span() for match in PHONE_RE.finditer(snippet)
                         if re.sub(r'\D', '', match.group()) == digits)
        if address:
            parts = [match.group() for match in ROAD_RE.finditer(address)] + administrative_hints(address)
            for part in parts:
                pattern = r'\s*'.join(re.escape(word) for word in part.split())
                spans.extend(match.span() for match in re.finditer(
                    r'(?<![가-힣a-zA-Z0-9])' + pattern + r'(?![가-힣a-zA-Z0-9-])', snippet))
        if not spans:
            continue
        # 전화번호의 점과 평점의 소수점은 문장 끝으로 보지 않는다.
        boundaries = [0, *(match.end() for match in re.finditer(r'[.!?](?=\s|$)|\n', snippet)), len(snippet)]
        sentences = [(start, end, sorted(set(span for span in spans if start <= span[0] and span[1] <= end)))
                     for start, end in zip(boundaries, boundaries[1:])]
        start, end, values = max(sentences, key=lambda sentence: len(sentence[2]))
        if not values:
            continue
        patterns = _name_patterns(name) if name else [re.compile(r'[가-힣a-zA-Z0-9]+동물(?:병원|의료센터|메디컬센터)')]
        names = [match.span() for pattern in patterns for match in pattern.finditer(snippet, start, values[0][0])]
        first = min((span[0] for span in names), default=values[0][0])
        last = values[-1][1]
        trimmed = ('…' if first else '') + snippet[first:last] + ('…' if last < len(snippet) else '')
        if COMPLAINT.search(trimmed) or len(trimmed) > 160:
            name_text = snippet[names[0][0]:names[0][1]] if names else ''
            value_text = ', '.join(snippet[left:right] for left, right in values)
            trimmed = f'{name_text}({value_text})' if name_text else value_text
            if first or last < len(snippet) or names:
                trimmed = '…' + trimmed + '…'
        if (len(trimmed) <= 160 and not COMPLAINT.search(trimmed)
                and (PHONE_RE.search(trimmed) or ROAD_RE.search(trimmed))):
            mention['snippet'] = trimmed


def counts(hospitals):
    counter = Counter(hospital['verdict'] for hospital in hospitals)
    matches = [hospital for hospital in hospitals if hospital['verdict'] == 'match']
    with_contact = sum(bool(set(hospital.get('checked', [])) & {'phone', 'address'}) for hospital in matches)
    closed = sum(hospital['verdict'] == 'check' and any(signal.get('code') == 'closed' for signal in hospital.get('signals', []))
                 for hospital in hospitals)
    return {'hospitals': len(hospitals), **{code: counter[code] for code in VERDICTS},
            'match_name_only': len(matches) - with_contact, 'match_with_contact': with_contact, 'check_closed': closed}


def run(offline=False, selected=None, root=ROOT, week=None):
    root = Path(root)
    if week is not None:
        genrank.validate_week(week)
        if not offline:
            raise ValueError('--week를 쓰려면 --offline도 붙여 주세요.')
    cache, output = root / '.cache', root / 'web/data'
    client = genrank.Client(cache)
    collection_failed = False
    if offline:
        directory = genrank.read_json(cache / 'regions.json')
    else:
        try:
            directory = client.regions()
        except genrank.FetchError as error:
            print(str(error))
            directory = genrank.read_json(cache / 'regions.json')
            collection_failed = True
    if not directory:
        raise ValueError('저장된 지역 목록이 없어요.')
    regions = genrank.eligible_regions(directory)
    if selected:
        unknown = set(selected) - {r['slug'] for r in regions}
        if unknown:
            raise ValueError('대상 지역 목록에 없는 이름이에요: ' + ', '.join(sorted(unknown)))
        regions = [r for r in regions if r['slug'] in selected]
    if not regions:
        raise ValueError('동물병원 질문을 공개한 지역이 없어요.')
    if week is not None and not any(genrank.latest_cached(cache, r['slug'], week) for r in regions):
        raise ValueError(f'{week} 주에 저장된 대상 지역 자료가 없어요.')
    all_regions = {r['id']: r for r in directory['regions']}
    ledger_path = cache / 'ledger/animal_hospitals.csv'
    ledger_stale = False
    if not offline:
        try:
            ledger.download_ledger(ledger_path)
        except (OSError, ValueError) as error:
            if not ledger_path.exists():
                raise ValueError('정부 인허가 대장을 받지 못했어요.') from None
            ledger_stale = True
            print('정부 인허가 대장을 받지 못해 저장된 대장을 사용해요.')
    rows = ledger.read_ledger(ledger_path)
    ledger_updated = max((r.get('updated_at') for r in rows if r.get('updated_at')), default=None)
    previous_index = genrank.read_json(output / 'index.json', {})
    cached = {r['slug']: genrank.latest_cached(cache, r['slug']) for r in regions}
    known_weeks = [genrank.response_week(p) for p in cached.values() if p]
    if previous_index.get('week_start'):
        known_weeks.append(previous_index['week_start'])
    target_week = week if week is not None else max(known_weeks, default=None)
    probe = None
    if not offline and not client.stopped:
        try:
            probe = client.result(regions[0])
            target_week = max(target_week or '', genrank.response_week(probe))
        except genrank.FetchError as error:
            print(str(error))
            collection_failed = True
    summaries = {r['slug']: r for r in previous_index.get('regions', [])} if selected and week is None else {}
    documents = {}
    for position, region in enumerate(regions):
        slug = genrank.safe_slug(region['slug'])
        payload = probe if position == 0 and probe else genrank.latest_cached(cache, slug, target_week) if target_week else None
        failed = collection_failed
        if not offline and payload is None and not client.stopped:
            try:
                payload = client.result(region)
                if genrank.response_week(payload) != target_week:
                    failed = True
            except genrank.FetchError as error:
                failed = True
                print(f'{region["name_ko"]}: {error}')
        if payload is None:
            failed = True
            payload = cached[slug] if week is None else None
        parent = all_regions.get(region.get('parent_id'), {}).get('name_ko', '')
        stale = failed or bool(payload and genrank.response_week(payload) != target_week)
        old = genrank.read_json(output / 'regions' / f'{slug}.json') if week is None else None
        if stale and old and (not payload or old.get('week_start', '') >= genrank.response_week(payload)):
            document = {**old, 'stale': True}
        elif payload:
            document = build_region(region, payload, rows, parent, stale)
        else:
            document = {'slug': slug, 'name': region['name_ko'], 'parent': parent, 'level': region['level'],
                        'week_start': None, 'question': None, 'models': [], 'hospitals': [],
                        'stale': True, 'unavailable': True, 'ledger_missing': not bool(ledger.slice_region(rows, region, parent))}
        document['ledger_updated'] = document.get('ledger_updated') if stale and old else ledger_updated
        document['ledger_stale'] = ledger_stale
        documents[slug] = document
        genrank.write_json(output / 'regions' / f'{slug}.json', document)
        ledger_output = output / 'ledger' / f'{slug}.json'
        if not (stale and old and ledger_output.exists()):
            region_names = [region['name_ko'], *region.get('aliases', [])]
            genrank.write_json(ledger_output, [public_record(r, region_names) for r in ledger.slice_region(rows, region, parent)])
        summaries[slug] = {key: document.get(key) for key in ('slug', 'name', 'parent', 'level', 'question', 'week_start', 'stale', 'ledger_missing')}
        summaries[slug].update(counts(document['hospitals']))
        summaries[slug]['aliases'] = region.get('aliases', [])
        summaries[slug]['unavailable'] = document.get('unavailable', False)
        print(f'{region["name_ko"]}: {len(document["hospitals"]):,}곳, ' + ('이전 자료 또는 수집 대기' if document['stale'] else '대조 완료'))
    for slug, summary in summaries.items():
        if slug not in documents and any(key not in summary for key in MATCH_COUNTS):
            existing = genrank.read_json(output / 'regions' / f'{genrank.safe_slug(slug)}.json')
            if existing:
                summary.update(counts(existing['hospitals']))
        if slug not in documents and summary.get('week_start') != target_week:
            summary['stale'] = True
            existing = genrank.read_json(output / 'regions' / f'{genrank.safe_slug(slug)}.json')
            if existing:
                genrank.write_json(output / 'regions' / f'{slug}.json', {**existing, 'stale': True})
    totals = {'regions': len(summaries), **{key: sum(r.get(key, 0) for r in summaries.values()) for key in ('hospitals', *VERDICTS, *MATCH_COUNTS)}}
    methods = {d.get('methodology_version') for d in documents.values() if d.get('methodology_version')}
    index = {'week_start': target_week, 'built_at': datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z'),
             'methodology_version': next(iter(methods)) if len(methods) == 1 else None,
             'ledger_updated': ledger_updated, 'ledger_stale': ledger_stale,
             'source': {'genrank': '출처: GenRank.com', 'ledger': '출처: 행정안전부 지방행정 인허가 데이터(동물병원)'},
             'totals': totals, 'regions': sorted(summaries.values(), key=lambda r: (r['parent'], r['name']))}
    genrank.write_json(output / 'index.json', index)
    history = genrank.read_json(output / 'history.json', [])
    if target_week:
        history = [entry for entry in history if entry['week_start'] != target_week]
        history.append({'week_start': target_week, 'totals': totals})
        genrank.write_json(output / 'history.json', sorted(history, key=lambda entry: entry['week_start']))
    genrank.write_json(output / 'matching.json', {'decorations': list(DECORATIONS)})
    print('\n판정 | 병원 수')
    print('--- | ---:')
    for code in VERDICTS:
        print(f'{LABELS[code]} | {totals[code]:,}곳')
    print(f'전체 | {totals["hospitals"]:,}곳 ({totals["regions"]:,}개 지역의 기록 합계)')
    print(f'이름만 대조해 일치 | {totals["match_name_only"]:,}곳')
    print(f'전화나 주소까지 대조해 일치 | {totals["match_with_contact"]:,}곳')
    missing = [r for r in summaries.values() if r.get('ledger_missing')]
    if missing:
        print('\n경고: 대장 기록을 찾지 못한 지역이 있어요.')
        print('시도 | 지역')
        print('--- | ---')
        for region in missing:
            print(f'{region.get("parent") or region["name"]} | {region["name"]}')
    return index


def main(argv=None):
    parser = argparse.ArgumentParser(description='동물병원 답변을 정부 인허가 기록과 대조해요.')
    parser.add_argument('--offline', action='store_true', help='네트워크를 쓰지 않고 저장된 자료만 읽어요.')
    parser.add_argument('--week', help='--offline으로 읽을 주를 YYYY-MM-DD로 적어 주세요. 생략하면 가장 새 주를 읽어요.')
    parser.add_argument('--regions', help='지역 식별자를 쉼표로 구분해 주세요.')
    args = parser.parse_args(argv)
    try:
        run(args.offline, [s.strip() for s in args.regions.split(',') if s.strip()] if args.regions else None, week=args.week)
    except (ValueError, OSError, genrank.FetchError) as error:
        print('자료를 만들지 못했어요. ' + str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
