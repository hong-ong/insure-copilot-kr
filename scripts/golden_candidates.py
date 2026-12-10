# 1번 평가 — 골든셋 초안(eval/golden/golden_v0_draft.csv)의 정답 조문 후보를 로컬 lake DB에서 찾아 준다.
#
# 읽기 전용이다. lake.chunks를 SELECT만 하고, LLM·임베딩 호출은 0회다(키워드 검색).
# 결과는 후보일 뿐이다. 정답·근거 조항은 재홍이 약관 원문을 보고 직접 확정한다(CLAUDE.md 절대 규칙 1, Ch08).
#
# 실행 (집 PC, 8.3 짧은 경로에서):
#   .venv\Scripts\python.exe scripts\golden_candidates.py
#   → eval/results/golden_candidates_v0.md (gitignore: 약관 본문 일부가 들어가므로 커밋하지 않음)

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
from lake_batch import connect  # noqa: E402

# 골든셋의 product 약칭 → data/lake_pilot.csv의 product 값을 고르는 조건
PRODUCT_MATCH = {
    "실손Ⅲ(2016)": lambda p: p == "(무)교보실손의료비보험(갱신형)Ⅲ",
    "실손Ⅲ_2107": lambda p: "Ⅲ_2107" in p,
    "실손Ⅴ[D]": lambda p: "실손의료비보험Ⅴ" in p,
    "간편통합암": lambda p: "간편통합암" in p,
    "뉴프리미어종신": lambda p: "뉴프리미어종신" in p,
    "바로받는연금[B]": lambda p: "바로받는연금" in p,
}


def pick_edition(pilot: list[dict], short: str, as_of: str) -> dict | None:
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""
    match = PRODUCT_MATCH.get(short)
    if match is None:
        return None
    eds = sorted((r for r in pilot if match(r["product"])), key=lambda r: r["sale_from"])
    if not as_of:
        return eds[-1] if eds else None
    before = [r for r in eds if r["sale_from"] <= as_of]
    return before[-1] if before else None  # 가입 시점 이전 판이 없으면 다른 판으로 대신하지 않는다


def search(con, file: str, terms: list[str], top: int) -> list[tuple]:
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""
    where = " and ".join(["(coalesce(heading,'') || ' ' || text) ilike %s"] * len(terms))
    score = " + ".join(
        ["(length(text) - length(replace(text, %s, ''))) / greatest(length(%s), 1)"] * len(terms)
    )
    params: list = []
    for t in terms:
        params += [t, t]
    params += [file] + [f"%{t}%" for t in terms] + [top]
    sql = f"""select chunk_key, heading, page, left(regexp_replace(text, '\\s+', ' ', 'g'), 160),
                     ({score}) as hits
              from lake.chunks where file = %s and {where}
              order by hits desc, seq limit %s"""
    return con.execute(sql, params).fetchall()


def main() -> None:
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""
    ap = argparse.ArgumentParser()
    ap.add_argument("--golden", default=str(ROOT / "eval" / "golden" / "golden_v0_draft.csv"))
    ap.add_argument("--out", default=str(ROOT / "eval" / "results" / "golden_candidates_v0.md"))
    ap.add_argument("--top", type=int, default=3)
    args = ap.parse_args()

    pilot = list(csv.DictReader(open(ROOT / "data" / "lake_pilot.csv", encoding="utf-8")))
    rows = list(csv.DictReader(open(args.golden, encoding="utf-8")))
    out = ["# 골든셋 v0 정답 조문 후보 (자동 키워드 검색 · 확인 필요)", ""]
    with connect() as con:
        for r in rows:
            out.append(f"## {r['id']} {r['question']}")
            out.append(f"- 기대 동작: {r['expected_behavior']} · 힌트: {r['evidence_hint']}")
            terms = [t for t in r["search_terms"].split(";") if t]
            if not r["product"] or not terms:
                out += ["- 검색 안 함 (근거 없음·판 선택 문항)", ""]
                continue
            shorts = r["product"].split(";")
            dates = r["as_of"].split(";") if r["as_of"] else [""] * len(shorts)
            if len(shorts) == 1 and len(dates) > 1:  # 한 상품의 두 판 비교 (G10·G14·G15)
                shorts = shorts * len(dates)
            for short, as_of in zip(
                shorts, dates + [""] * (len(shorts) - len(dates)), strict=False
            ):
                ed = pick_edition(pilot, short, as_of)
                if ed is None:
                    out.append(f"- {short} @ {as_of or '최신'}: 파일럿에 해당 판 없음")
                    continue
                out.append(f"- {short} {ed['sale_from']}판 (`{ed['file'][:40]}…`)")
                hits = search(con, ed["file"], terms, args.top)
                if not hits:
                    out.append("  - 후보 없음 (검색어를 바꿔 보거나 OCR 대기 판인지 확인)")
                for key, heading, page, snippet, n in hits:
                    out.append(f"  - `{key}` · {heading} · p.{page} · 일치 {n}회 — {snippet}…")
            out.append("")
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text("\n".join(out), encoding="utf-8")
    print(f"{len(rows)}문항 → {args.out}")


if __name__ == "__main__":
    main()
