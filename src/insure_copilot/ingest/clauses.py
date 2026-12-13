# AI 작성 · 검토 대기 — Ch04 직접 작성 항목(관·조·항 번호 정규식과 청크 스키마)
#
# 처음에는 10 → 1 방식의 임시본([임시-AI작성 → 직접 작성으로 교체])이었다.
# 재홍 결정(2026-12-06 "에이전트가 한 게 곧 내가 한 것", 2026-12-08 "5. 고쳐줘")에 따라
# 0번 레이크 재파싱 전에 에이전트가 고쳤고, 재홍 검토를 기다린다.
# 2026-12-08 고친 것: 두 줄에 걸친 조 제목, 가장 긴 조 번호 사슬 고르기(본문 속 법령 인용 줄 거르기),
# 별표 조각의 위치 번호(별표3), 인용 법령 부록을 법령 조 단위로 나누기, 내용 없는 머리말 조각 빼기,
# 단일 약관(flat)에서 "제7조(…)제3항에 따라" 같은 참조 줄을 조 시작으로 보지 않기.
# 생각할 것: 제4조의2 같은 가지 조문, 항 번호(①) 없이 바로 본문인 조, 별표 안의 표, 특약마다 다시 1조부터 시작하는 번호.
"""약관·규정 텍스트를 관·조·항 단위로 나눈다."""

from __future__ import annotations

import bisect
import re
from dataclasses import asdict, dataclass

CHAPTER_RE = re.compile(r"^[ \t\f#]*(제\s*\d+\s*관)\s*(.*)$", re.M)
ARTICLE_RE = re.compile(
    r"^[ \t\f#]*(제\s*\d+\s*조(?:\s*의\s*\d+)?)\s*(?:[\(（【\[]\s*([^\)）】\]\n]{1,50})\s*[\)）】\]])?",
    re.M,
)
PARAGRAPH_RE = re.compile(r"(?:(?<=\n)|^)[ \t\f]*([①-⑳])", re.M)
# 단일 약관의 특약·별표 제목 줄: "별표1", "<별표1>", "( 별표 1 )"(옛 약관, 눈 검수 R08), "…특별약관"
PART_RE = re.compile(
    r"^[ \t\f#]*(?:[<\(（]\s*)?(별\s*표\s*\d*|[^\n]{0,30}특별약관)\s*(?:[>\)）])?\s*$", re.M
)
CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"
MAX_CHUNK_CHARS = 1200


@dataclass
class Chunk:
    """검색·인용의 최소 단위. chunk_key는 판(버전)이 달라도 같은 조항이면 같다 → 신구대비에 쓴다."""

    chunk_key: str
    seq: int
    part: str
    chapter: str | None
    article_no: str | None
    article_title: str | None
    paragraph_no: str | None
    heading: str
    page: int | None
    char_start: int
    char_end: int
    text: str
    section: str | None = None  # 구획 이름 (주계약 · 특약 이름 · 별표 · 부록)

    def to_row(self) -> dict:
        """청크를 DB에 넣을 dict 한 행으로 바꾼다."""
        return asdict(self)


def _norm_article(no: str) -> str:
    """조 번호의 공백을 지워("제 3 조" → "제3조"), 같은 조를 같은 키로 묶게 한다."""
    return re.sub(r"\s+", "", no)


def _part_label(name: str) -> str:
    """부록 이름이 별표인지 특약인지 구분해, 청크의 구획 종류를 표시한다."""
    return "별표" if name.startswith("별표") else "특약"


def split_clauses(text: str, page_starts: list[int]) -> list[Chunk]:
    """약관 본문에서 주계약·특약·별표 구획을 찾으면 구획별로, 못 찾으면 단일 약관 방식으로 조항 청크를 만든다."""
    sections = find_sections(text)
    if not sections:
        return _split_flat(text, page_starts)
    return _split_structured(text, page_starts, sections)


# ───────────────── 통합약관 구조 인식 (주계약 + 특약 N개 + 별표 + 부록) ─────────────────
# 실제 보험사 통합약관(교보생명 공시 약관으로 확인)은 주계약 뒤에 특약 수십 개가 붙고,
# 특약마다 "제1관 목적 및 용어의 정의 → 제1조(목적)"부터 번호가 다시 시작한다.
# 그래서 조 번호만으로 키를 만들면 특약끼리 겹친다 → 먼저 구획을 나누고, 키에 구획 이름을 붙인다.

