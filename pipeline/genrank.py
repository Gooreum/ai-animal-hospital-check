"""API 호출 간격과 원자료 캐시를 관리한다."""

import json
import os
import re
import time
from datetime import datetime, timezone, timedelta, date
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, quote
from urllib.request import Request, urlopen

BASE_URL = 'https://www.genrank.com/api/v2'
LEAF = 'services-pets-vets'


class FetchError(Exception):
    pass


class RateLimited(FetchError):
    pass


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return default


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False) + '\n', encoding='utf-8')
    temporary.replace(path)


def safe_slug(value):
    if not isinstance(value, str) or not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', value):
        raise ValueError('지역 식별자 형식을 확인해 주세요.')
    return value


def response_week(payload):
    week = payload.get('meta', {}).get('week_start')
    try:
        parsed = date.fromisoformat(week)
    except (TypeError, ValueError):
        raise FetchError('응답에 측정 주가 없거나 날짜 형식이 맞지 않아요.') from None
    if parsed.isoformat() != week:
        raise FetchError('측정 주의 날짜 형식이 맞지 않아요.')
    return week


def validate_week(week):
    try:
        if date.fromisoformat(week).isoformat() == week:
            return week
    except (TypeError, ValueError):
        pass
    raise ValueError('주 날짜를 YYYY-MM-DD 형식으로 확인해 주세요.')


def eligible_regions(payload):
    return [region for region in payload.get('regions', [])
            if any(leaf.get('key') == LEAF and leaf.get('published')
                   for leaf in region.get('leaves', []))]


def latest_cached(cache, slug, week=None):
    slug = safe_slug(slug)
    if week is not None:
        validate_week(week)
    root = Path(cache) / 'results'
    paths = [root / week / f'{slug}.json'] if week else sorted(root.glob(f'*/{slug}.json'), reverse=True)
    for path in paths:
        payload = read_json(path)
        if not isinstance(payload, dict):
            continue
        try:
            if response_week(payload) == path.parent.name:
                return payload
        except FetchError:
            continue
    return None


class Client:
    def __init__(self, cache, key=None, opener=urlopen, sleep=time.sleep, clock=time.monotonic):
        self.cache = Path(cache)
        self.key = key if key is not None else os.environ.get('GENRANK_API_KEY', '')
        self.opener, self.sleep, self.clock = opener, sleep, clock
        self.last_call = None
        self.stopped = False

    def _reserve(self):
        today = datetime.now(timezone(timedelta(hours=9))).date().isoformat()
        path = self.cache / 'requests.json'
        counts = read_json(path, {})
        counts = {day: count for day, count in counts.items() if day[:7] == today[:7]}
        if counts.get(today, 0) >= 100 or sum(counts.values()) >= 1000:
            self.stopped = True
            raise RateLimited('API 호출 한도에 도달해 수집을 멈췄어요.')
        counts[today] = counts.get(today, 0) + 1
        write_json(path, counts)

    def get(self, endpoint, **params):
        if self.stopped:
            raise RateLimited('이번 수집은 이미 멈췄어요.')
        if not self.key:
            raise FetchError('GENRANK_API_KEY가 없어요. 저장된 자료를 쓰려면 --offline을 붙여 주세요.')
        params['language'] = 'ko'
        request = Request(BASE_URL + endpoint + '?' + urlencode(params), headers={
            'Authorization': 'Bearer ' + self.key, 'Accept': 'application/json',
        })
        for attempt in range(2):
            if self.last_call is not None:
                self.sleep(max(0, 7 - (self.clock() - self.last_call)))
            self._reserve()
            self.last_call = self.clock()
            try:
                with self.opener(request, timeout=30) as response:
                    payload = json.load(response)
                if not isinstance(payload, dict):
                    raise ValueError('응답 형식')
                return payload
            except HTTPError as error:
                if error.code == 429:
                    self.stopped = True
                    raise RateLimited('API 호출 제한으로 수집을 멈췄어요.') from None
                if error.code < 500 or attempt:
                    raise FetchError(f'API 응답을 받지 못했어요. 상태 코드: {error.code}') from None
            except (URLError, TimeoutError, OSError, ValueError):
                if attempt:
                    raise FetchError('API 응답을 받지 못했어요. 연결 상태를 확인해 주세요.') from None

    def regions(self):
        payload = self.get('/regions')
        if not isinstance(payload.get('regions'), list):
            raise FetchError('지역 목록 형식이 맞지 않아요.')
        write_json(self.cache / 'regions.json', payload)
        return payload

    def result(self, region):
        slug = safe_slug(region['slug'])
        payload = self.get('/questions/' + quote(LEAF + '--' + slug) + '/results', region_id=region['id'])
        week = response_week(payload)
        if not isinstance(payload.get('responses'), list):
            raise FetchError('지역 답변 형식이 맞지 않아요.')
        write_json(self.cache / 'results' / week / f'{slug}.json', payload)
        return payload
