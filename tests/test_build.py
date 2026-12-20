import contextlib
import copy
import csv
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pipeline.build import build_region, counts, run, trim_snippets
from pipeline.genrank import RateLimited, read_json, write_json
from pipeline.evaluate import evaluate, compare_cases
from pipeline.ledger import COLUMNS


ROWS = json.loads((Path(__file__).parent / 'fixtures/hospitals.json').read_text())
REGION = {'id':'region-a', 'slug':'sample-region', 'level':'sigungu', 'parent_id':'parent',
          'name_ko':'마포구', 'aliases':['마포'], 'leaves':[{'key':'services-pets-vets','published':True}]}
PARENT = {'id':'parent', 'slug':'seoul', 'level':'sido', 'parent_id':None,
          'name_ko':'서울특별시', 'aliases':[], 'leaves':[]}


def payload(name='가나동물병원', text='가나동물병원', week='2026-12-13'):
    entity = {'id':'hospital-a', 'name':name, 'slug':'hospital-a', 'rank':1, 'role':'answer'}
    return {'meta':{'week_start':week, 'methodology_version':'7.1'},
            'question':{'text':'마포 동물병원 추천해 줘'},
            'models':[{'model_id':'model-a', 'name':'서비스 가'}, {'model_id':'model-b', 'name':'서비스 나'}],
            'entities':[entity],
            'responses':[{'model_id':'model-a', 'status':'ok', 'response_text':text,
                          'entities':[entity], 'citations':[]}],
            'cells_4w':{'from_week':'2026-11-22','to_week':week,
                        'cells':[{'entity_id':'hospital-a','model_id':'model-a','trials':4,'mentions':2}]}}


