"""질문 속 '가입 시점'을 기간으로 바꾼다. 가입 시점마다 그때 판매된 약관 판으로 답하려고 쓴다 (3사 리뷰 A1·A2).

예) "26년 5월 가입자 도수치료 10만원, 25년 가입자와 비교"
    → [("2026년 5월", 2026-05-01, 2026-05-31), ("2025년", 2025-01-01, 2025-12-31)]

라우터의 as_of는 날짜 하나만 준다. 두 시점을 비교하는 질문은 날짜 하나로 담을 수 없어서
질문 글에서 직접 시점을 뽑는다. 뽑지 못하면 라우터의 as_of 하루를 기간으로 쓴다.
"""

from __future__ import annotations

import calendar
import re

Period = tuple[str, str, str]  # (화면용 이름, 시작일, 종료일) — 날짜는 YYYY-MM-DD

# 시점을 '가입 시점'으로 읽을 단서. 없으면 "2026년 4월에 뭐가 바뀌었어?" 같은 개정 질문까지 시점 검색으로 가 버린다
_ENROLL_HINT = re.compile(r"가입|계약|기준|시점|당시")
_YM4 = re.compile(r"(?<!\d)(20\d{2})\s*(?:년\s*|[.\-/]\s*)(\d{1,2})(?!\d)\s*월?")
_YM2 = re.compile(r"(?<![\d.])([12]\d)\s*년\s*(\d{1,2})\s*월")
_Y4 = re.compile(r"(?<!\d)(20\d{2})\s*년")
# 두 자리 연도만 있는 "25년"은 "보험기간 20년"과 헷갈리므로 바로 뒤에 '가입'이 올 때만 시점으로 본다
_Y2 = re.compile(r"(?<![\d.])(1[5-9]|2\d)\s*년(?=\s*(?:에|도|부터|이전|이후)?\s*가입)")


def _month(year: int, month: int) -> Period:
    """연·월을 그 달 1일~말일 기간으로 바꾼다."""
    last = calendar.monthrange(year, month)[1]
    return (f"{year}년 {month}월", f"{year}-{month:02d}-01", f"{year}-{month:02d}-{last:02d}")


def _year(year: int) -> Period:
    """연도를 1월 1일~12월 31일 기간으로 바꾼다."""
    return (f"{year}년", f"{year}-01-01", f"{year}-12-31")


def enrollment_periods(question: str, as_of: str | None = None) -> list[Period]:
    """질문에서 가입 시점(연·월 또는 연)을 모두 뽑아 기간 목록으로 돌려준다 (없으면 라우터 as_of 하루)."""
    found: list[tuple[int, Period]] = []
    text = question
    if _ENROLL_HINT.search(question) or as_of:
        for pattern, full in ((_YM4, 4), (_YM2, 2)):
            for m in pattern.finditer(text):
                year = int(m.group(1)) + (2000 if full == 2 else 0)
                month = int(m.group(2))
                if 1 <= month <= 12:
                    found.append((m.start(), _month(year, month)))
            # 이미 쓴 글자는 지워서 "2026년 5월"이 "2026년"으로 한 번 더 잡히지 않게 한다
            text = pattern.sub(lambda m: " " * len(m.group(0)), text)
        for pattern, full in ((_Y4, 4), (_Y2, 2)):
            for m in pattern.finditer(text):
                year = int(m.group(1)) + (2000 if full == 2 else 0)
                found.append((m.start(), _year(year)))
            text = pattern.sub(lambda m: " " * len(m.group(0)), text)
    periods = list(dict.fromkeys(p for _, p in sorted(found)))
    if periods:
        return periods
    if as_of:
        return [(as_of, as_of, as_of)]
    return []
