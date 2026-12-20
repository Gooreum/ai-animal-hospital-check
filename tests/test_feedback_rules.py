import copy
import unittest

from pipeline.build import build_region
from pipeline.extract import extract_mentions, phone_key
from pipeline.signals import recent_closure
from pipeline.verdict import classify
from test_build import ROWS, REGION, payload


class FeedbackRulesTests(unittest.TestCase):
    def hospital(self, text='가나동물병원', rows=None, second=None):
        data = payload(text=text)
        if second is not None:
            response = copy.deepcopy(data['responses'][0])
            response.update(model_id='model-b', response_text=second)
            data['responses'].append(response)
        return build_region(REGION, data, rows or ROWS, parent='서울특별시')['hospitals'][0]

    def codes(self, hospital):
        return {s['code'] for s in hospital['signals']}

    def test_same_district_neighborhood_is_note(self):
        h = self.hospital('가나동물병원 나래동')
        self.assertEqual(h['verdict'], 'match')
        self.assertIn('neighborhood_note', self.codes(h))
        self.assertNotIn('district_differs', self.codes(h))

    def test_unknown_neighborhood_is_note_not_address(self):
        h = self.hospital('가나동물병원 가상동')
        self.assertEqual(h['verdict'], 'match')
        self.assertNotIn('address_differs', self.codes(h))

    def test_other_district_neighborhood_is_weak_hold(self):
        rows = [ROWS[0], dict(ROWS[0], name='다솜병원', address='서울특별시 나래구 나래로 20 (나래동)',
                              parcel_address='서울특별시 나래구 나래동 2')]
        h = self.hospital('가나동물병원 나래동', rows, second='가나동물병원')
        self.assertEqual(h['verdict'], 'hold')
        self.assertIn('dong_elsewhere', self.codes(h))
        self.assertNotIn('district_differs', self.codes(h))
        self.assertNotIn('address_differs', self.codes(h))

    def test_neighborhood_present_in_both_districts_is_note(self):
        rows = [*ROWS[:2], dict(ROWS[0], name='다솜병원', address='서울특별시 나래구 나래로 20 (나래동)',
                              parcel_address='서울특별시 나래구 나래동 2')]
        h = self.hospital('가나동물병원 나래동', rows)
        self.assertEqual(h['verdict'], 'match')

    def test_city_name_is_compared(self):
        rows = [dict(ROWS[0], address='경기도 가람시 가나로 10'),
                dict(ROWS[0], name='다솜병원', address='경기도 나래시 나래로 20')]
        data = payload(text='가나동물병원 나래시')
        region = dict(REGION, name_ko='가람시')
        h = build_region(region, data, rows, parent='경기도')['hospitals'][0]
        self.assertIn('district_differs', self.codes(h))

    def test_hospital_and_building_name_are_not_neighborhoods(self):
        for text in ('시흥탑동물의료센터', '가나동물병원 대학동4'):
            entities = [{'id':'a', 'name': text if text.startswith('시흥') else '가나동물병원'}]
            self.assertIsNone(extract_mentions(text, entities)['a']['address'])

    def test_unknown_road_prose_is_not_address(self):
        h = self.hospital('가나동물병원 전문으로 24, 가상로 99')
        self.assertIsNone(h['mentions'][0]['address'])
        self.assertNotIn('address_differs', self.codes(h))

    def test_entrance_word_is_not_a_district(self):
        h = self.hospital('가나동물병원 가나로 10. 주차장 출입구 옆에 있습니다.')
        self.assertEqual(h['verdict'], 'match')
        self.assertNotIn('district_differs', self.codes(h))

    def test_automatic_door_does_not_hide_road_difference(self):
        h = self.hospital('가나동물병원 나래로 20 가나동. 자동 출입문이 있습니다.')
        self.assertIn('address_differs', self.codes(h))
        self.assertEqual(h['verdict'], 'hold')

    def test_registered_road_difference_is_medium(self):
        h = self.hospital('가나동물병원 나래로 20', second='가나동물병원')
        self.assertIn('address_differs', self.codes(h))
        self.assertEqual(h['verdict'], 'hold')

    def test_safe_and_representative_numbers_are_preserved_not_compared(self):
        for number in ('0507-1366-9975', '050-1234-5678', '1588-0000', '1688-0000', '1888-0000'):
            with self.subTest(number=number):
                h = self.hospital('가나동물병원 ' + number)
                self.assertEqual(h['mentions'][0]['phone'], number)
                self.assertNotIn('phone_differs', self.codes(h))
                self.assertNotIn('phone', h['checked'])
                self.assertEqual(h['verdict'], 'match')
                self.assertIsNone(phone_key(number))

    def test_partial_phone_is_not_extracted(self):
        for number in ('1366-9975', '1483-7584', '0507-1483-7584'):
            h = self.hospital('가나동물병원 ' + number)
            if not number.startswith('0507'):
                self.assertIsNone(h['mentions'][0]['phone'])
            self.assertNotIn('phone_differs', self.codes(h))

    def test_duplicate_phone_signals_group_models(self):
        h = self.hospital('가나동물병원 02-000-0001', second='가나동물병원 02-000-0001')
        signals = [s for s in h['signals'] if s['code'] == 'phone_differs']
        self.assertEqual(len(signals), 1)
        self.assertEqual(signals[0]['models'], ['model-a', 'model-b'])
        self.assertIn('서비스 가, 서비스 나', signals[0]['text'])
        self.assertEqual(h['verdict'], 'hold')

    def test_duplicate_road_signals_ignore_spaces(self):
        h = self.hospital('가나동물병원 나래로 20', second='가나동물병원 나래로20')
        signals = [s for s in h['signals'] if s['code'] == 'address_differs']
        self.assertEqual(len(signals), 1)
        self.assertEqual(signals[0]['models'], ['model-a', 'model-b'])

    def test_dong_in_district_name_does_not_erase_address(self):
        rows = [dict(ROWS[0], address='서울특별시 강동구 가나로 10 (성내동)',
                     parcel_address='서울특별시 강동구 성내동 1'),
                dict(ROWS[0], name='다솜병원', address='서울특별시 강동구 나래로 20 (성내동)',
                     parcel_address='서울특별시 강동구 성내동 2')]
        data = payload(text='가나동물병원 강동구 나래로 20 성내동')
        h = build_region(dict(REGION, name_ko='강동구'), data, rows, parent='서울특별시')['hospitals'][0]
        self.assertIn('address_differs', self.codes(h))
        self.assertIsNotNone(h['mentions'][0]['address'])

    def test_old_missing_future_closures_hold(self):
        for closed in ('2009-01-01', None, '2027-01-01'):
            rows = [dict(ROWS[0], status='폐업', closed_on=closed)]
            h = self.hospital(rows=rows)
            self.assertEqual(h['verdict'], 'hold')
            self.assertIn('old_closed_record', self.codes(h))
            self.assertNotIn('closed', self.codes(h))

    def test_outside_region_recent_closure_is_old_record(self):
        rows = [dict(ROWS[0], status='폐업', closed_on='2024-01-01',
                     address='서울특별시 나래구 가나로 10')]
        h = self.hospital(rows=rows)
        self.assertEqual(h['verdict'], 'hold')
        self.assertIn('old_closed_record', self.codes(h))

    def test_five_year_boundary_uses_ledger_update(self):
        self.assertTrue(recent_closure('2021-12-17', '2026-12-17'))
        self.assertFalse(recent_closure('2021-12-16', '2026-12-17'))
        self.assertTrue(recent_closure('2019-02-28', '2024-02-29'))
        self.assertFalse(recent_closure('2024-01-01', None))

    def test_successor_uses_closed_ledger_address_even_without_ai_address(self):
        rows = [dict(ROWS[0], status='폐업', closed_on='2024-01-01'),
                dict(ROWS[0], name='다솜병원', phone='02-000-0001', licensed_on='2025-01-01')]
        h = self.hospital(rows=rows)
        self.assertEqual(h['verdict'], 'check')
        self.assertIn('successor_at_address', self.codes(h))
        self.assertEqual(h['successor']['name'], '다솜병원')
        self.assertEqual(h['successor']['phone'], '02-000-0001')

    def test_same_road_in_other_district_is_not_successor(self):
        rows = [dict(ROWS[0], status='폐업', closed_on='2024-01-01'),
                dict(ROWS[0], name='다솜병원', address='서울특별시 나래구 가나로 10')]
        h = self.hospital(rows=rows)
        self.assertNotIn('successor_at_address', self.codes(h))
        self.assertNotIn('successor', h)

    def test_all_signals_have_known_weight(self):
        h = self.hospital('가나동물병원 나래로 20 02-000-0001')
        self.assertTrue(h['signals'])
        self.assertTrue(all(s['weight'] in {'strong', 'medium', 'weak', 'note'} for s in h['signals']))

    def test_support_only_does_not_escalate(self):
        self.assertEqual(classify(['single_ai', 'no_reopen', 'others_agree_with_ledger']), 'match')

    def test_medium_pairs_and_notes(self):
        self.assertEqual(classify(['phone_differs', 'address_differs']), 'check')
        self.assertEqual(classify(['district_differs']), 'hold')
        self.assertEqual(classify(['district_differs', 'single_ai']), 'hold')
        self.assertEqual(classify(['district_differs', 'others_agree_with_ledger']), 'check')
        self.assertEqual(classify(['dong_elsewhere', 'others_agree_with_ledger']), 'hold')
        self.assertEqual(classify(['neighborhood_note', 'ledger_phone_blank']), 'match')
        self.assertEqual(classify(['phone_differs', 'neighborhood_note']), 'hold')
        self.assertEqual(classify(['old_closed_record', 'single_ai', 'no_reopen']), 'hold')


if __name__ == '__main__':
    unittest.main()