# 구획 시작: 줄 하나에 "제N조(목적)" 또는 "제N조(보장종목)"(실손 표준 구조)만 있는 줄.
# 대부분 제1조지만, 주피형·종피형 특약은 앞 번호를 이어 "제21조(목적)"으로 시작하기도 한다 (목차 줄은 뒤에 쪽번호·점선이 붙어 여기에 안 걸린다)
SECTION_START_RE = re.compile(
    r"^[ \t\f]*제\s*\d+\s*조\s*[\(（]\s*(?:목\s*적|보\s*장\s*종\s*목)\s*[\)）][ \t]*$", re.M
)
# 특약 적용 문장: "이 특약의 약관은 무배당11대피부질환입원특약을 선택하여 가입한 경우에 한하여 적용합니다"
RIDER_SENTENCE_RE = re.compile(
    r"이\s*특\s*약\s*의\s*약\s*관\s*은\s*(.+?)\s*[을를]\s*(?:각\s*각\s*)?선\s*택\s*하\s*여", re.S
)
# 별표·부표·별첨 제목: "(별표3)", "( 별표3 )", "<부표9-1>" 로 시작하는 짧은 줄
APPENDIX_RE = re.compile(
    r"^[ \t\f]*[\(（<〈＜\[]\s*((?:별\s*표|부\s*표)\s*(?:\d+(?:\s*[-－]\s*\d+)?)?|별\s*첨)\s*[\)）>〉＞\]][^\n]{0,40}$",
    re.M,
)
# 인용 법령 부록: "[부록] 약관에서 인용된 법령내용" (목차 줄은 뒤에 쪽번호가 붙어 안 걸린다)
LAW_APPENDIX_RE = re.compile(
    r"^[ \t\f]*(?:\[\s*부\s*록\s*\][^\n]{0,30}법\s*령[^\n]{0,10}"
    r"|[^\n]{0,3}아래\s*법령은\s*약관에서\s*인용된\s*법령[^\n]*)$",
    re.M,
)
# 조 안의 소제목: "[질병입원형 보상내용]" 처럼 대괄호로 감싼 짧은 줄
SUBBLOCK_RE = re.compile(r"^[ \t\f]*\[\s*([^\]\n]{2,30}?)\s*\][ \t]*$", re.M)
# 별표 제목 줄이 아니라 본문 문장 속 참조("(별표5) …과 같이 계산합니다")인지 가르는 꼬리
APPENDIX_REF_TAIL_RE = re.compile(r"(다|니다)\.?\s*$|과\s*같이|에\s*따라|에서\s*정한|참\s*조")
# 조 제목 줄의 앞머리: "제28조 [" / "제4조의2(" — 제목 괄호는 ( ) 또는 [ ]이고, 안에 "(독촉)" 같은 괄호가
# 한 겹 더 있을 수 있으며, 제목이 다음 줄로 넘어가기도 한다 → 짝 맞추기는 _struct_articles가 한다
ARTICLE_HEAD_RE = re.compile(r"^[ \t\f]*(제\s*(\d+)\s*조(?:\s*의\s*(\d+))?)\s*[\(（\[]", re.M)
OPEN_BR, CLOSE_BR = "(（[", ")）]"
TITLE_WRAP_MAX = 40  # 다음 줄로 넘어간 제목 꼬리의 최대 길이
TITLE_LOOKBACK = 6  # 제1조(목적) 위로 구획 제목을 찾아볼 줄 수
TABLE_CHUNK_CHARS = 1000  # 별표 표를 자르는 크기 (조각마다 표 제목을 다시 붙이므로 한도보다 작게)
MAX_ARTICLE_JUMP = 5  # 삭제된 조 등으로 번호가 건너뛰는 최대 폭


@dataclass
class Section:
    """통합약관의 구획 하나 (주계약 · 특약 · 별표 · 부록 · 앞부분)."""

    kind: str  # 앞부분 / 주계약 / 특약 / 별표 / 부록
    name: str  # 화면·키에 쓰는 이름 (예: 무배당11대피부질환입원특약)
    start: int
    end: int
    parent: str | None = None  # 별표가 딸린 구획 이름


def _squash(s: str) -> str:
    """모든 공백을 지워, 줄바꿈·띄어쓰기가 달라도 같은 글로 비교하게 한다."""
    return re.sub(r"\s+", "", s)


@dataclass
class ArticleMark:
    """본문에서 찾은 조 제목 줄 하나 (시작 위치·조 번호·제목)."""

    pos: int
    no: str  # 공백 없는 "제4조의2"
    num: tuple[int, int]  # 비교용 (4, 2)
    title: str

    def start(self) -> int:
        """re.Match와 같은 모양으로 시작 위치를 돌려준다."""
        return self.pos


def _balanced_title(s: str) -> str | None:
    """여는 괄호 뒤의 글이 괄호 짝이 맞게 닫히고 거기서 줄이 끝나면, 괄호 안 제목을 돌려준다."""
    depth = 1
    for i, ch in enumerate(s):
        if ch in OPEN_BR:
            depth += 1
        elif ch in CLOSE_BR:
            depth -= 1
            if depth == 0:
                return s[:i] if not s[i + 1 :].strip() else None
    return None


def _struct_articles(body: str, chain: bool = True) -> list[ArticleMark]:
    """줄 하나(또는 다음 줄로 넘어간 두 줄)를 차지하는 "제N조(제목)" 줄을 찾는다. chain이면 번호 사슬로 거른다."""
    found = []
    for m in ARTICLE_HEAD_RE.finditer(body):
        eol = body.find("\n", m.end())
        eol = len(body) if eol < 0 else eol
        line_rest = body[m.end() : eol]
        title = _balanced_title(line_rest)
        if title is None and line_rest.strip():
            # 제목이 다음 줄로 넘어간 경우: "제28조 [“…”의 부활(효력회" + "복)]"
            nxt_end = body.find("\n", eol + 1)
            nxt_end = len(body) if nxt_end < 0 else nxt_end
            nxt = body[eol + 1 : nxt_end].strip()
            if nxt and len(nxt) <= TITLE_WRAP_MAX and not re.match(r"제\s*\d+\s*조|[①-⑳]", nxt):
                title = _balanced_title(line_rest.rstrip() + nxt)
        if not title or not title.strip() or len(title) > 120:
            continue
        num = (int(m.group(2)), int(m.group(3) or 0))
        found.append(ArticleMark(m.start(), _norm_article(m.group(1)), num, title))
    return _longest_chain(found) if chain else found


def _longest_chain(marks: list) -> list:
    """조 번호가 앞으로, 조금씩만(MAX_ARTICLE_JUMP 이내) 가는 가장 긴 사슬을 고른다.

    본문·표 안의 법령 인용 줄("제42조(요양기관)")은 번호가 튀므로 사슬에서 빠진다.
    앞에서부터 욕심내어 고르면 "제22조 → (인용) 제27조"를 먼저 잡아 23~26조를 놓치므로 사슬 전체를 비교한다.
    """
    n = len(marks)
    if n <= 1:
        return marks
    best = [1] * n
    prev = [-1] * n
    for i in range(n):
        for j in range(max(0, i - 400), i):  # 아주 긴 문서에서 계산이 너무 길어지지 않게
            a, b = marks[j].num, marks[i].num
            if b > a and b[0] <= a[0] + MAX_ARTICLE_JUMP and best[j] + 1 > best[i]:
                best[i], prev[i] = best[j] + 1, j
    i = max(range(n), key=lambda k: (best[k], -k))
    chain = []
    while i >= 0:
        chain.append(marks[i])
        i = prev[i]
    return chain[::-1]


