"""검색 평가 지표 — Recall@k와 MRR (교재 Ch09).

# [AI작성 — 직접 작성 예외] 원래 Ch09 직접 작성 항목이지만, 2026-12-18 재홍 결정으로 AI가 쓰고
# 시험(tests/test_retrieval_metrics.py) 16개로 검증한다. 재홍의 학습 목표는 코드가 아니라
# 지표의 정의와 현업 활용(해석·개선 판단)이다 → docs/practice/ch09-recall-mrr.html

용어
- retrieved: 검색이 돌려준 조각 키 목록. 0번째가 1등이다. 예: ["앞부분#7", "주계약|제3조", ...]
- gold_groups: 정답 묶음 목록. 묶음 하나는 "이 중 하나만 찾아도 맞음"인 조각 키 집합이다.
  예: [{"앞부분#7", "비급여특약|제3조[3대]-1"}, {"주계약|제19조"}]
  → 첫 묶음은 요약표와 같은 내용의 본문 조문 짝(D-004 요약표 인정 규칙), 둘째 묶음은 조항 하나.
"""

from __future__ import annotations


def recall_at_k(retrieved: list[str], gold_groups: list[set[str]], k: int = 5) -> float:
    """상위 k개 안에서 찾은 정답 묶음의 비율을 구해, 검색이 답에 필요한 근거를 빠뜨리는지 잰다."""
    if not gold_groups:
        raise ValueError("정답 묶음이 없는 문항은 Recall 채점 대상이 아니에요 (D-004 채점 규칙)")
    top = set(retrieved[:k])
    found = sum(1 for group in gold_groups if group & top)  # 묶음마다 한 번만 센다
    return found / len(gold_groups)


def reciprocal_rank(retrieved: list[str], gold_groups: list[set[str]]) -> float:
    """정답 근거가 처음 나온 등수의 역수를 구해, 근거를 얼마나 앞에 올려 주는지 잰다."""
    if not gold_groups:
        raise ValueError("정답 묶음이 없는 문항은 MRR 채점 대상이 아니에요 (D-004 채점 규칙)")
    gold = set().union(*gold_groups)
    for rank, key in enumerate(retrieved, start=1):  # 등수는 1부터 (k로 자르지 않는다)
        if key in gold:
            return 1.0 / rank
    return 0.0


def mean_reciprocal_rank(ranks: list[float]) -> float:
    """문항별 역순위를 평균 내어, 골든셋 전체의 검색 순위 품질을 숫자 하나로 요약한다."""
    if not ranks:
        raise ValueError("역순위 목록이 비어 있어요")
    return sum(ranks) / len(ranks)
