"""공공 대장을 읽고 행정구역별로 나눈다."""

import csv
import io
import re
from pathlib import Path
from urllib.request import Request, urlopen

URL = 'https://file.localdata.go.kr/file/download/animal_hospitals/info'
COLUMNS = {
    '사업장명': 'name', '영업상태명': 'status', '폐업일자': 'closed_on',
    '인허가일자': 'licensed_on', '도로명주소': 'address',
    '지번주소': 'parcel_address', '전화번호': 'phone', '데이터갱신시점': 'updated_at',
}
PROVINCES = {
    '전라북도': '전북특별자치도', '전북': '전북특별자치도',
    '강원도': '강원특별자치도', '강원': '강원특별자치도',
    '제주도': '제주특별자치도', '제주': '제주특별자치도',
    '서울': '서울특별시', '부산': '부산광역시', '대구': '대구광역시',
    '인천': '인천광역시', '광주': '광주광역시', '대전': '대전광역시',
    '울산': '울산광역시', '세종': '세종특별자치시', '경기': '경기도',
    '충북': '충청북도', '충남': '충청남도', '전남': '전라남도',
    '경북': '경상북도', '경남': '경상남도',
}


def canonical_province(value):
    return PROVINCES.get(value, value)


def is_active(row):
    return row.get('status') in ('영업/정상', '정상', '영업', '영업중', '영업 중')


def format_phone(value):
    digits = re.sub(r'\D', '', value or '')
    if not digits:
        return None
    if len(digits) == 8:
        return digits[:4] + '-' + digits[4:]
    if digits.startswith('02') and len(digits) in (9, 10):
        return f'{digits[:2]}-{digits[2:-4]}-{digits[-4:]}'
    if len(digits) in (10, 11):
        return f'{digits[:3]}-{digits[3:-4]}-{digits[-4:]}'
    return value.strip()


def _date(value):
    value = (value or '').strip()
    if not value:
        return None
    if re.fullmatch(r'\d{8}', value):
        return f'{value[:4]}-{value[4:6]}-{value[6:]}'
    return value[:10]


def parse_ledger(content):
    reader = csv.DictReader(io.StringIO(content.decode('cp949').lstrip('\ufeff')))
    missing = set(COLUMNS) - set(reader.fieldnames or [])
    if missing:
        raise ValueError('대장에 필요한 열이 없어요: ' + ', '.join(sorted(missing)))
    rows = []
    for raw in reader:
        row = {key: (raw.get(column) or '').strip() or None for column, key in COLUMNS.items()}
        if not row['name']:
            continue
        row['address'] = row['address'] or row['parcel_address']
        for key in ('closed_on', 'licensed_on', 'updated_at'):
            row[key] = _date(row[key])
        row['phone'] = format_phone(row['phone'])
        rows.append(row)
    if not rows:
        raise ValueError('대장에 병원 기록이 없어요.')
    return rows


def read_ledger(path):
    return parse_ledger(Path(path).read_bytes())


def download_ledger(path):
    request = Request(URL, headers={
        'User-Agent': 'Mozilla/5.0', 'Referer': 'https://www.data.go.kr/',
    })
    with urlopen(request, timeout=60) as response:
        content = response.read()
    parse_ledger(content)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_bytes(content)
    temporary.replace(path)


def province_rows(rows, province):
    province = canonical_province(province)
    def belongs(row):
        parts = (row.get('address') or row.get('parcel_address') or '').split()
        if not parts:
            return False
        if parts[0] == '전남광주통합특별시' and province in ('광주광역시', '전라남도'):
            # 통합 주소는 광주 구 이름 또는 전남 시·군 이름으로 바로 이어진다.
            if len(parts) < 2:
                return False
            gwangju = parts[1] in {'동구', '서구', '남구', '북구', '광산구', '광주', '광주시', '광주광역시'}
            return gwangju if province == '광주광역시' else parts[1].endswith(('시', '군')) and not gwangju
        return canonical_province(parts[0]) == province
    return [row for row in rows if belongs(row)]


def slice_region(rows, region, parent=''):
    name = region.get('name_ko') or region.get('name', '')
    selected = province_rows(rows, name if region['level'] == 'sido' else parent)
    if region['level'] == 'sido':
        return selected
    words = name.split()
    return [row for row in selected if all(word in (row.get('address') or row.get('parcel_address') or '').split() for word in words)]