class BuildRegionTests(unittest.TestCase):
    def build(self, data, rows=ROWS):
        return build_region(REGION, data, rows, parent='서울특별시')

    def test_name_only_match_and_missing_values(self):
        out = self.build(payload())
        hospital = out['hospitals'][0]
        self.assertEqual(hospital['verdict'], 'match')
        self.assertEqual(hospital['checked'], ['name'])
        self.assertIsNone(hospital['mentions'][0]['phone'])
        self.assertIsNone(hospital['ledger']['closed_on'])
        self.assertEqual(hospital['weeks']['models_any'], 1)
        self.assertEqual(out['models'][1]['status'], 'missing')

    def test_closed_and_single_ai_check(self):
        hospital = self.build(payload('나래동물병원', '나래동물병원에서 진료합니다.'))['hospitals'][0]
        self.assertEqual(hospital['verdict'], 'check')
        self.assertEqual(hospital['ledger']['closed_on'], '2024-04-30')
        self.assertIn('closed', [s['code'] for s in hospital['signals']])

    def test_same_field_agreement_needed(self):
        data = payload(text='가나동물병원 02-000-0001')
        data['responses'].append({'model_id':'model-b','status':'ok','response_text':'가나동물병원 가나로 10',
                                  'entities':data['entities'], 'citations':[]})
        hospital = self.build(data)['hospitals'][0]
        self.assertEqual(hospital['verdict'], 'hold')
        data['responses'][1]['response_text'] = '가나동물병원 02-000-0000'
        hospital = self.build(data)['hospitals'][0]
        self.assertEqual(hospital['verdict'], 'check')

    def test_blank_ledger_phone_does_not_claim_difference(self):
        rows = copy.deepcopy(ROWS)
        rows[0]['phone'] = None
        hospital = self.build(payload(text='가나동물병원 02-000-0000'), rows)['hospitals'][0]
        codes = [signal['code'] for signal in hospital['signals']]
        self.assertNotIn('phone_differs', codes)
        self.assertIn('ledger_phone_blank', codes)
        self.assertEqual(hospital['checked'], ['name'])

    def test_renamed_address_retains_new_record(self):
        hospital = self.build(payload('다솜동물병원','다솜동물병원 가나로 10'))['hospitals'][0]
        self.assertEqual(hospital['verdict'], 'hold')
        self.assertIsNone(hospital['ledger'])
        self.assertEqual(hospital['address_record']['name'], '가나동물병원')

    def test_shared_address_with_original_active_record_is_not_renamed(self):
        rows = copy.deepcopy(ROWS)
        rows.append(dict(rows[0], name='다솜동물병원'))
        hospital = self.build(payload(text='가나동물병원 가나로 10'), rows)['hospitals'][0]
        self.assertNotIn('renamed_at_address', [s['code'] for s in hospital['signals']])
        self.assertEqual(hospital['verdict'], 'match')

    def test_missing_snippet_remains_null(self):
        hospital = self.build(payload(text='병원 이름이 없는 안내 문장입니다.'))['hospitals'][0]
        self.assertIsNone(hospital['mentions'][0]['snippet'])
        self.assertIn('"snippet": null', json.dumps(hospital))

    def test_unmatched_name_is_unknown(self):
        hospital = self.build(payload('없는이름동물병원','없는이름동물병원'))['hospitals'][0]
        self.assertEqual(hospital['verdict'], 'unknown')
        self.assertIsNone(hospital['ledger'])

    def test_missing_ledger_is_marked(self):
        out = self.build(payload(), [])
        self.assertTrue(out['ledger_missing'])
        self.assertEqual(out['hospitals'][0]['verdict'], 'unknown')

    def test_citation_cap_and_no_full_answer(self):
        long_text = '나래동물병원 ' + '가상 안내 문장입니다. ' * 40
        data = payload('나래동물병원', long_text)
        data['responses'][0]['citations'] = [{'url':f'https://example.invalid/{i}', 'title':f'안내 {i}'} for i in range(12)]
        data['responses'][0]['citations'].insert(0, {'url':'javascript:alert(1)', 'title':'제외할 주소'})
        out = self.build(data)
        hospital = out['hospitals'][0]
        self.assertLessEqual(len(hospital['citations']), 8)
        self.assertTrue(all(c['url'].startswith('https://') for c in hospital['citations']))
        rendered = json.dumps(out, ensure_ascii=False)
        self.assertNotIn('response_text', rendered)
        self.assertNotIn(long_text, rendered)
        self.assertIsNone(hospital['mentions'][0]['snippet'])


    def test_parenthetical_district_difference_is_note(self):
        name = '가나동물의료원 (나래동)'
        records = [dict(ROWS[0], name='가나동물의료센터',
                        address='서울특별시 마포구 가나로 10', parcel_address='서울특별시 마포구 가람동 1')]
        hospital = self.build(payload(name, name + '에서 진료합니다.'), records)['hospitals'][0]
        self.assertEqual(hospital['verdict'], 'match')
        self.assertEqual(hospital['ledger']['name'], records[0]['name'])
        self.assertIn('neighborhood_note', [signal['code'] for signal in hospital['signals']])

    def test_parenthetical_district_matches_parcel_address(self):
        name = '가나동물병원 (나래동)'
        records = [dict(ROWS[0], parcel_address='서울특별시 마포구 나래동 1')]
        hospital = self.build(payload(name, name + '에서 진료합니다.'), records)['hospitals'][0]
        self.assertEqual(hospital['verdict'], 'match')
        self.assertNotIn('address_differs', [signal['code'] for signal in hospital['signals']])

    def test_non_clinic_entity_is_left_out(self):
        region = self.build(payload('네이버 예약', '네이버 예약에서 확인하세요.'), ROWS)
        self.assertEqual(region['hospitals'], [])

    def test_parenthetical_gu_difference_with_single_ai_holds(self):
        name = '가나동물병원 (나래구)'
        records = [*ROWS, dict(ROWS[0], name='다솜병원', address='서울특별시 나래구 가나로 10')]
        hospital = self.build(payload(name, name + '에서 진료합니다.'), records)['hospitals'][0]
        self.assertEqual(hospital['verdict'], 'hold')
        self.assertIn('district_differs', [signal['code'] for signal in hospital['signals']])

    def test_replacement_address_suppresses_other_region(self):
        records = [ROWS[0], dict(ROWS[0], name='다솜나래동물병원', address='서울특별시 나래구 나래로 20')]
        hospital = self.build(payload('다솜나래동물병원', '다솜나래동물병원 가나로 10'), records)['hospitals'][0]
        codes = [signal['code'] for signal in hospital['signals']]
        self.assertIn('renamed_at_address', codes)
        self.assertNotIn('other_region', codes)
        self.assertEqual(hospital['verdict'], 'hold')

    def test_other_region_signal_mentions_shared_address_hint(self):
        records = [ROWS[0], dict(ROWS[0], name='다솜나래동물병원', address='서울특별시 나래구 다솜로 20')]
        hospital = self.build(payload('다솜나래동물병원', '다솜나래동물병원은 다솜로에서 운영해요.'), records)['hospitals'][0]
        signals = [signal for signal in hospital['signals'] if signal['code'] == 'other_region']
        self.assertEqual(len(signals), 1)
        self.assertIn('다솜로', signals[0]['text'])
        self.assertIn('답변', signals[0]['text'])

    def test_unknown_road_is_not_compared(self):
        records = [dict(ROWS[0], parcel_address='서울특별시 마포구 가람동 1')]
        data = payload(text='가나동물병원 가나로 10 나래동')
        data['responses'].append({'model_id':'model-b', 'status':'ok',
                                  'response_text':'가나동물병원 나래로 20 가람동',
                                  'entities':data['entities'], 'citations':[]})
        hospital = self.build(data, records)['hospitals'][0]
        self.assertEqual(hospital['verdict'], 'match')
        codes = [signal['code'] for signal in hospital['signals']]
        self.assertNotIn('address_differs', codes)
        self.assertNotIn('others_agree_with_ledger', codes)

    def test_full_road_agreement_with_neighborhood_note_is_match(self):
        records = [dict(ROWS[0], parcel_address='서울특별시 마포구 가람동 1')]
        data = payload(text='가나동물병원 가나로 10 나래동')
        data['responses'].append({'model_id':'model-b', 'status':'ok',
                                  'response_text':'가나동물병원 가나로 10 가람동',
                                  'entities':data['entities'], 'citations':[]})
        hospital = self.build(data, records)['hospitals'][0]
        self.assertEqual(hospital['verdict'], 'match')
        self.assertIn('address', hospital['checked'])
        self.assertNotIn('others_agree_with_ledger', [s['code'] for s in hospital['signals']])

    def test_match_counts_split_contact_without_counting_hold(self):
        cases = [
            {'verdict':'match','checked':['name']},
            {'verdict':'match','checked':['name','phone']},
            {'verdict':'match','checked':['name','address']},
            {'verdict':'match','checked':['name','phone','address']},
            {'verdict':'hold','checked':['name','phone']},
        ]
        totals = counts(cases)
        self.assertEqual(totals['match_name_only'], 1)
        self.assertEqual(totals['match_with_contact'], 3)
        self.assertEqual(totals['match'], totals['match_name_only'] + totals['match_with_contact'])


class BuildRunTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        write_json(self.root / '.cache/regions.json', {'regions':[PARENT, REGION]})
        write_json(self.root / '.cache/results/2026-12-13/sample-region.json', payload())
        path = self.root / '.cache/ledger/animal_hospitals.csv'
        path.parent.mkdir(parents=True)
        with path.open('w', encoding='cp949', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=list(COLUMNS))
            writer.writeheader()
            writer.writerow({'사업장명':'가나동물병원','영업상태명':'영업/정상',
                             '인허가일자':'2020-01-01','도로명주소':'서울특별시 마포구 가나로 10',
                             '전화번호':'02-000-0000','데이터갱신시점':'2026-12-17'})

    def execute(self, **kwargs):
        with contextlib.redirect_stdout(io.StringIO()):
            return run(root=self.root, **kwargs)

    def test_offline_has_no_network_and_same_week_replaces_history(self):
        with patch('pipeline.genrank.Client.get', side_effect=AssertionError('네트워크 금지')), \
             patch('pipeline.ledger.download_ledger', side_effect=AssertionError('네트워크 금지')):
            first = self.execute(offline=True)
            second = self.execute(offline=True)
        self.assertEqual(first['totals'], second['totals'])
        self.assertEqual(second['totals']['regions'], 1)
        self.assertEqual(second['totals']['hospitals'], 1)
        self.assertEqual(len(read_json(self.root / 'web/data/history.json')), 1)
        self.assertIn('출처: GenRank.com', json.dumps(second, ensure_ascii=False))

    def test_explicit_week_uses_older_cache_and_replaces_newer_output(self):
        write_json(self.root / '.cache/results/2026-12-20/sample-region.json',
                   payload('새이름동물병원', week='2026-12-20'))
        self.assertEqual(self.execute(offline=True)['week_start'], '2026-12-20')
        with patch('pipeline.genrank.Client.get', side_effect=AssertionError('네트워크 금지')), \
             patch('pipeline.ledger.download_ledger', side_effect=AssertionError('네트워크 금지')):
            index = self.execute(offline=True, week='2026-12-13')
        self.assertEqual(index['week_start'], '2026-12-13')
        document = read_json(self.root / 'web/data/regions/sample-region.json')
        self.assertEqual(document['hospitals'][0]['name'], '가나동물병원')
        self.assertFalse(document['stale'])

    def test_explicit_week_does_not_reuse_missing_region_cache_or_output(self):
        second_region = dict(REGION, id='region-b', slug='second-region')
        write_json(self.root / '.cache/regions.json', {'regions':[PARENT, REGION, second_region]})
        write_json(self.root / '.cache/results/2026-12-20/second-region.json', payload(week='2026-12-20'))
        self.execute(offline=True)
        index = self.execute(offline=True, week='2026-12-13')
        missing = read_json(self.root / 'web/data/regions/second-region.json')
        self.assertTrue(missing['unavailable'])
        self.assertEqual(missing['hospitals'], [])
        self.assertIsNone(missing['week_start'])
        self.assertEqual(index['totals']['hospitals'], 1)

    def test_explicit_week_partial_run_excludes_previous_summaries(self):
        second_region = dict(REGION, id='region-b', slug='second-region')
        write_json(self.root / '.cache/regions.json', {'regions':[PARENT, REGION, second_region]})
        write_json(self.root / '.cache/results/2026-12-20/second-region.json', payload(week='2026-12-20'))
        self.execute(offline=True)
        index = self.execute(offline=True, selected=['sample-region'], week='2026-12-13')
        self.assertEqual([region['slug'] for region in index['regions']], ['sample-region'])
        history = read_json(self.root / 'web/data/history.json')
        selected = next(entry for entry in history if entry['week_start'] == '2026-12-13')
        self.assertEqual(selected['totals']['hospitals'], 1)

    def test_missing_selected_week_fails_without_changing_outputs(self):
        self.execute(offline=True)
        before = {path: path.read_bytes() for path in (self.root / 'web/data').rglob('*.json')}
        with self.assertRaisesRegex(ValueError, '2026-12-06.*자료'):
            self.execute(offline=True, week='2026-12-06')
        self.assertEqual(before, {path: path.read_bytes() for path in before})

    def test_week_requires_offline_and_valid_iso_date(self):
        for week in ('2026-02-30', '20261213', '../2026-12-13', '2026-1-1'):
            with self.subTest(week=week), self.assertRaisesRegex(ValueError, 'YYYY-MM-DD'):
                self.execute(offline=True, week=week)
        with self.assertRaisesRegex(ValueError, '--offline'):
            self.execute(week='2026-12-13')

    def test_evaluate_explicit_week_selects_old_result(self):
        fixtures = [{'region':'sample-region', 'name':'가나동물병원', 'expected':'match'}]
        write_json(self.root / '.cache/results/2026-12-20/sample-region.json',
                   payload('새이름동물병원', week='2026-12-20'))
        self.assertFalse(compare_cases(fixtures, root=self.root)[0]['correct'])
        self.assertTrue(compare_cases(fixtures, root=self.root, week='2026-12-13')[0]['correct'])

    def test_evaluate_missing_week_fails_instead_of_using_latest(self):
        fixtures = [{'region':'sample-region', 'name':'가나동물병원', 'expected':'match'}]
        with self.assertRaisesRegex(ValueError, '2026-12-20.*자료'):
            compare_cases(fixtures, root=self.root, week='2026-12-20')

    def test_cache_week_mismatch_is_not_accepted_as_requested_week(self):
        write_json(self.root / '.cache/results/2026-12-20/sample-region.json', payload())
        with self.assertRaisesRegex(ValueError, '2026-12-20.*자료'):
            self.execute(offline=True, week='2026-12-20')
        fixtures = [{'region':'sample-region', 'name':'가나동물병원', 'expected':'match'}]
        with self.assertRaisesRegex(ValueError, '2026-12-20.*자료'):
            compare_cases(fixtures, root=self.root, week='2026-12-20')

    def test_evaluate_invalid_week_is_reported_even_without_cases(self):
        for week in ('2026-02-30', '../2026-12-13', '20261213'):
            with self.subTest(week=week), self.assertRaisesRegex(ValueError, 'YYYY-MM-DD'):
                evaluate(self.root / 'missing.tsv', root=self.root, week=week)

    def test_evaluate_selected_week_skips_regions_without_that_week(self):
        second_region = dict(REGION, id='region-b', slug='second-region')
        write_json(self.root / '.cache/regions.json', {'regions':[PARENT, REGION, second_region]})
        write_json(self.root / '.cache/results/2026-12-20/second-region.json', payload(week='2026-12-20'))
        fixtures = [{'region':slug, 'name':'가나동물병원', 'expected':'match'}
                    for slug in ('sample-region', 'second-region')]
        results = compare_cases(fixtures, root=self.root, week='2026-12-13')
        self.assertTrue(results[0]['correct'])
        self.assertTrue(results[1]['skipped'])
        self.assertIsNone(results[1]['actual'])

    def test_cli_passes_week_to_build_and_evaluate(self):
        from pipeline import build, evaluate as evaluation
        with patch('pipeline.build.run') as build_run:
            self.assertEqual(build.main(['--offline', '--week', '2026-12-13']), 0)
        build_run.assert_called_once_with(True, None, week='2026-12-13')
        with patch('pipeline.evaluate.evaluate', return_value=0) as evaluate_run:
            self.assertEqual(evaluation.main(['golden.tsv', '--week', '2026-12-13']), 0)
        evaluate_run.assert_called_once_with(['golden.tsv'], week='2026-12-13')

    def test_rate_limit_preserves_existing_region(self):
        self.execute(offline=True)
        path = self.root / 'web/data/regions/sample-region.json'
        old = read_json(path)
        with patch('pipeline.genrank.Client.regions', return_value={'regions':[PARENT, REGION]}), \
             patch('pipeline.genrank.Client.result', side_effect=RateLimited('호출 제한')), \
             patch('pipeline.ledger.download_ledger'):
            self.execute(offline=False)
        current = read_json(path)
        self.assertTrue(current['stale'])
        self.assertEqual(current['hospitals'], old['hospitals'])

    def test_partial_run_keeps_other_region_summary(self):
        second_region = dict(REGION, id='region-b', slug='second-region')
        write_json(self.root / '.cache/regions.json', {'regions':[PARENT, REGION, second_region]})
        write_json(self.root / '.cache/results/2026-12-13/second-region.json', payload())
        self.execute(offline=True)
        path = self.root / 'web/data/regions/second-region.json'
        before = path.read_bytes()
        index = self.execute(offline=True, selected=['sample-region'])
        self.assertEqual(index['totals']['regions'], 2)
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(len(read_json(self.root / 'web/data/history.json')), 1)

    def test_partial_old_cache_does_not_rewind_global_week(self):
        second_region = dict(REGION, id='region-b', slug='second-region')
        write_json(self.root / '.cache/regions.json', {'regions':[PARENT, REGION, second_region]})
        write_json(self.root / '.cache/results/2026-12-20/second-region.json', payload(week='2026-12-20'))
        before = self.execute(offline=True)
        self.assertEqual(before['week_start'], '2026-12-20')
        after = self.execute(offline=True, selected=['sample-region'])
        self.assertEqual(after['week_start'], '2026-12-20')
        history = read_json(self.root / 'web/data/history.json')
        self.assertEqual([entry['week_start'] for entry in history], ['2026-12-20'])

    def test_cached_regions_require_only_one_probe(self):
        second_region = dict(REGION, id='region-b', slug='second-region')
        directory = {'regions':[PARENT, REGION, second_region]}
        write_json(self.root / '.cache/regions.json', directory)
        write_json(self.root / '.cache/results/2026-12-13/second-region.json', payload())
        with patch('pipeline.genrank.Client.regions', return_value=directory), \
             patch('pipeline.genrank.Client.result', return_value=payload()) as result, \
             patch('pipeline.ledger.download_ledger'):
            self.execute(offline=False)
        self.assertEqual(result.call_count, 1)

    def test_unknown_selection_rejected(self):
        with self.assertRaisesRegex(ValueError, '대상 지역'):
            self.execute(offline=True, selected=['unlisted-region'])

    def test_evaluate_reports_match_and_mismatch(self):
        table = self.root / 'golden.json'
        write_json(table, [{'region':'sample-region', 'name':'가나동물병원', 'expected':'match'}])
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(evaluate(table, root=self.root), 0)
        self.assertIn('대조 1건 중 일치 1건', output.getvalue())
        write_json(table, [{'region':'sample-region', 'name':'가나동물병원', 'expected':'hold'}])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(evaluate(table, root=self.root), 1)

    def test_evaluate_skips_absent_cache(self):
        table = self.root / 'golden.json'
        write_json(table, [{'region':'sample-region', 'name':'가나동물병원', 'expected':'match'}])
        (self.root / '.cache/results/2026-12-13/sample-region.json').unlink()
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(evaluate(table, root=self.root), 0)
        self.assertIn('건너뜀 1건', output.getvalue())

    def test_missing_response_is_not_invented(self):
        path = self.root / '.cache/results/2026-12-13/sample-region.json'
        path.unlink()
        self.execute(offline=True)
        out = read_json(self.root / 'web/data/regions/sample-region.json')
        self.assertTrue(out['unavailable'])
        self.assertTrue(out['stale'])
        self.assertEqual(out['hospitals'], [])
        self.assertIsNone(out['week_start'])


    def test_match_split_is_written_to_index_summary_and_history(self):
        result = self.execute(offline=True)
        for counts in (result['totals'], result['regions'][0], read_json(self.root / 'web/data/history.json')[0]['totals']):
            self.assertEqual(counts['match_name_only'], 1)
            self.assertEqual(counts['match_with_contact'], 0)

    def test_missing_ledger_region_is_reported_after_build(self):
        second_region = dict(REGION, id='region-b', slug='empty-region', name_ko='나래구')
        write_json(self.root / '.cache/regions.json', {'regions':[PARENT, REGION, second_region]})
        write_json(self.root / '.cache/results/2026-12-13/empty-region.json', payload())
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            result = run(root=self.root, offline=True)
        self.assertTrue(next(region for region in result['regions'] if region['slug'] == 'empty-region')['ledger_missing'])
        self.assertIn('경고', output.getvalue())
        self.assertIn('나래구', output.getvalue().split('경고')[-1])

    def test_evaluate_tsv_compares_ledger_name(self):
        path = self.root / 'golden.tsv'
        path.write_text('# 지역과 판정\nsample-region\t가나동물병원\t다솜동물병원\tmatch\t이름 확인\n', encoding='utf-8')
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            result = evaluate(path, root=self.root)
        self.assertEqual(result, 1)
        self.assertIn('다솜동물병원', output.getvalue())
        self.assertIn('가나동물병원', output.getvalue())
        self.assertIn('불일치 1건', output.getvalue())

    def test_evaluate_tsv_matches_and_accepts_dash(self):
        path = self.root / 'golden.tsv'
        for name in ('가나동물병원', '-'):
            with self.subTest(expected_name=name):
                path.write_text(f'sample-region\t가나동물병원\t{name}\tmatch\t\n', encoding='utf-8')
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    self.assertEqual(evaluate(path, root=self.root), 0)
                self.assertIn('대조 1건 중 일치 1건', output.getvalue())

    def test_evaluate_tsv_skips_missing_region_cache(self):
        path = self.root / 'golden.tsv'
        path.write_text('sample-region\t가나동물병원\t가나동물병원\tmatch\t\n', encoding='utf-8')
        (self.root / '.cache/results/2026-12-13/sample-region.json').unlink()
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(evaluate(path, root=self.root), 0)
        self.assertIn('건너뜀 1건', output.getvalue())

    def test_evaluate_tsv_reports_signals_on_verdict_mismatch(self):
        path = self.root / 'golden.tsv'
        path.write_text('sample-region\t가나동물병원\t가나동물병원\thold\t\n', encoding='utf-8')
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(evaluate(path, root=self.root), 1)
        self.assertIn('이번 주에는 AI 하나만 이 병원을 언급했어요', output.getvalue())


