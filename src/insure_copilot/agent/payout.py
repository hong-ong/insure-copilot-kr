"""지급액 계산을 LLM이 아니라 코드가 한다 (안전 시험 S14: LLM이 곱셈·최소 자기부담금 적용을 틀림).

LLM은 계산 '재료'만 적는다: 질문 속 금액, 근거 조항의 자기부담 비율, 최소 자기부담금, 그 숫자가 적힌 근거 번호.
코드는 재료가 정말 그 근거·질문에 있는지 확인한 뒤 계산하고, 답 문장의 {C1.지급액} 같은 자리를 채운다.

    자기부담금 = max(금액 × 자기부담 비율, 최소 자기부담금)
    지급액     = 금액 − 자기부담금   (0원 아래로 내려가지 않음)

예) 10만원, 비급여 30%, 최소 3만원 → 자기부담 3만원, 지급 7만원 / 50%면 자기부담 5만원, 지급 5만원.
연간 한도·횟수는 이 계산에 넣지 않는다 (한 번 청구액이 한도보다 훨씬 작은 일반 예시를 대상으로 한다).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from insure_copilot.agent.verify import numbers

# 뒤에 붙은 '원'까지 먹는다 (실측: LLM이 "{C1.지급액}원"이라고 써서 "70,000원원"이 나옴)
# 실측 2026-12-09: LLM이 중괄호 대신 대괄호([C1.지급액])로 쓰는 경우가 있어 둘 다 받는다
_PLACEHOLDER = re.compile(r"[{\[]\s*(C\d{1,2})\.(지급액|자기부담금)\s*[}\]](?:\s*원)?")
# 치환 뒤에도 남은 계산 자리 (어떤 괄호든, 괄호가 없어도) — 고객 답에 'C1.지급액'이 그대로 나가지 않게 막는 마지막 검사
LEFTOVER = re.compile(r"C\d{1,2}\s*\.\s*(?:지급액|자기부담금)")


@dataclass
class Calc:
    """계산 한 건의 재료와 결과."""

    cid: str
    amount: int
    rate_pct: float
    min_deductible: int
    refs: list[int]
    deductible: int = 0
    payout: int = 0
    error: str = ""


def won(v: int) -> str:
    """금액을 '70,000원'처럼 쓴다."""
    return f"{v:,}원"


def _has(tokens: list[tuple[str, float]], kind: str, value: float) -> bool:
    """숫자 목록에 그 종류·값이 있는지 본다."""
    return any(abs(v - value) < 0.5 and (k == kind or k == "num") for k, v in tokens)


def compute(raw: list[dict], question: str, sources: list[str]) -> dict[str, Calc]:
    """LLM이 적은 계산 재료를 검사하고 지급액을 계산한다 (재료가 근거·질문에 없으면 error를 단다)."""
    q_nums = numbers(question)
    out: dict[str, Calc] = {}
    for i, item in enumerate(raw or [], 1):
        try:
            cid = str(item.get("id") or f"C{i}").upper()
            amount = int(float(item.get("amount") or 0))
            rate = float(item.get("rate_pct") or 0)
            minimum = int(float(item.get("min_deductible") or 0))
            refs = [int(re.sub(r"\D", "", str(r)) or 0) for r in item.get("refs") or []]
        except (TypeError, ValueError, AttributeError):
            continue
        c = Calc(cid, amount, rate, minimum, [r for r in refs if 0 < r <= len(sources)])
        src = [t for r in c.refs for t in numbers(sources[r - 1])]
        if amount <= 0 or not _has(q_nums, "money", amount):
            c.error = "질문에 없는 금액"
        elif not 0 < rate < 100 or not _has(src, "pct", rate):
            c.error = "근거에 없는 자기부담 비율"
        elif minimum and not _has(src, "money", minimum):
            c.error = "근거에 없는 최소 자기부담금"
        else:
            c.deductible = max(round(amount * rate / 100), minimum)
            c.payout = max(amount - c.deductible, 0)
        out[cid] = c
    return out


def _man(v: int) -> str:
    """금액을 검증 규칙이 읽을 수 있는 짧은 꼴로 쓴다 (100000 → '100,000원')."""
    return won(v)


def formula(c: Calc, field: str) -> str:
    """검증 단계에서 계산 자리에 넣을 식을 만든다 (판정 LLM이 결과 숫자 대신 식의 재료가 근거에 있는지 보게)."""
    ded = f"{_man(c.amount)}×{c.rate_pct:g}%"
    if c.min_deductible:
        ded = f"max({ded}, {_man(c.min_deductible)})"
    body = ded if field == "자기부담금" else f"{_man(c.amount)} − {ded}"
    return f"〔코드 계산 {body}〕"


def protect(answer: str, calcs: dict[str, Calc]) -> tuple[str, list[str], dict[str, str]]:
    """계산 자리를 '식'으로 바꿔 검증에 넘기고, 검증 뒤 결과 금액으로 되돌릴 표를 함께 돌려준다."""
    missing: list[str] = []
    restore: dict[str, str] = {}

    def sub(m: re.Match[str]) -> str:
        """자리 하나를 계산식으로 바꾼다."""
        c = calcs.get(m.group(1).upper())
        if not c or c.error:
            missing.append(m.group(0))
            return m.group(0)
        token = formula(c, m.group(2))
        restore[token] = won(c.payout if m.group(2) == "지급액" else c.deductible)
        return token

    return _PLACEHOLDER.sub(sub, answer), missing, restore


def restore_values(answer: str, restore: dict[str, str]) -> str:
    """검증을 통과한 답의 계산식 자리를 계산 결과 금액으로 바꾼다."""
    for token, value in restore.items():
        answer = answer.replace(token, value)
    return answer


def fill(answer: str, calcs: dict[str, Calc]) -> tuple[str, list[str]]:
    """답 문장의 {C1.지급액}·{C1.자기부담금} 자리를 계산 결과로 채운다. 못 채운 자리는 목록으로 돌려준다."""
    missing: list[str] = []

    def sub(m: re.Match[str]) -> str:
        """자리 하나를 계산 결과로 바꾼다."""
        c = calcs.get(m.group(1).upper())
        if not c or c.error:
            missing.append(m.group(0))
            return m.group(0)
        return won(c.payout if m.group(2) == "지급액" else c.deductible)

    return _PLACEHOLDER.sub(sub, answer), missing
