# 신경과 암 브리핑 (nerve-cancer-briefings)

렌즈 3 — 보라색. 미주신경을 출발점으로, 신경 전체와 암의 관계를 봅니다.

- 렌즈 1 적갈색: 약 자체 (Repurposing-Drugs-in-Oncology)
- 렌즈 2 녹색: 미생물·미세환경 (microbiome-cancer-briefings)
- 렌즈 3 보라색: 신경 전체, 미주신경 포함 (이 저장소)

색은 우열이나 효과의 뜻이 아니라 구분 표시입니다.

## 주간 논문 목록 (렌즈 3, 자동 수집)

매주 월요일 아침(시드니 시간) GitHub Actions가 지난 30일 동안 나온 암과 신경 논문을 모아 JSON으로 올립니다. 공개 페이지(index.html, 브리핑 HTML)는 이 작업이 건드리지 않습니다.

- 워크플로: `.github/workflows/lens3-weekly.yml` (매주 월요일 + 수동 실행)
- 스크립트: `scripts/collect_lens3.py`
- 검색 조건: `config/lens3.json` (신경 쪽 단어 하나 + 암 쪽 단어 하나, 제목·초록 기준, 제외 단어, 씨앗 논문)
- 결과
  - `data/weekly/YYYY-Www.json`: 그 주의 새 논문 (최대 50편). 논문마다 제목, 저자, 학술지, 발행일, DOI, Semantic Scholar paperId, OpenAlex id, 초록, 주소, 출처, 걸린 검색어
  - `data/seen.json`: 이미 목록에 올린 논문 (다음 주에 다시 올리지 않음)
  - `data/backlog.json`: 50편이 넘어 다음 주로 넘긴 논문 (8주가 지나면 뺌, 최대 200편)
- 두 출처 결과는 DOI로 합치고, DOI가 없으면 제목으로 합칩니다.
- 50편이 넘는 주에는 씨앗 논문을 인용한 논문, 두 출처에 모두 나온 논문, 걸린 검색어가 많은 논문, 최신 논문 순으로 넣습니다.
- API 키는 저장소 Secrets(`S2_API_KEY`, `OPENALEX_API_KEY`)에만 있고, 로그나 파일에 남지 않습니다.
- 한국어 요약과 주간 페이지는 Muse가 이 JSON의 공개 주소(raw)를 읽어 따로 만듭니다.

### 출처 표시

- 논문 정보는 [Semantic Scholar](https://www.semanticscholar.org) API (Allen Institute for AI)와 [OpenAlex](https://openalex.org) (OurResearch)에서 가져옵니다.
- OpenAlex 데이터는 CC0로 공개되어 있습니다. Semantic Scholar 데이터는 Semantic Scholar API 이용 약관을 따릅니다.
