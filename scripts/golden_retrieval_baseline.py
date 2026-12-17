"""골든셋 v0 검색 쪽 베이스라인: 17문항(D-004)의 Recall@5·MRR과 다른 상품 조각 섞임을 잰다.

LLM을 부르지 않는다. 질문 벡터 1개 + lake 벡터 검색만 한다 (--embedding bge-m3면 집 PC ollama, 비용 0).
검색은 서비스의 search()를 그대로 쓴다 (질문 하나로 1회 검색, 검색어 확장·조 확장 전 순위).
  - 질문에 가입 시점이 있으면(periods.enrollment_periods) 서비스처럼 이전 판까지 검색한다.

실행 (집 PC, 로컬 lake Postgres):
  uv run --group lake python scripts/golden_retrieval_baseline.py --embedding bge-m3
결과: eval/results/retrieval-baseline-YYYYMMDD-HHMM-<임베딩>.md

채점 규칙 (D-004)
- 정답 근거 = evidence_ids의 조각 키. 질문의 상품(product 칸)에 속한 조각만 정답으로 센다
  (다른 상품의 같은 조 번호 '주계약|제19조'가 정답으로 잘못 세지지 않게). 판(시행일)까지는 가리지 않는다.
- 요약표(앞부분#N)는 "같은 내용 본문 조문 중 하나"도 정답으로 인정하기로 했지만, 짝(evidence_equiv)이
  재홍 판정(eval/golden/evidence_equiv_v0.csv) 전이면 요약표 키만으로 채점하고 '잠정'으로 표시한다. 판정이 있으면 짝을 정답 묶음에 더하고 확정으로 센다.
"""

from __future__ import annotations

import argparse
import csv
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import golden_answer_baseline as gab  # noqa: E402  (lake 흉내 클라이언트·bge-m3 질문 벡터 재사용)
from golden_candidates import PRODUCT_MATCH  # noqa: E402

from insure_copilot.config import settings  # noqa: E402
from insure_copilot.retrieval.search import product_title_patterns  # noqa: E402

SCORED = [f"G{i:02d}" for i in [*range(1, 12), *range(16, 22)]]  # D-004: Recall·MRR 17문항
K = 5
DEPTH = 20  # 역순위는 20등까지 본다 (5등에서 자르지 않음)


EQUIV_CSV = (
    gab.GOLDEN.parent / "evidence_equiv_v0.csv"
)  # 재홍 판정 (scripts/golden_equiv_html.py 화면에서 저장)


def load_equiv(path=EQUIV_CSV) -> dict[str, dict]:
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""
    # {문항 id: {"pairs": "앞부분#7=키A;앞부분#7=키B", "judged": {"앞부분#7", ...}}}
    out: dict[str, dict] = {}
    if not path.exists():
        return out
    for r in csv.DictReader(path.open(encoding="utf-8-sig")):
        e = out.setdefault(r["id"], {"pairs": [], "judged": set()})
        e["judged"].add(r["summary_key"])
        if r.get("no_pair") != "1":
            e["pairs"] += [
                f"{r['summary_key']}={k}" for k in r["equiv_keys"].split(";") if k.strip()
            ]
    return {i: {"pairs": ";".join(e["pairs"]), "judged": e["judged"]} for i, e in out.items()}


def is_provisional(row: dict) -> bool:
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""
    # 요약표 근거 중 하나라도 짝 판정이 없으면 잠정 (짝 없음 판정도 판정이다 → 확정)
    judged = row.get("_equiv_judged") or set()
    keys = [k.strip() for k in gab.clean(row["evidence_ids"]).split(";") if k.strip()]
    return any(k.startswith("앞부분#") and k not in judged for k in keys)


def gold_groups(row: dict) -> list[set[str]]:
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""
    # 근거 키 하나 = 묶음 하나. 요약표 짝(evidence_equiv)이 확인되면 같은 묶음에 본문 키를 더한다
    keys = [k.strip() for k in gab.clean(row["evidence_ids"]).split(";") if k.strip()]
    equiv = row.get("evidence_equiv") or ""
    pairs: dict[str, set[str]] = {}
    for pair in equiv.split(";"):
        if "=" in pair:
            a, b = (x.strip() for x in pair.split("=", 1))
            pairs.setdefault(a, set()).add(b)
    return [{k, *pairs.get(k, set())} for k in keys]