def _is_real_start(text: str, m: re.Match) -> bool:
    """찾은 "제1조" 자리가 목차가 아니라 실제 본문의 시작인지, 뒤에 "…니다." 문장이 있는지로 가려낸다."""
    # 목차라면 다음 줄이 곧바로 "제2조(…)" 같은 조 제목이거나 쪽번호다.
    # 본문이라면 다음 조 제목이 나오기 전에 "…니다." 로 끝나는 문장이 있다.
    rest = text[m.end() : m.end() + 400]
    # 다음 조 "제목 줄"만 본다. 줄 첫머리에 온 본문 참조("제5조(보험금의 지급사유)에서 정한 …")를
    # 다음 조로 보면 "…체결됩니다."를 못 보고 주계약 전체를 앞부분으로 잃는다 (눈 검수 2차 R24)
    nxt = re.search(
        r"^[ \t\f]*제\s*\d+\s*조(?:\s*의\s*\d+)?\s*[\(（][^\n]*[\)）][ \t]*$", rest, re.M
    )
    # 문장 끝이 줄바꿈으로 나뉜 경우("체결됩니 / 다.")도 잡도록 공백을 지우고 본다
    return "니다." in _squash(rest[: nxt.start()] if nxt else rest)


def _section_title(text: str, at: int, floor: int) -> tuple[str | None, int]:
    """제1조 위쪽 줄들을 거슬러 올라가 모아 구획 제목과 그 시작 위치를 찾고, 본문 문장·목차·표 줄을 만나면 멈춘다."""
    # 제1조(목적) 위쪽 줄들(제1관 줄 제외)을 모아 구획 제목으로 쓴다. 문장 끝(…니다.)을 만나면 멈춘다.
    lines, pos, title_at = [], at, at
    while len(lines) < TITLE_LOOKBACK and pos > floor:
        prev = text.rfind("\n", floor, pos - 1)
        line_start = prev + 1 if prev >= floor else floor
        line = text[line_start:pos].strip()
        pos = line_start
        # 빈 줄, 관 제목, "※ …보증합니다." 같은 안내 줄은 건너뛴다
        if not line or re.match(r"^제\s*\d+\s*관|^※", line):
            continue
        # 본문 문장의 끝(…다. / …다), 목록 항목(1. ① (주)), 목차 줄(점선·쪽번호)을 만나면 멈춘다
        if re.search(r"다\.?$|\.$", line) or re.match(r"(\d+\.|[①-⑳]|\(주\))", line):
            note_at = _note_start(text, floor, line_start)
            if note_at is not None:  # 여러 줄짜리 "※ …보증합니다." 안내문이면 통째로 건너뛴다
                pos = note_at
                continue
            break
        if re.search(r"\.{3,}|·{3,}|…\s*\d+$", line):
            break
        if "|" in line:  # 표 행("해지공제금 | 16 | 13 …")은 제목이 아니다 (눈 검수 3차 R20)
            break
        lines.insert(0, line)
        title_at = line_start
    if not lines:
        return None, at
    title = _squash("".join(lines))
    title = re.sub(r"[￡£]", "", title)
    # 제목 줄이 두 번 찍힌 판("…특약 약관 / …특약 약관")은 "약관"으로 나눈 첫 조각만 쓴다
    title = next((p for p in re.split(r"약관", title) if p), title)
    # 멈춘 줄(앞 문장)이 아니라 마지막으로 받아들인 제목 줄 시작을 돌려준다 (눈 검수 R22)
    return title, title_at


def _note_start(text: str, floor: int, pos: int) -> int | None:
    """바로 위 몇 줄 안에 "※" 안내문이 시작하면 그 위치를 돌려줘, 여러 줄짜리 안내문을 제목으로 잘못 넣지 않게 한다."""
    # pos 바로 위 3줄 안에 "※"로 시작하는 줄이 (다른 문장 끝 없이) 있으면 그 줄의 시작 위치
    for _ in range(3):
        if pos <= floor:
            return None
        prev = text.rfind("\n", floor, pos - 1)
        start = prev + 1 if prev >= floor else floor
        line = text[start:pos].strip()
        pos = start
        if line.startswith("※"):
            return start
        if re.search(r"다\.?$", line):
            return None
    return None


def find_sections(text: str) -> list[Section]:
    """한 PDF에 함께 실린 주계약·특약·별표의 경계를 찾아, 같은 "제3조"라도 어느 약관의 조항인지 구분하게 한다."""
    starts = [m for m in SECTION_START_RE.finditer(text) if _is_real_start(text, m)]
    if len(starts) < 2:  # 특약이 붙지 않은 단일 약관·규정 → 기존 방식
        return []

    heads: list[tuple[int, str, str]] = []  # (구획 시작 위치, 종류, 이름)
    floor = 0
    for i, m in enumerate(starts):
        window_from = max(floor, m.start() - 800)
        sentences = list(RIDER_SENTENCE_RE.finditer(text, window_from, m.start()))
        title, title_pos = _section_title(text, m.start(), floor)
        if sentences:
            kind, name = "특약", _clean_name(sentences[-1].group(1))
            begin = min(sentences[-1].start(), title_pos)
            # 적용 안내문 위에도 특약 제목이 한 벌 더 있으면(제목 → 안내문 → 제목 → 제1관) 거기서 시작한다.
            # 안 그러면 위쪽 제목이 앞 구획(별표) 끝에 붙는다 (눈 검수 R22)
            above, above_pos = _section_title(text, begin, floor)
            if above and ("특약" in above or "약관" in above):
                begin = above_pos
        elif i == 0 or (title and ("주계약" in title or "특약" not in title)):
            # 제목에 "특약"이 없으면 주계약의 다른 형(일반형 플러스 등)이다
            kind, name, begin = "주계약", f"주계약{_main_variant(title)}", title_pos
        else:
            kind, name, begin = "특약", _clean_name(title) if title else f"특약{i}", title_pos
        heads.append((begin, kind, name))
        floor = m.end()

    law_at = [m.start() for m in LAW_APPENDIX_RE.finditer(text) if m.start() > heads[0][0]]
    sections: list[Section] = []
    if heads[0][0] > 0:
        sections.append(Section("앞부분", "앞부분", 0, heads[0][0]))
    used: dict[str, int] = {}
    for i, (begin, kind, name) in enumerate(heads):
        end = heads[i + 1][0] if i + 1 < len(heads) else len(text)
        laws = [a for a in law_at if begin < a < end]
        if laws:
            end_body = laws[0]
        else:
            end_body = end
        used[name] = used.get(name, 0) + 1
        if used[name] > 1:
            name = f"{name}#{used[name]}"
        sections.extend(_with_appendices(text, kind, name, begin, end_body))
        if laws:
            sections.append(Section("부록", f"{name}:인용법령", laws[0], end, parent=name))
    return _mark_duplicate_copies(text, sections)


