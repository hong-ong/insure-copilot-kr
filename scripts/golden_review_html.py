# 1번 평가 — 골든셋 판정 화면(HTML)을 만든다. 재홍이 한 화면에서 문항·기대 답·후보 조문을 보고
# O / X / 수정, 메모, 근거 조항을 고른 뒤 [CSV에 저장]을 누르면 eval/golden/golden_v0_draft.csv의
# judge · judge_note · evidence_ids · status 칸이 바로 바뀐다(Chrome·Edge). 판정 중에는 브라우저에도 자동 보관한다.
#
# 읽기 전용이다. lake.chunks를 SELECT만 하고, LLM·임베딩 호출은 0회다.
# 결과 HTML에는 약관 본문 일부가 들어가므로 gitignore 대상인 eval/results/에 만든다.
#
# 실행 (집 PC, 판정 폴더 .worktrees\golden 안에서):
#   "..\..\.venv\Scripts\python.exe" scripts\golden_review_html.py
#   → eval\results\golden_review_v0.html 을 더블클릭해서 Chrome 또는 Edge로 연다

from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
from golden_candidates import collect  # noqa: E402
from lake_batch import connect  # noqa: E402

TEMPLATE = Path(__file__).resolve().parent / "templates" / "golden_review.html"
TEXT_LIMIT = 1500  # 후보 조문 본문을 화면에 보여 줄 최대 글자 수
FULL_LIMIT = 2000  # '판 전체에서 직접 찾기'용으로 넣는 조각 본문 최대 글자 수

# 문항별 대조 주의점 — 진단·후보 재생성(2026-12-10)에서 확인한 것. 판정을 대신하지 않는다.
CAUTIONS: dict[str, list[str]] = {
    "G01": [
        "실손 Ⅴ는 중증·비중증 비급여 특약이 나뉘어 있어요. 3대비급여 내용은 제3조 안 소제목에 있어요.",
    ],
    "G06": [
        "교보 약관 용어는 '유사암'이 아니라 '소액암'이에요.",
        "이 판(2026-06-29) 주계약에는 '소액암 정의' 조가 없어요. 소액암 정의는 특약마다 따로 있어요"
        " (예: 항암방사선약물치료특약 제4조 — 후보 14위라 위 5개에 없어요. 아래 '직접 찾기'에 '소액암 정의'를 넣어 찾아 주세요).",
    ],
    "G10": [
        "2107 2025-01-01판은 2024-07-01판과 내용이 같은 중복 판이라, 후보는 2024-07-01판 조각이에요.",
        "같은 조항 키가 두 판에 다 있으면 근거 칸에는 한 번만 적어도 돼요(판은 가입 시점으로 구분).",
    ],
    "G12": [
        "판을 고르는 문항이에요. 조문 근거는 없어도 돼요. 3월 가입자 = 2107 2026-01-01판이 맞는지만 봐 주세요."
    ],
    "G13": [
        "판 미등록 문항이에요. '다른 판으로 대신 답하지 않고 등록 안 됨으로 안내'가 정답인지만 봐 주세요."
    ],
    "G16": [
        "2016판은 3대 비급여 특약이 생기기 전 구조예요. 두 판의 보장 방식 차이를 기대 답과 비교해 주세요."
    ],
    "G19": [
        "비중증 특약에는 자기부담금·공제금액만 다루는 조가 따로 없어요. 공제 내용은 제3조 보상내용 소제목 안에 있어요.",
        "실손 Ⅴ 앞부분에 '공제금액 1회당 3만원과 30% 중 큰 금액' 문구가 있었어요. 초안의 '비중증 50%'와 다를 수 있어요.",
    ],
    "G20": [
        "가입일 경계: 2026-05-05까지 = 2107 2026-01-01판, 05-06부터 = 실손 Ⅴ.",
        "2107 2025-01-01판은 2024-07-01판의 중복 판이에요.",
        "G19의 '비중증 50%' 의심이 여기 금액(Ⅴ 5만원)에도 그대로 걸려요.",
    ],
    "G21": ["MRI 한도는 3대비급여형이 아니라 질병·상해비급여형 쪽 항일 가능성이 커요."],
}
COMMON_CAUTIONS = {
    "refuse_judgment": "거절 문항이에요. 판단을 거절하는 게 정답인지와, 함께 안내할 참고 조문이 맞는지 봐 주세요.",
    "insufficient": "근거 없음 문항이에요. 약관에 정말 근거가 없는지만 봐 주세요. 근거 칸은 비워 둬요.",
}


def chunk_text(con, file: str, key: str) -> str:
    """판 파일에서 조항 키에 해당하는 조각 본문을 길이 제한까지 가져와, 판정 화면에 후보 원문을 보여 준다."""
    row = con.execute(
        "select text from lake.chunks where file = %s and chunk_key = %s order by seq limit 1",
        [file, key],
    ).fetchone()
    return (row[0] or "")[:TEXT_LIMIT] if row else ""


def edition_chunks(con, file: str) -> list[list]:
    """판의 조각 전부를 가져와, 후보 밖의 조항도 재홍이 판정 화면에서 직접 찾을 수 있게 한다."""
    # 후보 5개 밖의 조항도 재홍이 직접 찾을 수 있도록 판의 조각 전부를 화면에 넣는다
    rows = con.execute(
        "select chunk_key, heading, page, left(text, %s) from lake.chunks where file = %s order by seq",
        [FULL_LIMIT, file],
    ).fetchall()
    return [list(r) for r in rows]


def build_payload(con, golden: Path, top: int) -> dict:
    """골든셋 문항의 후보·주의사항·원문·판 조각을 한 데이터로 모아, HTML 판정 화면에 넣을 준비를 한다."""
    pilot = list(csv.DictReader(open(ROOT / "data" / "lake_pilot.csv", encoding="utf-8")))
    with open(golden, encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        header, rows = reader.fieldnames, list(reader)
    items = collect(con, pilot, rows, top)
    for it in items:
        cautions = list(CAUTIONS.get(it["row"]["id"], []))
        common = COMMON_CAUTIONS.get(it["row"]["expected_behavior"])
        if common:
            cautions.append(common)
        it["cautions"] = cautions
        for e in it["editions"]:
            for h in e["hits"]:
                h["text"] = chunk_text(con, e["target"], h["key"])
    targets = {e["target"] for it in items for e in it["editions"] if e.get("n_chunks")}
    return {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "csv_name": golden.name,
        "csv_path": str(golden),
        "header": header,
        "items": items,
        "chunks": {t: edition_chunks(con, t) for t in sorted(targets)},
    }


def render(payload: dict) -> str:
    """판정 데이터를 JSON으로 HTML 템플릿에 끼워 넣어, 파일 하나로 열리는 판정 화면을 만든다."""
    data = json.dumps(payload, ensure_ascii=False, default=str).replace("</", "<\\/")
    return TEMPLATE.read_text(encoding="utf-8").replace("/*__DATA__*/null", data)


def main() -> None:
    """골든셋 CSV로 판정 데이터를 만들어 HTML 판정 화면 파일을 저장한다."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--golden", default=str(ROOT / "eval" / "golden" / "golden_v0_draft.csv"))
    ap.add_argument("--out", default=str(ROOT / "eval" / "results" / "golden_review_v0.html"))
    ap.add_argument("--top", type=int, default=5)
    args = ap.parse_args()
    with connect() as con:
        payload = build_payload(con, Path(args.golden), args.top)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(render(payload), encoding="utf-8")
    print(f"{len(payload['items'])}문항 판정 화면 → {args.out}")


if __name__ == "__main__":
    main()
