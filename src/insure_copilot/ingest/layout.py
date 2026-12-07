# AI 작성 · 검토 대기 — 재홍 결정(2026-12-06 "에이전트가 한 게 곧 내가 한 것", 2026-12-08 "고쳐줘")에 따라 에이전트가 작성
"""PDF 쪽 글을 행 단위로 다시 짜고, 머리글·쪽번호·겹친 글자·글꼴 매핑 깨짐을 걷어 낸다.

0번 레이크 재파싱(scripts/lake_batch.py)에서 쓴다. 서비스 업로드 경로(formats.extract)는 그대로 둔다.
고치는 것 (2026-12-08 눈 검수 24건에서 찾은 오류 유형):
- E1 쪽번호·머리글 섞임: 쪽 위·아래 여백(높이 10%)에 있는 줄 중 숫자뿐인 줄과 여러 쪽에서 반복되는 줄을 지운다.
- E3 겹친 글자 반복: 굵게 보이려고 같은 글자를 같은 자리에 겹쳐 찍은 PDF → 같은 자리 같은 글자는 한 번만.
- E4 표 행 구조 소실: 같은 높이에 있는 칸들을 한 행으로 모으고, 칸 사이를 " | "로 잇는다.
  괘선 표가 있는 쪽은 표 칸 상자 단위로 모아 여러 줄짜리 칸이 줄마다 섞이지 않게 한다.
- E6 원문자 깨짐: "○"와 그 안에 찍힌 숫자 "16" → "⑯".
- E2 글꼴 매핑 깨짐: 받침이 엉뚱하게 찍힌 문서(발생핚·읷반·보험기갂)를 찾아 낸다.
  받침을 규칙으로 되돌려 보면 "실종→신종"처럼 규칙 밖 글자가 남아서, 고치지 않고 OCR 대기로 돌린다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"
SPACE_GAP_RATIO = 0.25  # 글자 간격이 글자 크기의 이 비율보다 크면 띄어쓰기 (formats.py와 같은 값)
CELL_GAP_RATIO = 2.5  # 같은 행의 두 조각 사이가 글자 크기의 이 배수보다 멀면 표의 다른 칸으로 본다
TABLE_TRIGGER_ROWS = 3  # 칸이 둘 이상인 행이 이만큼 있는 쪽만 괘선 표 찾기를 돌린다 (쪽당 30~50ms라 전부 돌리면 느림)
MARGIN = 0.1  # 쪽 높이의 위·아래 이 비율 안을 머리글·꼬리글 자리(여백)로 본다
PAGE_NO_RE = re.compile(
    r"^\s*(?:[-–—(]\s*)?\d{1,4}(?:\s*[-–—)])?\s*$"  # 12 / - 12 - / (12)
    r"|^\s*\d{1,4}\s*/\s*\d{1,4}\s*$"  # 12/300
    r"|^\s*[pP](?:age)?\.?\s*\d{1,4}\s*$"
)
# 구획·조 머리 줄은 반복돼도(특약마다 "제1관 목적 및 용어의 정의") 머리글로 지우지 않는다
STRUCTURE_RE = re.compile(r"^\s*제\s*\d+\s*[관조]|특\s*약|약\s*관\s*$")
# 글꼴 매핑이 깨진 문서에만 나오는 글자 (정상 한국어에서는 거의 안 쓰는 음절)
BROKEN_MARKERS = set("핚읷갂맊짂읶젂홖렦핛곾늒")


@dataclass
class Seg:
    """PDF가 한 줄로 묶어 준 글 조각 하나와 그 위치."""

    text: str
    x0: float
    x1: float
    y0: float
    y1: float
    size: float

    @property
    def yc(self) -> float:
        """조각의 세로 가운데 위치."""
        return (self.y0 + self.y1) / 2


def _fix_circled(chars: list[dict]) -> list[dict]:
    """ "○" 안에 숫자를 겹쳐 찍은 원문자(○ + 16)를 한 글자(⑯)로 합친다."""
    out, i = [], 0
    while i < len(chars):
        ch = chars[i]
        if ch["c"] == "○":
            x0, _, x1, _ = ch["bbox"]
            j, digits = i + 1, ""
            while j < len(chars) and chars[j]["c"].isdigit():
                cx = (chars[j]["bbox"][0] + chars[j]["bbox"][2]) / 2
                if not (x0 - 1 <= cx <= x1 + 1):
                    break
                digits += chars[j]["c"]
                j += 1
            if digits and 1 <= int(digits) <= 20:
                out.append({**ch, "c": CIRCLED[int(digits) - 1]})
                i = j
                continue
        out.append(ch)
        i += 1
    return out


def _segments(page) -> list[Seg]:
    """쪽에서 글 조각(PDF 줄)을 뽑는다. 같은 자리에 겹쳐 찍힌 같은 글자는 한 번만 센다."""
    seen: set[tuple[str, int, int]] = set()
    segs: list[Seg] = []
    for block in page.get_text("rawdict")["blocks"]:
        for line in block.get("lines", []):
            chars, sizes = [], []
            for span in line["spans"]:
                for ch in span["chars"]:
                    c = ch["c"]
                    if not c.isspace():
                        key = (c, round(ch["bbox"][0] / 2), round(ch["bbox"][1] / 2))
                        if key in seen:  # 겹쳐 찍은 글자
                            continue
                        seen.add(key)
                    chars.append({"c": c, "bbox": ch["bbox"], "size": span["size"]})
                    sizes.append(span["size"])
            chars = _fix_circled(chars)
            if not any(not ch["c"].isspace() for ch in chars):
                continue
            out, prev_x1 = [], None
            for ch in chars:
                c = ch["c"]
                if c.isspace():
                    if out and out[-1] != " ":
                        out.append(" ")
                else:
                    gap = ch["size"] * SPACE_GAP_RATIO
                    if prev_x1 is not None and ch["bbox"][0] - prev_x1 > gap and out[-1:] != [" "]:
                        out.append(" ")
                    out.append(c)
                prev_x1 = ch["bbox"][2]
            boxes = [ch["bbox"] for ch in chars if not ch["c"].isspace()]
            segs.append(
                Seg(
                    "".join(out).strip(),
                    min(b[0] for b in boxes),
                    max(b[2] for b in boxes),
                    min(b[1] for b in boxes),
                    max(b[3] for b in boxes),
                    sorted(sizes)[len(sizes) // 2],
                )
            )
    return segs


def _rows(segs: list[Seg]) -> list[list[Seg]]:
    """세로 위치가 겹치는 조각끼리 한 행으로 묶는다 (위에서 아래, 행 안에서는 왼쪽에서 오른쪽)."""
    rows: list[list[Seg]] = []
    for s in sorted(segs, key=lambda s: (s.yc, s.x0)):
        if rows:
            r = rows[-1]
            h = min(s.y1 - s.y0, r[0].y1 - r[0].y0) or 1
            if abs(s.yc - r[0].yc) <= 0.5 * h and all(
                s.x0 >= o.x1 - 1 or s.x1 <= o.x0 + 1 for o in r
            ):
                r.append(s)
                continue
        rows.append([s])
    return [sorted(r, key=lambda s: s.x0) for r in rows]


def _is_two_column(rows: list[list[Seg]], width: float) -> bool:
    """두 단 편집 쪽인지 본다: 가운데를 기준으로 좌우 모두 긴 글이 놓인 행이 5개 이상."""
    mid = width / 2
    n = 0
    for r in rows:
        left = [s for s in r if s.x1 <= mid + 5]
        right = [s for s in r if s.x0 >= mid - 5]
        if left and right and len(left[-1].text) >= 20 and len(right[0].text) >= 20:
            n += 1
    return n >= 5


def _row_text(r: list[Seg]) -> str:
    """행 하나를 글로 바꾼다. 칸 사이가 멀면 표 칸으로 보고 " | "로 잇는다."""
    out = r[0].text
    for a, b in zip(r, r[1:], strict=False):
        sep = " | " if b.x0 - a.x1 > CELL_GAP_RATIO * max(a.size, b.size) else " "
        out += sep + b.text
    return out


Row = tuple[str, float, float]  # (글, 쪽 높이 대비 위쪽 위치, 아래쪽 위치) — 0이 맨 위, 1이 맨 아래


def _inside(s: Seg, box) -> bool:
    """조각의 가운데가 상자(x0, y0, x1, y1) 안에 있는지 본다."""
    cx = (s.x0 + s.x1) / 2
    return box[0] - 1 <= cx <= box[2] + 1 and box[1] - 1 <= s.yc <= box[3] + 1


def _table_rows(page, segs: list[Seg]) -> tuple[list[tuple[str, float, float]], set[int]]:
    """괘선 표를 찾아 표의 행마다 "칸 | 칸 | 칸" 글을 만든다. 표 안에 든 조각 번호도 돌려준다.

    여러 줄짜리 칸이 줄 단위로 섞이지 않도록(2026-12-08 눈 검수 R16·R17) 칸 상자 안의 조각을 모아 칸 하나로 잇는다.
    칸 글은 PyMuPDF 표 추출 글 대신 이 모듈의 조각(띄어쓰기 복원·겹친 글자 정리)을 쓴다.
    """
    try:
        tables = page.find_tables().tables
    except Exception:  # 표 찾기가 실패한 쪽은 행 단위 결과를 그대로 쓴다
        return [], set()
    out, used = [], set()
    for tb in tables:
        if tb.col_count < 2:  # 테두리만 친 안내 상자는 표가 아니다
            continue
        for row in tb.rows:
            cells = []
            for box in row.cells:
                if box is None:
                    continue
                inside = [i for i, s in enumerate(segs) if i not in used and _inside(s, box)]
                used.update(inside)
                text = " ".join(
                    segs[i].text for i in sorted(inside, key=lambda i: (segs[i].yc, segs[i].x0))
                )
                if text.strip():
                    cells.append(text.strip())
            if cells:
                out.append((" | ".join(cells), row.bbox[1], row.bbox[3]))
    return out, used


def page_rows(page) -> list[Row]:
    """쪽 하나를 행 목록으로 바꾼다. 두 단 편집 쪽은 PDF가 준 순서(단 순서)를 그대로 쓴다.

    칸이 둘 이상인 행이 3개 이상이면 괘선 표가 있다고 보고 표는 칸 상자 단위로 다시 짠다(_table_rows).
    """
    h = page.rect.height or 1
    segs = _segments(page)
    rows = _rows(segs)
    if _is_two_column(rows, page.rect.width):
        return [(s.text, s.y0 / h, s.y1 / h) for s in segs]
    if sum(len(r) >= 2 for r in rows) >= TABLE_TRIGGER_ROWS:
        trows, used = _table_rows(page, segs)
        if trows:
            rest = [s for i, s in enumerate(segs) if i not in used]
            items = [
                (_row_text(r), min(s.y0 for s in r), max(s.y1 for s in r)) for r in _rows(rest)
            ]
            items += trows
            items.sort(key=lambda it: (it[1], it[2]))
            return [(t, y0 / h, y1 / h) for t, y0, y1 in items]
    return [(_row_text(r), min(s.y0 for s in r) / h, max(s.y1 for s in r) / h) for r in rows]


def _norm(line: str) -> str:
    """머리글 비교용: 공백을 지우고 숫자를 #로 바꾼다 (쪽번호만 다른 머리글을 같은 줄로 본다)."""
    return re.sub(r"\d+", "#", re.sub(r"\s+", "", line))


