# 외부 자산과 사용 범위

- Pretendard Variable 1.3.9: 길형진 제작. SIL Open Font License 1.1로 배포된 글꼴을 수정 없이 사용했다. 원본은 https://github.com/orioncactus/pretendard/tree/v1.3.9 이며, 라이선스는 fonts/OFL.txt에 있다.
- 화면의 아이콘과 icon.svg: 이 웹 화면에 맞춰 작성한 인라인 SVG다. 외부 아이콘 묶음이나 실존 로고를 사용하지 않았다.
- 사진과 생성 이미지는 사용하지 않았다.
- 지역별 AI 답변 일부는 GenRank.com 자료다. 인허가 기록은 행정안전부 지방행정 인허가 데이터다. 화면마다 측정 주와 갱신일을 표시한다.

# 실행과 확인

웹 서버에서는 지역별 JSON 파일을 필요할 때 읽는다. 다음 명령으로 로컬에서 열 수 있다.

```sh
python3 -m http.server 8000 --directory web
```

index.html을 파일로 열었을 때 로컬 자료 묶음이 없으면 웹 서버 실행 방법을 안내한다. data-bundle.js는 저장소에 포함하지 않는다. 웹 서버에서는 이 묶음을 요청하지 않는다.

파일로 여는 동작을 로컬에서 확인할 때만 아래 명령으로 묶음을 만든다. 자료가 바뀌면 다시 만들어야 한다.

```sh
python3 web/pack-data.py
```

브라우저 시험과 촬영에는 Playwright가 설치된 폴더를 PW_ROOT로 지정한다.

```sh
PW_ROOT=/path/to/playwright-folder node web/test-web.mjs
PW_ROOT=/path/to/playwright-folder ROUND=2 node web/shot.mjs
```

문의 주소는 config.js의 issueUrl에 넣는다. 빈 값이면 문의 링크를 표시하지 않는다.
