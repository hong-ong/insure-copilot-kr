"""지표 가드레일 테스트 (LLM 없이): 기간 계산(D1) · 표본 부족 경고(D2) · 권한 없음 안내(D3)."""

import dataclasses
from datetime import date

import pytest

from insure_copilot.genbi import engine
from insure_copilot.genbi.mart import build_mart
from insure_copilot.genbi.period import resolve_period

AGENT = {"role": "agent", "agent_code": "A0007"}
STAFF = {"role": "staff"}
LEGAL = {"role": "legal"}


@pytest.fixture(scope="module", autouse=True)
def mart(tmp_path_factory):
    path = build_mart(tmp_path_factory.mktemp("mart") / "mart.duckdb")
    old = engine.settings
    engine.settings = dataclasses.replace(old, mart_path=str(path))
    engine._connect.cache_clear()
    yield path
    engine.settings = old
    engine._connect.cache_clear()


# ── D1: 기간은 오늘(또는 데이터 기준일)로부터 계산된다 ──


def test_recent_3m_counts_back_from_today_inside_data_range():
    p = resolve_period("recent_3m", today=date(2026, 9, 30))
    assert (p.start, p.end) == (date(2026, 7, 1), date(2026, 9, 30))
    assert p.notes == ()


def test_recent_3m_moves_with_today():
    a = resolve_period("recent_3m", today=date(2026, 8, 20))
    b = resolve_period("recent_3m", today=date(2026, 9, 20))
    assert (a.start, a.end) == (date(2026, 5, 21), date(2026, 8, 20))
    assert (b.start, b.end) == (date(2026, 6, 21), date(2026, 9, 20))


def test_after_data_end_uses_data_as_of_and_says_so():
    # 리뷰 당시(12/3)에 '최근 3개월'이 07-01로 고정돼 보였던 경우
    p = resolve_period("recent_3m", today=date(2026, 12, 3))
    assert (p.start, p.end) == (date(2026, 7, 16), date(2026, 10, 15))
    assert "2026-10-15" in p.notes[0]
    assert p.label.startswith("최근 3개월 (2026-07-16")


@pytest.mark.parametrize(
    "key, start, end",
    [
        ("recent_6m", date(2026, 3, 1), date(2026, 8, 31)),
        ("recent_12m", date(2025, 9, 1), date(2026, 8, 31)),
        ("this_quarter", date(2026, 7, 1), date(2026, 8, 31)),
        ("last_quarter", date(2026, 4, 1), date(2026, 6, 30)),
        ("this_year", date(2026, 1, 1), date(2026, 8, 31)),
        ("last_year", date(2025, 1, 1), date(2025, 12, 31)),
    ],
)
def test_period_keys(key, start, end):
    p = resolve_period(key, today=date(2026, 8, 31))
    assert (p.start, p.end) == (start, end)


def test_custom_period_is_clamped_to_data_range():
    p = resolve_period("custom", today=date(2026, 12, 3), start="2026-09-01", end="2026-12-31")
    assert (p.start, p.end) == (date(2026, 9, 1), date(2026, 10, 15))
    assert any("범위로 기간을 잘랐어요" in n for n in p.notes)


def test_unknown_or_broken_period_falls_back_to_recent_3m():
    assert resolve_period("next_decade", today=date(2026, 9, 30)).key == "recent_3m"
    assert (
        resolve_period("custom", today=date(2026, 9, 30), start="오늘", end=None).key == "recent_3m"
    )


def test_metric_answer_uses_resolved_period():
    ans = engine.compute_metric("retention_13", LEGAL, period="recent_3m", today=date(2026, 12, 3))
    assert ans.meta["period"]["start"] == "2026-07-16"
    assert "date '2026-07-16'" in ans.meta["sql"]
    assert "2026-07-01" not in ans.meta["sql"]


def test_period_can_be_changed_without_llm():
    a = engine.compute_metric("retention_13", LEGAL, period="recent_3m", today=date(2026, 12, 3))
    b = engine.compute_metric("retention_13", LEGAL, period="recent_12m", today=date(2026, 12, 3))
    assert b.meta["rows"][0]["base"] > a.meta["rows"][0]["base"]
    assert {o["key"] for o in a.meta["period_options"]} >= {"recent_3m", "recent_6m", "recent_12m"}


# ── D2: 표본 부족 경고 ──


