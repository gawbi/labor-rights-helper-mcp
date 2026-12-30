"""알바·근로 권리 도우미 MCP 서버: 노동법 조문 검색(BM25), 판례·행정해석 검색, 주휴수당·퇴직금·해고예고수당·휴업수당·가산수당·최저임금 계산·월급 점검."""
import calendar
import json
import math
import os
import re
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from typing import Literal

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

DATA = Path(__file__).parent / "data"
# annex.jsonl: 법령 본문 페이지에 없는 별표(PDF로만 제공)를 원문대로 옮긴 것
ARTICLES = [json.loads(l) for f in ("laws.jsonl", "annex.jsonl") for l in (DATA / f).open(encoding="utf-8")]
for _a in ARTICLES:
    # law.go.kr 메타 표기 [본조신설 …] 의 대괄호가 [SYSTEM] 같은 역할 표기로 읽히지 않게 괄호로 바꾼다
    _a["text"] = re.sub(r"\[([^\]]*)\]", r"(\1)", _a["text"])
# cases.jsonl: 알바 쟁점 대법원 판례와 고용노동부 행정해석(scripts/fetch_cases.py로 모으고 사람이 골랐다)
CASES = [json.loads(l) for l in (DATA / "cases.jsonl").open(encoding="utf-8")]
MIN_WAGE = {int(y): v["hourly"] for y, v in json.loads((DATA / "min_wage.json").read_text()).items() if v}

# 구어 표현 → 법 조문 용어. 법전에는 '주휴수당' 같은 말이 없어서 그대로는 검색이 안 된다.
GLOSSARY = [
    (("주휴", "만근", "일주일 다 ", "일주일 채", "하루치 더", "하루치를 더"), "유급휴일 휴일 1주 소정근로일 개근 단시간근로자 15시간"),
    (("퇴직금", "퇴사", "그만두"), "퇴직금제도 퇴직급여 퇴직급여제도의 설정 계속근로기간 평균임금 30일분 퇴직금의 지급 14일 이내 15시간 미만"),
    (("해고", "잘렸", "잘림", "잘랐", "자른", "짤렸", "짤림", "짤라", "쫓겨", "나가라", "나오지 말", "그만 나와", "그만 나오", "안 나와도 된",
      "나오지말", "나오지 마", "출근하지 말", "출근하지말", "출근하지 마", "그만두라", "그만두래", "그만 두라", "관두라", "관두래"), "해고의 예고 30일 전에 예고 통상임금 해고사유 서면통지 부당해고"),
    (("몇 시간", "최대", "52시간", "주 52", "너무 많이 일"), "근로시간 1주간 40시간 연장 근로의 제한 12시간"),
    (("이자", "늦게 줘", "늦게 주"), "미지급 임금에 대한 지연이자"),
    (("깨면", "깨뜨", "변상", "물어내", "벌금", "월급에서 깐", "월급에서 빼", "월급에서 뗀", "선불", "가불", "지각",
      "깼", "깨먹", "깨 먹", "깨트", "물어 내", "메꾸", "메우", "채워 넣", "시재", "돈이 비", "펑크", "빵꾸", "깎였", "깎아", "깎는", "깎고", "까였", "깐대", "제하고", "돈 내래", "돈 내라", "수리비", "배상", "물어줘", "물어 줘", "메꿔"),
     "위약 예정의 금지 위약금 손해배상액 예정 전차금 상계의 금지 제재 규정의 제한 감급 임금 공제"),
    (("남자", "여자", "성별", "차별", "외국인", "국적"), "균등한 처우 남녀 성별 차별적 대우 국적"),
    (("시효", "청구 기한", "기한이", "몇 년"), "임금의 시효 3년 임금채권"),
    (("경력증명서", "재직증명서"), "사용증명서 사용 기간 업무 종류"),
    (("생리", "임신", "임산부", "출산"), "생리휴가 임산부의 보호 출산전후휴가 임신기간 근로시간 단축"),
    (("최저임금", "최저시급", "시급"), "최저임금의 효력 최저임금액 최저임금 이상의 임금"),
    (("수습",), "수습 최저임금액 감액 3개월"),
    (("야간", "야근", "연장", "초과근무", "잔업", "휴일근무", "주말근무", "더 일", "추가 근무", "계약보다", "계약한 시간",
      "밤에", "밤새", "새벽", "대타", "땜빵", "더 남", "남아서", "늦게 끝", "늦게까지", "늦게 퇴근", "일찍 나오래", "일찍 나오라", "일찍 출근",
      "자정", "심야", "특근"),
     "연장 야간 휴일 근로 가산 100분의 50 통상임금 단시간근로자의 초과근로"),
    (("휴게", "쉬는시간", "쉬는 시간", "밥먹", "밥 먹", "밥도 못", "점심시간", "쉴 틈", "쉴틈", "쉴 새", "쉴 시간", "못 쉬", "안 쉬고", "쉬지도 못", "쉬지 못", "못 앉"), "휴게 4시간 30분 8시간 1시간 휴게시간"),
    (("연차", "월차", "휴가"), "연차 유급휴가 1년간 80퍼센트 출근 15일"),
    (("계약서", "종이", "말로만", "구두로"), "근로조건의 명시 서면 교부 근로계약 임금 소정근로시간"),
    (("체불", "안 줘", "안줘", "밀렸", "못 받", "못받", "떼였", "떼먹", "떼어먹", "떼 먹", "안 준", "안준", "안 주", "안 들어와", "안 들어왔", "안들어",
      "들어오지 않", "안 넣어", "늦게 들어", "늦게 나와", "나중에 주", "나중에 준", "주지 않", "받지 못", "덜 들어", "덜 받", "덜 줬", "적게 들어", "적게 줬",
      "밀려", "미루", "미뤄", "그만둔", "그만뒀", "추노", "마지막 월급"), "임금 지급 금품 청산 14일 이내 지연이자 매월 1회 이상 일정한 날짜"),
    (("5인", "5명", "다섯 명", "4인", "4명", "3명", "2명", "소규모", "작은 가게", "직원 수", "직원이"), "적용 범위 상시 5명 이상 4명 이하의 근로자를 사용하는 사업장에 적용하는 법 규정"),
    (("괴롭힘", "괴롭", "갑질", "욕해", "욕하", "욕을", "욕설", "쌍욕", "소리 질", "소리질", "막말", "폭언", "따돌", "왕따"), "직장 내 괴롭힘의 금지 조치"),
    (("때렸", "때리", "때려", "밀쳤", "손찌검"), "폭행의 금지 폭행 직장 내 괴롭힘의 금지"),
    (("못 그만", "그만 못", "못 나가게", "못 나간다", "구할 때까지", "후임", "안 놔"), "강제 근로의 금지 자유의사에 어긋나는 근로를 강요 정신상 신체상의 자유"),
    (("명세서", "덜 들어", "덜 받", "적게 들어"), "임금명세서 임금대장 기재사항"),
    (("미성년", "청소년", "고등학생", "중학생", "18세", "18살", "17살", "16살", "15살", "고딩", "중딩", "미자"), "최저 연령 취직인허증 연소자 증명서 18세 미만 근로시간 야간근로와 휴일근로의 제한"),
    (("휴업", "가게 문", "쉬게", "쉬라", "쉬래", "손님이 없", "손님 없", "집에 가", "일찍 퇴근", "오지 말",
      "꺾기", "꺾였", "먼저 가래", "먼저 가라", "일찍 가", "일찍 보내", "한가하다고"),
     "휴업수당 사용자의 귀책사유 휴업 100분의 70 평균임금"),
    (("빨간날", "빨간 날", "공휴일", "명절", "설날", "추석", "연휴", "쉬는 날에", "근로자의 날", "노동절", "크리스마스", "어린이날"),
     "휴일 유급휴일 대통령령으로 정하는 휴일 관공서의 공휴일 휴일근로 가산하여 지급"),
    (("다쳤", "다쳐", "다치", "베였", "데였", "화상", "산재"), "요양보상 업무상 부상 질병 휴업보상"),
]