if __name__ == '__main__':
    unittest.main()


class TrimSnippetsTest(unittest.TestCase):
    def test_matching_hospital_keeps_only_contact_snippets(self):
        mentions = [{'snippet': '친절하다는 후기가 있습니다.', 'phone': None, 'address': None},
                    {'snippet': '가나동물병원 02-123-4567', 'phone': '02-123-4567', 'address': None}]
        trim_snippets(mentions, 'match')
        self.assertIsNone(mentions[0]['snippet'])
        self.assertEqual(mentions[1]['snippet'], '가나동물병원 02-123-4567')

    def test_complaints_are_dropped_for_every_verdict(self):
        mentions = [{'snippet': '과잉진료있어요라고 불만을 적었습니다.', 'phone': '02-123-4567', 'address': None},
                    {'snippet': '같은 글에서 가나동물병원이 나옵니다.', 'phone': None, 'address': None}]
        trim_snippets(mentions, 'check')
        self.assertIsNone(mentions[0]['snippet'])
        self.assertIsNone(mentions[1]['snippet'])

    def test_no_overtreatment_praise_is_removed(self):
        mentions = [{'snippet': '과잉진료 없이 02-123-4567', 'phone': '02-123-4567', 'address': None}]
        trim_snippets(mentions, 'match')
        self.assertEqual(mentions[0]['snippet'], '…02-123-4567')

    def test_no_contact_removes_emergency_care_story_for_every_verdict(self):
        for verdict in ('match', 'check', 'hold', 'unknown'):
            mentions = [{'snippet':'가나동물병원은 같은 글에서 주말 응급 상담이 어려웠던 경험도 언급되어 있어요.',
                         'phone':None, 'address':None}]
            trim_snippets(mentions, verdict, '가나동물병원')
            self.assertIsNone(mentions[0]['snippet'])

    def test_negative_review_after_address_is_removed(self):
        mentions = [{'snippet':'여수동물병원(서교동, 좌수영로 32)에 대해서는 매우 부정적인 후기도 있었습니다.',
                     'phone':None, 'address':'좌수영로 32 서교동'}]
        trim_snippets(mentions, 'check', '여수동물병원')
        self.assertEqual(mentions[0]['snippet'], '여수동물병원(서교동, 좌수영로 32…')
        self.assertNotIn('부정적', mentions[0]['snippet'])

    def test_evaluation_between_name_and_contact_keeps_values_only(self):
        for praise in ('평점 4.6', '친절하고 꼼꼼하다는 평', '과잉진료 없고 저렴하다는 평', '장비는부족하지만 진심추천'):
            mentions = [{'snippet':f'가나동물병원 {praise}, 가나로 10, 02-123-4567입니다.',
                         'phone':'02-123-4567', 'address':'가나로 10'}]
            trim_snippets(mentions, 'match', '가나동물병원')
            snippet = mentions[0]['snippet']
            self.assertIsNotNone(snippet)
            self.assertIn('가나동물병원', snippet)
            self.assertIn('가나로 10', snippet)
            self.assertIn('02-123-4567', snippet)
            for word in ('어려웠', '부정적', '평점', '친절', '저렴', '추천'):
                self.assertNotIn(word, snippet)

    def test_single_sentence_and_exact_phone_format_are_preserved(self):
        mentions = [{'snippet':'가나동물병원은 친절해요. 전화 02.123.4567이며 주소는 가나로 10입니다. 다시 추천해요.',
                     'phone':'02-123-4567', 'address':'가나로 10'}]
        trim_snippets(mentions, 'hold', '가나동물병원')
        self.assertEqual(mentions[0]['snippet'], '…02.123.4567…')

    def test_long_snippet_keeps_whole_values_within_limit(self):
        mentions = [{'snippet':'가나동물병원 ' + '안내 ' * 60 + '02-123-4567 가나로 10',
                     'phone':'02-123-4567', 'address':'가나로 10'}]
        trim_snippets(mentions, 'match', '가나동물병원')
        self.assertLessEqual(len(mentions[0]['snippet']), 160)
        self.assertIn('02-123-4567', mentions[0]['snippet'])
        self.assertIn('가나로 10', mentions[0]['snippet'])

    def test_contact_not_present_in_snippet_is_not_invented(self):
        mentions = [{'snippet':'가나동물병원은 친절하다는 평이 있어요.',
                     'phone':'02-123-4567', 'address':'가나로 10'}]
        trim_snippets(mentions, 'hold', '가나동물병원')
        self.assertIsNone(mentions[0]['snippet'])

    def test_district_or_neighborhood_only_snippet_is_omitted(self):
        for address in ('달서구', '옥천동'):
            for verdict in ('match', 'check', 'hold', 'unknown'):
                with self.subTest(address=address, verdict=verdict):
                    mentions = [{'snippet': f'{address} 쪽', 'phone': None, 'address': address}]
                    trim_snippets(mentions, verdict)
                    self.assertIsNone(mentions[0]['snippet'])

    def test_phone_field_cannot_preserve_district_only_snippet(self):
        mentions = [{'snippet': '야간·응급, 달서구 쪽',
                     'phone': '02-123-4567', 'address': '달서구'}]
        trim_snippets(mentions, 'check')
        self.assertIsNone(mentions[0]['snippet'])

    def test_complete_phone_in_neighborhood_snippet_is_preserved(self):
        for phone in ('02-123-4567', '02.123.4567'):
            with self.subTest(phone=phone):
                mentions = [{'snippet': f'옥천동, 전화 {phone}',
                             'phone': '02-123-4567', 'address': '옥천동'}]
                trim_snippets(mentions, 'hold')
                self.assertIsNotNone(mentions[0]['snippet'])
                self.assertIn(phone, mentions[0]['snippet'])

    def test_road_with_building_number_is_preserved_without_phone(self):
        for address in ('가나로 10', '가나길 10-2'):
            with self.subTest(address=address):
                mentions = [{'snippet': f'주소: {address}',
                             'phone': None, 'address': address}]
                trim_snippets(mentions, 'check')
                self.assertIsNotNone(mentions[0]['snippet'])
                self.assertIn(address, mentions[0]['snippet'])

    def test_road_without_building_number_is_omitted(self):
        for address in ('가나로', '옥천동 가나길'):
            with self.subTest(address=address):
                mentions = [{'snippet': f'{address} 쪽', 'phone': None, 'address': address}]
                trim_snippets(mentions, 'check')
                self.assertIsNone(mentions[0]['snippet'])
