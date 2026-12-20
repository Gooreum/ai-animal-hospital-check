import json
import unittest
from pathlib import Path

from pipeline.names import match_name, normalize_name
from pipeline.extract import address_key, extract_mentions, phone_key
from pipeline.verdict import classify


ROWS = json.loads((Path(__file__).parent / 'fixtures/hospitals.json').read_text())


def row(name, address='서울특별시 마포구 가나로 10', status='영업/정상'):
    return dict(ROWS[0], name=name, address=address, status=status)


class NameTests(unittest.TestCase):
    def test_normalization(self):
        self.assertEqual(normalize_name('24시 마포 가나 동물메디컬센터 (가나동)', ('마포',)), '가나')
        self.assertEqual(normalize_name('24시 GaNa 동물종합병원'), 'gana')
        self.assertEqual(normalize_name('가나 종합동물병원'), '가나')

    def test_short_decorations_do_not_match(self):
        for name in ('24시 동물병원', '가 동물병원'):
            with self.subTest(name=name):
                self.assertEqual(match_name(name, ROWS, ROWS, ROWS)['status'], 'unknown')

    def test_two_letter_exact_is_allowed(self):
        result = match_name('가나동물병원', ROWS[:1], ROWS, ROWS)
        self.assertEqual(result['status'], 'matched')
        self.assertEqual(result['record']['name'], '가나동물병원')

    def test_two_letter_edge_match_requires_one_local_active_candidate(self):
        rows = [row('가나나래동물병원')]
        self.assertEqual(match_name('가나동물병원', rows, rows, rows)['status'], 'matched')
        self.assertEqual(match_name('가나동물병원', [], rows, rows)['status'], 'unknown')

    def test_three_letter_containment_is_local_only(self):
        rows = [row('가나다라동물병원')]
        self.assertEqual(match_name('가나다동물병원', rows, rows, rows)['status'], 'matched')
        self.assertEqual(match_name('가나다동물병원', [], rows, rows)['status'], 'unknown')

    def test_exact_precedes_containment(self):
        exact = row('가나다동물병원')
        result = match_name('가나다동물병원', [row('가나다라동물병원'), exact], [], [])
        self.assertEqual(result['record'], exact)

    def test_active_preferred(self):
        active, closed = row('가나동물병원'), row('가나동물병원', status='폐업')
        self.assertEqual(match_name('가나동물병원', [closed, active], [], [])['record'], active)

    def test_multiple_active_are_ambiguous(self):
        result = match_name('우리동물병원', ROWS[2:], ROWS[2:], ROWS)
        self.assertEqual(result['status'], 'ambiguous')
        self.assertIsNone(result['record'])

    def test_parenthesis_is_address_hint(self):
        result = match_name('우리동물병원(효자동)', ROWS[2:], ROWS[2:], ROWS)
        self.assertEqual(result['status'], 'matched')
        self.assertIn('효자동', result['record']['address'])

    def test_hint_disambiguates_active_rows(self):
        result = match_name('우리동물병원', ROWS[2:], ROWS[2:], ROWS, hints=('나래로',))
        self.assertEqual(result['status'], 'matched')
        self.assertIn('나래로', result['record']['address'])

    def test_fallback_scope(self):
        records = [row('가나다동물병원', '서울특별시 나래구 가나로 10')]
        self.assertEqual(match_name('가나다동물병원', [], records, records)['scope'], 'province')
        self.assertEqual(match_name('가나다동물병원', [], [], records)['status'], 'unknown')


    def test_single_character_exact_is_local_only(self):
        records = [row('가 동물병원')]
        self.assertEqual(match_name('가 동물의료센터', records, records, records)['record'], records[0])
        self.assertEqual(match_name('가 동물병원', [], records, records)['status'], 'unknown')
        self.assertEqual(match_name('가 동물병원', [row('가나다동물병원')], [], [])['status'], 'unknown')

    def test_decoration_only_never_matches_even_identical_record(self):
        records = [row('24시 동물병원')]
        self.assertEqual(match_name('24시 동물병원', records, records, records)['status'], 'unknown')

    def test_new_decorations_and_leading_24(self):
        for name in ('24시 가나동물의료원', '24시간 가나의료원', '24가나동물의료센터'):
            with self.subTest(name=name):
                self.assertEqual(normalize_name(name), '가나')
        self.assertEqual(normalize_name('가나24동물병원'), '가나24')

    def test_region_alias_inside_name_is_preserved(self):
        self.assertEqual(normalize_name('가람마포나래동물병원', ('마포',)), '가람마포나래')
        self.assertEqual(normalize_name('마포가람동물병원', ('마포',)), '가람')
        self.assertEqual(normalize_name('가람동물병원 마포', ('마포',)), '가람')

    def test_full_name_wins_before_alias_normalization(self):
        exact = row('가람 동물병원')
        records = [row('마포가람동물병원', '서울특별시 마포구 나래로 20'), exact]
        self.assertEqual(match_name('가람동물병원', records, [], [], region_names=('마포',))['record'], exact)

    def test_full_name_matches_when_region_removal_leaves_one_character(self):
        records = [row('가람온 동물메디컬센터')]
        self.assertEqual(match_name('가람온 동물메디컬센터', records, [], [], region_names=('가람',))['record'], records[0])

    def test_region_alias_leaving_one_character_keeps_original_variant(self):
        records = [row('가람온 동물병원')]
        self.assertEqual(match_name('가람온 동물의료센터', records, [], [], region_names=('가람',))['record'], records[0])

    def test_two_character_middle_containment_is_not_match(self):
        records = [row('다라가나마바동물병원')]
        self.assertEqual(match_name('가나동물병원', records, [], [])['status'], 'unknown')

    def test_partial_candidates_at_different_addresses_remain_unresolved(self):
        records = [row('가나나래동물병원'), row('가나다솜동물병원', '서울특별시 마포구 나래로 20')]
        self.assertNotEqual(match_name('가나동물병원', records, [], [])['status'], 'matched')

    def test_district_prefix_matches_local_suffix(self):
        records = [row('가나동물병원', '서울특별시 마포구 가나로 10 (나래동)')]
        self.assertEqual(match_name('나래동 가나동물병원', records, [], [])['record'], records[0])

    def test_same_road_and_building_records_choose_literal_name(self):
        exact = dict(row('24시 가람동물병원'), licensed_on='2020-01-01')
        newer = dict(row('가람동물의료센터'), licensed_on='2025-01-01')
        result = match_name('24시 가람동물병원', [newer, exact], [], [])
        self.assertEqual(result['record'], exact)

    def test_same_road_and_building_records_choose_latest_license(self):
        older = dict(row('가람동물병원'), licensed_on='2020-01-01')
        newer = dict(row('가람동물의료센터'), licensed_on='2025-01-01')
        self.assertEqual(match_name('가람동물의료원', [older, newer], [], [])['record'], newer)

    def test_different_building_numbers_do_not_merge(self):
        records = [row('가람동물병원'), row('가람동물의료센터', '서울특별시 마포구 가나로 20')]
        self.assertEqual(match_name('가람동물의료원', records, [], [])['status'], 'ambiguous')

    def test_province_short_name_requires_literal_equality(self):
        records = [row('가나동물병원', '서울특별시 나래구 가나로 10')]
        self.assertEqual(match_name('가나동물병원', [], records, records)['scope'], 'province')
        self.assertEqual(match_name('가나동물의료센터', [], records, records)['status'], 'unknown')

    def test_province_multiple_candidates_not_matched_by_hint(self):
        records = [row('가나다동물병원'), row('가나다동물병원', '서울특별시 나래구 나래로 20')]
        result = match_name('가나다동물병원', [], records, records, hints=('나래로',))
        self.assertNotEqual(result['status'], 'matched')

    def test_partial_multiple_candidates_stay_ambiguous_even_with_hint(self):
        records = [row('북가나동물병원'), row('가나남동물병원', '서울특별시 마포구 나래로 20')]
        result = match_name('가나동물병원', records, [], [], hints=('가나로',))
        self.assertEqual(result['status'], 'ambiguous')
        self.assertIsNone(result['record'])

    def test_unstripped_name_precedes_shared_single_character_alias(self):
        exact_base = row('가람온동물병원', '서울특별시 마포구 나래로 20')
        records = [exact_base, row('온동물병원')]
        result = match_name('가람온동물의료원', records, [], [], hints=('가나로',), region_names=('가람',))
        self.assertEqual(result['record'], exact_base)

    def test_same_road_name_in_different_cities_is_not_one_building(self):
        records = [dict(row('가나다동물병원', '경기도 가람시 가나로 10'), licensed_on='2020-01-01'),
                   dict(row('가나다동물의료센터', '경기도 나래시 가나로 10'), licensed_on='2025-01-01')]
        result = match_name('가나다동물의료원', records, [], [])
        self.assertEqual(result['status'], 'ambiguous')
        self.assertIsNone(result['record'])

    def test_romanization_is_not_invented(self):
        self.assertEqual(match_name('가나동물병원', [row('gana동물병원')], [], [])['status'], 'unknown')


