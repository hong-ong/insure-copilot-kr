"""검색 평가 지표 — Recall@k와 MRR (교재 Ch09 [직접 작성]).

# [직접 작성] 이 파일의 함수 본문은 재홍이 직접 쓴다 (CLAUDE.md 절대 규칙 1, Ch09).
# AI는 빈 틀(함수 이름·입력·출력 설명)과 시험(tests/test_retrieval_metrics.py)만 만든다.
# 실습장: docs/practice/ch09-recall-mrr.html

용어
- retrieved: 검색이 돌려준 조각 키 목록. 0번째가 1등이다. 예: ["앞부분#7", "주계약|제3조", ...]
- gold_groups: 정답 묶음 목록. 묶음 하나는 "이 중 하나만 찾아도 맞음"인 조각 키 집합이다.
  예: [{"앞부분#7", "비급여특약|제3조[3대]-1"}, {"주계약|제19조"}]
  → 첫 묶음은 요약표와 같은 내용의 본문 조문 짝(D-004 요약표 인정 규칙), 둘째 묶음은 조항 하나.
"""

from __future__ import annotations


def recall_at_k(retrieved: list[str], gold_groups: list[set[str]], k: int = 5) -> float:
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""
    # 출력: 상위 k개 안에서 찾은 정답 묶음 수 ÷ 전체 정답 묶음 수 (0.0 ~ 1.0)
    # 정답 묶음이 하나도 없으면 ValueError (채점에서 뺀 문항을 잘못 넣은 것이므로 알려 준다)
    raise NotImplementedError("[직접 작성] 재홍이 채울 자리")


def reciprocal_rank(retrieved: list[str], gold_groups: list[set[str]]) -> float:
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""
    # 출력: 어느 정답 묶음에든 속하는 조각이 처음 나온 등수 r에 대해 1 / r. 끝까지 없으면 0.0
    # 정답 묶음이 하나도 없으면 ValueError
    raise NotImplementedError("[직접 작성] 재홍이 채울 자리")


def mean_reciprocal_rank(ranks: list[float]) -> float:
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""
    # 입력: 문항마다 reciprocal_rank로 구한 값 목록. 출력: 그 평균 (MRR)
    # 목록이 비어 있으면 ValueError
    raise NotImplementedError("[직접 작성] 재홍이 채울 자리")
