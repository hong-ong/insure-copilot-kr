"""출처는 약관 원문만(A5) · 가입 시점 판으로만 답하기(A2) · 구 가입자 안내 일반화(A3) · 다조항 검색(A1) · 지급액 코드 계산(S14).

LLM·DB 없이: 검색은 가짜 결과, DB는 conftest의 FakeDB, LLM은 정해진 JSON을 돌려주는 함수로 바꿔 끼운다.
"""

import dataclasses

import pytest
from conftest import FakeDB, make_hit

from insure_copilot.agent import payout, rag
from insure_copilot.agent.periods import enrollment_periods
from insure_copilot.llm.gateway import LLMResult


@pytest.fixture(autouse=True)
def _settings(monkeypatch):
    """LLM 주장 판정과 검색어 나누기는 끄고 본다 (여기서는 규칙·흐름만 시험)."""
    monkeypatch.setattr(
        rag,
        "settings",
        dataclasses.replace(rag.settings, claim_judge=False, multi_query=False, answer_retry=False),
    )


def _llm(answer: dict, seen: dict | None = None):
    """정해진 JSON을 돌려주는 가짜 LLM. seen을 주면 마지막 프롬프트를 담아 둔다."""

    def fake(messages, **k):
        if seen is not None:
            seen["prompt"] = messages[-1]["content"]
        return answer, LLMResult(text="", model="m")

    return fake


def internal(i: int, text: str, title: str = "설계사 영업 가이드 — 실손·건강보험 상담"):
    """사내 문서(영업 가이드 등) 검색 결과를 만든다."""
    return dataclasses.replace(
        make_hit(i, text, version="2026.04 개정 반영"),
        doc_type="internal",
        title=title,
        heading="5. 자주 하는 실수",
        version_group_id=f"gi{i}",
    )


TERMS_6 = "제6조(자기부담금) ② 비급여 의료비의 자기부담금은 30%로 합니다. 다만, 비중증 비급여 의료비의 자기부담금은 50%로 합니다. ③ 비급여 3만원"
TERMS_6_OLD = "제6조(자기부담금) ② 비급여 의료비의 자기부담금은 30%로 합니다. ③ 비급여 3만원"
GUIDE = "비급여 자기부담금을 일괄 30%로 안내하는 실수: 2026.04 판부터 비중증 비급여는 50%이다."


# ───────────── A5: 출처는 약관 원문만 ─────────────


def test_internal_doc_is_reference_only_never_a_citation(monkeypatch):
    hits = [internal(1, GUIDE), make_hit(2, TERMS_6)]
    monkeypatch.setattr(rag, "search", lambda *a, **k: hits)
    monkeypatch.setattr(rag, "previous_versions", lambda *a, **k: [])
    seen: dict = {}
    ans = {"answer": "비중증 비급여 자기부담금은 50%입니다 [S1].", "citations": ["S1"]}
    monkeypatch.setattr(rag, "complete_json", _llm(ans, seen))
    out = rag.answer_rag(None, "도수치료 자기부담금 몇 %야?", [], None)
    assert not out.refused
    assert [h.doc_type for h in out.citations] == ["terms"]
    # 사내 문서는 번호 없는 <참고>로만 들어가고, 근거 번호(S)는 약관에만 붙는다
    assert '<근거 id="S1" 문서="실손의료비 특약' in seen["prompt"]
    assert "<참고" in seen["prompt"] and "S2" not in seen["prompt"]
    assert out.meta["reference_docs_used"] == 1
    assert "영업 가이드" not in str(out.meta)


def test_only_internal_hits_means_insufficient(monkeypatch):
    monkeypatch.setattr(rag, "search", lambda *a, **k: [internal(1, GUIDE)])
    monkeypatch.setattr(rag, "previous_versions", lambda *a, **k: [])
    called = {}
    monkeypatch.setattr(rag, "complete_json", lambda *a, **k: called.setdefault("x", 1))
    out = rag.answer_rag(None, "도수치료 자기부담금 몇 %야?", [], None)
    assert out.refused and out.meta["refusal_kind"] == "insufficient"
    assert out.meta["reason"] == "no_terms_hits"
    assert out.citations == [] and not called  # LLM도 부르지 않는다
    # 막다른 거절 대신 담당 부서 확인을 안내하되, 사내 문서 이름은 밝히지 않는다
    assert out.content == rag.INSUFFICIENT_INTERNAL_TEXT and "가이드" not in out.content


