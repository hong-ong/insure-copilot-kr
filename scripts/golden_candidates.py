# 1번 평가 — 골든셋 초안(eval/golden/golden_v0_draft.csv)의 정답 조문 후보를 로컬 lake DB에서 찾아 준다.
#
# 읽기 전용이다. lake.chunks를 SELECT만 하고, LLM·임베딩 호출은 0회다(키워드 검색).
# 검색어 문법: `;` = 모두 포함, `|` = 그중 하나 (예: 유사암|소액암;진단). 띄어쓰기는 무시한다.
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
    """문항의 상품과 가입 시점에 맞는 약관 판을 파일럿 목록에서 고르고, 그 시점 판이 없으면 다른 판으로 대신하지 않고 None을 돌려준다."""
    match = PRODUCT_MATCH.get(short)
    if match is None:
        return None
    eds = sorted((r for r in pilot if match(r["product"])), key=lambda r: r["sale_from"])
    if not as_of:
        return eds[-1] if eds else None
    before = [r for r in eds if r["sale_from"] <= as_of]
    return before[-1] if before else None  # 가입 시점 이전 판이 없으면 다른 판으로 대신하지 않는다


def file_state(con, file: str) -> tuple[str, str | None, int]:
    """판 파일의 적재 상태와 조각 수를 확인하고, 내용이 같은 중복 판이면 원본 파일의 조각을 보게 한다."""
    # 내용이 같은 판(status=duplicate)은 파싱하지 않고 원본(duplicate_of)에만 조각이 있다 → 원본 조각을 본다
    row = con.execute(
        "select status, duplicate_of from lake.files where file = %s", [file]
    ).fetchone()
    if row is None:
        return "lake.files에 없음", None, 0
    status, dup = row
    target = dup if status == "duplicate" and dup else file
    n = con.execute("select count(*) from lake.chunks where file = %s", [target]).fetchone()[0]
    return status, (target if target != file else None), n


def _term_sql(term: str) -> tuple[str, list[str]]:
    """검색어("A|B" 형태)를 띄어쓰기를 무시하는 SQL 조건으로 바꿔, 표기가 조금 달라도 일치를 찾게 한다."""
    # "도수치료|도수" = 둘 중 하나라도 있으면 일치. 띄어쓰기 차이는 공백을 지운 글에서 비교한다
    alts = [a.replace(" ", "") for a in term.split("|") if a.strip()]
    body = "regexp_replace(coalesce(heading,'') || text, '\\s+', '', 'g')"
    return "(" + " or ".join([f"{body} ilike %s"] * len(alts)) + ")", [f"%{a}%" for a in alts]


HEAD_BONUS = 10  # 검색어가 조 제목(article_title)에 있으면 더하는 점수 (정의 조항이 특약 본문 반복에 밀리지 않게)
BODY_CAP = 10  # 본문 출현 횟수는 10회까지만 센다 (같은 낱말이 많이 반복되는 긴 조각이 이기지 않게)


def _alts(term: str) -> list[str]:
    """검색어("A|B")를 공백 없는 소문자 대안 목록으로 나눠, 점수 계산에 쓴다."""
    return [a.replace(" ", "").lower() for a in term.split("|") if a.strip()]


def search(con, file: str, terms: list[str], top: int) -> list[tuple]:
    """판 하나의 조각들에서 모든 검색어가 본문·조 제목에 있는 조각만 골라 점수순으로 top개를 뽑아, 정답 조문 후보를 만든다."""
    # 점수 = min(본문 출현 횟수, BODY_CAP) + 조 제목에 들어간 검색어 수 × HEAD_BONUS
    # heading은 '특약 이름 + 조 번호(제목)'이라 특약 이름에 검색어가 있으면 그 특약 조각 전부가 걸린다
    #   → 가산과 '일치' 판정은 본문과 조 제목으로만 한다. 검색어 하나라도 본문·조 제목에 없으면 후보에서 뺀다.
    parts, params = [], []
    for t in terms:
        sql, ps = _term_sql(t)
        parts.append(sql)
        params += ps
    norm = "lower(regexp_replace(text, '\\s+', '', 'g'))"
    title = "lower(regexp_replace(coalesce(article_title, ''), '\\s+', '', 'g'))"
    body_parts, body_params = [], []
    bonus_parts, bonus_params = [], []
    found_parts, found_params = [], []
    for t in terms:
        alts = _alts(t)
        for a in alts:
            body_parts.append(f"(length({norm}) - length(replace({norm}, %s, ''))) / %s")
            body_params += [a, len(a)]
        in_title = " or ".join([f"{title} like %s"] * len(alts))
        in_body = " or ".join([f"{norm} like %s"] * len(alts))
        bonus_parts.append(f"(case when {in_title} then {HEAD_BONUS} else 0 end)")
        bonus_params += [f"%{a}%" for a in alts]
        found_parts.append(f"({in_body} or {in_title})")
        found_params += [f"%{a}%" for a in alts] * 2
    sql = f"""select chunk_key, heading, page, snippet, least(body_hits, {BODY_CAP}) + bonus, body_hits
              from (select seq, chunk_key, heading, page,
                           left(regexp_replace(text, '\\s+', ' ', 'g'), 160) as snippet,
                           ({" + ".join(body_parts)}) as body_hits, ({" + ".join(bonus_parts)}) as bonus
                    from lake.chunks
                    where file = %s and {" and ".join(parts)} and {" and ".join(found_parts)}) c
              order by 5 desc, seq limit %s"""
    args = body_params + bonus_params + [file] + params + found_params + [top]
    return con.execute(sql, args).fetchall()


