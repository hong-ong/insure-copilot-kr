"""실험 ④ 시험 — 한국어 바이그램 BM25 키워드 검색."""

from insure_copilot.retrieval.keyword import Bm25Index, tokenize


def test_tokenize_bigrams_ignore_particles():
    # 조사가 붙어도 '도수'·'수치'·'치료' 조각은 같다
    assert {"도수", "수치", "치료"} <= set(tokenize("도수치료는"))
    assert {"도수", "수치", "치료"} <= set(tokenize("도수치료"))
    assert "2107" in tokenize("실손(2107) MRI")
    assert "mri" in tokenize("실손(2107) MRI")


def test_rare_exact_term_ranks_first():
    idx = Bm25Index.build(
        [
            ("a", "보험금 지급 사유 보험금 지급"),
            ("b", "도수치료 체외충격파치료 증식치료 비급여 보험금"),
            ("c", "청약의 철회 보험금"),
        ]
    )
    top = idx.search("도수치료는 몇 번까지 보장돼?", k=3)
    assert top[0][0] == "b"
    assert all(s > 0 for _, s in top)


def test_allowed_limits_candidates_and_empty_query():
    idx = Bm25Index.build([("a", "도수치료"), ("b", "도수치료 도수치료")])
    assert [i for i, _ in idx.search("도수치료", k=5, allowed={"a"})] == ["a"]
    assert idx.search("?!", k=5) == []
    assert Bm25Index.build([]).search("도수", k=5) == []
