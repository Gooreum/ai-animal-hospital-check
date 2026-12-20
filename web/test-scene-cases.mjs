// 주마다 달라지는 자료 조건을 재현한다. 원본 자료 파일은 바꾸지 않는다.
export function sceneCases(source, active) {
  const original = source.hospitals.find(h => h.ledger && h.mentions.length) || source.hospitals[0];
  const hospital = () => structuredClone(original);
  const region = h => ({ ...structuredClone(source), hospitals: Array.isArray(h) ? h : [h], ledger_missing: false });
  const signal = (code, field, h) => ({ code, field, model: h.mentions[0].model, weight: 'strong', text: '정부 기록과 함께 확인하세요.' });
  const closed = hospital();
  closed.signals = [signal('closed', 'status', closed)];
  closed.ledger = { ...closed.ledger, status: '폐업', closed_on: source.week_start };
  closed.mentions.forEach(m => { m.snippet = null; m.phone = null; m.address = null; });
  delete closed.successor;
  const successor = structuredClone(closed);
  successor.id += '-successor';
  successor.name += ' (같은 주소 기록 확인)';
  successor.successor = { ...active };
  const noDate = structuredClone(closed);
  noDate.ledger.closed_on = null;
  const different = hospital();
  different.signals = [signal('address_differs', 'address', different)];
  different.mentions = [{ ...different.mentions[0], phone: null, address: active.address,
    snippet: different.name + '(' + active.address + ')' }];
  different.citations = [];
  const cited = structuredClone(different);
  cited.citations = [{ model: cited.mentions[0].model, url: 'https://example.org/record', title: '주소를 확인한 글', domain: 'example.org' }];
  const formatted = structuredClone(different);
  const quotedPhone = (active.phone || '02-000-0000').replaceAll('-', '.');
  formatted.mentions[0].phone = active.phone || '02-000-0000';
  formatted.mentions[0].snippet = formatted.name + ' ' + quotedPhone;
  formatted.signals = [signal('phone_differs', 'phone', formatted)];
  const renamed = hospital();
  renamed.signals = [signal('renamed_at_address', 'address', renamed)];
  renamed.verdict = 'check';
  renamed.address_record = { ...active };
  const other = hospital();
  other.signals = [signal('other_region', 'address', other)];
  other.mentions.forEach(m => { m.address = null; m.snippet = null; });
  const direct = hospital();
  direct.name = active.name;
  direct.ledger = { ...active };
  direct.mentions = [{ ...direct.mentions[0], phone: active.phone || '02-000-0000', address: null, snippet: null }];
  direct.signals = [signal('phone_differs', 'phone', direct)];
  const noCheck = hospital();
  noCheck.verdict = 'match';
  noCheck.signals = [];
  return [
    { name: '폐업 사례의 후속 기록 우선 선택', scene: 1, region: region([closed, successor]), heading: successor.name,
      include: ['같은 주소의 영업 기록을 볼 수 있어요.', 'AI가 든 병원 이름과 폐업일'], omitted: true },
    { name: '후속 기록 없는 폐업 사례 안내', scene: 1, region: region(closed), heading: closed.name,
      include: ['정부 기록의 폐업일을 볼 수 있어요.'], exclude: ['같은 주소의 영업 기록'], omitted: true },
    { name: '폐업일 미기재 안내', scene: 1, region: region(noDate), include: ['폐업일은 적혀 있지 않아요.'], exclude: ['폐업일을 볼 수'] },
    { name: '주소만 다른 사례와 줄인 구절의 밑줄', scene: 2, region: region(different),
      include: ['AI가 적은 번호나 주소가 정부 기록과 달라요', 'AI가 적은 값과 정부 기록의 값을 나란히 볼 수 있어요.'],
      exclude: ['근거로 든 글', '두 번호'], underlines: [active.address] },
    { name: '인용 목록이 있는 사례 안내', scene: 2, region: region(cited), include: ['AI가 근거로 든 글도 살펴볼 수 있어요.'] },
    { name: '구절 속 전화번호 구분자가 다른 경우의 밑줄', scene: 2, region: region(formatted),
      include: ['AI가 적은 값과 정부 기록의 값'], quoteUnderlines: [quotedPhone] },
    { name: '같은 주소 사례에서 판정 미룸을 단정하지 않음', scene: 3, region: region(renamed),
      include: ['주소로 찾은 정부 기록의 이름'], exclude: ['판정을 미룬', '현재 기록'] },
    { name: 'AI 주소가 없는 다른 지역 사례 안내', scene: 4, region: region(other),
      include: ['질문한 동네와 정부 기록의 주소'], exclude: ['AI가 적은 동네'] },
    { name: '번호만 입력한 직접 확인 안내', scene: 5, region: region(direct),
      include: ['입력한 번호를 정부 기록과 비교한 결과'], exclude: ['번호와 주소'] },
    { name: '직접 확인할 정부 기록이 없는 경우', scene: 5, region: { ...region(direct), ledger_missing: true },
      include: ['정부 기록을 준비하지 못했어요'], exclude: ['비교한 결과를 볼 수'] },
    { name: '확인 필요 병원이 없는 지역 안내', scene: 6, region: region(noCheck), check: 0,
      include: ['이 동네에서 확인한 병원 수', '다른 동네는 첫 화면에서 검색'], exclude: ['측정하지 않는 지역 안내를 볼 수'],
      mainIncludes: ['이번 주는 가기 전에 꼭 확인할 곳이 없어요'] },
    { name: '이번 주 사례가 없을 때 안내', scene: 1, region: region([]), include: ['이번 주에는 이런 사례가 없어요'], exclude: ['폐업일을 볼 수'] }
  ];
}
