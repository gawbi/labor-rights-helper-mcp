"""AutoRAG식 검색 설정 비교: 같은 질문셋으로 여러 조합을 돌려 Recall@k·MRR을 비교하고 가장 좋은 설정을 고른다.
실행: .venv/bin/python eval/eval_retrieval.py [eval/qa_holdout.jsonl]"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import server  # noqa: E402

QA_FILE = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / "qa.jsonl"
QA = [json.loads(l) for l in QA_FILE.open(encoding="utf-8")]

def word_tokens(text):
    import re
    return re.sub(r"[^0-9a-zA-Z가-힣]+", " ", text.lower()).split()

def evaluate(retriever, label):
    hit1 = hit3 = hit5 = 0
    rr = 0.0
    misses = []
    for item in QA:
        gold = {tuple(g) for g in item["gold"]}
        res = [(r["law"], r["article"]) for r in retriever.search(item["q"], 10)]
        rank = next((i for i, r in enumerate(res) if r in gold), None)
        if rank is not None:
            rr += 1 / (rank + 1)
            hit1 += rank < 1
            hit3 += rank < 3
            hit5 += rank < 5
        if rank is None or rank >= 3:
            misses.append((item["q"], res[:3]))
    n = len(QA)
    row = {"config": label, "R@1": hit1 / n, "R@3": hit3 / n, "R@5": hit5 / n, "MRR": rr / n}
    return row, misses

def main():
    configs = []
    orig = server._tokens
    server._tokens = word_tokens
    configs.append(("어절 BM25", server.Retriever(title_boost=1, expand=False)))
    server._tokens = orig
    for tb in (1, 3):
        for ex in (False, True):
            configs.append((f"어절+바이그램 BM25 / 제목가중 x{tb} / 용어확장 {'O' if ex else 'X'}", server.Retriever(title_boost=tb, expand=ex)))
    rows = []
    for label, r in configs:
        # 토크나이저는 인덱스 생성 때 결정되므로 검색 시점 토큰화도 같은 함수를 써야 한다
        if label == "어절 BM25":
            server._tokens = word_tokens
        row, misses = evaluate(r, label)
        server._tokens = orig
        rows.append((row, misses))
    print(f"질문 {len(QA)}개\n")
    print(f"{'설정':<48} R@1   R@3   R@5   MRR")
    for row, _ in rows:
        print(f"{row['config']:<48} {row['R@1']:.2f}  {row['R@3']:.2f}  {row['R@5']:.2f}  {row['MRR']:.2f}")
    best_row, best_misses = max(rows, key=lambda x: (x[0]["R@3"], x[0]["MRR"]))
    print(f"\n최고: {best_row['config']}")
    for q, top in best_misses:
        print("  top3 밖:", q, "→", top)
    (Path(__file__).parent / f"results_{QA_FILE.stem}.json").write_text(json.dumps([r for r, _ in rows], ensure_ascii=False, indent=1))

if __name__ == "__main__":
    main()