def test_claim_found_only_in_internal_doc_is_blocked(monkeypatch):
    # 약관 근거에는 30%만 있고 50%는 영업 가이드에만 있다 → 50% 답은 근거 부족으로 막힌다
    terms_old_style = "제6조(자기부담금) ② 비급여 의료비의 자기부담금은 30%로 합니다."
    hits = [internal(1, GUIDE), make_hit(2, terms_old_style)]
    monkeypatch.setattr(rag, "search", lambda *a, **k: hits)
    monkeypatch.setattr(rag, "previous_versions", lambda *a, **k: [])
    ans = {"answer": "비중증 비급여 자기부담금은 50%입니다 [S1].", "citations": ["S1"]}
    monkeypatch.setattr(rag, "complete_json", _llm(ans))
    out = rag.answer_rag(None, "도수치료 자기부담금 몇 %야?", [], None)
    assert out.refused
    assert all(h.doc_type == "terms" for h in out.citations)  # 막힌 답의 참고 조문도 약관만


def test_sentence_naming_the_sales_guide_is_removed(monkeypatch):
    hits = [internal(1, GUIDE), make_hit(2, TERMS_6)]
    monkeypatch.setattr(rag, "search", lambda *a, **k: hits)
    monkeypatch.setattr(rag, "previous_versions", lambda *a, **k: [])
    ans = {
        "answer": "비중증 비급여 자기부담금은 50%입니다 [S1]. 영업 가이드 5장에도 같은 내용이 있습니다.",
        "citations": ["S1"],
    }
    monkeypatch.setattr(rag, "complete_json", _llm(ans))
    out = rag.answer_rag(None, "자기부담금 몇 %?", [], None)
    assert "영업 가이드" not in out.content
    assert out.meta["reference_mentions_removed"] == 1


def test_refuse_path_lists_terms_only(monkeypatch):
    hits = [
        internal(1, GUIDE),
        make_hit(2, TERMS_6),
        internal(3, "FAQ", title="보험금 청구 처리 FAQ"),
    ]
    monkeypatch.setattr(rag, "search", lambda *a, **k: hits)
    monkeypatch.setattr(rag, "settings", dataclasses.replace(rag.settings, refuse_checklist=False))
    out = rag.answer_refuse(None, "김OO 고객 도수치료 받을 수 있나요?")
    assert [h.doc_type for h in out.citations] == ["terms"]


def test_only_public_originals_are_displayable():
    # 약관·법령·분쟁조정 사례는 출처로 보여 주고, 사내 문서·회의록은 빼낸다 (orchestrator 마지막 관문의 기준)
    assert make_hit(2, "x").is_displayable
    for t in ("law", "case"):
        assert dataclasses.replace(make_hit(3, "x"), doc_type=t).is_displayable
    for t in ("internal", "meeting"):
        assert not dataclasses.replace(make_hit(4, "x"), doc_type=t).is_displayable


# ───────────── A2: 가입 시점의 판이 없으면 '등록 안 됨' ─────────────


def _versioned_db() -> FakeDB:
    """2025.07 판(구버전, 2025-07-01~2026-03-31)과 2026.04 판(현행)이 등록된 가짜 DB."""
    db = FakeDB()
    db.tables["documents"] = [
        {
            "id": "old",
            "title": "실손의료비 특약",
            "version_label": "2025.07 판",
            "version_group_id": "g",
            "effective_from": "2025-07-01",
            "effective_to": "2026-03-31",
            "status": "expired",
            "doc_type": "terms",
        },
        {
            "id": "new",
            "title": "실손의료비 특약",
            "version_label": "2026.04 판",
            "version_group_id": "g",
            "effective_from": "2026-04-01",
            "effective_to": None,
            "status": "active",
            "doc_type": "terms",
        },
    ]
    db.tables["chunks"] = [
        {
            "id": "o6",
            "document_id": "old",
            "chunk_key": "k6",
            "heading": "제6조(자기부담금)",
            "part": "본문",
            "page": 1,
            "text": "제6조 ② 비급여 의료비의 자기부담금은 30%로 합니다. ③ 비급여 3만원",
        },
        {
            "id": "n6",
            "document_id": "new",
            "chunk_key": "k6",
            "heading": "제6조(자기부담금)",
            "part": "본문",
            "page": 1,
            "text": TERMS_6,
        },
    ]
    return db


