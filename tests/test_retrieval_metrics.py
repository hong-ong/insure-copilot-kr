"""Ch09 검색 지표 시험 — AI가 쓴 retrieval_metrics.py를 손 계산과 같은 예제로 검증한다 (2026-12-18 직접 작성 예외)."""

import pytest

from insure_copilot.evaluation import retrieval_metrics as m

A, B, C, D, E, F, G = "A", "B", "C", "D", "E", "F", "G"


def _call(fn, *args, **kwargs):
    """직접 작성 전(NotImplementedError)이면 실패 대신 건너뛴다."""
    try:
        return fn(*args, **kwargs)
    except NotImplementedError:
        pytest.skip("[직접 작성] 대기 — retrieval_metrics.py를 채우면 돌아간다")


# --- Recall@k ---


def test_recall_found_in_top1():
    assert _call(m.recall_at_k, [A, B, C], [{A}]) == 1.0


def test_recall_not_found():
    assert _call(m.recall_at_k, [B, C, D], [{A}]) == 0.0


def test_recall_cut_at_k():
    # 정답 A가 6등이라 상위 5개에는 없다
    assert _call(m.recall_at_k, [B, C, D, E, F, A], [{A}], k=5) == 0.0
    assert _call(m.recall_at_k, [B, C, D, E, F, A], [{A}], k=6) == 1.0


def test_recall_partial_groups():
    # 정답 묶음 2개 중 1개만 찾음 → 0.5
    assert _call(m.recall_at_k, [A, C, D], [{A}, {B}]) == 0.5


def test_recall_group_any_member_counts():
    # 묶음 {A, B}는 둘 중 하나만 찾아도 맞음 (요약표 또는 같은 내용 본문)
    assert _call(m.recall_at_k, [C, B, D], [{A, B}]) == 1.0


def test_recall_group_counted_once():
    # 같은 묶음의 두 키를 다 찾아도 묶음 하나로만 센다 → 1/2
    assert _call(m.recall_at_k, [A, B, C], [{A, B}, {G}]) == 0.5


def test_recall_fewer_results_than_k():
    assert _call(m.recall_at_k, [A], [{A}], k=5) == 1.0


def test_recall_empty_gold_raises():
    with pytest.raises(ValueError):
        _call(m.recall_at_k, [A, B], [])


# --- reciprocal rank / MRR ---


def test_rr_first():
    assert _call(m.reciprocal_rank, [A, B, C], [{A}]) == 1.0


def test_rr_third():
    assert _call(m.reciprocal_rank, [B, C, A], [{A}]) == pytest.approx(1 / 3)


def test_rr_not_found():
    assert _call(m.reciprocal_rank, [B, C, D], [{A}]) == 0.0


def test_rr_first_hit_of_any_group():
    # 두 묶음 중 먼저 나온 쪽(2등의 G)이 기준
    assert _call(m.reciprocal_rank, [B, G, A], [{A}, {G}]) == 0.5


def test_rr_not_cut_at_5():
    # MRR은 등수를 자르지 않는다 (6등이면 1/6)
    assert _call(m.reciprocal_rank, [B, C, D, E, F, A], [{A}]) == pytest.approx(1 / 6)


def test_rr_empty_gold_raises():
    with pytest.raises(ValueError):
        _call(m.reciprocal_rank, [A], [])


def test_mrr_average():
    # 교재 예: 1등, 4등, 못 찾음 → (1 + 0.25 + 0) / 3
    assert _call(m.mean_reciprocal_rank, [1.0, 0.25, 0.0]) == pytest.approx(1.25 / 3)


def test_mrr_empty_raises():
    with pytest.raises(ValueError):
        _call(m.mean_reciprocal_rank, [])