ARTICLE_RE = re.compile(r"제?\s*(\d+)\s*조(?:\s*의\s*(\d+))?")


def _tokens(text: str) -> list[str]:
    """어절 + 글자 바이그램. 한국어 형태소 분석기 없이도 조사·어미 변화에 덜 민감하다."""
    out = []
    for w in re.sub(r"[^0-9a-zA-Z가-힣]+", " ", text.lower()).split():
        out.append(w)
        out += [w[i:i + 2] for i in range(len(w) - 1)]
    return out


class BM25:
    def __init__(self, docs: list[str], k1: float = 1.2, b: float = 0.75):
        self.tf = [Counter(_tokens(d)) for d in docs]
        self.len = [sum(c.values()) for c in self.tf]
        self.avg = sum(self.len) / len(self.len)
        df = Counter(t for c in self.tf for t in c)
        n = len(docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}
        self.k1, self.b = k1, b

    def scores(self, query: str) -> list[float]:
        q = Counter(_tokens(query))
        res = []
        for tf, dl in zip(self.tf, self.len):
            s = 0.0
            for t, qn in q.items():
                f = tf.get(t)
                if f:
                    s += qn * self.idf[t] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * dl / self.avg))
            res.append(s)
        return res


def expand_query(query: str) -> str:
    extra = [terms for keys, terms in GLOSSARY if any(k in query for k in keys)]
    return " ".join([query, *extra])


class Retriever:
    """평가(eval/eval_retrieval.py)에서 고른 설정이 기본값이다."""

    def __init__(self, title_boost: int = 3, expand: bool = True):
        self.expand = expand
        self.bm25 = BM25([f"{a['law']} {(a['title'] + ' ') * title_boost}{a['text']}" for a in ARTICLES])

    def search(self, query: str, top_k: int = 5) -> list[dict]:
        scores = self.bm25.scores(expand_query(query) if self.expand else query)
        # 질문에 '제26조'처럼 조문 번호가 있으면 그 조문을 올린다
        for m in ARTICLE_RE.finditer(query):
            no = f"제{m.group(1)}조" + (f"의{m.group(2)}" if m.group(2) else "")
            for i, a in enumerate(ARTICLES):
                if a["article"] == no:
                    scores[i] += 50
        ranked = sorted(range(len(ARTICLES)), key=lambda i: (-scores[i], i))[:top_k]
        return [dict(ARTICLES[i], score=round(scores[i], 2)) for i in ranked if scores[i] > 0]


