"""알바 쟁점에 관한 대법원 판례와 고용노동부 행정해석(중앙부처 1차 해석)을 law.go.kr 공개 화면에서 모아 cases.jsonl로 쓴다.

Usage: python3 -I scripts/fetch_cases.py <raw_dir> <out_jsonl> [--offline]
--offline: raw_dir에 저장한 HTML만 다시 파싱한다.
판례는 판시사항, 판결요지, 참조조문만, 행정해석은 질의요지와 회답만 쓴다(담당자 연락처 등은 넣지 않는다).
"""
import html
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

BASE = "https://www.law.go.kr"
UA = "Mozilla/5.0 (compatible; law-corpus-fetcher)"

# 쟁점별 대법원 판례 본문 검색어. 결과 중 대법원 판결 상위 PREC_PER_QUERY건을 쓴다.
PREC_QUERIES = [
    "주휴수당 최저임금", "주휴수당 단시간근로자", "최저임금 수습", "상시 사용하는 근로자 수 산정",
    "휴게시간 대기시간 근로시간", "근로자 해당 여부 종속적인 관계", "해고예고수당", "해고사유 서면통지",
    "시용 본채용 거부", "퇴직금 분할 약정", "포괄임금제", "연차휴가 1년 기간제", "위약 예정 연수비",
    "통상임금 고정성", "퇴직금 계속근로기간", "임금 전액 지급 상계", "연장근로 가산임금 단시간근로자",
    # v1.5에서 넓힌 쟁점
    "휴업수당 사용자의 귀책사유", "근로시간 작업 준비 교육시간", "손해배상 임금 공제 근로자 동의", "임금 지급 지연 퇴직 금품청산",
    "연차휴가 미사용 수당", "근로자의 날 유급휴일", "사업장 쪼개기 하나의 사업", "근로계약 기간 갱신 기대권",
    "직장 내 괴롭힘", "최저임금 산입 범위", "단시간근로자 초과근로", "야간근로 가산임금",
    "아르바이트", "편의점 종업원", "학원 강사 근로자", "배달 근로자 해당", "최저임금 미달 고의", "근로계약서 미작성",
    "해고 문자메시지 서면",
]
PREC_PER_QUERY = 2
PREC_CASE_NOS = ["2004다29736", "2016다243078", "2021다246545", "2007다90760", "2011다42324", "2008다6052",
                 "2020다247190", "2021다227100", "2020도16541", "2011다112391", "2015두41401", "2020다300299", "2018도965",
                 "2014다49074", "2002다62432", "2018다239110"]
