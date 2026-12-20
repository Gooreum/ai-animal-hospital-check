"""대장과 답변에서 판정 근거를 만든다."""

import re
from datetime import date

from . import ledger
from .extract import address_key, administrative_hints, phone_key, DISTRICT_RE
from .names import normalize_name

ADMIN_WORD = re.compile(r'^[가-힣]+(?:시|군|구)$')
WEIGHTS = {
    'closed': 'strong',
    'phone_differs': 'medium', 'address_differs': 'medium', 'district_differs': 'medium',
    'others_agree_with_ledger': 'medium', 'no_reopen': 'medium', 'single_ai': 'medium',
    'successor_at_address': 'medium', 'renamed_at_address': 'medium',
    'other_region': 'medium', 'old_closed_record': 'medium', 'ambiguous': 'medium',
    'dong_elsewhere': 'weak', 'neighborhood_note': 'weak', 'ledger_phone_blank': 'note',
}


def date_text(value):
    try:
        parsed = date.fromisoformat(value)
        return f'{parsed.year}년 {parsed.month}월 {parsed.day}일'
    except (ValueError, TypeError):
        return '날짜 미기재'


def public_record(row, region_names=()):
    if not row:
        return None
    return {**{key: row.get(key) for key in ('name', 'status', 'closed_on', 'licensed_on', 'address', 'phone')},
            'norm': normalize_name(row['name'], region_names)}


def same_phone(first, second):
    a, b = phone_key(first), phone_key(second)
    if not a or not b:
        return False
    length = min(8, len(a), len(b))
    return length >= 7 and a[-length:] == b[-length:]


def district_path(address):
    # 도로명 뒤의 건물명과 층수는 행정구역으로 읽지 않는다.
    words = str(address or '').split()
    result = []
    for word in words[1:]:
        if not ADMIN_WORD.fullmatch(word):
            break
        result.append(word)
    return tuple(result)


def geography(rows):
    roads, districts, neighborhoods = set(), set(), {}
    for row in rows:
        address = row.get('address') or row.get('parcel_address')
        path = district_path(address)
        if ledger.is_active(row):
            districts.update(path)
        road = address_key(address)
        if road:
            roads.add(road[0])
        for field in ('address', 'parcel_address'):
            for token in DISTRICT_RE.findall(row.get(field) or ''):
                neighborhoods.setdefault(token, set()).add(path)
    return {'roads': roads, 'districts': districts, 'neighborhoods': neighborhoods}


def recent_closure(value, updated):
    try:
        closed, reference = date.fromisoformat(value), date.fromisoformat(updated)
        try:
            cutoff = reference.replace(year=reference.year - 5)
        except ValueError:
            cutoff = reference.replace(year=reference.year - 5, day=28)
        return cutoff <= closed <= reference
    except (ValueError, TypeError):
        return False