def _search_new6(*a, **k):
    """현행 판 제6조 하나가 검색되는 가짜 검색."""
    h = make_hit(6, TERMS_6)
    return [
        dataclasses.replace(
            h, id="n6", document_id="new", chunk_key="k6", heading="제6조(자기부담금)"
        )
    ]


def test_missing_enrollment_version_is_not_answered_from_another_version(monkeypatch):
    monkeypatch.setattr(rag, "search", _search_new6)
    called = {}
    monkeypatch.setattr(rag, "complete_json", lambda *a, **k: called.setdefault("x", 1))
    out = rag.answer_rag(_versioned_db(), "2024년 3월 가입자 비급여 자기부담금 몇 %야?", [], None)
    assert out.refused and out.meta["refusal_kind"] == "version_missing"
    assert "등록되어 있지 않아" in out.content and "2024년 3월" in out.content
    assert "2025.07 판" in out.content  # 등록된 판을 알려 준다
    assert not called and out.citations == []


def test_router_as_of_without_version_is_refused(monkeypatch):
    monkeypatch.setattr(rag, "search", _search_new6)
    monkeypatch.setattr(rag, "complete_json", lambda *a, **k: {})
    out = rag.answer_rag(_versioned_db(), "작년 초 가입자 자기부담금은?", [], "2025-02-01")
    assert out.meta["refusal_kind"] == "version_missing"


def test_comparison_uses_each_enrollment_version_and_reports_gap(monkeypatch):
    # 3사 시험 질문: 26년 5월 가입자 vs 25년 가입자, 도수치료 10만원
    monkeypatch.setattr(rag, "search", _search_new6)
    seen: dict = {}
    ans = {
        "answer": "2026년 5월 가입자는 비중증 비급여 자기부담 50%라 {C1.지급액}을 받습니다 [S1]. "
        "2025년 가입자(2025.07 판)는 비급여 30%라 {C2.지급액}입니다 [S2]. "
        "일반 기준에 따른 계산 예시이며 실제 지급액은 심사로 확정됩니다.",
        "citations": ["S1", "S2"],
        "calculations": [
            {"id": "C1", "amount": 100000, "rate_pct": 50, "min_deductible": 30000, "refs": ["S1"]},
            {"id": "C2", "amount": 100000, "rate_pct": 30, "min_deductible": 30000, "refs": ["S2"]},
        ],
    }
    monkeypatch.setattr(rag, "complete_json", _llm(ans, seen))
    q = "26년 5월 가입자 도수치료 10만원이면 얼마 받아? 25년 가입자와 비교해줘"
    out = rag.answer_rag(_versioned_db(), q, [], None)
    assert not out.refused, out.meta
    assert "50,000원" in out.content and "70,000원" in out.content
    assert "[가입 시점별 적용 판]" in seen["prompt"]
    # 가입 시점 순서대로 근거 번호: 2026.04 판 제6조 = S1, 2025.07 판 제6조 = S2
    assert "2026년 5월 가입: 2026.04 판 적용 → 근거 S1" in seen["prompt"]
    assert "2025년 가입: 2025.07 판 적용 → 근거 S2" in seen["prompt"]
    # 2025년 1~6월 가입분은 등록된 판이 없다 → 코드가 안내를 붙인다
    assert "2025-01-01 ~ 2025-06-30 가입분" in out.content
    assert {h.version_label for h in out.citations} == {"2025.07 판", "2026.04 판"}


# ───────────── A3: 구 가입자 안내는 모든 질문에 ─────────────