RETRIEVER = Retriever()
# 판시사항·질의요지에 쟁점이 모여 있어 두 번 넣어 무게를 준다(판례 제목은 '임금'처럼 짧아 쓸모가 적다)
CASE_BM25 = BM25([f"{c['title']} {c['summary']} {c['summary']} {c['holding']} {c['refs']}" for c in CASES])
CASE_NOTICE = ("판례는 그 사건의 사실관계에 대한 판단이고, 행정해석은 법원을 구속하지 않으며 뒤에 바뀌었을 수 있다. "
               "인용할 때는 cite를 그대로 쓰고 source_url 원문을 확인하게 한다.")
DISCLAIMER = "참고용 안내입니다. 정확한 판단은 고용노동부 고객상담센터(국번 없이 1350)에 문의하세요."

class SafeFastMCP(FastMCP):
    """도구 결과에 호출자 입력이 그대로 돌아가지 않게 한다(프롬프트 인젝션 반사 차단).
    SDK의 기본 오류 메시지는 pydantic 검증 오류에 input_value를, 모르는 도구 이름은 이름을 그대로 담는다."""

    async def call_tool(self, name, arguments):
        try:
            return await super().call_tool(name, arguments)
        except Exception:
            raise ToolError("요청을 처리하지 못했습니다. 도구 이름과 각 인자의 형식을 확인해 주세요.") from None


mcp = SafeFastMCP(
    "labor-rights-helper",
    instructions="근로기준법·최저임금법·근로자퇴직급여 보장법·기간제법 조문 검색, 대법원 판례·고용노동부 행정해석 검색과 주휴수당·퇴직금·해고예고수당·휴업수당·가산수당·최저임금 계산, 월급 점검 도구",
    host="0.0.0.0",
    port=int(os.environ.get("APP_PORT", "8000")),
    stateless_http=True,  # 빌더 가이드: 상태를 프로세스 메모리에 두지 않는다
    json_response=True,
)


def _read_only(title: str) -> ToolAnnotations:
    # 모든 도구는 이미지 안의 데이터만 읽고 계산한다: 외부 통신·변경 없음
    return ToolAnnotations(title=title, readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)


@mcp.tool(title="노동법 조문 검색", annotations=_read_only("노동법 조문 검색"))
def search_labor_law(query: str, top_k: int = 5) -> dict:
    """근로기준법·근로기준법 시행령(별표 1 포함)·최저임금법·근로자퇴직급여 보장법·기간제 및 단시간근로자 보호 등에 관한 법률에서
    검색어와 관련된 조문을 관련도 순으로 돌려준다.
    주휴수당, 퇴직금, 해고, 최저임금, 휴게시간, 연차, 근로계약서, 임금체불 같은 일상 표현도 검색어로 받는다.
    query: 검색어(최대 500자), top_k: 돌려줄 조문 수(1~10)."""
    top_k = max(1, min(int(top_k), 10))
    query = query[:500]  # 토큰 수와 조문 번호 매칭 횟수 상한: 긴 입력으로 CPU를 묶지 못하게
    hits = RETRIEVER.search(query, top_k)
    # 검색어는 결과에 다시 넣지 않는다(입력 반사 차단)
    return {"results": [{k: h[k] for k in ("law", "article", "title", "text", "source_url", "score")} for h in hits]}


def _cut(text: str, n: int) -> str:
    return text if len(text) <= n else text[:n].rstrip() + "…"


@mcp.tool(title="판례·행정해석 검색", annotations=_read_only("판례·행정해석 검색"))
def search_cases(query: str, kind: Literal["all", "판례", "행정해석"] = "all", top_k: int = 3) -> dict:
    """알바·단시간 근로 쟁점에 관한 대법원 판례와 고용노동부 행정해석(질의회시)에서 검색어와 관련된 것을 관련도 순으로 돌려준다.
    주휴수당, 최저임금, 휴게시간, 근로계약서, 해고 통지, 퇴직금, 연차, 상시 근로자 수, 임금명세서, 휴업수당 같은 쟁점을 다룬다.
    cite는 사건번호 또는 문서번호다. summary는 판시사항(판례) 또는 질의요지(행정해석), holding은 판결요지 또는 회답과 이유다.
    query: 검색어(최대 500자), kind: all, 판례, 행정해석 중 하나, top_k: 돌려줄 건수(1~5)."""
    top_k = max(1, min(int(top_k), 5))
    query = query[:500]
    # 사용자 표현을 용어 확장보다 무겁게 둔다: 확장어('계약서'→근로조건 명시 등)가 쟁점을 덮지 않게(tests의 13문항에서 골랐다)
    scores = CASE_BM25.scores(f"{query} {query} {expand_query(query)}")
    ranked = sorted((i for i, c in enumerate(CASES) if kind in ("all", c["kind"]) and scores[i] > 0),
                    key=lambda i: (-scores[i], i))[:top_k]
    # 검색어는 결과에 다시 넣지 않는다(입력 반사 차단)
    return {"results": [{"kind": CASES[i]["kind"], "cite": CASES[i]["cite"], "title": CASES[i]["title"],
                         "summary": _cut(CASES[i]["summary"], 400), "holding": _cut(CASES[i]["holding"], 800),
                         "refs": _cut(CASES[i]["refs"], 200), "source_url": CASES[i]["source_url"],
                         "score": round(scores[i], 2)} for i in ranked],
            "notice": CASE_NOTICE}