# 행정해석 검색어. 결과 중 고용노동부 해석 상위 EXPC_PER_QUERY건을 쓴다(2015년 이후).
EXPC_QUERIES = [
    "주휴수당", "단시간근로자 주휴", "초단시간 근로자", "최저임금 수습", "휴게시간", "상시근로자 수 산정",
    "해고예고", "퇴직금 단시간", "단시간근로자 연장근로 가산", "근로조건 서면 명시", "아르바이트",
    "임금명세서", "야간근로 가산", "연차휴가 1년 계약", "임금 지급 지연", "근로계약서 미작성",
    "위약 예정", "임금 공제", "휴업수당", "최저임금 산입", "퇴직금 15시간", "주휴일 결근",
    # v1.5에서 넓힌 쟁점
    "휴업수당 단시간", "조기퇴근", "근로자의 날", "공휴일 유급휴일 단시간", "관공서 공휴일 5인 미만", "근로시간 교육",
    "근로시간 준비시간", "손해배상 임금", "금품청산", "연차휴가 단시간근로자", "연차휴가 미사용 수당", "수습 최저임금 감액",
    "임금 지급일", "주휴수당 소정근로시간 변경", "단시간근로자 초과근로", "최저임금 주휴수당", "근로계약 서면 교부",
    "연소근로자", "18세 미만", "임금 직접 지급", "상시근로자 수 판단", "주휴일 근로", "휴일근로 가산", "대체공휴일",
    "편의점", "음식점", "카페", "배달", "학원 강사", "지각 공제", "유니폼 착용 시간", "마감 청소", "퇴직 통보 30일",
    "물품 파손 배상", "최저임금 고지", "임금체불 진정", "쪼개기 계약", "주 15시간 미만 계약", "근로시간 기록",
    "퇴직 마지막 주 주휴수당",
]
EXPC_PER_QUERY = 3
# 검토 후 뺀 항목: 알바 쟁점과 거리가 먼 것(파견, 산업안전, 공공부문 사업, 특수 직종 등)과
# 뒤 판례로 기준이 바뀐 것(2013 통상임금 전원합의체는 2024 전원합의체로 고정성 기준 폐기)
EXCLUDE = {
    "prec-209681", "prec-201892", "prec-84857", "prec-239897", "prec-621909", "prec-237583", "prec-616499",
    "prec-231917", "prec-211087", "prec-238041", "prec-226867", "prec-166720", "prec-239473", "prec-166372",
    "prec-197951", "prec-209199", "prec-226009",
    "expc-16808", "expc-22984", "expc-16914", "expc-30448", "expc-16510", "expc-2334", "expc-2320", "expc-16796",
    "expc-18566", "expc-30586", "expc-23512", "expc-16794", "expc-18408", "expc-18404", "expc-16660", "expc-15580",
    "expc-15250", "expc-16694", "expc-16714", "expc-18548", "expc-30548", "expc-30538", "expc-30442", "expc-16124",
    "expc-15396", "expc-16098", "expc-2286533", "expc-16730", "expc-16588", "expc-16768", "expc-16786", "expc-15138",
    "expc-14892", "expc-16486", "expc-30444", "expc-15346", "expc-15592", "expc-16702", "expc-16610", "expc-16902", "expc-15586", "expc-2314",
    # v1.5 검토에서 뺀 것(2021 재직자 상여금 해석 expc-16668은 2024 전원합의체로 바뀜)
    "prec-198087", "prec-211793", "prec-235589", "prec-231447", "prec-226147", "prec-237043", "prec-211803",
    "expc-2724051", "expc-16626", "expc-16732", "expc-18488", "expc-26918", "expc-280352", "expc-16696",
    "expc-22508", "expc-2724169", "expc-17090", "expc-16536", "expc-16596", "expc-16718", "expc-16668",
    "expc-29670", "expc-15908", "expc-17110", "expc-2724167", "expc-16604", "expc-16566", "expc-30204",
    "expc-30436", "expc-30176", "expc-18400", "expc-18402", "expc-16916", "expc-16918", "expc-16860",
    "expc-18396",
    "prec-190410", "prec-228269", "prec-207145", "prec-207489", "prec-605067", "expc-16658", "expc-15328",
    "expc-22324", "expc-16644", "expc-16652", "expc-18406", "expc-27024", "expc-17206", "expc-16562",
    "expc-30254", "expc-24562", "expc-30236", "expc-16690", "expc-16830", "expc-16584", "expc-16838",
    "expc-24554", "expc-23540", "expc-30150", "expc-361182", "expc-23606", "expc-17150", "expc-23642",
    "expc-30592", "expc-23640", "expc-30172", "expc-18484", "expc-16630", "expc-16900",
    "expc-23298", "expc-16620", "expc-14896", "expc-14954", "expc-16856", "expc-16368", "expc-30218", "expc-30450", "expc-30618", "expc-17066",
    "expc-16526", "expc-16452", "expc-22560", "expc-14906", "expc-17248", "expc-30406", "expc-30166", "expc-30168", "expc-26878",
    "expc-15642", "expc-23006", "expc-16606", "expc-29996", "expc-15256",
    "expc-17168", "expc-18482",
    "expc-15218", "expc-22546",  # expc-22546(2015 퇴사 주 주휴 불발생)은 2021년 해석 변경으로 바뀜
}