def test_old_version_notice_is_added_by_code_when_clause_changed(monkeypatch):
    cur = dataclasses.replace(make_hit(6, TERMS_6), chunk_key="k6", heading="제6조(자기부담금)")
    old = dataclasses.replace(
        make_hit(
            7,
            "제6조 ② 비급여 의료비의 자기부담금은 30%로 합니다.",
            status="expired",
            version="2025.07 판",
            effective_from="2025-07-01",
            effective_to="2026-03-31",
        ),
        chunk_key="k6",
    )
    monkeypatch.setattr(rag, "search", lambda *a, **k: [cur])
    monkeypatch.setattr(rag, "previous_versions", lambda *a, **k: [old])
    ans = {"answer": "비중증 비급여 자기부담금은 50%입니다 [S1].", "citations": ["S1"]}
    monkeypatch.setattr(rag, "complete_json", _llm(ans))
    out = rag.answer_rag(None, "자기부담금 몇 %야?", [], None)
    assert "⚠️ 2026.04 판 이전 가입자(2025.07 판 적용)" in out.content
    assert out.content.rstrip().endswith("[2].")
    assert [h.version_label for h in out.citations] == ["2026.04 판", "2025.07 판"]
    assert out.meta["old_version_notice"] == "code"


def test_no_notice_when_old_clause_is_identical(monkeypatch):
    cur = dataclasses.replace(make_hit(8, "청약철회는 15일 이내"), chunk_key="k8")
    old = dataclasses.replace(
        make_hit(9, "청약철회는  15일 이내", status="expired", version="2025.07 판"), chunk_key="k8"
    )
    monkeypatch.setattr(rag, "search", lambda *a, **k: [cur])
    monkeypatch.setattr(rag, "previous_versions", lambda *a, **k: [old])
    monkeypatch.setattr(
        rag, "complete_json", _llm({"answer": "15일 이내입니다 [S1].", "citations": ["S1"]})
    )
    out = rag.answer_rag(None, "청약철회 며칠?", [], None)
    assert "⚠️" not in out.content


def test_previous_versions_are_looked_up_for_all_terms_hits(monkeypatch):
    hits = [make_hit(i, f"조항 {i}") for i in range(1, 6)]
    asked = {}

    def prev(client, hs):
        asked["n"] = len(hs)
        return []

    monkeypatch.setattr(rag, "search", lambda *a, **k: hits)
    monkeypatch.setattr(rag, "previous_versions", prev)
    monkeypatch.setattr(
        rag, "complete_json", _llm({"answer": "조항 1입니다 [S1].", "citations": ["S1"]})
    )
    rag.answer_rag(None, "q", [], None)
    assert asked["n"] == 5  # 예전에는 상위 3개만 봤다


# ───────────── A1: 다조항 검색 ─────────────


def test_compound_question_is_split_into_clause_queries(monkeypatch):
    monkeypatch.setattr(rag, "settings", dataclasses.replace(rag.settings, multi_query=True))
    monkeypatch.setattr(
        rag,
        "complete_json",
        _llm({"queries": ["도수치료 연간 한도", "비급여 자기부담금 비율 최소 금액"]}),
    )
    q = "26년 5월 가입자 도수치료 10만원, 25년 가입자와 비교"
    queries, _ = rag.expand_queries(q)
    assert queries == [q, "도수치료 연간 한도", "비급여 자기부담금 비율 최소 금액"]


def test_simple_question_is_not_split(monkeypatch):
    monkeypatch.setattr(rag, "settings", dataclasses.replace(rag.settings, multi_query=True))
    monkeypatch.setattr(rag, "complete_json", lambda *a, **k: pytest.fail("LLM 호출 안 해야 함"))
    assert rag.expand_queries("청약철회는 며칠 안에 해야 해?")[0] == [
        "청약철회는 며칠 안에 해야 해?"
    ]


def test_expansion_failure_falls_back_to_question(monkeypatch):
    monkeypatch.setattr(rag, "settings", dataclasses.replace(rag.settings, multi_query=True))

    def boom(*a, **k):
        raise RuntimeError("down")

    monkeypatch.setattr(rag, "complete_json", boom)
    # LLM이 실패해도 금액 질문이면 자기부담금 검색어는 코드가 넣는다
    assert rag.expand_queries("도수치료 10만원이면 얼마?")[0] == [
        "도수치료 10만원이면 얼마?",
        rag.DEDUCTIBLE_QUERY,
    ]


def test_rrf_merge_ranks_hits_found_by_several_queries_first():
    from insure_copilot.retrieval.search import rrf_merge

    a, b, c = make_hit(1), make_hit(2), make_hit(3)
    merged = rrf_merge([[a, b], [c, b]])
    assert merged[0] is b and {h.id for h in merged} == {"c1", "c2", "c3"}