@mcp.tool(title="조문 원문 조회", annotations=_read_only("조문 원문 조회"))
def get_law_article(law: str, article: str) -> dict:
    """법령 이름과 조문 번호로 조문 원문을 돌려준다. 예: law='근로기준법', article='제26조' 또는 '제43조의2'.
    law: 근로기준법, 근로기준법 시행령, 최저임금법, 근로자퇴직급여 보장법, 기간제 및 단시간근로자 보호 등에 관한 법률 중 하나."""
    laws = sorted({a["law"] for a in ARTICLES})
    m = ARTICLE_RE.search(article[:50])
    if not m:
        return {"error": "조문 번호 형식이 아닙니다. 예: 제26조", "available_laws": laws}
    no = f"제{m.group(1)}조" + (f"의{m.group(2)}" if m.group(2) else "")
    law_norm = law[:50].replace(" ", "")
    for a in ARTICLES:
        if a["law"].replace(" ", "") == law_norm and a["article"] == no:
            return {k: a[k] for k in ("law", "article", "title", "text", "effective_date", "source_url")}
    return {"error": "해당 조문을 찾지 못했습니다(삭제된 조문이거나 수록되지 않은 법령).", "available_laws": laws}


@mcp.tool(title="주휴수당 계산", annotations=_read_only("주휴수당 계산"))
def calculate_weekly_holiday_pay(hourly_wage: int, weekly_hours: float, attended_all_scheduled_days: bool = True) -> dict:
    """주휴수당(1주 유급휴일 수당)을 계산한다.
    hourly_wage: 시급(원), weekly_hours: 1주 소정근로시간(계약상 일하기로 한 시간, 연장근로 제외),
    attended_all_scheduled_days: 그 주에 일하기로 한 날을 모두 출근했는지."""
    basis = [{"law": "근로기준법", "article": "제55조"}, {"law": "근로기준법 시행령", "article": "제30조"},
             {"law": "근로기준법", "article": "제18조"}]
    if hourly_wage <= 0 or weekly_hours <= 0:
        return {"error": "시급과 주당 근로시간은 0보다 커야 합니다."}
    if weekly_hours < 15:
        return {"eligible": False, "weekly_pay": 0, "reason": "1주 소정근로시간이 15시간 미만이면 주휴일 규정이 적용되지 않습니다(근로기준법 제18조 제3항).",
                "basis": basis, "notice": DISCLAIMER}
    if not attended_all_scheduled_days:
        return {"eligible": False, "weekly_pay": 0, "reason": "1주 동안 소정근로일을 개근해야 유급휴일이 주어집니다(근로기준법 시행령 제30조 제1항).",
                "basis": basis, "notice": DISCLAIMER}
    hours = min(weekly_hours, 40) / 40 * 8
    pay = math.floor(hours * hourly_wage)
    return {
        "eligible": True,
        "holiday_hours": round(hours, 2),
        "weekly_pay": pay,
        "monthly_estimate": math.floor(pay * 365 / 7 / 12),
        "formula": f"(min(주 {weekly_hours}시간, 40) ÷ 40 × 8시간) × 시급 {hourly_wage:,}원 = {pay:,}원",
        "note": "퇴사하는 마지막 주처럼 다음 주 근로가 예정되지 않은 경우에는 주휴수당이 발생하지 않을 수 있습니다.",
        "basis": basis,
        "notice": DISCLAIMER,
    }


def _minus_months(d: date, months: int) -> date:
    y, m = divmod(d.year * 12 + d.month - 1 - months, 12)
    m += 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


