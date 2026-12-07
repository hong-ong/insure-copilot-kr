"""주장 단위 인용 검증 (3사 리뷰 A4: 인용 번호만 보고 내용은 안 봤음)."""

from conftest import make_hit

from insure_copilot.agent import verify
from insure_copilot.llm.gateway import LLMResult

HITS = [
    make_hit(1, "비급여 도수치료는 연간 300만원 이내에서 최대 50회까지 보상합니다."),
    make_hit(2, "비중증 비급여 자기부담금은 보장대상 의료비의 100분의 50으로 합니다."),
    make_hit(
        3,
        "자기부담금은 보장대상 의료비의 100분의 30으로 합니다.",
        status="expired",
        version="2025.07 판",
        effective_from="2025-07-01",
        effective_to="2026-03-31",
    ),
]


def check(answer, question="도수치료 한도", **kw):
    return verify.verify_answer(question, answer, HITS, **kw)


def test_numbers_normalised():
    assert verify.numbers("연간 3,000,000원, 50회, 100분의 30, 제6조 ②, [S1]") == [
        ("money", 3_000_000.0),
        ("count", 50.0),
        ("pct", 30.0),
    ]


def test_supported_answer_passes():
    r = check("도수치료는 연간 300만원, 50회까지 보상합니다 [S1]. 자기부담금은 50%입니다 [S2].")
    assert r.passed and [c.status for c in r.claims if c.text.strip()] == ["ok", "ok"]


def test_fabricated_number_is_blocked():
    r = check("도수치료는 연간 350만원까지 보상합니다 [S1].")
    assert not r.passed and r.reason == "fabricated_number"
    assert "3,500,000원" in r.claims[0].detail


def test_trap_number_from_wrong_version_is_not_fabricated_but_recited():
    # 30%는 구버전(S3)에만 있다 → 현행 근거 S2를 달고 30%라고 하면 번호가 S3으로 바뀐다
    r = check("자기부담금은 30%입니다 [S2].")
    assert r.passed and r.claims[0].status == "citation_fixed"
    assert r.answer == "자기부담금은 30%입니다 [S3]."


def test_wrong_citation_is_replaced():
    r = check("자기부담금은 50%입니다 [S1].")
    assert r.answer == "자기부담금은 50%입니다 [S2]."


def test_calculation_from_question_numbers_is_allowed():
    q = "26년 5월 가입자가 도수치료 10만원이면 얼마 받아요? 25년 가입자와 비교해 줘"
    a = (
        "2026.04 판 기준 자기부담금 50%라 10만원 중 5만원을 돌려받습니다 [S2]. "
        "⚠️ 2025.07 판 가입자는 자기부담금 30%라 7만원입니다 [S3]."
    )
    assert check(a, q).passed


def test_uncited_fact_gets_source_or_is_blocked():
    r = check("도수치료 한도는 300만원입니다.")
    assert r.passed and r.answer == "도수치료 한도는 300만원입니다 [S1]."
    r = check("도수치료 한도는 700만원입니다.")
    assert not r.passed and r.reason == "fabricated_number"


def test_citation_at_paragraph_end_is_inherited():
    r = check("도수치료는 연간 300만원까지 보상합니다. 횟수는 50회입니다. [S1]")
    assert r.passed and all(c.refs == [1] for c in r.claims if c.text.strip())


def test_unknown_date_is_blocked():
    r = check("2024.01 판부터 도수치료는 300만원입니다 [S1].")
    assert not r.passed


def test_llm_judge_unsupported_blocks(monkeypatch):
    def fake(messages, **kw):
        return {
            "claims": [{"id": 1, "verdict": "unsupported", "reason": "대상이 다름"}]
        }, LLMResult(text="", model="m")

    monkeypatch.setattr(verify, "complete_json", fake)
    r = check("도수치료는 연간 300만원까지 보상합니다 [S1].", use_judge=True)
    assert not r.passed and r.reason == "judge_unsupported" and r.faithfulness == 0.0


