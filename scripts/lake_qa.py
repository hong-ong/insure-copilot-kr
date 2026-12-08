# 0번 파싱 품질 검수 — 파싱된 조각에 머리글·쪽번호가 섞였는지, 표가 깨졌는지 표본으로 잰다 (C3 완료 기준).
#
# 1) 자동 측정 (표본 파일 N개): 원본 PDF에서 쪽마다 반복되는 머리글·꼬리글 줄을 찾고,
#    그 줄이 조각 본문에 섞인 비율을 잰다. 표(별표) 조각은 "한 줄에 칸 하나"로 흩어진 비율을 잰다.
# 2) 눈 검수용 표본: 유형별로 조각을 골라 원본 쪽 글과 나란히 qa_samples.md에 쓴다.
#    판정은 사람이(또는 검수자가) qa_verdicts.csv에 적는다.
#
# 실행: .venv\Scripts\python.exe scripts\lake_qa.py --files 200 --samples 8

from __future__ import annotations

import argparse
import csv
import random
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lake_batch import KYOBO, LAKE, connect  # noqa: E402

PAGE_NO_RE = re.compile(r"^\s*[-–(]?\s*\d{1,4}\s*[-–)]?\s*$|^\s*\d{1,4}\s*/\s*\d{1,4}\s*$")


def _norm(line: str) -> str:
    """줄을 비교하기 쉽게 다듬는다. 숫자는 #로 바꿔 쪽번호만 다른 머리글을 같은 줄로 본다."""
    return re.sub(r"\d+", "#", re.sub(r"\s+", "", line))


