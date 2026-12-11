"""Fetch current Korean labor-law texts from law.go.kr web pages and write laws.jsonl.

Usage: python3 -I scripts/fetch_laws.py <raw_dir> <out_jsonl> [--offline]
--offline re-parses the HTML already saved in raw_dir.
The DRF Open API needs a registered OC id, so this reads the public viewer pages instead:
  /법령/<name>            -> current (현행) version ids (lsiSeq, efYd)
  /LSW/lsInfoR.do?...     -> full-text HTML fragment; nwJoYnInfo=N = only text in force today
                             (Y would append not-yet-effective amended text after the current text)
"""
import html
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

LAWS = ["근로기준법", "근로기준법 시행령", "최저임금법", "근로자퇴직급여 보장법", "기간제 및 단시간근로자 보호 등에 관한 법률"]
UA = "Mozilla/5.0 (compatible; law-corpus-fetcher)"
BASE = "https://www.law.go.kr"


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": BASE + "/LSW/lsInfoP.do"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8", errors="replace")


def hidden(page, id_):
    m = re.search(r'id="%s"[^>]*value="([^"]*)"' % re.escape(id_), page)
    if not m:
        raise ValueError(f"missing {id_} in law info page")
    return m.group(1)


def fetch(name, raw):
    info = get(BASE + urllib.parse.quote("/법령/" + name))
    (raw / f"{name}.info.html").write_text(info, encoding="utf-8")
    seq, ef = hidden(info, "frm_lsiSeq"), hidden(info, "frm_efYd")
    body = get(f"{BASE}/LSW/lsInfoR.do?lsiSeq={seq}&efYd={ef}&chrClsCd=010202&ancYnChk=0&nwJoYnInfo=N")
    (raw / f"{name}.html").write_text(body, encoding="utf-8")


def to_text(fragment):
    lines = []
    for p in re.findall(r"<p[^>]*>(.*?)</p>", fragment, re.S):
        t = html.unescape(re.sub(r"<[^>]+>", "", p))
        t = re.sub(r"\s+", " ", t).strip()
        if t:
            lines.append(t)
    return "\n".join(lines)


def parse(name, raw):
    info = (raw / f"{name}.info.html").read_text(encoding="utf-8")
    seq, ef = hidden(info, "frm_lsiSeq"), hidden(info, "frm_efYd")
    s = (raw / f"{name}.html").read_text(encoding="utf-8")
    # header like: [시행 2026. 12. 10.] [법률 제21784호, 2026. 6. 9., 일부개정]
    h = re.search(r"\[시행 (\d{4})\. (\d{1,2})\. (\d{1,2})\.\]", s)
    eff = f"{h.group(1)}-{int(h.group(2)):02d}-{int(h.group(3)):02d}"
    assert eff.replace("-", "") == ef, (name, eff, ef)
    title_h2 = re.search(r"<h2>\s*([^<]*?)\s*(?:<|</h2>)", s).group(1)
    assert title_h2 == name, (title_h2, name)
    s = s.split('<div id="arDivArea">')[0]  # 부칙 starts here
    src = f"{BASE}/LSW/lsInfoP.do?lsiSeq={seq}&efYd={ef}"
    out = []
    parts = re.split(r'<a name="([^"]+)"[^>]*></a>', s)
    for anchor, seg in zip(parts[1::2], parts[2::2]):
        m = re.fullmatch(r"J(\d+):(\d+)", anchor)
        if not m or 'class="lawcon"' not in seg:
            continue
        if 'id="delJo' in seg:  # deleted article
            continue
        text = to_text(seg.split('class="lawcon"', 1)[1])
        lab = re.match(r"(제\d+조(?:의\d+)?)(?:\((.*?)\))?", text)
        assert lab, (name, anchor, text[:80])
        art = lab.group(1)
        want = f"제{int(m.group(1))}조" + (f"의{int(m.group(2))}" if int(m.group(2)) else "")
        assert art == want, (name, anchor, art)
        assert len(re.findall(r"^%s\(" % art, text, re.M)) == 1, (name, art, "two versions in one article")
        out.append({"law": name, "article": art, "title": lab.group(2) or "", "text": text,
                    "effective_date": eff, "source_url": src})
    assert out, name
    return out


def main():
    raw, dst = Path(sys.argv[1]), Path(sys.argv[2])
    offline = "--offline" in sys.argv
    raw.mkdir(parents=True, exist_ok=True)
    rows = []
    for name in LAWS:
        if not offline:
            fetch(name, raw)
            time.sleep(1)
        arts = parse(name, raw)
        print(f"{name}: {len(arts)} articles, 시행 {arts[0]['effective_date']}, {arts[0]['source_url']}")
        rows += arts
    keys = [(r["law"], r["article"]) for r in rows]
    assert len(keys) == len(set(keys)), "duplicate articles"
    with dst.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"wrote {len(rows)} rows -> {dst}")


if __name__ == "__main__":
    main()
