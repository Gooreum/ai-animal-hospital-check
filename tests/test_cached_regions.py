import unittest
from pathlib import Path

from pipeline.genrank import read_json, eligible_regions, latest_cached
from pipeline.ledger import read_ledger
from pipeline.build import build_region


ROOT = Path(__file__).resolve().parents[1]


class CachedRegionTests(unittest.TestCase):
    def test_all_62_cached_regions_have_ledger_records(self):
        directory = read_json(ROOT / '.cache/regions.json')
        ledger_path = ROOT / '.cache/ledger/animal_hospitals.csv'
        if not directory or not ledger_path.exists():
            self.skipTest('지역 목록이나 대장 캐시가 없어요.')
        regions = eligible_regions(directory)
        if any(latest_cached(ROOT / '.cache', region['slug']) is None for region in regions):
            self.skipTest('전체 지역의 응답 캐시가 없어요.')
        parents = {region['id']:region['name_ko'] for region in directory['regions']}
        rows = read_ledger(ledger_path)
        self.assertEqual(len(regions), 62)
        missing = []
        for region in regions:
            document = build_region(region, latest_cached(ROOT / '.cache', region['slug']), rows,
                                    parents.get(region.get('parent_id'), ''))
            if document['ledger_missing']:
                missing.append(region['slug'])
        self.assertEqual(missing, [], '대장이 없는 지역: ' + ', '.join(missing))


if __name__ == '__main__':
    unittest.main()