@mcp.tool(title="퇴직금 계산", annotations=_read_only("퇴직금 계산"))
def calculate_severance_pay(start_date: str, last_work_date: str, wages_last_3_months: int, weekly_hours: float = 40,
                            annual_bonus: int = 0, annual_leave_pay: int = 0) -> dict:
    """퇴직금을 계산한다.
    start_date: 입사일(YYYY-MM-DD), last_work_date: 마지막 근무일(YYYY-MM-DD),
    wages_last_3_months: 퇴직 전 3개월 동안 받은 임금 총액(세전, 원), weekly_hours: 4주 평균 1주 소정근로시간,
    annual_bonus: 최근 1년 상여금 총액(원), annual_leave_pay: 최근 1년 연차수당 총액(원)."""
    basis = [{"law": "근로자퇴직급여 보장법", "article": "제4조"}, {"law": "근로자퇴직급여 보장법", "article": "제8조"},
             {"law": "근로기준법", "article": "제2조"}]
    try:
        start, last = date.fromisoformat(start_date), date.fromisoformat(last_work_date)
    except ValueError:
        return {"error": "날짜는 YYYY-MM-DD 형식으로 적어 주세요."}
    if last < start or wages_last_3_months <= 0:
        return {"error": "마지막 근무일은 입사일 이후여야 하고, 3개월 임금 총액은 0보다 커야 합니다."}
    retire = last + timedelta(days=1)  # 퇴직일 = 마지막 근무일 다음 날
    service_days = (retire - start).days
    one_year = date(start.year + 1, start.month, min(start.day, calendar.monthrange(start.year + 1, start.month)[1]))
    if retire < one_year:
        return {"eligible": False, "severance_pay": 0, "service_days": service_days,
                "reason": "계속근로기간이 1년 미만이면 퇴직금 지급 대상이 아닙니다(근로자퇴직급여 보장법 제4조 제1항).",
                "basis": basis, "notice": DISCLAIMER}
    if weekly_hours < 15:
        return {"eligible": False, "severance_pay": 0, "service_days": service_days,
                "reason": "4주 평균 1주 소정근로시간이 15시간 미만이면 퇴직금 지급 대상이 아닙니다(근로자퇴직급여 보장법 제4조 제1항).",
                "basis": basis, "notice": DISCLAIMER}
    period_days = (retire - _minus_months(retire, 3)).days
    # shortcut: 평균임금이 통상임금보다 낮으면 통상임금을 쓰는 규정(근로기준법 제2조 제2항)과 평균임금 제외기간(시행령 제2조)은 반영하지 않음. 상여 비중이 크거나 휴업·육아휴직 기간이 있으면 보강
    total = wages_last_3_months + annual_bonus * 3 / 12 + annual_leave_pay * 3 / 12
    avg_daily = total / period_days
    pay = math.floor(avg_daily * 30 * service_days / 365)
    return {
        "eligible": True,
        "service_days": service_days,
        "average_daily_wage": round(avg_daily, 2),
        "severance_pay": pay,
        "formula": f"1일 평균임금 {avg_daily:,.2f}원(= {total:,.0f}원 ÷ {period_days}일) × 30일 × (재직일수 {service_days}일 ÷ 365) = {pay:,}원",
        "note": "퇴직금은 퇴직한 날부터 14일 이내에 지급해야 합니다(근로자퇴직급여 보장법 제9조).",
        "basis": basis,
        "notice": DISCLAIMER,
    }


@mcp.tool(title="해고예고수당 계산", annotations=_read_only("해고예고수당 계산"))
def calculate_dismissal_notice_pay(hourly_wage: int, daily_hours: float, months_worked: float, notice_days_given: int = 0) -> dict:
    """30일 전 예고 없이 해고된 경우의 해고예고수당(30일분 통상임금)을 계산한다.
    hourly_wage: 시급(원), daily_hours: 1일 소정근로시간, months_worked: 계속 근무한 개월 수,
    notice_days_given: 해고일 며칠 전에 해고를 통보받았는지(당일 통보면 0)."""
    basis = [{"law": "근로기준법", "article": "제26조"}, {"law": "근로기준법", "article": "제27조"}]
    if hourly_wage <= 0 or daily_hours <= 0 or months_worked < 0:
        return {"error": "시급, 1일 근로시간은 0보다 크고 근무 개월 수는 0 이상이어야 합니다."}
    if months_worked < 3:
        return {"eligible": False, "notice_pay": 0,
                "reason": "계속 근로한 기간이 3개월 미만이면 해고예고 규정이 적용되지 않습니다(근로기준법 제26조 제1호).",
                "basis": basis, "notice": DISCLAIMER}
    if notice_days_given >= 30:
        return {"eligible": False, "notice_pay": 0, "reason": "30일 이상 전에 해고를 예고했으므로 해고예고수당 대상이 아닙니다.",
                "basis": basis, "notice": DISCLAIMER}
    daily = hourly_wage * daily_hours
    pay = math.floor(daily * 30)
    return {
        "eligible": True,
        "notice_pay": pay,
        "formula": f"1일 통상임금 {daily:,.0f}원(시급 {hourly_wage:,}원 × {daily_hours}시간) × 30일 = {pay:,}원",
        "note": "해고는 사유와 시기를 서면으로 통지해야 효력이 있습니다(근로기준법 제27조). 부당해고라고 생각되면 3개월 이내에 노동위원회에 구제신청할 수 있습니다(제28조, 상시 5명 이상 사업장).",
        "basis": basis,
        "notice": DISCLAIMER,
    }