def product_matcher(row: dict):
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""
    shorts = [s for s in row["product"].split(";") if s]
    funcs = [PRODUCT_MATCH[s] for s in shorts if s in PRODUCT_MATCH]
    return lambda title: any(f(title) for f in funcs)


KEYWORD = None  # --hybrid일 때 BM25 색인 (lake 파일럿 조각 전체, 한 번만 만든다)
HIT_COLS = """c.id, c.document_id, c.chunk_key, c.heading, c.part, c.page, c.text,
              d.title, d.doc_type, d.version_label, d.version_group_id,
              d.effective_from, d.effective_to, d.status as doc_status"""


def build_keyword_index(con):
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""
    from insure_copilot.retrieval.keyword import Bm25Index

    rows = con.execute(
        "select id, coalesce(heading, '') || ' ' || text from eval_chunks"
    ).fetchall()
    return Bm25Index.build(rows)


def hybrid(client, q: str, vector_hits: list, include_expired: bool) -> list:
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""
    # 실험 ④: 벡터 상위 DEPTH개 + 키워드(BM25) 상위 DEPTH개를 RRF로 합쳐 DEPTH개로 자른다 (서비스 multi_search와 같은 합치기)
    from insure_copilot.retrieval.search import Hit, rrf_merge

    statuses = ["active", "expired"] if include_expired else ["active"]
    allowed = {
        r[0]
        for r in client.con.execute(
            "select c.id from eval_chunks c join eval_docs d on d.id = c.document_id"
            " where d.status = any(%s)",
            [statuses],
        ).fetchall()
    }
    top = KEYWORD.search(q, k=DEPTH, allowed=allowed)
    if not top:
        return vector_hits
    cur = client.con.execute(
        f"select {HIT_COLS} from eval_chunks c join eval_docs d on d.id = c.document_id"
        " where c.id = any(%s)",
        [[i for i, _ in top]],
    )
    names = [d.name for d in cur.description]
    by_id = {r[0]: gab._jsonable(dict(zip(names, r, strict=True))) for r in cur.fetchall()}
    score = dict(top)
    kw_hits = [Hit(**{**by_id[i], "similarity": score[i]}) for i, _ in top if i in by_id]
    return rrf_merge([vector_hits, kw_hits])[:DEPTH]


def run(client, row: dict) -> dict:
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""
    from insure_copilot.agent.periods import enrollment_periods
    from insure_copilot.evaluation.retrieval_metrics import recall_at_k, reciprocal_rank
    from insure_copilot.ingest.masking import mask
    from insure_copilot.retrieval.search import search

    q = mask(row["question"]).text
    as_of = row["as_of"].split(";")[0] or None
    include_expired = bool(enrollment_periods(q, None)) or bool(
        as_of and len(row["as_of"].split(";")) > 1
    )
    products = product_title_patterns(q) if settings.product_filter else None
    hits = search(client, q, k=DEPTH, include_expired=include_expired, title_patterns=products)
    if KEYWORD is not None:
        hits = hybrid(client, q, hits, include_expired)
    same = product_matcher(row)
    # 다른 상품 조각은 정답 키와 이름이 같아도 정답이 아니다 → 키에 상품 표시를 붙여 구분
    retrieved = [h.chunk_key if same(h.title) else f"[다른 상품]{h.chunk_key}" for h in hits]
    groups = gold_groups(row)
    top5_other = sum(1 for h in hits[:K] if not same(h.title))
    return {
        "products": products,
        "id": row["id"],
        "question": row["question"],
        "recall": recall_at_k(retrieved, groups, k=K),
        "rr": reciprocal_rank(retrieved, groups),
        "provisional": is_provisional(row),
        "other_top5": top5_other,
        "include_expired": include_expired,
        "top5": [f"{h.title[:12]}·{h.version_label or ''}·{h.chunk_key[-30:]}" for h in hits[:K]],
        "gold": sorted({k for g in groups for k in g}),
    }