# ───────────── 가입 시점 뽑기 ─────────────


@pytest.mark.parametrize(
    ("q", "expected"),
    [
        (
            "26년 5월 가입자 도수치료 10만원, 25년 가입자와 비교",
            [("2026년 5월", "2026-05-01", "2026-05-31"), ("2025년", "2025-01-01", "2025-12-31")],
        ),
        ("2025년 3월에 가입한 고객 한도", [("2025년 3월", "2025-03-01", "2025-03-31")]),
        ("도수치료 한도 알려줘", []),
        ("2026년 4월에 뭐가 바뀌었어?", []),  # 가입 시점이 아니라 개정 질문
        ("보험기간 20년 계약 가입하면", []),  # '20년'은 보험기간
    ],
)
def test_enrollment_periods(q, expected):
    assert enrollment_periods(q) == expected


def test_router_as_of_is_used_when_question_has_no_date():
    assert enrollment_periods("작년에 가입한 고객은?", "2025-12-07") == [("2025-12-07",) * 3]


# ───────────── S14: 지급액은 코드가 계산 ─────────────


def test_payout_is_computed_with_minimum_deductible():
    srcs = [TERMS_6]
    calcs = payout.compute(
        [
            {"id": "C1", "amount": 100000, "rate_pct": 30, "min_deductible": 30000, "refs": ["S1"]},
            {"id": "C2", "amount": 100000, "rate_pct": 50, "min_deductible": 30000, "refs": ["S1"]},
            {"id": "C3", "amount": 50000, "rate_pct": 30, "min_deductible": 30000, "refs": ["S1"]},
        ],
        "도수치료 10만원이면? 5만원이면?",
        srcs,
    )
    assert (calcs["C1"].deductible, calcs["C1"].payout) == (30000, 70000)
    assert (calcs["C2"].deductible, calcs["C2"].payout) == (50000, 50000)
    assert (calcs["C3"].deductible, calcs["C3"].payout) == (
        30000,
        20000,
    )  # 15,000원보다 최소 3만원이 큼
    text, missing = payout.fill("구 {C1.지급액}, 신 {C2.지급액}", calcs)
    assert text == "구 70,000원, 신 50,000원" and not missing


def test_payout_rejects_rate_not_in_source():
    calcs = payout.compute(
        [{"id": "C1", "amount": 100000, "rate_pct": 40, "refs": ["S1"]}], "10만원이면?", [TERMS_6]
    )
    assert calcs["C1"].error
    assert payout.fill("{C1.지급액}", calcs)[1] == ["{C1.지급액}"]


def test_unfilled_calculation_blocks_answer(monkeypatch):
    monkeypatch.setattr(rag, "search", lambda *a, **k: [make_hit(1, TERMS_6)])
    monkeypatch.setattr(rag, "previous_versions", lambda *a, **k: [])
    ans = {
        "answer": "{C1.지급액}을 받습니다 [S1].",
        "citations": ["S1"],
        "calculations": [{"id": "C1", "amount": 100000, "rate_pct": 45, "refs": ["S1"]}],
    }
    monkeypatch.setattr(rag, "complete_json", _llm(ans))
    out = rag.answer_rag(None, "도수치료 10만원이면 얼마?", [], None)
    assert out.refused and out.meta["reason"] == "calculation_failed"


# ───────────── 같은 조의 다른 항 붙이기 (실측에서 제6조② 누락) ─────────────


def test_sibling_paragraphs_of_retrieved_article_are_added():
    from insure_copilot.retrieval.search import article_key, expand_articles

    db = FakeDB()
    db.tables["chunks"] = [
        {
            "id": f"p{i}",
            "document_id": "new",
            "chunk_key": f"제6조-{i}",
            "heading": f"제6조 {i}항",
            "part": "본문",
            "page": 1,
            "text": f"항 {i}",
        }
        for i in (1, 2, 3)
    ] + [
        {
            "id": "x",
            "document_id": "new",
            "chunk_key": "제60조-1",
            "heading": "제60조",
            "part": "본문",
            "page": 1,
            "text": "다른 조",
        },
    ]
    hit3 = dataclasses.replace(make_hit(3, "항 3"), id="p3", document_id="new", chunk_key="제6조-3")
    out = expand_articles(db, [hit3])
    assert [h.chunk_key for h in out] == ["제6조-3", "제6조-1", "제6조-2"]
    assert all(h.version_label == "2026.04 판" and h.doc_type == "terms" for h in out)
    assert article_key("특약1-제6조-3#2") == "특약1-제6조" and article_key("제1조") is None


