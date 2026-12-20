"""목록과 표에서 병원별 번호와 주소를 분리한다."""

import re


PHONE_RE = re.compile(r"(?<![\d-])(?:0507[-. \t)]\d{4}[-. \t]\d{4}|0\d{1,2}[-. \t)]\d{3,4}[-. \t]\d{4}|1[568]\d{2}-\d{4})(?!\d)")
ROAD_RE = re.compile(r"([가-힣0-9]+(?:로|길))\s*(\d+)(?:-\d+)?(?![-\d가-힣])")
DISTRICT_RE = re.compile(r"(?<![가-힣a-zA-Z0-9])[가-힣]+\d?동(?:\d?가)?(?![가-힣a-zA-Z0-9])")
ADMIN_RE = re.compile(r"(?<![가-힣a-zA-Z0-9])[가-힣]+(?:\d?동(?:\d?가)?|구)(?![가-힣a-zA-Z0-9])")


def administrative_hints(value):
    words = ADMIN_RE.findall(str(value or ''))
    return list(dict.fromkeys(word for word in words
                             if word not in {'행동', '활동', '운동', '공동', '작동', '구동'}
                             and not word.endswith(('탈구', '지구'))
                             and (not word.endswith('구') or len(word) >= 3
                                  or word in {'동구', '서구', '남구', '북구', '중구'})))


def phone_key(value):
    digits = re.sub(r"\D", "", str(value or ""))
    if not digits or digits.startswith(('050', '15', '16', '18')):
        return None
    if digits.startswith("02") and len(digits) in (9, 10):
        digits = digits[2:]
    elif digits.startswith("0") and len(digits) in (10, 11):
        digits = digits[3:]
    return digits[-8:] if len(digits) >= 7 else None


def address_key(value):
    found = ROAD_RE.search(str(value or ""))
    return (found.group(1), str(int(found.group(2)))) if found else None


def address_hints(value):
    value = str(value or "")
    roads = [match.group(1) for match in ROAD_RE.finditer(value)]
    return list(dict.fromkeys([*roads, *administrative_hints(value)]))


def _clean(value):
    value = re.sub(r"\[([^\]]+)\]\(https?://[^)]+\)", r"\1", value)
    value = re.sub(r"https?://\S+", "", value)
    return re.sub(r"[*_`]+", "", value)


def _name_patterns(name):
    core = re.sub(r"\([^()]*\)", "", name or "").strip()
    choices = [core]
    for suffix in ("동물병원", "동물의료센터", "동물메디컬센터"):
        if core.endswith(suffix):
            stem = core[:-len(suffix)].strip()
            if stem:
                choices.append(suffix + " " + stem)
    result = []
    for choice in choices:
        letters = re.sub(r"[^가-힣a-zA-Z0-9]", "", choice)
        if len(letters) >= 2:
            body = r"[\s·&.]*".join(re.escape(letter) for letter in letters)
            result.append(re.compile(r"(?<![가-힣a-zA-Z0-9])" + body + r"(?![a-zA-Z0-9])", re.IGNORECASE))
    return result


def _find_names(line, patterns):
    found = []
    for entity_id, options in patterns.items():
        for pattern in options:
            found.extend((match.start(), match.end(), entity_id) for match in pattern.finditer(line))
    # 긴 이름 안에 든 짧은 이름을 별도 병원으로 세지 않는다.
    selected = []
    for candidate in sorted(set(found), key=lambda item: (-(item[1] - item[0]), item[0], str(item[2]))):
        if not any(candidate[0] < other[1] and candidate[1] > other[0] for other in selected):
            selected.append(candidate)
    return sorted(selected)


def _format_phone(value):
    digits = re.sub(r"\D", "", value)
    if digits.startswith('0507'):
        return '-'.join((digits[:4], digits[4:-4], digits[-4:]))
    if digits.startswith("02"):
        return "-".join((digits[:2], digits[2:-4], digits[-4:]))
    if digits.startswith("0"):
        return "-".join((digits[:3], digits[3:-4], digits[-4:]))
    return digits[:4] + "-" + digits[4:]