def _mark_duplicate_copies(text: str, sections: list[Section]) -> list[Section]:
    """한 PDF에 같은 특약 약관이 글자 하나까지 똑같이 여러 벌 실렸으면 뒤의 벌을 제외로 표시해, 중복 청크를 만들지 않는다."""
    # 같은 특약 약관이 한 PDF에 여러 벌 실린 경우(실손 비급여 특약 3벌, 암진단보험료환급특약 1형·2형):
    # 이름이 "…#2"이고 본문(공백 제외)이 첫 벌과 글자 하나까지 같을 때만 "제외"로 표시해 청크를 만들지 않는다.
    # 한 글자라도 다르면 다른 특약으로 보고 남긴다 (1형·2형의 실제 차이를 잃지 않게).
    bodies = {
        s.name: _squash(text[s.start : s.end]) for s in sections if s.kind in ("주계약", "특약")
    }
    dropped: set[str] = set()
    for s in sections:
        m = re.match(r"(.+)#\d+$", s.name)
        if s.kind not in ("주계약", "특약") or not m or m.group(1) not in bodies:
            continue
        if bodies[m.group(1)] == bodies[s.name]:
            dropped.add(s.name)
    for s in sections:
        if s.name in dropped or s.parent in dropped:
            s.kind = "제외"
    return sections


def _main_variant(title: str | None) -> str:
    """주계약 제목에서 일반형·집중보장형 같은 형 이름을 뽑아, 주계약이 여러 개인 상품을 구분한다."""
    # "주계약(일반형,집중보장형)" 처럼 주계약이 여러 개인 상품은 괄호 안 이름으로 구분한다
    m = re.search(r"주계약(\([^)]{1,40}\))", title or "")
    if m:
        return m.group(1)
    # "…종신보험Ⅱ(보증비용부과형)일반형플러스,집중보장형플러스" → "(일반형플러스,집중보장형플러스)"
    tail = re.search(r"\)([^()]{2,40}형[^()]{0,20})$", title or "")
    return f"({tail.group(1)})" if tail else ""


def _clean_name(name: str) -> str:
    """특약 이름에 붙은 공백·표 꼬리·두 번 찍힌 제목을 정리하고 보장종목을 대괄호로 묶어, 읽기 쉬운 구획 이름을 만든다."""
    name = _squash(name)
    name = name.rsplit("`", 1)[-1]  # 앞 표의 꼬리("…와동일`")가 붙은 경우
    half = len(name) // 2
    if len(name) % 2 == 0 and name[:half] == name[half:]:  # 제목이 두 번 찍힌 경우
        name = name[:half]
    # "…_2107비급여실손의료비특약(갱신형)의질병비급여형,상해비급여형,3대비급여형보장종목"
    # → "비급여실손의료비특약(갱신형)[질병비급여형,상해비급여형,3대비급여형]"
    m = re.match(r"(?:.*_\d{4})?(.+?특약(?:\([^)]*\))?)의(.+?)보장종목$", name)
    if m:
        name = f"{m.group(1)}[{m.group(2)}]"
    return name


def _is_toc_entry(text: str, at: int) -> bool:
    """별표 제목 줄이 점선과 쪽번호로 끝나는 목차 줄인지 확인해, 목차를 별표 시작으로 잘못 자르지 않게 한다."""
    # 별표 제목 줄과 그 아래 두 줄 안에서 점선 + 쪽번호로 끝나면 목차 줄이다
    # ("( 별표 4 ) 적립이율 계산 / (제9조 … 관련)……..… 121"처럼 꼬리가 다음 줄로 넘어가기도 한다)
    nl = at
    for _ in range(3):
        nl = text.find("\n", nl + 1)
        if nl < 0:
            nl = len(text)
            break
    return bool(re.search(r"[.…·]{3,}\s*\d+\s*$", text[at:nl], re.M))


def _with_appendices(text: str, kind: str, name: str, begin: int, end: int) -> list[Section]:
    """구획 안의 별표 제목을 찾아 본문과 별표들로 나누고, 본문 참조·목차 줄은 별표 시작에서 뺀다."""
    marks = [
        mk
        for mk in APPENDIX_RE.finditer(text, begin, end)
        if not APPENDIX_REF_TAIL_RE.search(text[mk.end(1) : mk.end()])
        # 한 줄에 별표를 둘 이상 드는 줄("(별표 5) “…” 또는 (별표 6) “…")은 제목이 아니라 본문 참조다 (눈 검수 R12)
        and not re.search(r"별\s*표|또\s*는", text[mk.end(1) : mk.end()])
        # 목차 줄("( 별표 1 ) 보험금 지급기준표……91")도 별표 시작이 아니다 (눈 검수 R24)
        and not _is_toc_entry(text, mk.end(1))
    ]
    if not marks:
        return [Section(kind, name, begin, end)]
    out = [Section(kind, name, begin, marks[0].start())]
    seen: dict[str, int] = {}
    for j, mk in enumerate(marks):
        a_end = marks[j + 1].start() if j + 1 < len(marks) else end
        label = _squash(mk.group(1))
        seen[label] = seen.get(label, 0) + 1
        if seen[label] > 1:
            label = f"{label}#{seen[label]}"
        out.append(Section("별표", f"{name}:{label}", mk.start(), a_end, parent=name))
    return out