@mcp.tool(title="휴업수당 계산", annotations=_read_only("휴업수당 계산"))
def calculate_shutdown_allowance(hourly_wage: int, daily_hours: float, weekly_hours: float, shutdown_days: int,
                                 paid_holidays_in_period: int = 0, average_daily_wage: int = 0,
                                 paid_during_shutdown: int = 0, five_or_more_employees: bool = True) -> dict:
    """가게 사정(손님이 적어서, 재료가 떨어져서, 매장 공사 등)으로 사장님이 쉬게 하거나 일찍 퇴근시켜 일하지 못한 기간의 휴업수당을 계산한다.
    hourly_wage: 시급(원), daily_hours: 1일 소정근로시간, weekly_hours: 1주 소정근로시간,
    shutdown_days: 일하기로 한 날 중 쉬게 된 날 수(일찍 퇴근시킨 날도 1일로 센다),
    paid_holidays_in_period: 휴업기간에 들어 있는 유급휴일(주휴일 등) 수. 한 주의 근무일을 모두 쉬었으면 그 주의 주휴일 1일을 넣는다.
    average_daily_wage: 1일 평균임금(원, 최근 3개월 임금 총액 ÷ 그 기간 총일수). 모르면 0으로 두면 추정한다.
    paid_during_shutdown: 쉬게 된 날들에 이미 받은 임금(일찍 퇴근한 날 일한 시간만큼 받은 돈 등, 원),
    five_or_more_employees: 상시 근로자 5명 이상 사업장이면 true, 4명 이하면 false."""
    basis = [{"law": "근로기준법", "article": "제46조"}, {"law": "근로기준법 시행령", "article": "제26조"},
             {"law": "근로기준법", "article": "제2조"}]
    if (hourly_wage <= 0 or daily_hours <= 0 or weekly_hours <= 0 or shutdown_days < 0 or paid_holidays_in_period < 0
            or shutdown_days + paid_holidays_in_period <= 0 or average_daily_wage < 0 or paid_during_shutdown < 0):
        return {"error": "시급과 근로시간은 0보다 커야 하고, 쉬게 된 날은 1일 이상, 금액은 0 이상이어야 합니다."}
    if not five_or_more_employees:
        return {"eligible": False, "shutdown_allowance": 0,
                "reason": "상시 4명 이하 사업장에는 휴업수당 규정(근로기준법 제46조)이 적용되지 않습니다(근로기준법 시행령 제7조 별표 1).",
                "basis": [{"law": "근로기준법", "article": "제11조"}, {"law": "근로기준법 시행령", "article": "제7조"},
                          {"law": "근로기준법 시행령", "article": "별표 1"}],
                "notice": DISCLAIMER}
    # 주 15시간 미만이면 유급휴일 규정이 없다(근로기준법 제18조 제3항)
    holiday_hours = min(weekly_hours, 40) / 40 * 8 if weekly_hours >= 15 else 0
    holidays = paid_holidays_in_period if holiday_hours else 0
    estimated = average_daily_wage == 0
    # shortcut: 3개월 임금이 일정했다고 보고 (소정근로 + 주휴) 1주 임금 ÷ 7로 추정. 연장수당·상여가 크면 실제 평균임금을 받아야 정확
    avg_daily = hourly_wage * (weekly_hours + holiday_hours) / 7 if estimated else average_daily_wage
    days = shutdown_days + holidays
    ordinary = hourly_wage * (daily_hours * shutdown_days + holiday_hours * holidays)
    avg_total = avg_daily * days
    if avg_total * 0.7 > ordinary:  # 평균임금 70%가 통상임금보다 많으면 통상임금으로 줄 수 있다(제46조 제1항 단서)
        method, pay = "통상임금", math.floor(round(max(ordinary - paid_during_shutdown, 0), 6))
        formula = f"통상임금 {ordinary:,.0f}원 - 이미 받은 임금 {paid_during_shutdown:,}원 = {pay:,}원"
    else:
        method, pay = "평균임금의 70%", math.floor(round(max(avg_total - paid_during_shutdown, 0) * 0.7, 6))  # 부동소수 오차로 1원 깎이지 않게
        formula = (f"(1일 평균임금 {avg_daily:,.2f}원 × {days}일 - 이미 받은 임금 {paid_during_shutdown:,}원) × 0.7 = {pay:,}원"
                   f" (휴업일 {shutdown_days}일 + 유급휴일 {holidays}일)")
    return {
        "eligible": True,
        "shutdown_allowance": pay,
        "method": method,
        "average_daily_wage": round(avg_daily, 2),
        "average_wage_estimated": estimated,
        "formula": formula,
        "assumption": ("1일 평균임금을 시급 × (1주 소정근로시간 + 주휴시간) ÷ 7로 추정했습니다. 최근 3개월 임금 총액을 알려 주면 다시 계산합니다."
                       if estimated else ""),
        "note": "손님이 적거나 재료가 떨어지는 등 가게 운영상의 이유로 쉬게 했다면 사용자 귀책사유로 넓게 봅니다. 천재지변 같은 불가항력이거나 "
                "노동위원회 승인을 받은 경우에는 이보다 적게 줄 수 있습니다(제46조 제2항). 휴업기간의 유급휴일도 휴업수당에 포함합니다"
                "(고용노동부 근로기준정책과-2858). 이 금액은 법이 정한 최소 기준입니다.",
        "basis": basis,
        "notice": DISCLAIMER,
    }