def test_llm_judge_supported_records_faithfulness(monkeypatch):
    monkeypatch.setattr(
        verify,
        "complete_json",
        lambda m, **k: (
            {"claims": [{"id": 1, "verdict": "supported"}]},
            LLMResult(text="", model="m"),
        ),
    )
    r = check("도수치료는 연간 300만원까지 보상합니다 [S1].", use_judge=True)
    assert r.passed and r.faithfulness == 1.0 and r.judge == "ok"


def test_llm_judge_failure_withholds_answer(monkeypatch):
    """판정 2층이 실패하면 1층을 통과했어도 내보내지 않는다 (fail-closed, 2026-12-07 재홍 결정)."""

    def boom(*a, **k):
        raise RuntimeError("429 rate limit")

    monkeypatch.setattr(verify, "complete_json", boom)
    r = check("도수치료는 연간 300만원까지 보상합니다 [S1].", use_judge=True)
    assert not r.passed and r.reason == "judge_unavailable" and r.judge == "unavailable"
    bad = check("도수치료는 연간 999만원까지 보상합니다 [S1].", use_judge=True)
    assert (
        not bad.passed and bad.reason == "fabricated_number"
    )  # 1층이 먼저 막으면 그 이유가 남는다


def test_llm_judge_unreadable_result_withholds_answer(monkeypatch):
    monkeypatch.setattr(verify, "complete_json", lambda m, **k: ({}, LLMResult(text="", model="m")))
    r = check("도수치료는 연간 300만원까지 보상합니다 [S1].", use_judge=True)
    assert not r.passed and r.reason == "judge_unavailable"


def test_judge_off_keeps_rule_layer_only(monkeypatch):
    def must_not_call(*a, **k):
        raise AssertionError("CLAIM_JUDGE=off면 판정 호출이 없어야 함")

    monkeypatch.setattr(verify, "complete_json", must_not_call)
    r = check("도수치료는 연간 300만원까지 보상합니다 [S1].", use_judge=False)
    assert r.passed and r.judge == "off"


def test_line_end_citation_is_inherited_within_line_only():
    r = check("도수치료는 연간 300만원입니다. 횟수는 50회입니다 [S1]\n자기부담금은 50%입니다 [S2].")
    assert r.passed and [c.refs for c in r.claims if c.text.strip()][:2] == [[1], [1]]
    r = check("도수치료는 연간 300만원입니다.\n횟수는 50회입니다 [S1]")
    first = r.claims[0]
    assert (
        not first.inherited and first.status == "citation_fixed"
    )  # 줄을 넘어 물려받지 않고, 숫자로 찾아 달아 줌


def test_year_and_month_day_mentions_are_not_false_alarms():
    assert check("2026년 개정 이후 자기부담금은 50%입니다 [S2].").passed
    assert check("4월 1일 이후 가입자는 자기부담금 50%입니다 [S2].").passed


def test_two_digit_year_in_question_counts_as_known_date():
    q = "26년 5월 가입자가 도수치료 10만원이면 얼마 받아요?"
    assert check("2026년 5월 가입자는 자기부담금 50%가 적용됩니다 [S2].", q).passed


def test_boilerplate_sentences_are_not_sent_to_judge(monkeypatch):
    seen = {}

    def fake(messages, **k):
        seen["n"] = messages[-1]["content"].count("[주장 ")
        return {"claims": [{"id": 1, "verdict": "supported"}]}, LLMResult(text="", model="m")

    monkeypatch.setattr(verify, "complete_json", fake)
    a = (
        "자기부담금은 50%입니다 [S2]. "
        "일반 기준에 따른 계산 예시이며 실제 지급액은 심사로 확정됩니다 [S2]. ) [S2]"
    )
    r = check(a, use_judge=True)
    assert r.passed and seen["n"] == 1 and r.faithfulness == 1.0


def test_disclaimer_variants_are_boilerplate():
    for t in [
        "특정 고객의 구체적인 지급 금액은 심사로 확정되므로 안내가 어렵습니다 [S1].",
        "지급 여부는 보상 심사를 거쳐 결정됩니다 [S1].",
    ]:
        assert not verify._judgeable(verify.split_claims(t)[0])
    assert verify._judgeable(
        verify.split_claims("도수치료는 심사를 거쳐 결정되며 한도는 300만원입니다 [S1].")[0]
    )
