"""병원 이름을 정리하고 주소로 동명 병원을 구분한다."""

import re
from functools import lru_cache

from .extract import ROAD_RE


DECORATIONS = (
    "24시간", "24시", "동물의료센터", "동물메디컬센터", "동물종합병원",
    "종합동물병원", "동물의료원", "동물병원", "의료센터", "메디컬센터", "의료원", "병원",
)


def _without_parentheses(value):
    value = str(value or "").lower()
    while re.search(r"\([^()]*\)", value):
        value = re.sub(r"\([^()]*\)", "", value)
    return value


def _compact(value):
    return re.sub(r"[^가-힣a-z0-9]", "", str(value or "").lower())


def _base_name(name):
    value = _compact(_without_parentheses(name))
    for word in sorted(DECORATIONS, key=len, reverse=True):
        value = value.replace(word, "")
    return re.sub(r"^24", "", value)


def normalize_name(name, region_names=()):
    if isinstance(region_names, str):
        region_names = (region_names,)
    return _normalize_cached(str(name or ""), tuple(str(word) for word in (region_names or ())))


@lru_cache(maxsize=131072)
def _normalize_cached(name, region_names):
    value = _base_name(name)
    words = sorted({_compact(word) for word in region_names} - {""}, key=lambda word: (-len(word), word))
    for word in words:
        if value.startswith(word):
            value = value[len(word):]
        elif value.endswith(word):
            value = value[:-len(word)]
    return value


def _variants(name, region_names):
    normalized = normalize_name(name, region_names)
    values = {normalized}
    # 지역 이름을 지운 뒤 한 글자만 남으면 원래 이름도 대조한다.
    if len(normalized) <= 1:
        values.add(_base_name(name))
    return values - {""}


def is_active(row):
    return str(row.get("status") or "").replace(" ", "") in {
        "영업/정상", "영업", "정상", "영업중",
    }


def _hint_tokens(values):
    result = set()
    for value in values:
        result.update(re.findall(r"(?<![가-힣a-zA-Z0-9])[가-힣]+\d?동(?:\d?가)?(?![가-힣a-zA-Z0-9])|[가-힣0-9]+(?:로|길)", str(value or "")))
    return result


def _building_key(row):
    address = str(row.get("address") or "")
    found = ROAD_RE.search(address)
    if not found:
        return None
    # 다른 시군의 같은 도로명이나 다른 부번을 한 건물로 합치지 않는다.
    district = " ".join(address[:found.start()].split())
    road_number = re.sub(r"\s+", "", found.group(0))
    return district, road_number


def _same_building(candidates, name):
    keys = {_building_key(row) for row in candidates}
    if len(keys) != 1 or None in keys:
        return candidates
    exact = [row for row in candidates if _compact(row.get("name")) == _compact(name)]
    chosen = max(exact or candidates, key=lambda row: (row.get("licensed_on") or "", row.get("name") or ""))
    return [chosen]


def _select(candidates, scope, hints, name):
    active = [row for row in candidates if is_active(row)]
    preferred = active or candidates
    if len(preferred) > 1 and hints:
        scored = []
        for row in preferred:
            address = " ".join(str(row.get(key) or "") for key in ("address", "parcel_address"))
            score = sum(hint in address for hint in hints)
            scored.append((score, row))
        best = max(score for score, _ in scored)
        if best:
            preferred = [row for score, row in scored if score == best]
    if len(preferred) > 1 and active:
        preferred = _same_building(preferred, name)
    return {
        "status": "matched" if len(preferred) == 1 else "ambiguous",
        "scope": scope,
        "candidates": preferred,
        "record": preferred[0] if len(preferred) == 1 else None,
    }


def match_name(name, local_rows, province_rows, all_rows, hints=(), region_names=()):
    empty = {"status": "unknown", "scope": None, "candidates": [], "record": None}
    targets = _variants(name, region_names)
    if not targets:
        return empty
    if isinstance(hints, str):
        hints = (hints,)
    hint_words = _hint_tokens([*hints, name])
    full_name = _compact(name)
    full_exact = [row for row in local_rows if _compact(row.get("name")) == full_name]
    if any(is_active(row) for row in full_exact):
        return _select(full_exact, "local", hint_words, name)
    base_name = _base_name(name)
    base_exact = [row for row in local_rows if _base_name(row.get("name")) == base_name]
    if any(is_active(row) for row in base_exact):
        return _select(base_exact, "local", hint_words, name)
    local_pairs = [(row, _variants(row.get("name"), region_names)) for row in local_rows]
    exact = [row for row, values in local_pairs if values & targets]
    if exact:
        if full_exact and not any(is_active(row) for row in exact):
            return _select(full_exact, "local", hint_words, name)
        return _select(exact, "local", hint_words, name)
    if len(normalize_name(name, region_names)) <= 1:
        return empty
    partial = [row for row, values in local_pairs if is_active(row)
               and any(len(target) >= 2 and len(value) >= 2
                       and (target.startswith(value) or target.endswith(value)
                            or value.startswith(target) or value.endswith(target))
                       for target in targets for value in values)]
    if partial:
        # 부분 이름이 같은 병원이 여럿이면 답변의 주소만으로 확정하지 않는다.
        return _select(partial, "local", (), name)
    # 짧은 이름은 같은 이름의 다른 병원과 혼동하기 쉬워 지역 밖에서 찾지 않는다.
    if len(normalize_name(name, region_names)) <= 1:
        return empty
    outside = [row for row in province_rows if row not in local_rows
               and (_compact(row.get("name")) == full_name
                    or any(len(target) >= 3 and target in _variants(row.get("name"), region_names)
                           for target in targets))]
    if len(outside) == 1:
        return _select(outside, "province", (), name)
    return empty