class ExtractTests(unittest.TestCase):
    entities = [{'id':'a', 'name':'가나동물병원'}, {'id':'b', 'name':'나래동물병원'}]

    def test_single_list_item(self):
        out = extract_mentions('- **가나 동물병원**: 가나로 10, 02-000-0000', self.entities)
        self.assertEqual(out['a']['phone'], '02-000-0000')
        self.assertEqual(address_key(out['a']['address']), ('가나로', '10'))

    def test_multiline_sections_keep_own_number(self):
        text = '### 가나동물병원\n주소: 가나로 10\n전화: 02-000-0000\n### 나래동물병원\n전화: 02-000-0001'
        out = extract_mentions(text, self.entities)
        self.assertEqual(out['a']['phone'], '02-000-0000')
        self.assertEqual(out['b']['phone'], '02-000-0001')

    def test_two_hospitals_in_line_no_phone(self):
        out = extract_mentions('가나동물병원과 나래동물병원: 02-000-0000', self.entities)
        self.assertIsNone(out['a']['phone'])
        self.assertIsNone(out['b']['phone'])

    def test_two_numbers_in_section_no_phone(self):
        out = extract_mentions('가나동물병원\n02-000-0000 또는 02-000-0001', self.entities)
        self.assertIsNone(out['a']['phone'])

    def test_markdown_table_isolated(self):
        text = '| 병원 | 주소 | 전화 |\n|---|---|---|\n| 가나동물병원 | 가나로 10 | 02-000-0000 |\n| 나래동물병원 | 나래로 20 | 02-000-0001 |'
        out = extract_mentions(text, self.entities)
        self.assertEqual(out['a']['phone'], '02-000-0000')
        self.assertEqual(out['b']['phone'], '02-000-0001')

    def test_representative_number(self):
        out = extract_mentions('가나동물병원 1588-0000', self.entities)
        self.assertEqual(out['a']['phone'], '1588-0000')

    def test_snippet_is_bounded(self):
        out = extract_mentions('가나동물병원 ' + '진료 안내입니다. ' * 40, self.entities)
        self.assertLessEqual(len(out['a']['snippet']), 160)

    def test_missing_phone_is_null(self):
        out = extract_mentions('가나동물병원에서 진료합니다.', self.entities)
        self.assertIsNone(out['a']['phone'])
        self.assertIn('"phone": null', json.dumps(out['a']))

    def test_english_suffix_does_not_match_longer_name(self):
        entities = [{'id':'a', 'name':'가나동물병원W'}]
        matched = extract_mentions('가나동물병원W 02-000-0000', entities)
        unrelated = extract_mentions('가나동물병원West 02-000-0001', entities)
        self.assertEqual(matched['a']['phone'], '02-000-0000')
        self.assertIsNone(unrelated['a']['phone'])

    def test_ambiguous_line_does_not_erase_separate_clear_number(self):
        text = '가나동물병원과 나래동물병원 02-000-0001\n가나동물병원 02-000-0000'
        out = extract_mentions(text, self.entities)
        self.assertEqual(out['a']['phone'], '02-000-0000')
        self.assertIsNone(out['b']['phone'])

    def test_hospital_name_and_prose_are_not_districts(self):
        entities = [{'id':'a', 'name':'가람동물병원'}]
        out = extract_mentions('가람동물병원에서 진료를 찾는다면 전화하세요.', entities)
        self.assertIsNone(out['a']['address'])

    def test_parenthetical_district_is_preserved(self):
        entities = [{'id':'a', 'name':'우리동물병원(효자동)'}]
        out = extract_mentions('우리동물병원 (효자동3가): 진료 안내입니다.', entities)
        self.assertEqual(out['a']['address'], '효자동3가')

    def test_address_uses_main_building_number(self):
        self.assertEqual(address_key('서울특별시 마포구 가나로 10-2'), address_key('가나로 10'))
        self.assertNotEqual(address_key('가나로 10'), address_key('나래로 10'))

    def test_prose_words_are_not_addresses(self):
        texts = (
            '가나동물병원은 탈구 수술을 해요.',
            '가나동물병원은 출구 근처에 있어요.',
            '가나동물병원에서 행동 상담을 받아요.',
            '가나동물병원은 대구 지역에서 찾을 수 있어요.',
            '가나동물병원은 진건지구 근처에 있어요.',
            '가나동물병원은 수술 전문으로 24시간 진료해요.',
            '가나동물병원은 자체적으로 24시간 운영해요.',
        )
        for text in texts:
            with self.subTest(text=text):
                out = extract_mentions(text, self.entities)
                self.assertIsNone(out['a']['address'])

    def test_multiple_neighborhoods_in_general_description_are_not_one_address(self):
        out = extract_mentions('가나동물병원은 가람동, 나래동 주민이 이용해요.', self.entities)
        self.assertIsNone(out['a']['address'])

    def test_phone_comparison_ignores_area_prefix(self):
        self.assertEqual(phone_key('02-000-0000'), phone_key('0000000'))
        self.assertIsNone(phone_key(None))