def _protected(rows: list[str], i: int) -> bool:
    """지우면 안 되는 줄인지 본다: 조·관 머리, 또는 바로 아래 5줄 안에 새 구획(제1관·제N조(목적))이 시작."""
    if re.match(r"^\s*제\s*\d+\s*[관조]", rows[i]):
        return True
    # 별표·부표·별첨 제목과 부록 제목은 쪽 맨 위에 자주 놓여 머리글처럼 반복되지만 구획 경계다 (눈 검수 R07)
    if re.match(r"^\s*[\(（<〈＜\[]\s*(별\s*표|부\s*표|별\s*첨|부\s*록|붙\s*임)", rows[i]):
        return True
    below = "\n".join(rows[i + 1 : i + 6])
    return bool(
        re.search(r"(^|\n)\s*제\s*\d+\s*관|(^|\n)\s*제\s*\d+\s*조\s*[\(（]\s*목\s*적", below)
    )


def _in_margin(row: Row) -> bool:
    """행이 쪽 위·아래 여백(머리글·꼬리글 자리)에 있는지 본다."""
    return row[2] <= MARGIN or row[1] >= 1 - MARGIN


def _longest_close_run(pnos: list[int], gap: int = 2) -> int:
    """쪽 번호 목록에서 간격 gap 이하로 이어지는 가장 긴 줄기의 길이를 센다 (머리글은 이웃 쪽마다 찍힌다)."""
    best = run = 1 if pnos else 0
    for a, b in zip(pnos, pnos[1:], strict=False):
        run = run + 1 if b - a <= gap else 1
        best = max(best, run)
    return best


