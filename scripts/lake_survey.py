# 0번 1단계 — E 드라이브 교보 약관 전체를 훑어 매니페스트(파일 목록표)를 만든다.
#
# 원본은 읽기만 한다. 결과는 E:\insure-copilot-data\lake\ 아래에 쓴다.
#   survey_files.jsonl   파일마다 한 줄: 크기·해시·쪽수·표본 쪽 글자 수·스캔 의심 여부 (중단 후 재실행하면 이어서 함)
#   manifest_full.csv    위 결과 + manifest.jsonl의 상품·판·판매기간을 합친 전체 매니페스트
#   catalog.csv          약관명 / 판 / 개시일 / 시행일 목록표 (사람이 보는 용도)
#
# 실행 (8.3 짧은 경로에서, 한글 경로 함정 회피):
#   .venv\Scripts\python.exe scripts\lake_survey.py scan     # 전체 파일 훑기 (병렬)
#   .venv\Scripts\python.exe scripts\lake_survey.py manifest # 상품 정보와 합쳐 CSV 만들기
#   .venv\Scripts\python.exe scripts\lake_survey.py catalog  # 약관명/판/개시일/시행일 목록표 (파싱 후)

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

KYOBO = Path(r"E:\insure-copilot-data\kyobo")
LAKE = Path(r"E:\insure-copilot-data\lake")
SAMPLE_PAGES = 8  # 스캔 여부를 보려고 글자를 세어 볼 쪽 수 (앞 3쪽 + 고르게 5쪽)
HANGUL = re.compile(r"[가-힣]")


def probe_file(path_str: str) -> dict:
    """파일 하나의 크기·내용 해시·쪽수·표본 쪽 글자 수를 재서, 중복 판과 스캔본을 가려낼 근거를 만든다."""
    import pymupdf as fitz  # PyMuPDF — 프로세스마다 따로 불러온다

    path = Path(path_str)
    out: dict = {"file": path.name, "bytes": path.stat().st_size}
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    out["sha256"] = h.hexdigest()
    try:
        doc = fitz.open(path)
    except Exception as e:  # 손상된 파일
        out.update(error=f"open: {e}"[:300])
        return out
    with doc:
        n = doc.page_count
        out["pages"] = n
        out["encrypted"] = bool(doc.needs_pass)
        idx = sorted(set(list(range(min(3, n))) + [int(n * k / 6) for k in range(1, 6) if n > 3]))[
            :SAMPLE_PAGES
        ]
        chars = hangul = images = 0
        for i in idx:
            try:
                page = doc.load_page(i)
                t = page.get_text("text")
                images += len(page.get_images(full=False))
            except Exception as e:
                out.setdefault("page_errors", []).append(f"p{i}: {e}"[:120])
                continue
            chars += len(t.strip())
            hangul += len(HANGUL.findall(t))
        out["sample_pages"] = len(idx)
        out["sample_chars_per_page"] = round(chars / max(len(idx), 1))
        out["sample_hangul_ratio"] = round(hangul / max(chars, 1), 3)
        out["sample_images_per_page"] = round(images / max(len(idx), 1), 2)
        # 글자가 거의 없는데 그림이 있으면 스캔본으로 본다 → OCR 대상
        out["scanned_like"] = out["sample_chars_per_page"] < 80 and images > 0
    return out


def scan(workers: int) -> None:
    """terms 폴더의 모든 PDF를 병렬로 훑어 survey_files.jsonl에 쌓는다. 이미 훑은 파일은 건너뛴다."""
    LAKE.mkdir(parents=True, exist_ok=True)
    out_path = LAKE / "survey_files.jsonl"
    done = set()
    if out_path.exists():
        done = {json.loads(line)["file"] for line in open(out_path, encoding="utf-8")}
    files = sorted(p for p in (KYOBO / "terms").iterdir() if p.is_file())
    todo = [str(p) for p in files if p.name not in done]
    print(f"전체 {len(files)} · 이미 처리 {len(done)} · 남은 {len(todo)}", flush=True)
    started = time.time()
    with open(out_path, "a", encoding="utf-8") as f, ProcessPoolExecutor(workers) as ex:
        futs = {ex.submit(probe_file, p): p for p in todo}
        for k, fut in enumerate(as_completed(futs), 1):
            try:
                row = fut.result()
            except Exception as e:
                row = {"file": Path(futs[fut]).name, "error": f"probe: {e}"[:300]}
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            if k % 200 == 0:
                f.flush()
                print(f"  {k}/{len(todo)} · {time.time() - started:,.0f}초", flush=True)
    print("끝", flush=True)