def get(url, data=None):
    body = urllib.parse.urlencode(data).encode() if data else None
    req = urllib.request.Request(url, data=body, headers={"User-Agent": UA, "Referer": BASE + "/LSW/main.html"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8", errors="replace")


def cached(raw, name, fetch, offline):
    p = raw / name
    if p.exists():
        return p.read_text(encoding="utf-8")
    if offline:
        raise FileNotFoundError(p)
    s = fetch()
    p.write_text(s, encoding="utf-8")
    time.sleep(0.4)
    return s


def to_text(fragment):
    s = re.sub(r"<script.*?</script>|<style.*?</style>", "", fragment, flags=re.S)
    s = re.sub(r"<br\s*/?>|</p>|</div>|</li>", "\n", s)
    s = html.unescape(re.sub(r"<[^>]+>", "", s))
    s = re.sub(r"[ \t ]+", " ", s)
    s = re.sub(r" *\n *", "\n", s)
    s = re.sub(r"\[([^\]]*)\]", r"(\1)", s)  # 대괄호가 [SYSTEM] 같은 역할 표기로 읽히지 않게
    return re.sub(r"\n{2,}", "\n", s).strip()


def section(text, head, heads):
    m = re.search(r"【\s*%s\s*】" % head, text)
    if not m:
        return ""
    rest = text[m.end():]
    ends = [mm.start() for h in heads if h != head for mm in [re.search(r"【\s*%s\s*】" % h, rest)] if mm]
    return rest[:min(ends)].strip() if ends else rest.strip()


def prec_list(raw, q, section_name, offline):
    key = re.sub(r"\W+", "_", f"precsc_{section_name}_{q}") + ".html"
    s = cached(raw, key, lambda: get(BASE + "/precScListR.do",
                                     {"q": q, "query": q, "section": section_name, "outmax": "20", "pg": "1"}), offline)
    return [(sid, re.sub(r"\s+", " ", html.unescape(t))) for sid, t in
            re.findall(r"precView\('(\d+)'[^>]*title=\"([^\"]*)\"", s, flags=re.S)]


def prec_detail(raw, sid, offline):
    s = cached(raw, f"prec_{sid}.html", lambda: get(BASE + f"/LSW/precInfoP.do?precSeq={sid}&mode=0"), offline)
    t = to_text(s)
    heads = ["판시사항", "판결요지", "참조조문", "참조판례", "전문"]
    cite = re.search(r"\(\s*(대법원 \d{4}\. ?\d{1,2}\. ?\d{1,2}\. 선고 [^)]+?(?:판결|결정))\s*\)", t)
    title = re.search(r"\n([^\n]+)\n\(\s*대법원", t)
    if not cite:
        return None
    return {"kind": "판례", "id": f"prec-{sid}", "cite": cite.group(1), "title": title.group(1).strip() if title else "",
            "summary": section(t, "판시사항", heads), "holding": section(t, "판결요지", heads),
            "refs": section(t, "참조조문", heads).replace("\n", " "),
            "source_url": f"{BASE}/LSW/precInfoP.do?precSeq={sid}"}


def expc_list(raw, q, offline):
    key = re.sub(r"\W+", "_", f"expcsc_{q}") + ".html"
    s = cached(raw, key, lambda: get(BASE + "/LSW/cgmExpcSc.do?" + urllib.parse.urlencode(
        {"menuId": "11", "subMenuId": "579", "tabMenuId": "617", "tabMenuIdx": "1", "outmax": "50", "pg": "1", "query": q})),
               offline)
    out = []
    for row in re.findall(r"<tr.*?</tr>", s, flags=re.S):
        m = re.search(r"cgmExpcView\('(\d+)',\s*'(\d+)'", row)
        if m and "고용노동부" in row:
            out.append(m.groups())
    return list(dict.fromkeys(out))


def expc_detail(raw, seq, cls, offline):
    s = cached(raw, f"expc_{seq}.html",
               lambda: get(BASE + f"/LSW/cgmExpcInfoP.do?cgmExpcDatSeq={seq}&ofiClsCd={cls}"), offline)
    t = to_text(s)
    heads = ["질의요지", "회답", "이유", "관련법령", "중앙부처 1차 해석에 대한 안내"]
    cite = re.search(r"\(\s*(고용노동부[^()\n]*?,\s*(\d{4})\. ?\d{1,2}\. ?\d{1,2}\.)\s*\)", t)
    if not cite or int(cite.group(2)) < 2015:
        return None
    if re.search(r"산업안전|산재예방|안전보건|노사관계법제", cite.group(1)):  # 산업안전·노조 업무 부서의 해석은 알바 쟁점이 아니다
        return None
    title = re.search(r"\n([^\n]+)\n\(\s*고용노동부", t)
    reply = section(t, "회답", heads)
    reason = section(t, "이유", heads)
    cite_s = cite.group(1)
    if not re.search(r"-\d", cite_s) and title:  # 문서번호 없는 최근 질의회시: 같은 날짜끼리 겹치지 않게 제목을 붙인다
        cite_s = f"{cite_s} 「{title.group(1).strip()}」"
    return {"kind": "행정해석", "id": f"expc-{seq}", "cite": cite_s, "title": title.group(1).strip() if title else "",
            "summary": section(t, "질의요지", heads), "holding": (reply + ("\n" + reason if reason else "")).strip(),
            "refs": section(t, "관련법령", heads).replace("\n", " "),
            "source_url": f"{BASE}/LSW/cgmExpcInfoP.do?cgmExpcDatSeq={seq}&ofiClsCd={cls}"}


def main():
    raw, out = Path(sys.argv[1]), Path(sys.argv[2])
    offline = "--offline" in sys.argv
    raw.mkdir(parents=True, exist_ok=True)
    docs = {}
    prec_ids = []
    for q in PREC_QUERIES:
        prec_ids += [sid for sid, t in prec_list(raw, q, "bdyText", offline) if "대법원" in t][:PREC_PER_QUERY]
    for no in PREC_CASE_NOS:
        prec_ids += [sid for sid, t in prec_list(raw, no, "evtNo", offline) if re.search(re.escape(no) + r"(?!\d)", t)][:1]
    for sid in dict.fromkeys(prec_ids):
        d = prec_detail(raw, sid, offline)
        if d and (d["holding"] or d["summary"]) and d["id"] not in EXCLUDE:  # 판결요지가 없는 판결도 있다
            docs[d["id"]] = d
    for q in EXPC_QUERIES:
        n = 0
        for seq, cls in expc_list(raw, q, offline):
            if n >= EXPC_PER_QUERY:
                break
            d = expc_detail(raw, seq, cls, offline)
            if d and d["holding"] and d["id"] not in EXCLUDE and d["id"] not in docs:
                docs[d["id"]] = d
                n += 1
    with out.open("w", encoding="utf-8") as f:
        for d in docs.values():
            f.write(json.dumps(d, ensure_ascii=False) + "\n")
    print(f"{out}: 판례 {sum(d['kind'] == '판례' for d in docs.values())}건, "
          f"행정해석 {sum(d['kind'] == '행정해석' for d in docs.values())}건")


if __name__ == "__main__":
    main()