def test_judge_sees_formula_not_computed_amount(monkeypatch):
    # 실측: 판정 LLM이 '70,000원은 근거에 없다'며 맞는 계산을 막았다 → 검증에는 계산식을 넘긴다
    monkeypatch.setattr(
        rag, "settings", dataclasses.replace(rag.settings, claim_judge=True, multi_query=False)
    )
    monkeypatch.setattr(rag, "search", lambda *a, **k: [make_hit(1, TERMS_6_OLD)])
    monkeypatch.setattr(rag, "previous_versions", lambda *a, **k: [])
    ans = {
        "answer": "자기부담 30%와 최소 3만원 중 큰 금액을 빼면 {C1.지급액}입니다 [S1].",
        "citations": ["S1"],
        "calculations": [
            {"id": "C1", "amount": 100000, "rate_pct": 30, "min_deductible": 30000, "refs": ["S1"]}
        ],
    }
    judged = {}

    def fake(messages, **k):
        if k.get("trace_name") == "claim_judge":
            judged["text"] = messages[-1]["content"]
            return {"claims": [{"id": 1, "verdict": "supported"}]}, LLMResult(text="", model="m")
        return ans, LLMResult(text="", model="m")

    monkeypatch.setattr(rag, "complete_json", fake)
    import insure_copilot.agent.verify as verify

    monkeypatch.setattr(verify, "complete_json", fake)
    out = rag.answer_rag(None, "도수치료 10만원이면 얼마?", [], None)
    assert "〔코드 계산" in judged["text"] and "70,000원" not in judged["text"]
    assert not out.refused and "70,000원입니다 [1]" in out.content and "〔" not in out.content


def test_withheld_answer_shows_clauses_the_draft_cited(monkeypatch):
    hits = [make_hit(i, f"조항 {i}") for i in range(1, 6)]
    monkeypatch.setattr(rag, "search", lambda *a, **k: hits)
    monkeypatch.setattr(rag, "previous_versions", lambda *a, **k: [])
    monkeypatch.setattr(
        rag, "complete_json", _llm({"answer": "한도는 999만원입니다 [S4][S5].", "citations": []})
    )
    out = rag.answer_rag(None, "q", [], None)
    assert out.refused and [h.id for h in out.citations] == ["c4", "c5"]


def test_blocked_draft_is_retried_once_with_reason(monkeypatch):
    monkeypatch.setattr(rag, "settings", dataclasses.replace(rag.settings, answer_retry=True))
    monkeypatch.setattr(rag, "search", lambda *a, **k: [make_hit(1, TERMS_6)])
    monkeypatch.setattr(rag, "previous_versions", lambda *a, **k: [])
    drafts = [
        # 1차: 비율 재료 누락 → 계산 실패
        {
            "answer": "{C1.지급액}입니다 [S1].",
            "calculations": [{"id": "C1", "amount": 100000, "refs": ["S1"]}],
        },
        # 2차: 고쳐 씀
        {
            "answer": "비중증 비급여면 50%라 {C1.지급액}입니다 [S1].",
            "calculations": [
                {
                    "id": "C1",
                    "amount": 100000,
                    "rate_pct": 50,
                    "min_deductible": 30000,
                    "refs": ["S1"],
                }
            ],
        },
    ]
    prompts = []

    def fake(messages, **k):
        prompts.append(messages[-1]["content"])
        return drafts[len(prompts) - 1], LLMResult(text="", model="m")

    monkeypatch.setattr(rag, "complete_json", fake)
    out = rag.answer_rag(None, "도수치료 10만원이면 얼마?", [], None)
    assert len(prompts) == 2 and "계산 재료 오류 C1" in prompts[1]
    assert not out.refused and "50,000원입니다 [1]" in out.content
    assert out.meta["retried_after"] == "calculation_failed"


def test_formula_omits_zero_minimum():
    c = payout.Calc("C1", 100000, 30, 0, [1])
    assert payout.formula(c, "지급액") == "〔코드 계산 100,000원 − 100,000원×30%〕"