class VerdictTests(unittest.TestCase):
    def verdict(self, codes, **kwargs):
        return classify([{'code':code, 'text':'확인 근거'} for code in codes], **kwargs)

    def test_rules(self):
        cases = [
            ([], {}, 'match'),
            (['closed'], {'active':False}, 'hold'),
            (['closed','no_reopen'], {'active':False}, 'check'),
            (['closed','single_ai'], {'active':False}, 'check'),
            (['closed','renamed_at_address'], {'active':False}, 'hold'),
            (['phone_differs'], {}, 'hold'),
            (['address_differs'], {}, 'hold'),
            (['phone_differs','others_agree_with_ledger'], {}, 'check'),
            (['address_differs','others_agree_with_ledger'], {}, 'check'),
            (['phone_differs','address_differs'], {}, 'check'),
            (['renamed_at_address'], {}, 'hold'),
            (['other_region'], {}, 'hold'),
            ([], {'ambiguous':True}, 'hold'),
            ([], {'matched':False}, 'unknown'),
            (['ledger_phone_blank'], {}, 'match'),
            (['single_ai'], {}, 'match'),
            (['closed','closed'], {'active':False}, 'hold'),
        ]
        for codes, kwargs, expected in cases:
            with self.subTest(codes=codes, kwargs=kwargs):
                self.assertEqual(self.verdict(codes, **kwargs), expected)

    def test_ambiguous_prevents_assertive_verdict(self):
        self.assertEqual(self.verdict(['phone_differs','others_agree_with_ledger'], ambiguous=True), 'hold')

    def test_nonactive_record_is_not_match(self):
        self.assertEqual(self.verdict([], active=False), 'hold')


if __name__ == '__main__':
    unittest.main()