def make_signals(match, mentions, province, local, name, region_names, model_names,
                 geo, updated):
    signals = []

    def add(code, text, **details):
        signals.append({'code': code, 'text': text, 'weight': WEIGHTS[code], **details})

    def difference(code, title, ai_value, ledger_value, mention, field):
        def value_key(value):
            if code == 'address_differs':
                return address_key(value)
            if code == 'phone_differs':
                return phone_key(value)
            return value
        existing = next((s for s in signals if s['code'] == code
                         and value_key(s.get('ai_value')) == value_key(ai_value)
                         and value_key(s.get('ledger_value')) == value_key(ledger_value)), None)
        if existing is None:
            add(code, '', model=mention['model'], models=[mention['model']], field=field,
                ai_value=ai_value, ledger_value=ledger_value)
            existing = signals[-1]
        elif mention['model'] not in existing['models']:
            existing['models'].append(mention['model'])
        names = ', '.join(model_names.get(model, '한 AI') for model in existing['models'])
        existing['text'] = f'{names}의 답변과 정부 기록의 {title}가 달라요. 답변: {existing["ai_value"]}. 정부 기록: {ledger_value or "미기재"}'

    candidates, record = match['candidates'], match['record']
    all_closed = bool(candidates) and all(row.get('status') == '폐업' for row in candidates)
    if match['status'] == 'ambiguous':
        add('ambiguous', '같은 이름의 병원이 여러 곳이라 주소를 더 확인해야 해요')
    if all_closed:
        dates = sorted({row['closed_on'] for row in candidates if row.get('closed_on')})
        if match['scope'] == 'local' and all(recent_closure(row.get('closed_on'), updated) for row in candidates):
            add('closed', '정부 인허가 기록에 ' + ', '.join(map(date_text, dates)) + ' 폐업으로 나와요')
        else:
            years = ', '.join(sorted({value[:4] + '년' for value in dates})) or '폐업일 미기재'
            add('old_closed_record', f'같은 이름의 옛 폐업 기록({years})이 있어요. 지금은 다른 이름으로 영업하거나 같은 이름의 다른 병원일 수 있어요.')
        normalized = normalize_name(name, region_names)
        if not any(ledger.is_active(row) and normalize_name(row['name'], region_names) == normalized for row in province):
            add('no_reopen', '같은 시도에서 같은 이름의 영업 기록을 찾지 못했어요')
    if len({mention['model'] for mention in mentions}) == 1:
        add('single_ai', '이번 주에는 AI 하나만 이 병원을 언급했어요')

    successor = None
    if record and all_closed and address_key(record.get('address')):
        found = [row for row in province if ledger.is_active(row)
                 and district_path(row.get('address')) == district_path(record.get('address'))
                 and address_key(row.get('address')) == address_key(record['address'])
                 and normalize_name(row['name'], region_names) != normalize_name(name, region_names)]
        if len(found) == 1:
            successor = found[0]
            add('successor_at_address', f'같은 주소에 지금은 {successor["name"]}의 영업 기록이 있어요.',
                record=public_record(successor, region_names))

    replacement = None
    for mention in mentions:
        key = address_key(mention.get('address'))
        if not key or any(ledger.is_active(row) and address_key(row.get('address')) == key for row in candidates):
            continue
        found = [row for row in local if ledger.is_active(row) and address_key(row.get('address')) == key
                 and normalize_name(row['name'], region_names) != normalize_name(name, region_names)]
        if len(found) == 1:
            replacement = found[0]
            if replacement != successor:
                add('renamed_at_address', f'이 주소에 {replacement["name"]}의 영업 기록이 있어요. 인허가일은 {date_text(replacement.get("licensed_on"))}이에요',
                    record=public_record(replacement, region_names))
            break

    if match['scope'] == 'province' and record and not replacement:
        address = record.get('address') or '주소 미기재'
        clues = re.findall(r'(?<![가-힣a-zA-Z0-9])[가-힣0-9]+(?:시|군|구|동|로|길)(?![가-힣a-zA-Z0-9])',
                           ' '.join(str(record.get(key) or '') for key in ('address', 'parcel_address')))
        matched_clues = sorted({clue for clue in clues if any(
            re.search(r'(?<![가-힣a-zA-Z0-9])' + re.escape(clue) + r'(?:에서|에는|에|의|은|는|이|가|으로|로|를|을)?(?![가-힣a-zA-Z0-9])',
                      ' '.join(str(m.get(key) or '') for key in ('snippet', 'address'))) for m in mentions)})
        evidence = ' AI 답변에서 확인한 지명: ' + ', '.join(matched_clues) + '.' if matched_clues else ''
        add('other_region', f'이 동네에는 없고 같은 시도의 다른 지역 기록에서 찾았어요. 정부 기록 주소: {address}.' + evidence)

    checked = ['name'] if record else []
    if record and match['status'] != 'ambiguous':
        record_address = ' '.join(str(record.get(key) or '') for key in ('address', 'parcel_address'))
        record_dongs = set(DISTRICT_RE.findall(record_address))
        record_path = district_path(record.get('address'))
        name_hints = ' '.join(re.findall(r'\(([^()]*)\)', name))

        def district_differences(mention):
            value = ' '.join([name_hints, mention.get('address') or ''])
            tokens = set(administrative_hints(value))
            tokens.update(word for word in re.findall(r'[가-힣]+(?:시|군|구)', value)
                          if re.search(r'(?<![가-힣a-zA-Z0-9])' + re.escape(word) + r'(?![가-힣a-zA-Z0-9])', value)
                          and word in geo['districts'])
            explicit = sorted(t for t in tokens if t in geo['districts'] and t not in record_path)
            other_dongs, note_dongs = [], []
            for token in tokens:
                if token.endswith(('시', '군', '구')) or token in record_dongs:
                    continue
                paths = geo['neighborhoods'].get(token, set())
                if paths and record_path and record_path not in paths and all(paths):
                    other_dongs.append(token)
                else:
                    note_dongs.append(token)
            return explicit, sorted(set(note_dongs)), sorted(set(other_dongs))

        district_info = {m['model']: district_differences(m) for m in mentions}
        for field, key_fn, same_fn, title in (
            ('phone', phone_key, same_phone, '전화번호'),
            ('address', address_key, lambda a, b: address_key(a) == address_key(b), '주소'),
        ):
            if not key_fn(record.get(field)):
                if field == 'phone' and not record.get('phone'):
                    add('ledger_phone_blank', '기록에 전화번호가 없어 번호는 대조하지 못했어요')
                continue
            usable = [m for m in mentions if key_fn(m.get(field))]
            agreeing = [m for m in usable if same_fn(m[field], record[field])
                        and (field != 'address' or not district_info[m['model']][0])]
            differing = [m for m in usable if not same_fn(m[field], record[field])]
            if usable and not differing:
                checked.append(field)
            for mention in differing:
                difference(field + '_differs', title, mention[field], record[field], mention, field)
            if differing and any(a['model'] != d['model'] for a in agreeing for d in differing):
                add('others_agree_with_ledger', f'다른 AI가 적은 {title}는 정부 인허가 기록과 같아요', field=field,
                    models=list(dict.fromkeys(m['model'] for m in agreeing)))

        district_bad, district_good = [], []
        for mention in mentions:
            bad, notes, elsewhere = district_info[mention['model']]
            if bad:
                district_bad.append(mention)
                difference('district_differs', '시군구', ', '.join(bad), record.get('address'), mention, 'address')
            elif (address_key(mention.get('address')) and address_key(mention['address']) == address_key(record.get('address'))):
                district_good.append(mention)
            if elsewhere and not bad:
                text = f'AI가 적은 동네({", ".join(elsewhere)})는 기록 주소와 다른 구·시에 있는 동이에요. 정부 기록: {record.get("address") or "미기재"}'
                if not any(s['code'] == 'dong_elsewhere' and s['text'] == text for s in signals):
                    add('dong_elsewhere', text, model=mention['model'], field='address',
                        ai_value=', '.join(elsewhere), ledger_value=record.get('address'))
            if notes:
                text = f'AI가 적은 동네 이름({", ".join(notes)})이 기록 주소의 동({", ".join(sorted(record_dongs)) or "미기재"})과 달라요. 행정동과 법정동이 달라서일 수 있어요.'
                if not any(s['code'] == 'neighborhood_note' and s['text'] == text for s in signals):
                    add('neighborhood_note', text)
        if district_bad:
            checked = [field for field in checked if field != 'address']
            if any(a['model'] != d['model'] for a in district_good for d in district_bad):
                if not any(s['code'] == 'others_agree_with_ledger' and s.get('field') == 'address' for s in signals):
                    add('others_agree_with_ledger', '다른 AI가 적은 주소는 정부 인허가 기록과 같아요', field='address',
                        models=list(dict.fromkeys(m['model'] for m in district_good)))
    return signals, checked, replacement, successor