def term_counts(con, file: str, terms: list[str]) -> str:
    """검색어마다 일치하는 조각 수를 세어, 후보가 0개일 때 검색어 문제인지 판 문제인지 가르게 한다."""
    # 후보가 0개일 때 어느 검색어가 못 찾았는지 보여 준다 (검색어 문제인지 판 문제인지 가르려고)
    out = []
    for t in terms:
        sql, ps = _term_sql(t)
        n = con.execute(f"select count(*) from lake.chunks where file = %s and {sql}", [file] + ps)
        out.append(f"'{t}' {n.fetchone()[0]}개")
    return ", ".join(out)


def editions_of(row: dict) -> list[tuple[str, str]]:
    """문항의 상품·가입 시점 칸을 (상품, 시점) 쌍 목록으로 풀어, 두 판 비교 문항도 판마다 검색하게 한다."""
    shorts = row["product"].split(";")
    dates = row["as_of"].split(";") if row["as_of"] else [""] * len(shorts)
    if len(shorts) == 1 and len(dates) > 1:  # 한 상품의 두 판 비교 (G10·G14·G15)
        shorts = shorts * len(dates)
    return list(zip(shorts, dates + [""] * (len(shorts) - len(dates)), strict=False))


def collect(con, pilot: list[dict], rows: list[dict], top: int) -> list[dict]:
    """골든셋 문항마다 판을 고르고 후보 조각을 찾아 구조로 모아, md 보고서와 HTML 판정 화면이 같은 후보를 쓰게 한다."""
    # md 보고서와 HTML 판정 화면이 같은 후보를 쓰도록 결과를 구조로 모은다
    result = []
    for r in rows:
        terms = [t for t in r["search_terms"].split(";") if t]
        item = {"row": r, "searched": bool(r["product"] and terms), "editions": []}
        if item["searched"]:
            for short, as_of in editions_of(r):
                ed = pick_edition(pilot, short, as_of)
                e = {"short": short, "as_of": as_of, "found": ed is not None, "hits": []}
                item["editions"].append(e)
                if ed is None:
                    continue
                status, src, n_chunks = file_state(con, ed["file"])
                target = src or ed["file"]
                e.update(sale_from=ed["sale_from"], file=ed["file"], status=status, src=src)
                e.update(n_chunks=n_chunks, target=target, term_counts="")
                if n_chunks:
                    e["hits"] = [
                        dict(
                            zip(("key", "heading", "page", "snippet", "score", "n"), h, strict=True)
                        )
                        for h in search(con, target, terms, top)
                    ]
                    if not e["hits"]:
                        e["term_counts"] = term_counts(con, target, terms)
        result.append(item)
    return result


def to_markdown(items: list[dict]) -> str:
    """수집한 후보를 문항별 마크다운 보고서로 바꿔, 사람이 정답 조문을 확인할 출발점을 만든다."""
    out = ["# 골든셋 v0 정답 조문 후보 (자동 키워드 검색 · 확인 필요)", ""]
    for it in items:
        r = it["row"]
        out.append(f"## {r['id']} {r['question']}")
        out.append(f"- 기대 동작: {r['expected_behavior']} · 힌트: {r['evidence_hint']}")
        if not it["searched"]:
            out += ["- 검색 안 함 (근거 없음·판 선택 문항)", ""]
            continue
        for e in it["editions"]:
            if not e["found"]:
                out.append(f"- {e['short']} @ {e['as_of'] or '최신'}: 파일럿에 해당 판 없음")
                continue
            note = f" · 상태 {e['status']} · 조각 {e['n_chunks']}개"
            if e["src"]:
                note += f" (내용 같은 원본 `{e['src'][:40]}…`의 조각을 봄)"
            out.append(f"- {e['short']} {e['sale_from']}판 (`{e['file'][:40]}…`){note}")
            if e["n_chunks"] == 0:
                out.append("  - 후보 없음 — 이 판에 조각이 없음 (OCR 대기·실패·미파싱)")
            elif not e["hits"]:
                out.append(f"  - 후보 없음 — 검색어별 일치 조각: {e['term_counts']}")
            for h in e["hits"]:
                out.append(
                    f"  - `{h['key']}` · {h['heading']} · p.{h['page']} · 점수 {h['score']}"
                    f" (본문 {h['n']}회) — {h['snippet']}…"
                )
        out.append("")
    return "\n".join(out)


def main() -> None:
    """골든셋 CSV와 파일럿 목록을 읽어 정답 조문 후보 보고서를 파일로 저장한다."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--golden", default=str(ROOT / "eval" / "golden" / "golden_v0_draft.csv"))
    ap.add_argument("--out", default=str(ROOT / "eval" / "results" / "golden_candidates_v0.md"))
    ap.add_argument("--top", type=int, default=5)
    args = ap.parse_args()

    pilot = list(csv.DictReader(open(ROOT / "data" / "lake_pilot.csv", encoding="utf-8")))
    rows = list(csv.DictReader(open(args.golden, encoding="utf-8")))
    with connect() as con:
        items = collect(con, pilot, rows, args.top)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(to_markdown(items), encoding="utf-8")
    print(f"{len(rows)}문항 → {args.out}")


if __name__ == "__main__":
    main()
