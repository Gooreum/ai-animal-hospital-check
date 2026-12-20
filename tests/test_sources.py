import csv
import io
import json
import tempfile
import unittest
from pathlib import Path
from datetime import datetime, timezone, timedelta
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlparse

from pipeline.genrank import Client, FetchError, RateLimited, latest_cached, response_week, write_json
from pipeline.ledger import COLUMNS, province_rows, read_ledger, slice_region


class LedgerTests(unittest.TestCase):
    def test_cp949_required_columns_and_missing_values(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'ledger.csv'
            with path.open('w', encoding='cp949', newline='') as stream:
                writer = csv.DictWriter(stream, fieldnames=list(COLUMNS))
                writer.writeheader()
                writer.writerow({'사업장명':'가나동물병원', '영업상태명':'영업/정상',
                                 '인허가일자':'20200101', '지번주소':'서울특별시 마포구 가나동 1',
                                 '데이터갱신시점':'2026-12-17 10:00:00'})
            record = read_ledger(path)[0]
            self.assertEqual(record['address'], '서울특별시 마포구 가나동 1')
            self.assertEqual(record['licensed_on'], '2020-01-01')
            self.assertIsNone(record['phone'])
            self.assertIsNone(record['closed_on'])
            self.assertEqual(record['updated_at'], '2026-12-17')

    def test_missing_column_names_are_reported(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'ledger.csv'
            path.write_bytes('사업장명\n가나동물병원\n'.encode('cp949'))
            with self.assertRaisesRegex(ValueError, '전화번호'):
                read_ledger(path)

    def test_historical_province_names(self):
        for old, current in [('전라북도','전북특별자치도'), ('강원도','강원특별자치도'), ('제주도','제주특별자치도')]:
            with self.subTest(old=old):
                rows = [{'address': old + ' 가나시 가나로 10'}, {'address': current + ' 가나시 나래로 20'}]
                self.assertEqual(len(province_rows(rows, current)), 2)
                self.assertEqual(len(province_rows(rows, old)), 2)

    def test_first_token_and_region_words(self):
        rows = [
            {'address':'경기도 성남시 분당구 가나로 10'},
            {'address':'경기도 성남시 수정구 가나로 10'},
            {'address':'서울특별시 가나구 성남시 분당구길 10'},
        ]
        region = {'name_ko':'성남시 분당구', 'level':'sigungu'}
        self.assertEqual(slice_region(rows, region, '경기도'), rows[:1])

    def test_empty_region_is_empty(self):
        region = {'name_ko':'가나시', 'level':'sigungu'}
        self.assertEqual(slice_region([], region, '경기도'), [])

    def test_parcel_fallback_in_region(self):
        rows = [{'address':None, 'parcel_address':'전라북도 전주시 효자동 1'}]
        region = {'name_ko':'전주시', 'level':'sigungu'}
        self.assertEqual(slice_region(rows, region, '전북특별자치도'), rows)


    def test_merged_province_separates_city_districts_from_counties(self):
        rows = [
            {'address':'전남광주통합특별시 북구 가나로 10'},
            {'address':'전남광주통합특별시 광산구 나래로 20'},
            {'address':'전남광주통합특별시 목포시 가나로 30'},
            {'address':'전남광주통합특별시 순천시 나래로 40'},
            {'address':'전남광주통합특별시 화순군 가나로 50'},
            {'address':'경기도 광주시 가나로 60'},
        ]
        self.assertEqual(province_rows(rows, '광주광역시'), rows[:2])
        self.assertEqual(province_rows(rows, '전라남도'), rows[2:5])
        self.assertEqual(slice_region(rows, {'level':'sigungu','name_ko':'목포시'}, '전라남도'), rows[2:3])
        self.assertEqual(slice_region(rows, {'level':'sido','name_ko':'광주광역시'}), rows[:2])

    def test_merged_province_parcel_fallback(self):
        rows = [{'address':None, 'parcel_address':'전남광주통합특별시 여수시 가나동 10'}]
        self.assertEqual(slice_region(rows, {'level':'sigungu','name_ko':'여수시'}, '전라남도'), rows)


class FakeClock:
    def __init__(self):
        self.now = 0
        self.waits = []

    def __call__(self):
        return self.now

    def sleep(self, duration):
        self.waits.append(duration)
        self.now += duration


def response(value):
    return io.BytesIO(json.dumps(value).encode())


class GenrankTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.cache = Path(self.directory.name)
        self.clock = FakeClock()
        self.requests = []

    def client(self, results):
        values = iter(results)

        def opener(request, timeout):
            self.requests.append(request)
            value = next(values)
            if isinstance(value, Exception):
                raise value
            return response(value)

        return Client(self.cache, key='test-only-value', opener=opener,
                      sleep=self.clock.sleep, clock=self.clock)

    def test_language_and_spacing(self):
        client = self.client([{'regions':[]}, {'regions':[]}])
        client.get('/regions')
        client.get('/regions')
        self.assertGreaterEqual(sum(self.clock.waits), 7)
        self.assertEqual(parse_qs(urlparse(self.requests[0].full_url).query)['language'], ['ko'])
        self.assertEqual(self.requests[0].get_header('Authorization').split()[-1], 'test-only-value')

    def test_429_stops_without_retry(self):
        client = self.client([HTTPError('https://example.invalid', 429, 'limit', {}, None)])
        with self.assertRaises(RateLimited):
            client.get('/regions')
        with self.assertRaises(RateLimited):
            client.get('/regions')
        self.assertEqual(len(self.requests), 1)

    def test_server_error_retried_once(self):
        client = self.client([HTTPError('https://example.invalid', 503, 'busy', {}, None), {'ok':True}])
        self.assertEqual(client.get('/regions'), {'ok':True})
        self.assertEqual(len(self.requests), 2)
        self.assertGreaterEqual(sum(self.clock.waits), 7)

    def test_connection_error_does_not_expose_key(self):
        error = URLError('test-only-value')
        client = self.client([error, error])
        with self.assertRaises(FetchError) as caught:
            client.get('/regions')
        self.assertEqual(len(self.requests), 2)
        self.assertNotIn('test-only-value', str(caught.exception))
        for path in self.cache.rglob('*'):
            if path.is_file():
                self.assertNotIn('test-only-value', path.read_text())

    def test_authentication_error_not_retried(self):
        client = self.client([HTTPError('https://example.invalid', 401, 'test-only-value', {}, None)])
        with self.assertRaises(FetchError):
            client.get('/regions')
        self.assertEqual(len(self.requests), 1)

    def test_missing_key_never_calls_opener(self):
        with patch.dict('os.environ', {'GENRANK_API_KEY':''}):
            client = Client(self.cache, key='', opener=lambda *args, **kwargs: self.fail('요청하면 안 됩니다'))
            with self.assertRaisesRegex(FetchError, 'GENRANK_API_KEY'):
                client.get('/regions')

    def test_daily_budget_stops_before_request(self):
        today = datetime.now(timezone(timedelta(hours=9))).date().isoformat()
        write_json(self.cache / 'requests.json', {today:100})
        client = self.client([])
        with self.assertRaises(RateLimited):
            client.get('/regions')
        self.assertEqual(self.requests, [])

    def test_monthly_budget_stops_before_request(self):
        today = datetime.now(timezone(timedelta(hours=9))).date().isoformat()
        other = today[:8] + ('02' if today[-2:] == '01' else '01')
        write_json(self.cache / 'requests.json', {other:1000})
        client = self.client([])
        with self.assertRaises(RateLimited):
            client.get('/regions')
        self.assertEqual(self.requests, [])

    def test_response_week_determines_cache_directory(self):
        payload = {'meta':{'week_start':'2026-12-13'}, 'responses':[]}
        client = self.client([payload])
        client.result({'slug':'sample-region', 'id':'sample-id'})
        self.assertTrue((self.cache / 'results/2026-12-13/sample-region.json').is_file())
        self.assertEqual(latest_cached(self.cache, 'sample-region'), payload)

    def test_invalid_cache_is_ignored(self):
        write_json(self.cache / 'results/2026-12-20/sample-region.json', {'meta':{'week_start':'2026-12-13'}})
        self.assertIsNone(latest_cached(self.cache, 'sample-region'))
        with self.assertRaises(FetchError):
            response_week({'meta':{'week_start':'../outside'}})

    def test_week_missing_does_not_write_result(self):
        client = self.client([{'responses':[]}])
        with self.assertRaises(FetchError):
            client.result({'slug':'sample-region', 'id':'sample-id'})
        self.assertFalse((self.cache / 'results').exists())


if __name__ == '__main__':
    unittest.main()