def running_lines(pdf_path: Path) -> set[str]:
    """원본 PDF에서 쪽의 위·아래 3줄 안에 30% 이상의 쪽에서 반복되는 줄(머리글·꼬리글)을 찾는다."""
    import pymupdf

    counts: Counter[str] = Counter()
    with pymupdf.open(pdf_path) as doc:
        n = doc.page_count
        step = max(1, n // 60)  # 큰 파일은 쪽을 건너뛰며 본다
        seen = 0
        for i in range(0, n, step):
            lines = [ln for ln in doc.load_page(i).get_text("text").splitlines() if ln.strip()]
            for ln in set(lines[:3] + lines[-3:]):
                key = _norm(ln)
                if 2 <= len(key) <= 60:
                    counts[key] += 1
            seen += 1
    return {k for k, c in counts.items() if c >= max(3, 0.3 * seen) and k != "#"}


def is_scattered_table(text: str) -> bool:
    """표 조각이 '한 줄에 칸 하나'로 흩어졌는지 본다: 줄 10개 이상, 그중 70% 이상이 12자 이하."""
    lines = [ln for ln in text.splitlines()[1:] if ln.strip()]
    return len(lines) >= 10 and sum(len(ln.strip()) <= 12 for ln in lines) / len(lines) >= 0.7


BROKEN_RE = re.compile(r"[핚늒읷갂슺곾벿맊짂닧젓잒졲젂]")
REPEAT3_RE = re.compile(r"^(.+)\n\1\n\1$", re.M)
CIRCLE_BROKEN_RE = re.compile(r"(^|\n)\s*○\s*\n?\s*\d{1,2}\s")
SECTION_TAIL_RE = re.compile(r"(특\s*약|약\s*관)\s*(\([^)]*\))?\s*$")
DEFECTS = {
    "E1": "쪽번호 줄 섞임",
    "E2": "글꼴 매핑 깨짐",
    "E3": "같은 줄 3번 반복",
    "E4": "표 칸이 한 줄씩 흩어짐",
    "E5a": "내용 없는 짧은 조각(20자 미만)",
    "E5b": "조 조각이 조 제목으로 시작하지 않음",
    "E5c": "조 조각 끝에 다음 구획 제목",
    "E6": "원문자 깨짐(○ + 숫자)",
}


def chunk_defects(text: str, page: int | None, article_no: str | None, chunk_key: str) -> list[str]:
    """조각 하나의 자동 검출 오류 유형 목록 (2026-12-08 통과율 정의: 이 목록이 비면 무결함)."""
    out = []
    lines = [ln.strip() for ln in text.splitlines()]
    if page and any(
        PAGE_NO_RE.match(ln) and abs(int(re.sub(r"\D", "", ln) or -99) - page) <= 2
        for ln in lines
        if ln
    ):
        out.append("E1")
    if len(BROKEN_RE.findall(text)) >= 3:
        out.append("E2")
    if REPEAT3_RE.search("\n".join(ln for ln in lines if ln)):
        out.append("E3")
    if is_scattered_table(text):
        out.append("E4")
    if len(re.sub(r"\s+", "", text)) < 20:
        out.append("E5a")
    is_article = bool(
        article_no and article_no.startswith("제") and "#" not in chunk_key.rsplit("|", 1)[-1]
    )
    if is_article and not re.sub(r"\s+", "", text).startswith(article_no):
        out.append("E5b")
    tail = next((ln for ln in reversed(lines) if ln), "")
    if is_article and SECTION_TAIL_RE.search(tail) and not re.search(r"다\.?$", tail):
        out.append("E5c")
    if CIRCLE_BROKEN_RE.search(text):
        out.append("E6")
    return out


def measure(a) -> None:
    """통과율을 잰다: 무작위 파일 표본의 조각마다 자동 검출 오류를 세고, 무결함·조 번호 비율을 낸다.

    --live N 이면 DB의 기존 조각(이전 파서)과, 같은 파일을 지금 코드로 다시 파싱한 조각을 나란히 잰다(DB 안 바꿈).
    """
    import json

    from lake_batch import parse_file

    rnd = random.Random(a.seed)
    with connect() as con:
        files = con.execute(
            "select file, coalesce(product, file) from lake.files where status in ('parsed','embedded')"
            " and file not like '%%변경대비%%' order by file"
        ).fetchall()
        picked = rnd.sample(files, min(a.files, len(files)))
        result = {}
        for label in ["db"] + (["live"] if a.live else []):
            stats, n_files = Counter(), 0
            examples: dict[str, list] = {}
            for f, product in picked:
                if label == "db":
                    rows = con.execute(
                        "select chunk_key, article_no, page, text from lake.chunks where file=%s",
                        (f,),
                    ).fetchall()
                else:
                    res = parse_file(f, product)
                    stats["file_" + res["status"]] += 1
                    rows = [
                        (c["chunk_key"], c["article_no"], c["page"], c["text"])
                        for c in res["chunks"]
                    ]
                rows = rnd.sample(rows, min(a.per_file, len(rows)))
                n_files += 1
                for key, art, page, text in rows:
                    d = chunk_defects(text, page, art, key)
                    stats["chunks"] += 1
                    stats["clean"] += not d
                    stats["has_article"] += bool(art)
                    stats["has_jo"] += bool(art and art.startswith("제"))
                    for code in d:
                        stats[code] += 1
                        examples.setdefault(code, []).append((f, key, page, text[:600]))
            c = stats["chunks"] or 1
            result[label] = {
                "files": n_files,
                "chunks": stats["chunks"],
                "무결함": f"{stats['clean'] / c:.2%}",
                "위치 번호(조·별표·인용법령 조)": f"{stats['has_article'] / c:.2%}",
                "제N조만": f"{stats['has_jo'] / c:.2%}",
                **{f"{k} {v}": f"{stats[k]} ({stats[k] / c:.2%})" for k, v in DEFECTS.items()},
                **{k: v for k, v in stats.items() if k.startswith("file_")},
            }
            with open(LAKE / f"qa_measure_{label}_examples.txt", "w", encoding="utf-8") as fh:
                for code, items in examples.items():
                    for f, key, page, text in rnd.sample(items, min(5, len(items))):
                        fh.write(f"### {code} {f} · {key} · p{page}\n{text}\n\n")
    out = LAKE / ("qa_measure_live.json" if a.live else "qa_measure.json")
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=1))


def review_samples(a) -> None:
    """눈 검수 표본을 뽑는다: 층(조항·항·별표·인용법령·기타)마다 무작위 조각을 원본 쪽 글과 나란히 파일로 쓴다."""
    import pymupdf

    rnd = random.Random(a.seed)
    strata = {
        "조항": "article_no like '제%%' and paragraph_no is null and heading not like '%%인용법령%%'",
        "항": "paragraph_no is not null",
        "별표": "article_no ~ '^(별표|부표|별첨)'",
        "인용법령": "heading like '%%인용법령%%'",
        "위치 번호 없음": "article_no is null",
    }
    quota = {"조항": 6, "항": 5, "별표": 6, "인용법령": 3, "위치 번호 없음": 4}
    out, n = [], 0
    with connect() as con:
        for name, where in strata.items():
            rows = con.execute(
                "select c.file, c.seq, c.chunk_key, c.heading, c.page, c.text from lake.chunks c"
                " tablesample system (0.5) join lake.files f using (file)"
                f" where f.status = 'parsed' and {where} limit 400"
            ).fetchall()
            for f, seq, key, heading, page, text in rnd.sample(rows, min(quota[name], len(rows))):
                n += 1
                with pymupdf.open(KYOBO / "terms" / f) as doc:
                    lo, hi = max(0, (page or 1) - 1), min(doc.page_count, (page or 1) + 1)
                    orig = "\n".join(doc.load_page(i).get_text("text") for i in range(lo, hi))
                out.append(
                    f"=== R{n:02d} [{name}] {f} · 조각 {seq} · {key} · p{page}\n제목: {heading}\n"
                    f"--- 조각 ---\n{text}\n--- 원본 p{lo + 1}~{hi} (PyMuPDF 기본 추출) ---\n{orig[:4000]}\n"
                )
    path = LAKE / "qa_review2_samples.txt"
    path.write_text("\n".join(out), encoding="utf-8")
    print(f"눈 검수 표본 {n}건 → {path}")