def test_small_sample_warning_for_single_agent():
    ans = engine.compute_metric("retention_13", AGENT, period="recent_3m", today=date(2026, 12, 3))
    base = ans.meta["rows"][0]["base"]
    assert base < 30
    assert ans.meta["small_sample"] is True
    assert "표본 부족" in ans.content
    assert "95% 신뢰구간" in ans.content
    lo, hi = ans.meta["rows"][0]["ci"]
    assert 0 <= lo <= ans.meta["rows"][0]["value"] <= hi <= 100


def test_no_warning_for_company_wide():
    ans = engine.compute_metric("retention_13", LEGAL, period="recent_3m", today=date(2026, 12, 3))
    assert ans.meta["small_sample"] is False
    assert "표본 부족" not in ans.content


def test_wilson_interval_stays_in_range_at_100_percent():
    lo, hi = engine.wilson_interval(100.0, 5)
    assert hi == 100.0
    assert 50 < lo < 60  # 5건 중 5건 = 100%여도 실제로는 약 57%일 수도 있다


# ── D3: 권한 없음 안내 ──


@pytest.mark.parametrize(
    "question, subject",
    [
        ("우리 지점 설계사 유지율 순위 알려줘", None),
        ("A0002 설계사 유지율 알려줘", None),
        ("다른 설계사들 청약철회율은?", None),
        ("김민준 설계사 유지율", "others"),
    ],
)
def test_agent_asking_about_others_gets_permission_notice(question, subject):
    ans = engine.compute_metric(
        "retention_13", AGENT, question=question, subject=subject, today=date(2026, 12, 3)
    )
    assert ans.meta["permission_denied"] is True
    assert "권한 없음" in ans.content
    assert "본인 실적" in ans.content
    assert ans.meta["scope"] == "본인"


def test_agent_asking_own_number_has_no_notice():
    ans = engine.compute_metric(
        "retention_13",
        AGENT,
        question="내 13회차 유지율 알려줘 (A0007)",
        subject="self",
        today=date(2026, 12, 3),
    )
    assert ans.meta["permission_denied"] is False
    assert "권한 없음" not in ans.content


def test_staff_cannot_drill_down_by_agent():
    ans = engine.compute_metric(
        "new_contracts_per_agent",
        STAFF,
        group_by="agent",
        question="설계사별 신계약",
        today=date(2026, 9, 30),
    )
    assert ans.meta["permission_denied"] is True
    assert ans.meta["group_by"] == "none"
    assert "전사 집계" in ans.content


def test_staff_branch_ranking_is_allowed():
    ans = engine.compute_metric(
        "training_completion_rate",
        STAFF,
        group_by="branch",
        question="지점별 이수율 상위 순서로",
        today=date(2026, 9, 30),
    )
    assert ans.meta["permission_denied"] is False


def test_hq_can_drill_down_by_agent():
    ans = engine.compute_metric(
        "new_contracts_per_agent",
        LEGAL,
        group_by="agent",
        subject="ranking",
        today=date(2026, 9, 30),
    )
    assert ans.meta["permission_denied"] is False
    assert ans.meta["group_by"] == "agent"


# ── LLM 장애 시 키워드 대체 ──


def test_keyword_fallback_when_llm_fails(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("quota")

    monkeypatch.setattr(engine, "complete_json", boom)
    ans = engine.answer_metric("지난 분기 지점별 13회차 유지율", LEGAL, today=date(2026, 9, 30))
    assert ans.ok
    assert ans.meta["metric"] == "retention_13"
    assert ans.meta["group_by"] == "branch"
    assert ans.meta["period"]["key"] == "last_quarter"
    assert ans.meta["selection"]["fallback"] == "keyword"


def test_unknown_metric_is_not_ok():
    ans = engine.compute_metric("nps", LEGAL)
    assert not ans.ok
    assert "정의되지 않은 지표" in ans.content


# ── 기간 바꾸기 API: LLM 없이 다시 계산, 권한은 서버가 다시 적용 ──


def test_metrics_compute_endpoint_reapplies_scope():
    from fastapi.testclient import TestClient

    from insure_copilot.agent.orchestrator import UserContext
    from insure_copilot.api.deps import current_user
    from insure_copilot.api.main import app

    app.dependency_overrides[current_user] = lambda: UserContext("u1", "t", dict(AGENT))
    try:
        client = TestClient(app)
        res = client.post(
            "/metrics/compute",
            json={"metric": "retention_13", "group_by": "agent", "period": "recent_12m"},
        )
        assert res.status_code == 200
        meta = res.json()["meta"]
        assert meta["scope"] == "본인"
        assert meta["group_by"] == "none"
        assert meta["period"]["key"] == "recent_12m"
        assert client.post("/metrics/compute", json={"metric": "nps"}).status_code == 400
    finally:
        app.dependency_overrides.clear()