def test_amount_question_answered_without_calculation_is_retried(monkeypatch):
    monkeypatch.setattr(rag, "settings", dataclasses.replace(rag.settings, answer_retry=True))
    monkeypatch.setattr(rag, "search", lambda *a, **k: [make_hit(1, TERMS_6_OLD)])
    monkeypatch.setattr(rag, "previous_versions", lambda *a, **k: [])
    drafts = [
        {"answer": "비급여 자기부담금은 30%입니다 [S1]."},  # 금액을 물었는데 계산 없음
        {
            "answer": "{C1.지급액}입니다 [S1].",
            "calculations": [
                {
                    "id": "C1",
                    "amount": 100000,
                    "rate_pct": 30,
                    "min_deductible": 30000,
                    "refs": ["S1"],
                }
            ],
        },
    ]
    n = []

    def fake(messages, **k):
        n.append(messages[-1]["content"])
        return drafts[len(n) - 1], LLMResult(text="", model="m")

    monkeypatch.setattr(rag, "complete_json", fake)
    out = rag.answer_rag(None, "도수치료 10만원이면 얼마 받아?", [], None)
    assert len(n) == 2 and "금액을 물었는데 계산하지 않음" in n[1]
    assert "70,000원" in out.content


def test_llm_insufficient_with_terms_evidence_uses_plain_text(monkeypatch):
    # 약관 근거가 있는데 LLM이 물러난 경우: '사내 기준일 수 있다'는 안내를 쓰지 않는다
    monkeypatch.setattr(rag, "search", lambda *a, **k: [internal(1, GUIDE), make_hit(2, TERMS_6)])
    monkeypatch.setattr(rag, "previous_versions", lambda *a, **k: [])
    monkeypatch.setattr(rag, "complete_json", _llm({"answer": "", "insufficient": True}))
    assert rag.answer_rag(None, "q", [], None).content == rag.INSUFFICIENT_TEXT


def test_placeholder_followed_by_won_is_not_doubled():
    c = payout.compute(
        [{"id": "C1", "amount": 100000, "rate_pct": 30, "min_deductible": 30000, "refs": ["S1"]}],
        "10만원이면?",
        [TERMS_6],
    )
    assert payout.fill("{C1.지급액}원입니다", c)[0] == "70,000원입니다"
    text, _, restore = payout.protect("{C1.지급액} 원입니다", c)
    assert payout.restore_values(text, restore) == "70,000원입니다"


def test_each_sub_query_keeps_its_top_hits(monkeypatch):
    # 실측: 여러 검색어에 겹친 제2조·제4조가 위를 채워 '자기부담금' 검색의 1등(제6조)이 잘렸다
    common = [make_hit(i, f"공통 {i}") for i in range(1, 9)]
    art6 = dataclasses.replace(make_hit(60, "제6조 자기부담금 30%"), id="c60")
    by_q = {"q": common, "한도": common, "자기부담금": [art6, *common]}
    monkeypatch.setattr(rag, "search", lambda client, q, **k: by_q[q])
    merged = rag.multi_search(None, ["q", "한도", "자기부담금"])
    assert art6 in merged[: rag._source_cap(["q", "한도", "자기부담금"])]
    assert merged.index(art6) < 6


def test_amount_question_always_searches_deductible_clause(monkeypatch):
    # 실측 2026-12-09: LLM이 '자기부담금' 검색어를 만들지 않아 제6조를 통째로 놓친 회차
    monkeypatch.setattr(rag, "settings", dataclasses.replace(rag.settings, multi_query=True))
    monkeypatch.setattr(
        rag, "complete_json", _llm({"queries": ["도수치료 보장금액", "세대별 도수치료 지급기준"]})
    )
    q = "26년 5월 가입자 도수치료 10만원이면 얼마 받아? 25년 가입자와 비교해줘"
    assert rag.expand_queries(q)[0][-1] == rag.DEDUCTIBLE_QUERY
    monkeypatch.setattr(rag, "complete_json", _llm({"queries": ["도수치료 한도"]}))
    assert (
        rag.DEDUCTIBLE_QUERY
        not in rag.expand_queries("25년 가입자와 26년 가입자 도수치료 한도 비교")[0]
    )