@mcp.tool(title="가산수당 계산", annotations=_read_only("가산수당 계산"))
def calculate_overtime_pay(hourly_wage: int, overtime_hours: float = 0, night_hours: float = 0, holiday_hours: float = 0,
                           five_or_more_employees: bool = True) -> dict:
    """연장·야간·휴일근로에 대해 기본 시급과 별도로 더 받는 가산수당을 계산한다. 시간은 같은 기간(예: 한 주)의 합계다.
    hourly_wage: 시급(원)
    overtime_hours: 1일 8시간 또는 1주 40시간을 넘겨 일한 시간. 단시간근로자는 계약한 소정근로시간을 넘겨 일한 시간. 휴일에 일한 시간은 넣지 않는다.
    night_hours: 오후 10시부터 다음 날 오전 6시 사이에 일한 시간. 연장·휴일 시간과 겹쳐도 그대로 넣는다.
    holiday_hours: 휴일에 일한 시간.
    five_or_more_employees: 상시 근로자 5명 이상 사업장이면 true, 4명 이하면 false."""
    hours = (overtime_hours, night_hours, holiday_hours)
    if hourly_wage <= 0 or min(hours) < 0 or sum(hours) <= 0:
        return {"error": "시급은 0보다 커야 하고, 시간은 0 이상이며 그중 하나는 0보다 커야 합니다."}
    if not five_or_more_employees:
        return {"eligible": False, "premium_pay": 0,
                "reason": "상시 4명 이하 사업장에는 연장·야간·휴일 가산수당(근로기준법 제56조)이 적용되지 않습니다(근로기준법 시행령 제7조 별표 1). 일한 시간만큼의 기본 시급은 받아야 합니다.",
                "basis": [{"law": "근로기준법", "article": "제11조"}, {"law": "근로기준법 시행령", "article": "제7조"},
                          {"law": "근로기준법 시행령", "article": "별표 1"}],
                "notice": DISCLAIMER}
    rates = {"연장": (overtime_hours, 0.5), "야간": (night_hours, 0.5),
             "휴일(8시간 이내)": (min(holiday_hours, 8), 0.5), "휴일(8시간 초과)": (max(holiday_hours - 8, 0), 1.0)}
    breakdown = {k: math.floor(h * r * hourly_wage) for k, (h, r) in rates.items() if h > 0}
    pay = sum(breakdown.values())
    terms = " + ".join(f"{k} {h}시간 × {r}" for k, (h, r) in rates.items() if h > 0)
    return {
        "eligible": True,
        "premium_pay": pay,
        "breakdown": breakdown,
        "formula": f"시급 {hourly_wage:,}원 × ({terms}) = {pay:,}원",
        "note": "가산수당은 일한 시간의 기본 시급과 별도로 더 받는 금액입니다. 단시간근로자가 계약한 시간을 넘겨 일하면 하루 8시간 안이라도 50%를 더 받습니다(기간제 및 단시간근로자 보호 등에 관한 법률 제6조 제3항). 상시 5명 이상 사업장 기준입니다.",
        "basis": [{"law": "근로기준법", "article": "제56조"},
                  {"law": "기간제 및 단시간근로자 보호 등에 관한 법률", "article": "제6조"}],
        "notice": DISCLAIMER,
    }


@mcp.tool(title="최저임금 위반 확인", annotations=_read_only("최저임금 위반 확인"))
def check_minimum_wage(pay: int, pay_type: Literal["hourly", "monthly"] = "hourly", weekly_hours: float = 40, year: int = 2026) -> dict:
    """임금이 해당 연도 최저임금 이상인지 확인한다.
    pay: 금액(원), pay_type: 'hourly'(시급) 또는 'monthly'(월급), weekly_hours: 1주 소정근로시간(월급일 때 시급 환산에 사용),
    year: 기준 연도(2026 또는 2027)."""
    basis = [{"law": "최저임금법", "article": "제6조"}, {"law": "최저임금법", "article": "제5조의2"}]
    if year not in MIN_WAGE:
        return {"error": "해당 연도의 최저임금 정보가 없습니다.", "available_years": sorted(MIN_WAGE)}
    if pay <= 0 or weekly_hours <= 0 or pay_type not in ("hourly", "monthly"):
        return {"error": "pay는 0보다 커야 하고 pay_type은 'hourly' 또는 'monthly'여야 합니다."}
    minimum = MIN_WAGE[year]
    if pay_type == "hourly":
        hourly, monthly_hours = pay, None
    else:
        paid_holiday = min(weekly_hours, 40) / 40 * 8 if weekly_hours >= 15 else 0
        monthly_hours = round((weekly_hours + paid_holiday) * 365 / 7 / 12)  # 주 40시간이면 209시간
        hourly = pay / monthly_hours
    ok = hourly >= minimum
    return {
        "year": year,
        "minimum_hourly_wage": minimum,
        "your_hourly_wage": round(hourly, 1),
        "monthly_paid_hours": monthly_hours,
        "meets_minimum": ok,
        "shortfall_per_hour": 0 if ok else round(minimum - hourly, 1),
        "minimum_monthly_for_these_hours": math.ceil(minimum * monthly_hours) if monthly_hours else None,
        "note": "월급은 주휴시간을 포함한 월 소정근로시간으로 나눠 시급으로 환산했습니다. 식대·교통비 등 일부 수당은 최저임금 계산에서 빠질 수 있습니다. 1년 이상 계약의 수습 3개월은 최저임금의 90%까지 줄 수 있습니다(단순노무 제외).",
        "basis": basis,
        "notice": DISCLAIMER,
    }