def first_file_by_hash(rows: list[dict], sale_from_of: dict[str, str]) -> dict[str, str]:
    """내용 해시마다 '원본'으로 삼을 파일을 고른다: 판매 시작이 가장 이른 파일(같으면 이름순). 나머지는 중복으로 본다."""
    first: dict[str, str] = {}
    for r in sorted(rows, key=lambda r: (sale_from_of.get(r["file"], ""), r["file"])):
        sha = r.get("sha256")
        if sha and sha not in first:
            first[sha] = r["file"]
    return first


def build_manifest() -> None:
    """훑은 결과에 상품·판매기간 정보를 붙이고, 내용이 같은 파일(해시 동일)을 묶어 전체 매니페스트 CSV를 쓴다."""
    meta: dict[str, dict] = {}
    for line in open(KYOBO / "manifest.jsonl", encoding="utf-8"):
        p = json.loads(line)
        for per in p["periods"]:
            if per.get("terms"):
                meta.setdefault(
                    per["terms"],
                    {
                        "product_id": p["product_id"],
                        "product_code": p["product_code"],
                        "product": p["name"],
                        "category": p["category"],
                        "on_sale": p["on_sale"],
                        "period_id": per["period_id"],
                        "sale_from": per["sale_start"],
                        "sale_to": per["sale_end"] or "",
                    },
                )
    rows = [json.loads(line) for line in open(LAKE / "survey_files.jsonl", encoding="utf-8")]
    first_by_hash = first_file_by_hash(rows, {f: m.get("sale_from") or "" for f, m in meta.items()})
    fields = [
        "file",
        "product_id",
        "product_code",
        "product",
        "category",
        "on_sale",
        "period_id",
        "sale_from",
        "sale_to",
        "file_format",
        "bytes",
        "pages",
        "sample_chars_per_page",
        "sample_hangul_ratio",
        "scanned_like",
        "encrypted",
        "sha256",
        "duplicate_of",
        "error",
    ]
    with open(LAKE / "manifest_full.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in sorted(rows, key=lambda r: r["file"]):
            m = meta.get(r["file"], {})
            dup = first_by_hash.get(r.get("sha256") or "")
            w.writerow(
                {
                    **m,
                    **r,
                    "file_format": "pdf",
                    "duplicate_of": dup if dup and dup != r["file"] else "",
                }
            )
    print(
        f"manifest_full.csv {len(rows)}행 · 메타 없는 파일 {sum(1 for r in rows if r['file'] not in meta)}"
    )


DATE_PATTERNS = [
    # (정규식, 연·월·일 해석) — 파일 이름 속 날짜. [20160415172238287] 같은 17자리 등록 시각은 앞에서 지운다.
    (re.compile(r"(?<!\d)((?:19|20)\d{2})[.\-_ ](\d{1,2})[.\-_ ](\d{1,2})(?!\d)"), "ymd"),
    (re.compile(r"(?<!\d)((?:19|20)\d{2})(\d{2})(\d{2})(?!\d)"), "ymd"),
    (re.compile(r"(?<![\d.])(\d{2})\.(\d{2})\.(\d{2})(?![\d.])"), "yy"),
    (re.compile(r"\(((?:19|20)\d{2})\.(\d{1,2})\)"), "ym"),
]
EFFECTIVE_RE = re.compile(
    r"((?:19|20)\d{2})\s*[.년]\s*(\d{1,2})\s*[.월]\s*(\d{1,2})\s*일?\s*(?:부터|이후)?\s*시행"
)
EDITION_TAG_RE = re.compile(r"\[(D\d{4}|D)\]|(?<![\d.])(\d{2}\.\d{2})(?![\d.])\s*\(|_(\d{4})_")


def date_in_name(name: str) -> tuple[str, str]:
    """파일 이름에서 약관 날짜(보통 시행일)를 찾는다. 찾은 날짜와 '어떻게 찾았는지'를 함께 돌려준다."""
    s = re.sub(r"\[\d{14,}\]", "", name)  # 공시 등록 시각
    s = re.sub(r"^\d{13}_", "", s)  # 앞머리 13자리 업로드 시각
    s = re.sub(r"_v\d+\.pdf$|\.pdf$", "", s, flags=re.I)
    for rx, kind in DATE_PATTERNS:
        ms = list(rx.finditer(s))
        if not ms:
            continue
        g = ms[-1].groups()  # 이름 끝쪽 날짜가 판 날짜인 경우가 많다
        if kind == "ymd":
            y, m, d = int(g[0]), int(g[1]), int(g[2])
        elif kind == "yy":
            y = int(g[0]) + (1900 if int(g[0]) > 50 else 2000)
            m, d = int(g[1]), int(g[2])
        else:
            if 1 <= int(g[1]) <= 12:
                return f"{g[0]}-{int(g[1]):02d}", "파일명(연·월만)"
            continue
        if 1 <= m <= 12 and 1 <= d <= 31:
            return f"{y}-{m:02d}-{d:02d}", "파일명"
    return "", ""


def doc_kind(name: str) -> str:
    """파일 이름으로 문서 종류를 가른다. 변경대비표는 약관 본문이 아니라 표시해 둔다."""
    for key, label in [
        ("변경대비", "변경대비표"),
        ("중도부가", "중도부가특약 약관"),
        ("통합약관", "통합약관"),
        ("인쇄약관", "인쇄약관"),
        ("약관", "약관"),
    ]:
        if key in name:
            return label
    return "약관(이름에 표시 없음)"


def build_catalog() -> None:
    """약관명 / 판 / 개시일 / 시행일 목록표를 만든다. 개시일은 공시 매니페스트, 시행일은 파일명 → 본문 부칙 순으로 채우고 빈칸은 표시한다."""
    import psycopg

    rows = list(csv.DictReader(open(LAKE / "manifest_full.csv", encoding="utf-8-sig")))
    # 본문 부칙의 "○년 ○월 ○일부터 시행" — 파싱된 조각에서 찾는다 (파일명에 날짜가 없을 때만 쓴다)
    body_dates: dict[str, str] = {}
    with psycopg.connect("host=localhost port=54329 user=postgres dbname=lake") as con:
        q = r"""select file, text from lake.chunks where text ~ '시행' and text ~ '(19|20)\d\d\s*[.년]'"""
        for file, text in con.execute(q):
            for m in EFFECTIVE_RE.finditer(text):
                d = f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
                if d > body_dates.get(file, ""):
                    body_dates[file] = d  # 가장 늦은 시행일 = 이 판의 시행일로 본다
        status = dict(con.execute("select file, status from lake.files").fetchall())

    by_product: dict[str, list[dict]] = {}
    for r in rows:
        by_product.setdefault(r["product_id"] or r["file"], []).append(r)
    out = []
    for prows in by_product.values():
        prows.sort(key=lambda r: (r["sale_from"], r["file"]))
        for k, r in enumerate(prows, 1):
            eff, how = date_in_name(r["file"])
            src = (
                r["duplicate_of"] or r["file"]
            )  # 내용 중복 파일은 원본 파일의 본문 날짜를 그대로 쓴다
            if not eff and src in body_dates:
                eff, how = body_dates[src], "본문 부칙"
            tag = next(
                (
                    g
                    for m in EDITION_TAG_RE.finditer(r["product"] + " " + r["file"])
                    for g in m.groups()
                    if g
                ),
                "",
            )
            flags = []
            if not eff:
                flags.append("시행일 없음")
            elif len(eff) == 10 and r["sale_from"] and eff > r["sale_from"]:
                flags.append("시행일이 개시일보다 늦음")
            kind = doc_kind(r["file"])
            if kind == "변경대비표":
                flags.append("약관 본문 아님")
            if r["duplicate_of"]:
                flags.append("내용 중복")
            out.append(
                {
                    "약관명": r["product"],
                    "판": f"{k}판/{len(prows)}",
                    "판표시": tag,
                    "개시일": r["sale_from"],
                    "판매종료일": r["sale_to"],
                    "시행일": eff,
                    "시행일_출처": how,
                    "문서종류": kind,
                    "분류": r["category"],
                    "쪽수": r["pages"],
                    "처리상태": status.get(r["file"], ""),
                    "확인필요": "; ".join(flags),
                    "파일": r["file"],
                }
            )
    out.sort(key=lambda r: (r["약관명"], r["개시일"]))
    with open(LAKE / "catalog.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0].keys()))
        w.writeheader()
        w.writerows(out)
    from collections import Counter

    print(
        f"catalog.csv {len(out)}행 · 시행일 출처 {Counter(r['시행일_출처'] or '없음' for r in out)}"
    )
    print(f"문서종류 {Counter(r['문서종류'] for r in out)}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["scan", "manifest", "catalog"])
    ap.add_argument("--workers", type=int, default=8)
    a = ap.parse_args()
    if a.cmd == "scan":
        scan(a.workers)
    elif a.cmd == "manifest":
        build_manifest()
    else:
        build_catalog()
    sys.exit(0)