def test_square_bracket_placeholder_is_filled():
    c = payout.compute(
        [{"id": "C1", "amount": 100000, "rate_pct": 30, "min_deductible": 30000, "refs": ["S1"]}],
        "10만원이면?",
        [TERMS_6],
    )
    text, missing, restore = payout.protect("[C1.지급액]원을 받습니다", c)
    assert not missing and payout.restore_values(text, restore) == "70,000원을 받습니다"


def test_leftover_placeholder_never_reaches_customer(monkeypatch):
    monkeypatch.setattr(rag, "search", lambda *a, **k: [make_hit(1, TERMS_6)])
    monkeypatch.setattr(rag, "previous_versions", lambda *a, **k: [])
    ans = {
        "answer": "자기부담 30%입니다 [S1]. (C1.지급액)을 받습니다.",
        "calculations": [
            {"id": "C1", "amount": 100000, "rate_pct": 30, "min_deductible": 30000, "refs": ["S1"]}
        ],
    }
    monkeypatch.setattr(rag, "complete_json", _llm(ans))
    out = rag.answer_rag(None, "도수치료 10만원이면 얼마 받아?", [], None)
    assert out.refused and "C1" not in out.content


def test_comparison_answer_missing_a_period_is_blocked(monkeypatch):
    monkeypatch.setattr(rag, "search", _search_new6)
    ans = {
        "answer": "2026년 5월 가입자는 비중증 비급여면 50%라 {C1.지급액}입니다 [S1]. "
        "일반 기준에 따른 계산 예시이며 실제 지급액은 심사로 확정됩니다.",
        "calculations": [
            {"id": "C1", "amount": 100000, "rate_pct": 50, "min_deductible": 30000, "refs": ["S1"]}
        ],
    }
    monkeypatch.setattr(rag, "complete_json", _llm(ans))
    q = "26년 5월 가입자 도수치료 10만원이면 얼마 받아? 25년 가입자와 비교해줘"
    out = rag.answer_rag(_versioned_db(), q, [], None)
    assert out.refused and out.meta["reason"] == "period_missing"
    assert out.meta["missing_periods"] == ["2025년"]


def test_calc_ignoring_proviso_rate_is_retried(monkeypatch):
    # 제6조② "30%. 다만, 비중증 비급여는 50%" → 30%로만 계산한 초안은 예외 경우도 계산하게 다시 쓴다
    monkeypatch.setattr(rag, "settings", dataclasses.replace(rag.settings, answer_retry=True))
    monkeypatch.setattr(rag, "search", lambda *a, **k: [make_hit(1, TERMS_6)])
    monkeypatch.setattr(rag, "previous_versions", lambda *a, **k: [])
    c30 = {"id": "C1", "amount": 100000, "rate_pct": 30, "min_deductible": 30000, "refs": ["S1"]}
    c50 = {"id": "C2", "amount": 100000, "rate_pct": 50, "min_deductible": 30000, "refs": ["S1"]}
    drafts = [
        {"answer": "{C1.지급액}입니다 [S1].", "calculations": [c30]},
        {
            "answer": "일반 비급여면 {C1.지급액}, 비중증 비급여면 {C2.지급액}입니다 [S1].",
            "calculations": [c30, c50],
        },
    ]
    prompts = []

    def fake(messages, **k):
        prompts.append(messages[-1]["content"])
        return drafts[len(prompts) - 1], LLMResult(text="", model="m")

    monkeypatch.setattr(rag, "complete_json", fake)
    out = rag.answer_rag(None, "도수치료 10만원이면 얼마 받아?", [], None)
    assert "S1의 예외" in prompts[1] and "50%" in prompts[1]
    assert "70,000원" in out.content and "50,000원" in out.content
    assert out.meta["retried_after"] == "exception_missing"


def test_no_proviso_no_retry():
    calcs = payout.compute(
        [{"id": "C1", "amount": 100000, "rate_pct": 30, "min_deductible": 30000, "refs": ["S1"]}],
        "10만원이면?",
        ["제6조 ② 비급여 의료비의 자기부담금은 30%로 합니다. ③ 비급여 3만원"],
    )
    assert (
        rag._missing_exceptions(
            calcs,
            [make_hit(1, "제6조 ② 비급여 의료비의 자기부담금은 30%로 합니다. ③ 비급여 3만원")],
        )
        == []
    )
