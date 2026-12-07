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


def main() -> None:
    """표본 파일로 머리글 섞임·쪽번호 섞임·표 흩어짐 비율을 재고, 눈 검수용 표본을 파일로 쓴다."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--files", type=int, default=200)
    ap.add_argument("--samples", type=int, default=8, help="유형마다 눈 검수 표본 수")
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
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
