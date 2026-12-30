# 알바·근로 권리 도우미 MCP 서버

아르바이트생과 사회초년생의 근로 권리 질문에 **법 조문 근거와 금액 계산**으로 답하는 MCP 서버입니다.
근로기준법, 근로기준법 시행령, 최저임금법, 근로자퇴직급여 보장법, 기간제 및 단시간근로자 보호 등에 관한 법률의 조문 327개와
근로기준법 시행령 별표 1(상시 4명 이하 사업장에 적용하는 규정)을 담고 있습니다(국가법령정보센터, 2026-12-11 기준 현행).
알바 쟁점에 관한 대법원 판례 30건과 고용노동부 행정해석 59건도 골라 넣었습니다.

## 도구

| 도구 | 하는 일 |
|---|---|
| `search_labor_law` | 일상 표현으로 관련 조문 검색 (BM25 + 구어→법률 용어 사전) |
| `get_law_article` | 법령명과 조문 번호로 원문 조회 |
| `search_cases` | 대법원 판례와 고용노동부 행정해석 검색 (사건번호·문서번호, 판시사항·질의요지, 판결요지·회답, 원문 주소) |
| `calculate_weekly_holiday_pay` | 주휴수당 |
| `calculate_severance_pay` | 퇴직금 |
| `calculate_dismissal_notice_pay` | 해고예고수당 |
| `calculate_overtime_pay` | 연장·야간·휴일 가산수당 (상시 4명 이하 사업장은 미적용) |
| `calculate_shutdown_allowance` | 휴업수당: 평균임금 70%와 통상임금 중 법이 정한 쪽, 휴업기간 유급휴일 포함 (상시 4명 이하 사업장은 미적용) |
| `check_minimum_wage` | 최저임금 위반 여부 (2026년 10,320원, 2027년 10,700원) |
| `check_monthly_pay` | 월급 점검: 받아야 할 한 달 임금(기본급, 주휴, 연장·휴일 기본분, 가산수당)과 덜 받은 금액 |

## 실행

```bash
uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python server.py                 # Streamable HTTP, 포트 8000, 경로 / 와 /mcp
.venv/bin/python tests/test_server.py      # 계산 검증 + MCP 왕복 테스트
docker build -t labor-rights-helper . && docker run -p 8000:8000 labor-rights-helper
```

푸시마다 GitHub Actions가 위 테스트와 아래 검증셋 평가를 돌려, 검증셋 Recall@5가 0.80으로 나오는지 확인합니다. [![test](https://github.com/gawbi/labor-rights-helper-mcp/actions/workflows/test.yml/badge.svg)](https://github.com/gawbi/labor-rights-helper-mcp/actions/workflows/test.yml)

## 검색 설정 평가

AutoRAG처럼 같은 질문셋으로 검색 설정 조합을 비교해 가장 좋은 설정을 골랐습니다.
`eval/qa.jsonl`(개발용 36문항)으로 튜닝했고, `eval/qa_holdout.jsonl`(튜닝에 쓰지 않은 검증용 30문항)으로 성능을 확인합니다.

```bash
.venv/bin/python eval/eval_retrieval.py eval/qa_holdout.jsonl
```

| 설정 (검증셋 30문항) | Recall@3 | Recall@5 | MRR |
|---|---|---|---|
| 어절 BM25 | 0.10 | 0.10 | 0.07 |
| 어절+글자 바이그램 BM25 | 0.30 | 0.40 | 0.22 |
| + 구어→법률 용어 사전 + 조문 제목 가중 (채택) | **0.77** | **0.80** | **0.66** |

기간제법 26개 조문을 더한 뒤(v1.2) 다시 잰 값입니다. 더하기 전에는 Recall@5 0.83, MRR 0.68이었습니다.

## 데이터

- 법령 원문: 국가법령정보센터(law.go.kr). 법령은 저작권법 제7조에 따라 보호 대상이 아닙니다.
- 최저임금: 고용노동부 고시 보도자료 (`data/min_wage.json`에 출처 URL)
- 다시 받기: `python3 -I scripts/fetch_laws.py data/raw data/laws.jsonl`
- 별표 1은 법령 본문 페이지에 없고 PDF로만 제공돼 `data/annex.jsonl`에 원문대로 옮겼습니다(개정 2026. 12. 7.).
- 판례와 행정해석: 국가법령정보센터의 대법원 판례와 중앙부처 1차 해석(고용노동부) 공개 화면에서 쟁점별 검색어로 모은 뒤,
  알바 쟁점과 먼 것(산업안전, 파견, 공공부문 사업 등)과 뒤 판례로 기준이 바뀐 것(2013 통상임금 전원합의체)을 사람이 뺐습니다.
  판례는 판시사항, 판결요지, 참조조문만, 행정해석은 질의요지, 회답, 이유, 관련법령만 담고 담당자 연락처는 넣지 않습니다.
  판결은 저작권법 제7조에 따라 보호 대상이 아닙니다. 행정해석은 법원을 구속하지 않고 뒤에 바뀌었을 수 있어 도구 결과에 그 안내를 붙입니다.
  다시 받기: `python3 -I scripts/fetch_cases.py data/raw/cases data/cases.jsonl` (뺀 목록은 스크립트의 `EXCLUDE`)

이 서버의 답은 참고용입니다. 정확한 판단은 고용노동부 고객상담센터(1350)에 문의하세요.
