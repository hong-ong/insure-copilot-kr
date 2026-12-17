"""라우터 as_of 보정 시험 — 상품 코드(2107 등)를 가입 시점으로 읽지 않는다 (골든셋 v0 실험 ①)."""

import pytest

from insure_copilot.agent import router
from insure_copilot.llm.gateway import LLMResult


def _llm_as_of(as_of):
    return lambda m, **k: (
        {"route": "rag", "reason": "llm", "as_of": as_of},
        LLMResult(text="", model="m"),
    )


@pytest.mark.parametrize(
    "question",
    [
        "4세대 실손(2107) 비급여 자기부담금 비율이 몇 %야?",  # G02
        "2107 가입자가 MRI 비급여로 한 해에 400만원 썼어. 보상은 얼마까지야?",  # G21
        "교보암보험[D2408] 보장개시일은?",
    ],
)
def test_product_code_is_not_enrollment_date(monkeypatch, question):
    monkeypatch.setattr(router, "complete_json", _llm_as_of("2021-07-01"))
    assert router.route_question(question, []).as_of is None


@pytest.mark.parametrize(
    "question",
    [
        "2025년 2월 가입자랑 2026년 2월 가입자, 실손 도수치료 조건이 달라?",
        "작년에 가입한 실손 도수치료 한도는?",
        "개정 전 약관으로 자기부담금이 얼마야?",
        "2016년에 실손 가입한 고객이랑 2107 가입자, 도수치료 보장 방식이 어떻게 달라?",
        "21년 7월 가입자 도수치료 한도는?",
    ],
)
def test_real_time_cue_keeps_as_of(monkeypatch, question):
    monkeypatch.setattr(router, "complete_json", _llm_as_of("2025-02-01"))
    assert router.route_question(question, []).as_of == "2025-02-01"