def main() -> None:
    """표본 파일로 머리글 섞임·쪽번호 섞임·표 흩어짐 비율을 재고, 눈 검수용 표본을 파일로 쓴다."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--files", type=int, default=200)
    ap.add_argument("--samples", type=int, default=8, help="유형마다 눈 검수 표본 수")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--measure", action="store_true", help="통과율 측정 (무결함·조 번호 비율)")
    ap.add_argument(
        "--live", action="store_true", help="측정 때 지금 코드로 다시 파싱한 결과도 잰다"
    )
    ap.add_argument("--per-file", type=int, default=50, help="측정 때 파일마다 뽑을 조각 수")
    ap.add_argument("--review", action="store_true", help="눈 검수 표본 24건을 원본 쪽 글과 나란히 쓴다")
    a = ap.parse_args()
    if a.measure:
        measure(a)
        return
    if a.review:
        review_samples(a)
        return
    rnd = random.Random(a.seed)

    with connect() as con:
        files = [
            f
            for (f,) in con.execute(
                "select file from lake.files where status='parsed' order by file"
            )
        ]
        sample_files = rnd.sample(files, min(a.files, len(files)))
        stats = Counter()
        picks: dict[str, list] = {"머리글 섞임 의심": [], "표 흩어짐 의심": [], "일반 조항": []}
        for k, f in enumerate(sample_files, 1):
            heads = running_lines(KYOBO / "terms" / f)
            rows = con.execute(
                "select seq, section, heading, page, text from lake.chunks where file=%s", (f,)
            ).fetchall()
            for seq, section, heading, page, text in rows:
                stats["chunks"] += 1
                body = text.splitlines()
                leak = any(_norm(ln) in heads for ln in body)
                pno = any(PAGE_NO_RE.match(ln) for ln in body)
                table = (
                    bool(section and "별표" in section) or "|" in text or "(별표" in (heading or "")
                )
                stats["header_leak"] += leak
                stats["page_no_line"] += pno
                if table:
                    stats["table_chunks"] += 1
                    stats["table_scattered"] += is_scattered_table(text)
                item = (f, seq, section, heading, page, text)
                if leak:
                    picks["머리글 섞임 의심"].append(item)
                elif table and is_scattered_table(text):
                    picks["표 흩어짐 의심"].append(item)
                elif not table:
                    picks["일반 조항"].append(item)
            if k % 50 == 0:
                print(f"  {k}/{len(sample_files)}", flush=True)

    c = stats["chunks"] or 1
    t = stats["table_chunks"] or 1
    report = [
        ("표본 파일", len(sample_files), ""),
        ("표본 조각", stats["chunks"], ""),
        ("머리글·꼬리글 줄이 섞인 조각", stats["header_leak"], f"{stats['header_leak'] / c:.1%}"),
        ("쪽번호만 있는 줄이 섞인 조각", stats["page_no_line"], f"{stats['page_no_line'] / c:.1%}"),
        ("표 조각", stats["table_chunks"], f"{stats['table_chunks'] / c:.1%}"),
        (
            "표 조각 중 칸이 한 줄씩 흩어진 조각",
            stats["table_scattered"],
            f"{stats['table_scattered'] / t:.1%}",
        ),
    ]
    with open(LAKE / "qa_report.csv", "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["항목", "개수", "비율"])
        w.writerows(report)
    for r in report:
        print(*r)

    with open(LAKE / "qa_samples.md", "w", encoding="utf-8") as fh:
        n = 0
        for kind, items in picks.items():
            for f, seq, section, heading, page, text in rnd.sample(
                items, min(a.samples, len(items))
            ):
                n += 1
                fh.write(
                    f"## S{n:02d} [{kind}] {f} · 조각 {seq} · p{page}\n\n구획: {section} · 제목: {heading}\n\n"
                )
                fh.write("```\n" + text[:1500] + "\n```\n\n")
    print(f"표본 {n}건 → {LAKE / 'qa_samples.md'}")


if __name__ == "__main__":
    main()