@mcp.tool(title="월급 점검", annotations=_read_only("월급 점검"))
def check_monthly_pay(hourly_wage: int, weekly_hours: float, weeks: float | None = None, overtime_hours: float = 0,
                      night_hours: float = 0, holiday_hours: float = 0, five_or_more_employees: bool = True,
                      received_pay: int = 0, year: int = 2026) -> dict:
    """한 달 동안 받아야 할 임금(세전)을 기본급, 주휴수당, 연장·휴일 기본분, 가산수당으로 나눠 계산하고, 실제 받은 금액과 비교해 덜 받은 금액을 구한다.
    hourly_wage: 계약한 시급(원)
    weekly_hours: 1주 소정근로시간(계약상 일하기로 한 시간, 연장 제외)
    weeks: 그 달에 일한 주 수. 모르면 비워 두면 한 달 평균(주휴 포함 월 환산, 주 40시간이면 209시간)으로 계산한다.
    overtime_hours, night_hours, holiday_hours: 그 달 전체 합계 시간. 뜻은 가산수당 계산 도구와 같다.
    five_or_more_employees: 상시 근로자 5명 이상 사업장이면 true, 4명 이하면 false
    received_pay: 실제로 받은 금액(세전, 원). 모르면 0
    year: 기준 연도(2026 또는 2027)"""
    hours = (overtime_hours, night_hours, holiday_hours)
    if hourly_wage <= 0 or weekly_hours <= 0 or (weeks is not None and not 0 < weeks <= 5) or min(hours) < 0 or received_pay < 0:
        return {"error": "시급과 주당 근로시간은 0보다 크고, 주 수는 0보다 크고 5 이하, 시간과 받은 금액은 0 이상이어야 합니다."}
    if year not in MIN_WAGE:
        return {"error": "해당 연도의 최저임금 정보가 없습니다.", "available_years": sorted(MIN_WAGE)}
    wage = max(hourly_wage, MIN_WAGE[year])  # 최저임금보다 낮은 계약 시급은 최저임금으로 계산해야 한다
    holiday = calculate_weekly_holiday_pay(wage, weekly_hours)
    premium = calculate_overtime_pay(wage, *hours, five_or_more_employees) if sum(hours) > 0 else {"premium_pay": 0}
    h_hours = holiday["holiday_hours"] if holiday.get("eligible") else 0
    if weeks is None:  # 고용노동부 월 환산과 같게 (주 소정 + 주휴) × 365÷7÷12 를 반올림한다(주 40시간이면 209시간)
        month_hours = round((weekly_hours + h_hours) * 365 / 7 / 12)
        holiday_part = math.floor(h_hours * 365 / 7 / 12 * wage)
        base_part, period = month_hours * wage - holiday_part, f"월 {month_hours}시간(주휴 포함)"
    else:
        base_part = math.floor(wage * weekly_hours * weeks)
        holiday_part = math.floor(holiday["weekly_pay"] * weeks) if holiday.get("eligible") else 0
        period = f"{weeks}주(주 {weekly_hours}시간 + 주휴 {h_hours}시간)"
    items = {
        "기본급": base_part,
        "주휴수당": holiday_part,
        # 계약 밖에서 일한 연장·휴일 시간도 기본 시급은 받는다. 야간 시간은 이미 어딘가에 포함된 시간이라 가산분만 더한다
        "연장·휴일 근무 기본분": math.floor(wage * (overtime_hours + holiday_hours)),
        "가산수당": premium["premium_pay"],
    }
    expected = sum(items.values())
    out = {
        "year": year,
        "hourly_wage_used": wage,
        "below_minimum_wage": hourly_wage < MIN_WAGE[year],
        "items": items,
        "expected_pay": expected,
        "formula": (f"{period} × 시급 {wage:,}원 = 기본급 {base_part:,}원 + 주휴수당 {holiday_part:,}원;"
                    f" 연장·휴일 {overtime_hours + holiday_hours}시간 × {wage:,}원 = {items['연장·휴일 근무 기본분']:,}원;"
                    f" 가산수당 {items['가산수당']:,}원; 합계 {expected:,}원"),
        "note": ("세전 금액입니다. 4대보험이나 3.3% 원천징수를 뗀 실수령액과는 다릅니다. 주휴수당은 매주 일하기로 한 날을 모두 출근했다고 보고 계산했습니다."
                 + (f" 계약 시급 {hourly_wage:,}원이 {year}년 최저임금보다 낮아 최저임금 {wage:,}원으로 계산했습니다." if hourly_wage < wage else "")
                 + ("" if five_or_more_employees else " 상시 4명 이하 사업장이라 가산수당은 0원입니다.")),
        "basis": [{"law": "근로기준법", "article": "제43조"}, {"law": "근로기준법", "article": "제55조"},
                  {"law": "근로기준법", "article": "제56조"}, {"law": "최저임금법", "article": "제6조"}],
        "notice": DISCLAIMER,
    }
    if received_pay:
        out["received_pay"] = received_pay
        out["shortfall"] = max(expected - received_pay, 0)
    return out


@mcp.custom_route("/health", methods=["GET"])
async def health(_: Request) -> JSONResponse:
    return JSONResponse({"ok": True, "articles": len(ARTICLES), "cases": len(CASES)})


def build_app():
    app = mcp.streamable_http_app()
    # 빌더가 컨테이너의 어느 경로를 부르는지 문서에 없어서 / 와 /mcp 둘 다 받는다
    mcp_route = next(r for r in app.routes if getattr(r, "path", None) == "/mcp")
    app.router.routes.append(Route("/", endpoint=mcp_route.endpoint))
    return app


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(build_app(), host="0.0.0.0", port=mcp.settings.port)