def _section_values(lines, allow_phone, anchor=0, known_roads=None, known_districts=None, known_neighborhoods=None):
    section = "\n".join(lines)
    phones = PHONE_RE.findall(section)
    phone = _format_phone(phones[0]) if allow_phone and len(phones) == 1 else None
    roads = list(dict.fromkeys(match.group(0) for match in ROAD_RE.finditer(section)
                               if known_roads is None or match.group(1) in known_roads))
    road_keys = {address_key(value) for value in roads}
    districts = administrative_hints(section)
    if known_districts is not None:
        districts = [word for word in districts if not word.endswith('구') or word in known_districts]
    if known_neighborhoods is not None:
        districts = [word for word in districts if word.endswith('구') or word in known_neighborhoods]
    districts += [word for word in (known_districts or ()) if word not in districts and re.search(
        r'(?<![가-힣a-zA-Z0-9])' + re.escape(word) + r'(?![가-힣a-zA-Z0-9])', section)]
    unique_district = len({d for d in districts if DISTRICT_RE.fullmatch(d)}) <= 1 and len({d for d in districts if d.endswith('구')}) <= 1
    if len(road_keys) == 1 and unique_district:
        address = " ".join([roads[0], *districts])
    elif not roads and districts and unique_district:
        address = ' '.join(districts)
    else:
        address = None
    start = max(0, anchor - 40)
    snippet = re.sub(r"\s+", " ", lines[0][start:]).strip(" -|#")[:160]
    return {"phone": phone, "address": address, "snippet": snippet,
            "phone_ambiguous": len(phones) > 1}


def extract_mentions(text, entities, known_roads=None, known_districts=None, known_neighborhoods=None):
    patterns = {entity["id"]: _name_patterns(entity.get("name")) for entity in entities}
    pieces = {entity_id: [] for entity_id in patterns}
    pending_id = None
    pending_lines = []
    pending_start = 0

    def flush():
        nonlocal pending_id, pending_lines, pending_start
        if pending_id is not None:
            pieces[pending_id].append(_section_values(pending_lines, True, pending_start, known_roads, known_districts, known_neighborhoods))
        pending_id, pending_lines, pending_start = None, [], 0

    for raw_line in str(text or "").splitlines():
        line = _clean(raw_line)
        found = _find_names(line, patterns)
        if found:
            flush()
            distinct = {entity_id for _, _, entity_id in found}
            if len(distinct) > 1:
                for index, (start, end, entity_id) in enumerate(found):
                    stop = found[index + 1][0] if index + 1 < len(found) else len(line)
                    pieces[entity_id].append(_section_values([line[start:stop]], False, known_roads=known_roads, known_districts=known_districts, known_neighborhoods=known_neighborhoods))
            elif "|" in line:
                pieces[found[0][2]].append(_section_values([line], True, found[0][0], known_roads, known_districts, known_neighborhoods))
            else:
                pending_id, pending_lines, pending_start = found[0][2], [line], found[0][0]
        elif pending_id is not None:
            new_item = re.match(r"^\s*(?:[-*+]|\d+[.)])\s+", line)
            field_item = re.match(r"^\s*(?:[-*+]|\d+[.)])\s*(?:주소|위치|전화|연락처|번호)\s*[:：]", line)
            if ("|" in line or re.match(r"^\s*#{1,6}\s", line)
                    or re.search(r"동물(?:병원|의료센터|메디컬센터)", line)
                    or (new_item and not field_item)):
                flush()
            elif line.strip():
                pending_lines.append(line)
    flush()

    result = {}
    for entity_id, sections in pieces.items():
        numbers = {part["phone"] for part in sections if part["phone"]}
        phone = next(iter(numbers)) if len(numbers) == 1 and not any(part["phone_ambiguous"] for part in sections) else None
        addresses = [part["address"] for part in sections if part["address"]]
        road_values = [value for value in addresses if address_key(value)]
        road_keys = {address_key(value) for value in road_values}
        if len(road_keys) == 1:
            address = road_values[0]
        elif not road_keys and len(set(addresses)) == 1:
            address = addresses[0]
        else:
            address = None
        detailed = [part for part in sections if part["phone"] or part["address"]]
        chosen = (detailed or sections)
        result[entity_id] = {"phone": phone, "address": address,
                             "snippet": chosen[0]["snippet"] if chosen else None}
    return result
