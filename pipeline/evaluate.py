"""손으로 확인한 판정표와 수집 결과를 비교한다."""

import argparse
import csv
import glob
from pathlib import Path
import sys

from .build import ROOT, LABELS, build_region
from .genrank import read_json, latest_cached, validate_week
from .ledger import read_ledger


def read_cases(paths):
    if isinstance(paths, (str, Path)):
        paths = [paths]
    files = []
    for value in paths:
        path = Path(value)
        matches = sorted(path.glob('*.tsv')) if path.is_dir() else [Path(p) for p in sorted(glob.glob(str(path)))]
        files.extend(p for p in matches if p not in files)
    cases = []
    for path in files:
        if path.suffix.lower() == '.tsv':
            with path.open(encoding='utf-8-sig', newline='') as stream:
                for number, columns in enumerate(csv.reader(stream, delimiter='\t'), 1):
                    if not columns or not any(columns) or columns[0].lstrip().startswith('#'):
                        continue
                    if columns[0].strip() in ('region', 'slug') and len(columns) > 3 and columns[3].strip() in ('expected', 'verdict'):
                        continue
                    if len(columns) < 4:
                        raise ValueError(f'{path.name} {number}행에 지역, 병원 이름, 대장 이름, 기대 판정이 필요해요.')
                    slug, name, ledger_name, expected = (c.strip() for c in columns[:4])
                    cases.append({'region': slug, 'name': name, 'ledger_name': ledger_name,
                                  'expected': expected, 'note': columns[4].strip() if len(columns) > 4 else ''})
        else:
            fixtures = read_json(path)
            if isinstance(fixtures, dict):
                fixtures = fixtures.get('cases', fixtures.get('hospitals'))
            if not isinstance(fixtures, list):
                raise ValueError('정답표는 지역, 병원 이름, 기대 판정이 있는 목록이어야 해요.')
            cases.extend(fixtures)
    return cases


def compare_cases(fixtures, root=ROOT, week=None):
    root = Path(root)
    if week is not None:
        validate_week(week)
    directory = read_json(root / '.cache/regions.json')
    ledger_path = root / '.cache/ledger/animal_hospitals.csv'
    if not directory or not ledger_path.exists():
        if week is not None:
            raise ValueError('저장된 지역 목록이나 대장이 없어 대조할 수 없어요.')
        return None
    rows = read_ledger(ledger_path)
    regions = {r['slug']: r for r in directory['regions']}
    if week is not None and not any(latest_cached(root / '.cache', slug, week)
                                   for slug in {f.get('region', f.get('slug')) for f in fixtures} if slug in regions):
        raise ValueError(f'{week} 주에 저장된 정답표 지역 자료가 없어요.')
    parents = {r['id']: r['name_ko'] for r in directory['regions']}
    documents, results = {}, []
    for fixture in fixtures:
        slug = fixture.get('region', fixture.get('slug'))
        name = fixture.get('name')
        expected = fixture.get('expected', fixture.get('verdict'))
        expected_ledger = fixture.get('ledger_name', fixture.get('expected_ledger'))
        if not slug or not name or expected not in LABELS:
            raise ValueError('정답표의 지역, 병원 이름, 기대 판정을 확인해 주세요.')
        if slug not in documents:
            payload = latest_cached(root / '.cache', slug, week) if slug in regions else None
            documents[slug] = build_region(regions[slug], payload, rows, parents.get(regions[slug].get('parent_id'), '')) if payload else None
        document = documents[slug]
        found = [h for h in document['hospitals'] if h['name'] == name] if document else []
        hospital = found[0] if len(found) == 1 else None
        actual = hospital['verdict'] if hospital else None
        actual_ledger = (hospital.get('ledger') or {}).get('name') if hospital else None
        verdict_ok = actual == expected
        ledger_ok = expected_ledger in (None, '', '-') or actual_ledger == expected_ledger
        results.append({'region': slug, 'region_name': regions.get(slug, {}).get('name_ko', slug),
                        'name': name, 'expected': expected, 'actual': actual,
                        'expected_ledger': expected_ledger, 'actual_ledger': actual_ledger,
                        'signals': hospital.get('signals', []) if hospital else [],
                        'skipped': document is None, 'verdict_ok': verdict_ok, 'ledger_ok': ledger_ok,
                        'correct': document is not None and verdict_ok and ledger_ok})
    return results


def evaluate(path, root=ROOT, week=None):
    if week is not None:
        validate_week(week)
    fixtures = read_cases(path)
    if not fixtures:
        print('정답표가 없어 대조를 건너뛰어요.')
        return 0
    results = compare_cases(fixtures, root, week)
    if results is None:
        print('저장된 지역 목록이나 대장이 없어 대조를 건너뛰어요.')
        return 0
    correct = sum(r['correct'] for r in results)
    skipped = sum(r['skipped'] for r in results)
    compared = len(results) - skipped
    verdict_correct = sum(r['verdict_ok'] and not r['skipped'] for r in results)
    print('지역 | 병원 이름 | 기대 판정 | 계산한 판정 | 기대 대장 이름 | 찾은 대장 이름 | 근거')
    print('--- | --- | --- | --- | --- | --- | ---')
    for result in results:
        if result['correct']:
            continue
        fields = [result['region_name'], result['name'], LABELS[result['expected']],
                  '자료 없음' if result['skipped'] else LABELS.get(result['actual'], '병원 이름 확인 필요'),
                  result['expected_ledger'] if result['expected_ledger'] not in (None, '', '-') else '대장 이름 대조 제외',
                  result['actual_ledger'] or '찾지 못함',
                  '캐시가 없어 건너뜀' if result['skipped'] else ' / '.join(s['text'] for s in result['signals']) or '추가 근거 없음']
        print(' | '.join(str(field).replace('|', ' / ').replace('\n', ' ') for field in fields))
    print(f'판정 일치 {verdict_correct:,}건 / 대조 {compared:,}건')
    print(f'대조 {compared:,}건 중 일치 {correct:,}건, 불일치 {compared-correct:,}건, 건너뜀 {skipped:,}건')
    return int(correct != compared)


def main(argv=None):
    parser = argparse.ArgumentParser(description='손으로 확인한 정답표와 계산한 판정 및 대장 이름을 대조해요.')
    parser.add_argument('path', nargs='*', default=['tests/golden/*.tsv'], help='정답표 파일이나 폴더 경로')
    parser.add_argument('--week', help='대조할 주를 YYYY-MM-DD로 적어 주세요. 생략하면 가장 새 주를 읽어요.')
    args = parser.parse_args(argv)
    try:
        return evaluate(args.path or ['tests/golden/*.tsv'], week=args.week)
    except (ValueError, OSError) as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