def clean_pages(pages: list[list[Row]]) -> list[list[str]]:
    """여백에 있는 쪽번호 줄과 여러 쪽에서 반복되는 머리글·꼬리글을 지우고, 연달아 반복되는 줄을 합친다.

    본문 자리의 줄은 여러 쪽에서 반복돼도 지우지 않는다: 같은 특약 약관이 여러 벌 실린 통합약관에서는
    본문 줄도 같은 자리에 반복되므로, 위치(여백)를 보지 않으면 실제 조항 글이 지워진다(2026-12-08 시험에서 확인).
    """
    seen_on: dict[str, list[int]] = {}
    for pno, rows in enumerate(pages):
        for k in {_norm(r[0]) for r in rows if _in_margin(r)}:
            if 2 <= len(k) <= 80 and k != "#":
                seen_on.setdefault(k, []).append(pno)
    # 머리글은 이웃한 쪽마다(홀짝 쪽이면 한 쪽 건너) 이어서 찍힌다. 같은 특약이 여러 벌 실린 통합약관에서
    # 쪽 맨 위에 우연히 같은 본문 줄("합니다.", "또는 혈액(hemic system)검사에 …")이 수십 쪽 간격으로 반복되는 것과
    # 가르려고, 2쪽 이내 간격으로 3쪽 이상 이어질 때만 머리글로 본다 (눈 검수 3차 R07·R11 본문 줄 삭제)
    running = {k for k, pnos in seen_on.items() if _longest_close_run(pnos) >= 3}

    out = []
    for rows in pages:
        texts = [r[0] for r in rows]
        keep = []
        for i, r in enumerate(rows):
            if _in_margin(r):
                if PAGE_NO_RE.match(r[0]):
                    continue
                if _norm(r[0]) in running and not _protected(texts, i):
                    continue
            keep.append(r[0])
        out.append(_collapse_repeats(keep))
    return out