def _split_structured(text: str, page_starts: list[int], sections: list[Section]) -> list[Chunk]:
    """찾은 구획마다 관·조·항 단위로 청크를 만들어, 주계약·특약·별표가 섞인 약관도 조항별로 검색·인용되게 한다."""
    chunks: list[Chunk] = []
    used: dict[str, int] = {}

    def add(key, part, chapter, article_no, title, para_no, heading, start, end, piece, sec):
        """조각 하나를 청크로 만들어 목록에 넣고, 키가 겹치면 "~N" 표시를 붙여 검수에서 놓친 중복을 셀 수 있게 한다."""
        if not piece.strip():  # 별표가 구획 첫 줄부터 시작하면 앞 몸통이 비어 빈 조각이 생긴다
            return
        used[key] = used.get(key, 0) + 1
        if used[key] > 1:  # 구조 인식이 놓친 중복 → 키를 살리되 표시(~N)를 남겨 검수에서 센다
            key = f"{key}~{used[key]}"
        c = _make(
            len(chunks),
            key,
            part,
            chapter,
            article_no,
            title,
            para_no,
            heading,
            start,
            end,
            piece,
            page_starts,
        )
        c.section = sec
        # 길어서 여러 조각으로 잘린 경우 조각마다 실제 위치의 쪽 번호를 쓴다 (조각 가운데 글을 원문에서 찾는다)
        mid = piece[len(piece) // 2 : len(piece) // 2 + 30]
        loc = text.find(mid, start, end + 1) if len(mid) == 30 else -1
        if loc >= 0:
            c.page = _page_of(loc, page_starts)
        chunks.append(c)

    for sec in sections:
        if sec.kind == "제외":
            continue
        body = text[sec.start : sec.end]
        if sec.kind == "부록" and _split_law_appendix(sec, body, add):
            continue
        if sec.kind in ("앞부분", "별표", "부록"):
            heading = sec.name if sec.kind != "앞부분" else "앞부분(목차·유의사항)"
            # 별표 조각은 별표 번호("별표3")를 위치 번호로 쓴다 — 출처에 "별표3"으로 인용할 수 있게
            label = (
                re.sub(r"#\d+$", "", sec.name.rsplit(":", 1)[-1]) if sec.kind == "별표" else None
            )
            # 별표 표는 조각마다 표 제목 줄을 다시 붙여, 조각만 검색돼도 무슨 표인지 알 수 있게 한다
            pieces = _split_table(body.strip(), repeat_title=sec.kind == "별표")
            for j, piece in enumerate(pieces):
                add(
                    f"{sec.name}#{j + 1}",
                    sec.kind,
                    None,
                    label,
                    None,
                    None,
                    heading,
                    sec.start,
                    sec.end,
                    piece,
                    sec.parent or sec.name,
                )
            continue

        chapters = [
            (sec.start + m.start(), f"{_norm_article(m.group(1))} {m.group(2).strip()}".strip())
            for m in CHAPTER_RE.finditer(body)
        ]
        # 조 번호가 앞으로, 조금씩만 가는 가장 긴 사슬만 조 제목으로 인정한다 (_longest_chain).
        # 구획의 첫 조는 번호와 상관없다 (주피형·종피형 특약은 제21조(목적)처럼 이어서 시작)
        articles = _struct_articles(body)
        if not articles:
            for j, piece in enumerate(_split_long(body.strip())):
                add(
                    f"{sec.name}#{j + 1}",
                    sec.kind,
                    None,
                    None,
                    None,
                    None,
                    sec.name,
                    sec.start,
                    sec.end,
                    piece,
                    sec.name,
                )
            continue
        head = body[: articles[0].start()].strip()
        if head and not _is_bare_preamble(head):
            for j, piece in enumerate(_split_long(head)):
                add(
                    f"{sec.name}|머리" + (f"#{j + 1}" if j else ""),
                    sec.kind,
                    None,
                    None,
                    None,
                    None,
                    f"{sec.name} 머리말",
                    sec.start,
                    sec.start + articles[0].start(),
                    piece,
                    sec.name,
                )

        for i, m in enumerate(articles):
            a_start = m.start()
            a_end = articles[i + 1].start() if i + 1 < len(articles) else len(body)
            for at, _ in chapters:  # 다음 관 제목이 사이에 있으면 거기서 끊는다
                if sec.start + a_start < at < sec.start + a_end:
                    a_end = at - sec.start
            art_body = body[a_start:a_end].strip()
            article_no = m.no
            title = re.sub(r"\s+", " ", m.title).strip()
            chapter = _last_before(chapters, sec.start + a_start)
            base = f"{sec.name}|{article_no}"
            # 출처에 어느 주계약·특약의 조항인지 보이도록 화면 제목 앞에 구획 이름을 붙인다
            base_heading = f"{sec.name} {article_no}({title})"
            para_marks = list(PARAGRAPH_RE.finditer(art_body))
            # 조 하나가 한도 안이면 통째로 한 청크 (조 전체 맥락이 한 번에 검색된다)
            if len(art_body) <= MAX_CHUNK_CHARS or len(para_marks) < 2:
                for j, piece in enumerate(_split_long(art_body)):
                    add(
                        base + (f"#{j + 1}" if j else ""),
                        sec.kind,
                        chapter,
                        article_no,
                        title,
                        None,
                        base_heading,
                        sec.start + a_start,
                        sec.start + a_end,
                        piece,
                        sec.name,
                    )
                continue
            p_head = art_body[: para_marks[0].start()].strip()
            # 실손 제3조처럼 "[질병입원형 보상내용]" 소제목마다 ①부터 다시 시작하는 조가 있다
            # 소제목 뒤에서 ①부터 다시 시작할 때만 소제목으로 본다. "[책임준비금]" 같은 항 속 설명 상자는
            # 번호가 이어지므로 뒤 항들의 키·제목에 붙이지 않는다 (눈 검수 2차 R09·R11)
            subs = [
                (sm.start(), _squash(sm.group(1)))
                for sm in SUBBLOCK_RE.finditer(art_body)
                if next((pm.group(1) for pm in para_marks if pm.start() > sm.start()), None) == "①"
            ]
            for k, pm in enumerate(para_marks):
                p_end = para_marks[k + 1].start() if k + 1 < len(para_marks) else len(art_body)
                para_no = pm.group(1)
                para_text = art_body[pm.start() : p_end].strip()
                full = f"{p_head}\n{para_text}" if p_head else para_text
                idx = CIRCLED.index(para_no) + 1
                sub = _last_before(subs, pm.start())
                p_key = f"{base}[{sub}]-{idx}" if sub else f"{base}-{idx}"
                p_heading = (
                    f"{base_heading} [{sub}] {para_no}항" if sub else f"{base_heading} {para_no}항"
                )
                for j, piece in enumerate(_split_long(full)):
                    add(
                        p_key + (f"#{j + 1}" if j else ""),
                        sec.kind,
                        chapter,
                        article_no,
                        title,
                        para_no,
                        p_heading,
                        sec.start + a_start + pm.start(),
                        sec.start + a_start + p_end,
                        piece,
                        sec.name,
                    )
    return chunks


def _split_table(body: str, repeat_title: bool) -> list[str]:
    """긴 별표(표)를 줄 단위로 나누고 이어지는 조각에 표 제목을 다시 붙여, 조각만 검색돼도 어떤 표인지 알게 한다."""
    lines = [ln for ln in body.split("\n")]
    title = ""
    if repeat_title:
        firsts = [ln.strip() for ln in lines if ln.strip()][:2]
        title = " ".join(firsts)[:120]
    pieces, current = [], ""
    for ln in lines:
        if current and len(current) + len(ln) + 1 > TABLE_CHUNK_CHARS:
            pieces.append(current.strip())
            current = f"{title} (이어서)\n" if title else ""
        current += ln + "\n"
    if current.strip():
        pieces.append(current.strip())
    return [q for p in pieces for q in _hard_cap(p)]


RIDER_NOTICE_RE = re.compile(
    r"이\s*특\s*약\s*의\s*약\s*관\s*은[\s\S]{1,200}?적\s*용\s*합\s*니\s*다\.?"
)
BARE_PREAMBLE_CHARS = (
    15  # 머리말에서 제목·관 줄·적용 안내문을 빼고 남은 글이 이보다 짧으면 조각을 만들지 않는다
)


def _is_bare_preamble(head: str) -> bool:
    """구획 머리말이 제목·관 줄·"이 특약의 약관은 …에 적용합니다" 안내문뿐인지 본다.

    그런 머리말은 구획 이름과 관 이름이 이미 임베딩 글 머리에 붙으므로, 따로 조각을 만들면
    조 번호 없는 짧은 조각만 늘어난다 (2026-12-08 측정: 머리말 조각 10만여 개, 평균 98자).
    """
    rest = RIDER_NOTICE_RE.sub("", head)
    lines = [ln for ln in rest.splitlines() if ln.strip() and not _is_title_line(ln)]
    return len(_squash("".join(lines))) < BARE_PREAMBLE_CHARS


def _is_title_line(ln: str) -> bool:
    """머리말 속 제목류 줄인지 본다: 관 제목, "…약관", 쪽번호, "(주피형)", 목차 줄, 문장으로 끝나지 않는 상품·특약 이름."""
    s = ln.strip()
    return bool(
        re.match(r"^제\s*\d+\s*관", s)
        or re.search(r"약\s*관$", s)
        or re.match(r"^\d{1,4}$", s)
        or re.match(r"^[\(（][^()（）]{0,30}형[^()（）]{0,30}[\)）]$", s)
        or re.search(r"[.…·]{3,}\s*\d+$", s)  # 목차 줄 (눈 검수 R24)
        # 특약 이름이 여러 줄로 나뉜 조각: "무배당" 한 줄, "(연간30회한)(간편N)" 괄호뿐인 줄 (눈 검수 3차 R22)
        or re.match(r"^(?:무\s*배\s*당|유\s*배\s*당)$", s)
        or re.search(r"\|\s*\d{1,4}$", s)  # 표로 된 목차 행 "(무)정기특약 | 274" (눈 검수 3차 R23)
        or re.match(r"^(?:[\(（\[][^()（）\[\]]{1,20}[\)）\]]\s*){1,4}$", s)
        # 두 줄로 나뉜 특약 이름 (눈 검수 R22·R23): 문장 끝(다.)이 없고 짧으며 상품·특약 낱말이 있다
        or (
            len(s) <= 60
            and not re.search(r"다\.?$", s)
            and re.search(r"특\s*약|보\s*험|약\s*관", s)
        )
    )


def _split_law_appendix(sec: Section, body: str, add) -> bool:
    """인용 법령 부록을 "법령 이름(제N관) → 제N조" 단위 조각으로 나눈다. 조를 하나도 못 찾으면 False.

    부록의 조 번호는 법령마다 다시 시작하고 발췌라서 크게 건너뛰므로, 본문처럼 번호 사슬로 거르지 않는다.
    안내문("아래 법령은 약관에서 인용된 법령으로…")만 있는 앞부분은 조각을 만들지 않는다.
    """
    laws = [
        (m.start(), f"{_norm_article(m.group(1))} {m.group(2).strip()}".strip())
        for m in CHAPTER_RE.finditer(body)
    ]
    bounds = [0] + [at for at, _ in laws] + [len(body)]
    names = [None] + [name for _, name in laws]
    blocks = [
        (bounds[i], bounds[i + 1], names[i]) for i in range(len(names)) if bounds[i] < bounds[i + 1]
    ]
    marks = [(b0, b1, law, _struct_articles(body[b0:b1], chain=False)) for b0, b1, law in blocks]
    if not any(arts for *_, arts in marks):
        return False
    owner = sec.parent or sec.name
    for b0, b1, law, arts in marks:
        law_name = re.sub(r"^제\d+관\s*", "", law) if law else None
        stops = [a.pos for a in arts] + [b1 - b0]
        pre = body[b0 : b0 + stops[0]].strip()
        if law:  # 첫 줄은 법령 이름(제N관) 줄
            pre = pre.split("\n", 1)[1].strip() if "\n" in pre else ""
        if len(_squash(pre)) >= BARE_PREAMBLE_CHARS and "인용된법령" not in _squash(pre):
            for j, piece in enumerate(_split_long(pre)):
                add(
                    f"{sec.name}|{law_name or ''}|머리#{j + 1}",
                    sec.kind,
                    law,
                    None,
                    None,
                    None,
                    f"{sec.name} {law_name or ''} 머리말".replace("  ", " "),
                    sec.start + b0,
                    sec.start + b0 + stops[0],
                    piece,
                    owner,
                )
        for i, a in enumerate(arts):
            art = body[b0 + a.pos : b0 + stops[i + 1]].strip()
            title = re.sub(r"\s+", " ", a.title).strip()
            heading = f"{sec.name} {law_name + ' ' if law_name else ''}{a.no}({title})"
            for j, piece in enumerate(_split_long(art)):
                add(
                    f"{sec.name}|{law_name or ''}|{a.no}" + (f"#{j + 1}" if j else ""),
                    sec.kind,
                    law,
                    a.no,
                    title,
                    None,
                    heading,
                    sec.start + b0 + a.pos,
                    sec.start + b0 + stops[i + 1],
                    piece,
                    owner,
                )
    return True


def embedding_text(doc_title: str, version_label: str | None, c: Chunk) -> str:
    """청크 본문 앞에 문서명·판·구획·관 정보를 붙여, 같은 조 번호라도 상품·판이 다르면 다른 벡터가 되게 한다."""
    # 임베딩할 글 앞에 위치 정보를 붙인다: 같은 "제3조"라도 상품·판·특약이 다르면 다른 벡터가 되게
    head = f"[{doc_title}" + (f" {version_label}" if version_label else "") + "]"
    if c.section and c.section not in c.heading:
        head += f" [{c.section}]"
    if c.chapter:
        head += f" [{c.chapter}]"
    return f"{head} {c.heading}\n{c.text}"


def _split_flat(text: str, page_starts: list[int]) -> list[Chunk]:
    """특약 구획이 없는 단일 약관·규정을 관·조·항 단위로 자르고, 조가 거의 없으면 제목 단위 분할로 넘긴다."""
    parts = [
        (
            m.start(),
            _squash(m.group(1)) if _squash(m.group(1)).startswith("별표") else m.group(1).strip(),
        )
        for m in PART_RE.finditer(text)
    ]
    articles = _flat_articles(text, [at for at, _ in parts])
    if len(articles) < 2:
        return split_sections(text, page_starts)

    chapters = [
        (m.start(), f"{_norm_article(m.group(1))} {m.group(2).strip()}".strip())
        for m in CHAPTER_RE.finditer(text)
    ]

    chunks: list[Chunk] = []
    seq = 0
    preamble = text[: articles[0].start()].strip()
    if len(preamble) > 40:
        chunks.append(
            _make(
                seq,
                "전문",
                "일반",
                None,
                None,
                None,
                None,
                "전문",
                0,
                articles[0].start(),
                preamble,
                page_starts,
            )
        )
        seq += 1

    for i, m in enumerate(articles):
        start = m.start()
        end = articles[i + 1].start() if i + 1 < len(articles) else len(text)
        # 다음 조 앞에 관·특약·별표 제목이 있으면 거기서 끊는다 (마지막 항에 "## 제2관 ..."이 붙지 않게)
        for at, _ in chapters + parts:
            if start < at < end:
                end = at
        body = text[start:end].strip()
        article_no = _norm_article(m.group(1))
        title = (m.group(2) or "").strip() or None
        chapter = _last_before(chapters, start)
        part_name = _last_before(parts, start)
        part = _part_label(part_name) if part_name else "본문"
        prefix = f"{part_name}:" if part_name else ""
        base_heading = f"{article_no}({title})" if title else article_no

        para_marks = list(PARAGRAPH_RE.finditer(body))
        if len(para_marks) < 2:
            for j, piece in enumerate(_split_long(body)):
                key = f"{prefix}{article_no}" + (f"#{j + 1}" if j else "")
                chunks.append(
                    _make(
                        seq,
                        key,
                        part,
                        chapter,
                        article_no,
                        title,
                        None,
                        base_heading,
                        start,
                        start + len(body),
                        piece,
                        page_starts,
                    )
                )
                seq += 1
            continue

        head = body[: para_marks[0].start()].strip()
        for k, pm in enumerate(para_marks):
            p_start = pm.start()
            p_end = para_marks[k + 1].start() if k + 1 < len(para_marks) else len(body)
            para_no = pm.group(1)
            para_text = body[p_start:p_end].strip()
            # 조 제목을 항 앞에 붙여 둬야 항만 검색돼도 무슨 조인지 알 수 있다
            full = f"{head}\n{para_text}" if head else para_text
            idx = CIRCLED.index(para_no) + 1
            for j, piece in enumerate(_split_long(full)):
                key = f"{prefix}{article_no}-{idx}" + (f"#{j + 1}" if j else "")
                chunks.append(
                    _make(
                        seq,
                        key,
                        part,
                        chapter,
                        article_no,
                        title,
                        para_no,
                        f"{base_heading} {para_no}항",
                        start + p_start,
                        start + p_end,
                        piece,
                        page_starts,
                    )
                )
                seq += 1
    return chunks


# 줄 첫머리의 "제7조(…)" 뒤에 바로 "제3항에 따라"처럼 이어지면 조 제목이 아니라 본문·표 칸의 참조다
FLAT_REF_TAIL_RE = re.compile(
    r"[ \t]*(?:제\s*\d+\s*[항호]|에\s|에서|에\s*따|에\s*의|및\s|의\s|과\s|와\s|을\s|를\s)"
)


@dataclass
class _FlatMark:
    """단일 약관(flat)에서 찾은 조 제목 후보 (번호 사슬 비교용)."""

    m: re.Match
    num: tuple[int, int]


def _flat_articles(text: str, part_starts: list[int]) -> list[re.Match]:
    """단일 약관에서 조 제목 줄을 고른다: 참조 줄을 빼고, 특약·별표 구간마다 가장 긴 번호 사슬만 남긴다."""
    cands = []
    for m in ARTICLE_RE.finditer(text):
        if FLAT_REF_TAIL_RE.match(text, m.end()):
            continue
        nums = re.findall(r"\d+", m.group(1))
        cands.append(_FlatMark(m, (int(nums[0]), int(nums[1]) if len(nums) > 1 else 0)))
    bounds = sorted({0, *part_starts, len(text) + 1})
    out: list[re.Match] = []
    for lo, hi in zip(bounds, bounds[1:], strict=False):
        group = [c for c in cands if lo <= c.m.start() < hi]
        out.extend(c.m for c in _longest_chain(group))
    return out


def split_sections(text: str, page_starts: list[int]) -> list[Chunk]:
    """조항이 없는 문서(영업 가이드·FAQ·회의록)를 마크다운 제목 단위로, 길면 문단 단위로 잘라 청크를 만든다."""
    # 조항이 없는 문서(영업 가이드·FAQ·회의록): 마크다운 제목(#) 단위, 길면 문단 단위로 자른다.
    heading_re = re.compile(r"^(#{1,4})\s+(.+)$", re.M)
    marks = list(heading_re.finditer(text))
    sections: list[tuple[int, int, str]] = []
    if not marks:
        sections.append((0, len(text), "본문"))
    else:
        if marks[0].start() > 0 and text[: marks[0].start()].strip():
            sections.append((0, marks[0].start(), "개요"))
        for i, m in enumerate(marks):
            end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
            sections.append((m.start(), end, m.group(2).strip()))

    chunks: list[Chunk] = []
    seen: dict[str, int] = {}
    for start, end, title in sections:
        body = text[start:end].strip()
        if len(body) < 20:
            continue
        base = re.sub(r"\s+", " ", title)[:60]
        for j, piece in enumerate(_split_long(body)):
            key = base + (f"#{j + 1}" if j else "")
            seen[key] = seen.get(key, 0) + 1
            if seen[key] > 1:
                key = f"{key}~{seen[key]}"
            chunks.append(
                _make(
                    len(chunks),
                    key,
                    "일반",
                    None,
                    None,
                    None,
                    None,
                    title,
                    start,
                    end,
                    piece,
                    page_starts,
                )
            )
    return chunks


def _split_long(body: str) -> list[str]:
    """긴 본문을 문단·목록 경계에서 한도 길이 이하로 나눠, 청크 하나가 너무 커지지 않게 한다."""
    if len(body) <= MAX_CHUNK_CHARS:
        return [body]
    pieces, current = [], ""
    for para in re.split(r"\n\s*\n|\n(?=[-·•\d]+[.)]?\s)", body):
        if current and len(current) + len(para) > MAX_CHUNK_CHARS:
            pieces.append(current.strip())
            current = ""
        current += para + "\n"
    if current.strip():
        pieces.append(current.strip())
    return [q for p in pieces for q in _hard_cap(p)]


def _hard_cap(piece: str) -> list[str]:
    """문단으로 나눠도 한도를 넘는 덩어리를 줄 단위로, 그래도 넘는 줄은 글자 수로 잘라 모든 청크가 한도를 지키게 한다."""
    # 문단 경계로 잘라도 한도를 넘는 덩어리(줄바꿈뿐인 표 등)는 줄 단위로, 그래도 넘는 줄은 글자 수로 자른다
    if len(piece) <= MAX_CHUNK_CHARS:
        return [piece]
    out, current = [], ""
    for ln in piece.split("\n"):
        while len(ln) > MAX_CHUNK_CHARS:
            if current:
                out.append(current.strip())
                current = ""
            out.append(ln[:MAX_CHUNK_CHARS])
            ln = ln[MAX_CHUNK_CHARS:]
        if current and len(current) + len(ln) + 1 > MAX_CHUNK_CHARS:
            out.append(current.strip())
            current = ""
        current += ln + "\n"
    if current.strip():
        out.append(current.strip())
    return [o for o in out if o]


def _last_before(items: list[tuple[int, str]], pos: int) -> str | None:
    """위치순 목록에서 주어진 위치 바로 앞의 항목 이름을 찾아, 청크가 속한 관·구획을 알아낸다."""
    found = None
    for at, name in items:
        if at <= pos:
            found = name
        else:
            break
    return found


def _page_of(pos: int, page_starts: list[int]) -> int | None:
    """글자 위치가 몇 쪽에 있는지 계산해, 출처 표시에 쪽 번호를 넣게 한다."""
    if not page_starts:
        return None
    return max(1, bisect.bisect_right(page_starts, pos))


def _make(
    seq, key, part, chapter, article_no, title, para_no, heading, start, end, text, page_starts
) -> Chunk:
    """조항 정보와 위치로 Chunk를 만들고 쪽 번호를 채워, 청크 생성 코드를 한 곳으로 모은다."""
    return Chunk(
        chunk_key=key,
        seq=seq,
        part=part,
        chapter=chapter,
        article_no=article_no,
        article_title=title,
        paragraph_no=para_no,
        heading=heading,
        page=_page_of(start, page_starts),
        char_start=start,
        char_end=end,
        text=text,
    )
