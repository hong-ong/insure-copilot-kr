"""라우터 as_of 보정 시험 — 상품 코드(2107 등)를 가입 시점으로 잘못 읽은 경우만 지운다 (골든셋 v0 실험 ①)."""

import pytest

from insure_copilot.agent import router
from insure_copilot.llm.gateway import LLMResult


def _route(monkeypatch, question, as_of):
    monkeypatch.setattr(
        router,
        "complete_json",
        lambda m, **k: (
            {"route": "rag", "reason": "llm", "as_of": as_of},
            LLMResult(text="", model="m"),
        ),
    )
    return router.route_question(question, []).as_of


@pytest.mark.parametrize(
    "question",
    [
        "4세대 실손(2107) 비급여 자기부담금 비율이 몇 %야?",  # G02
        "2107 가입자가 MRI 비급여로 한 해에 400만원 썼어. 보상은 얼마까지야?",  # G21
        "2107 실손 도수치료 한도는?",
    ],
)
def test_product_code_misread_is_dropped(monkeypatch, question):
    assert _route(monkeypatch, question, "2021-07-01") is None


@pytest.mark.parametrize(
    "question",
    [
        "3년 전에 가입한 실손 도수치료 한도는?",
        "6개월 전 가입자 자기부담금은?",
        "지난달 가입한 고객 도수치료 한도",
        "이번 달 가입자 보장 내용",
        "작년 말 가입자 자기부담금",
        "25.03 가입 고객 약관 기준은?",
        "가입일 2025.3.5인 고객 도수치료 한도",
        "2025년 2월 가입자랑 2026년 2월 가입자, 실손 도수치료 조건이 달라?",
        "개정 전 약관으로 자기부담금이 얼마야?",
    ],
)
def test_real_time_expressions_keep_as_of(monkeypatch, question):
    assert _route(monkeypatch, question, "2021-07-01") == "2021-07-01"


def test_code_with_other_date_keeps_that_date(monkeypatch):
    q = "2107 가입자인데 2024년 3월 가입이야. 도수치료 한도는?"
    assert _route(monkeypatch, q, "2024-03-01") == "2024-03-01"
    # 코드와 실제 시점이 함께 있으면 코드와 같은 연·월이라도 지우지 않는다 (애매하면 남김)
    assert _route(monkeypatch, q, "2021-07-01") == "2021-07-01"


def test_as_of_not_matching_code_is_kept(monkeypatch):
    assert _route(monkeypatch, "2107 실손 도수치료 한도는?", "2025-01-01") == "2025-01-01"