def _collapse_repeats(rows: list[str]) -> list[str]:
    """같은 줄이 3번 이상 연달아 나오거나, 조·관 머리 줄이 2번 연달아 나오면 한 번만 남긴다."""
    out: list[str] = []
    run = 0
    for ln in rows:
        # 숫자까지 같은 줄만 반복으로 본다 (_norm은 숫자를 지워서 "31일~60일"과 "61일~90일" 표 행을 같은 줄로 봤다)
        if out and re.sub(r"\s+", "", ln) == re.sub(r"\s+", "", out[-1]) and ln.strip():
            run += 1
            if run >= 2 or STRUCTURE_RE.match(ln) or len(ln.strip()) >= 8:
                continue
            out.append(ln)
        else:
            run = 0
            out.append(ln)
    return out


def is_broken_font(text: str) -> bool:
    """받침이 엉뚱하게 찍힌 글꼴 매핑 깨짐 문서인지 본다 (정상 글에 거의 없는 표지 글자가 20번 이상)."""
    return sum(text.count(c) for c in BROKEN_MARKERS) >= 20


def pdf_pages(data: bytes) -> list[str]:
    """PDF를 쪽별 글로 바꾼다: 겹친 글자·원문자 정리 → 행 복원 → 머리글·쪽번호·반복 줄 정리."""
    import pymupdf

    with pymupdf.open(stream=data, filetype="pdf") as doc:
        raw = [page_rows(p) for p in doc]
    return ["\n".join(rows) + "\n" for rows in clean_pages(raw)]