def main() -> int:
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""
    from insure_copilot.evaluation.retrieval_metrics import mean_reciprocal_rank

    parser = argparse.ArgumentParser()
    parser.add_argument("--embedding", choices=["gemini", "bge-m3"], default="gemini")
    parser.add_argument(
        "--hybrid", action="store_true", help="실험 ④: 벡터 + 키워드(BM25) 결과를 RRF로 합침"
    )
    args = parser.parse_args()
    import psycopg

    con = psycopg.connect(gab.DSN, autocommit=True)
    gab.build_views(con, args.embedding)
    if args.embedding == "bge-m3":
        from insure_copilot.retrieval import search as search_mod

        search_mod.embed_query = gab.bge_m3_query
    rows = {r["id"]: r for r in csv.DictReader(gab.GOLDEN.open(encoding="utf-8"))}
    equiv = load_equiv()
    for i, e in equiv.items():
        if i in rows:
            rows[i]["evidence_equiv"] = e["pairs"]
            rows[i]["_equiv_judged"] = e["judged"]
    client = gab.LakeClient(con)
    global KEYWORD
    if args.hybrid:
        KEYWORD = build_keyword_index(con)
    out = [run(client, rows[i]) for i in SCORED if rows.get(i, {}).get("evidence_ids")]
    skipped = [i for i in SCORED if not rows.get(i, {}).get("evidence_ids")]
    recall = sum(r["recall"] for r in out) / len(out)
    mrr = mean_reciprocal_rank([r["rr"] for r in out])
    firm = [r for r in out if not r["provisional"]]
    mixed = sum(1 for r in out if r["other_top5"])
    lines = [
        f"> {gab.CONFIG_NOTE[args.embedding]}. 검색 1회(질문 그대로, 검색어 확장·조 확장 전), LLM 호출 0"
        + (". 같은 조항 중복 제거 켬(DEDUPE_CLAUSES=1)" if settings.dedupe_clauses else "")
        + (". 상품 계열 필터 켬(PRODUCT_FILTER=1)" if settings.product_filter else "")
        + (". 하이브리드 켬(벡터 + 바이그램 BM25, RRF)" if args.hybrid else ""),
        "",
        "| 지표 | 값 | 비고 |",
        "| --- | --- | --- |",
        f"| Recall@5 | {recall:.3f} | {len(out)}문항 평균 |",
        f"| MRR (20등까지) | {mrr:.3f} | |",
        f"| Recall@5 (확정 문항만) | {sum(r['recall'] for r in firm) / len(firm):.3f} | 요약표 짝 확인 전 '잠정' {len(out) - len(firm)}문항 제외, {len(firm)}문항 |"
        if firm
        else "| Recall@5 (확정 문항만) | - | |",
        f"| MRR (확정 문항만) | {mean_reciprocal_rank([r['rr'] for r in firm]):.3f} | {len(firm)}문항 |"
        if firm
        else "| MRR (확정 문항만) | - | |",
        f"| 상위 5개에 다른 상품 조각이 섞인 문항 | {mixed}/{len(out)} | 서비스 검색(match_chunks)에 상품 필터가 없어서 생김. 운영 데모는 실손 한 상품뿐이라 드러나지 않음 |",
        "",
        f"채점 제외: {', '.join(skipped) or '없음'} (근거 칸 빔)",
        "",
        *(
            [
                "상품 계열 판단(질문 → 약관 제목 패턴, 없음 = 필터 없이 전체 검색): "
                + ", ".join(f"{r['id']} {'·'.join(r['products'] or ['없음'])}" for r in out),
                "",
            ]
            if settings.product_filter
            else []
        ),
        "| id | Recall@5 | 역순위 | 잠정 | 다른 상품(상위5) | 상위 5개 | 정답 키 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    lines += [
        f"| {r['id']} | {r['recall']:.2f} | {r['rr']:.3f} | {'잠정' if r['provisional'] else ''} | {r['other_top5']} | {' / '.join(r['top5'])} | {' ; '.join(k[-30:] for k in r['gold'])} |"
        for r in out
    ]
    text = "\n".join(lines)
    print(text)
    stamp = (
        f"{datetime.now():%Y%m%d-%H%M}-{args.embedding}"
        + ("-dedupe" if settings.dedupe_clauses else "")
        + ("-product" if settings.product_filter else "")
        + ("-hybrid" if args.hybrid else "")
    )
    path = gab.RESULTS / f"retrieval-baseline-{stamp}.md"
    gab.RESULTS.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"# 골든셋 v0 검색 베이스라인 {datetime.now():%Y-%m-%d %H:%M}\n\n{text}\n", encoding="utf-8"
    )
    print(f"\n저장: {path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
