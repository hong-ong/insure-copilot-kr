"""지표 기간 계산: "최근 3개월" 같은 상대 기간을 코드가 기준일로부터 계산한다.

예전에는 LLM이 시작일·종료일을 직접 골랐고, 실패하면 2026-07-01로 고정된 값이 쓰였다.
그래서 오늘이 12월이어도 "최근 3개월"이 7월부터 시작하는 일이 생겼다 (리뷰 D1).
이제 LLM은 기간 '종류'(recent_3m 등)만 고르고, 날짜는 이 모듈이 계산한다.

기준일(reference date) = min(오늘, 데이터 기준일).
가상 마트 데이터는 2026-10-15까지만 있으므로, 오늘이 그 뒤라면 데이터 기준일에서 거꾸로 센다.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from insure_copilot.genbi.mart import END as DATA_END
from insure_copilot.genbi.mart import START as DATA_START

# 화면의 "기간 바꾸기" 버튼 순서와 같다
PERIOD_LABELS: dict[str, str] = {
    "recent_3m": "최근 3개월",
    "recent_6m": "최근 6개월",
    "recent_12m": "최근 12개월",
    "this_quarter": "이번 분기",
    "last_quarter": "지난 분기",
    "this_year": "올해",
    "last_year": "작년",
}
DEFAULT_PERIOD = "recent_3m"


@dataclass(frozen=True)
class Period:
    """계산에 쓸 기간과 화면에 보여 줄 설명."""

    key: str  # recent_3m … / custom
    start: date
    end: date
    label: str  # "최근 3개월 (2026-07-16 ~ 2026-10-15)"
    notes: tuple[str, ...] = ()


def reference_date(today: date | None = None) -> date:
    """오늘과 데이터 기준일 중 이른 날을 돌려줘, 데이터가 없는 미래 구간을 세지 않게 한다."""
    today = today or date.today()
    return min(today, DATA_END)


def _months_back(d: date, months: int) -> date:
    """기준일에서 n개월 전의 다음 날을 계산해 "최근 n개월"의 시작일로 쓴다."""
    # d에서 months개월 전의 '다음 날' (예: 10-15에서 3개월 → 07-16). 말일 넘침은 그 달 말일로 맞춘다.
    y, m = d.year, d.month - months
    while m <= 0:
        y, m = y - 1, m + 12
    last_day = (date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1)).day
    return date(y, m, min(d.day, last_day)) + timedelta(days=1)


def _quarter_start(d: date) -> date:
    """날짜가 속한 분기의 첫날을 돌려줘 이번·지난 분기 계산에 쓴다."""
    return date(d.year, (d.month - 1) // 3 * 3 + 1, 1)


def resolve_period(
    key: str | None,
    today: date | None = None,
    start: str | None = None,
    end: str | None = None,
) -> Period:
    """기간 종류(또는 직접 지정한 날짜)를 실제 시작일·종료일로 바꾸고, 데이터 범위로 자른 이유를 안내 문구로 남긴다."""
    real_today = today or date.today()
    ref = reference_date(real_today)
    notes: list[str] = []
    if ref < real_today:
        notes.append(
            f"가상 데이터가 {DATA_END.isoformat()}까지만 있어서, 기간은 이 날짜를 기준으로 계산했어요."
        )

    key = key or DEFAULT_PERIOD
    if key == "custom":
        try:
            s, e = date.fromisoformat(start or ""), date.fromisoformat(end or "")
        except ValueError:
            key = DEFAULT_PERIOD
        else:
            if s > e:
                s, e = e, s
            cs, ce = max(s, DATA_START), min(e, DATA_END)
            if (cs, ce) != (s, e):
                notes.append(
                    f"데이터가 있는 {DATA_START.isoformat()} ~ {DATA_END.isoformat()} 범위로 기간을 잘랐어요."
                )
            if cs > ce:  # 범위가 데이터와 전혀 겹치지 않으면 기본 기간으로
                key = DEFAULT_PERIOD
            else:
                return Period(
                    "custom", cs, ce, f"{cs.isoformat()} ~ {ce.isoformat()}", tuple(notes)
                )
    if key not in PERIOD_LABELS:
        key = DEFAULT_PERIOD

    if key.startswith("recent_"):
        months = int(key.removeprefix("recent_").removesuffix("m"))
        s, e = _months_back(ref, months), ref
    elif key == "this_quarter":
        s, e = _quarter_start(ref), ref
    elif key == "last_quarter":
        e = _quarter_start(ref) - timedelta(days=1)
        s = _quarter_start(e)
    elif key == "this_year":
        s, e = date(ref.year, 1, 1), ref
    else:  # last_year
        s, e = date(ref.year - 1, 1, 1), date(ref.year - 1, 12, 31)
    s = max(s, DATA_START)
    label = f"{PERIOD_LABELS[key]} ({s.isoformat()} ~ {e.isoformat()})"
    return Period(key, s, e, label, tuple(notes))
