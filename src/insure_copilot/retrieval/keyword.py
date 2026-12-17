"""키워드 검색(BM25) — 실험 ④ 하이브리드 검색에서 벡터 검색 결과와 RRF로 합친다.

한국어는 조사가 붙어 띄어쓰기 단위로는 단어가 잘 안 맞는다("도수치료는" ≠ "도수치료").
그래서 형태소 분석기 없이 글자 2개씩 자른 조각(바이그램)을 단어로 쓴다. 숫자·영문은 통째로 쓴다.
BM25 = 질문의 단어가 문서에 자주 나올수록, 그리고 그 단어가 전체 문서에서 드물수록 점수를 높게 주는 키워드 점수.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field

_HANGUL_RUN = re.compile(r"[가-힣]+")
_ASCII_WORD = re.compile(r"[0-9]+(?:\.[0-9]+)?|[A-Za-z]+")


def tokenize(text: str) -> list[str]:
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""
    tokens: list[str] = []
    for run in _HANGUL_RUN.findall(text):
        if len(run) == 1:
            tokens.append(run)
        else:
            tokens += [run[i : i + 2] for i in range(len(run) - 1)]
    tokens += [w.lower() for w in _ASCII_WORD.findall(text)]
    return tokens


@dataclass
class Bm25Index:
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""

    k1: float = 1.2
    b: float = 0.75
    ids: list[str] = field(default_factory=list)
    tfs: list[Counter] = field(default_factory=list)
    lengths: list[int] = field(default_factory=list)
    df: Counter = field(default_factory=Counter)

    @classmethod
    def build(cls, docs: list[tuple[str, str]]) -> Bm25Index:
        """TODO(재홍): 무엇을 왜 하는가 한 문장"""
        idx = cls()
        for doc_id, text in docs:
            tf = Counter(tokenize(text))
            idx.ids.append(doc_id)
            idx.tfs.append(tf)
            idx.lengths.append(sum(tf.values()))
            idx.df.update(tf.keys())
        return idx

    def search(
        self, query: str, k: int, allowed: set[str] | None = None
    ) -> list[tuple[str, float]]:
        """TODO(재홍): 무엇을 왜 하는가 한 문장"""
        n = len(self.ids)
        if n == 0:
            return []
        avg = sum(self.lengths) / n
        terms = set(tokenize(query))
        idf = {
            t: math.log(1 + (n - self.df[t] + 0.5) / (self.df[t] + 0.5))
            for t in terms
            if self.df[t]
        }
        scored = []
        for i, tf in enumerate(self.tfs):
            if allowed is not None and self.ids[i] not in allowed:
                continue
            s = 0.0
            for t, w in idf.items():
                f = tf.get(t)
                if f:
                    s += (
                        w
                        * f
                        * (self.k1 + 1)
                        / (f + self.k1 * (1 - self.b + self.b * self.lengths[i] / avg))
                    )
            if s > 0:
                scored.append((self.ids[i], s))
        scored.sort(key=lambda x: -x[1])
        return scored[:k]
