"""실험 ② 시험 — 상위 k를 같은 상품·같은 조항의 다른 판이 중복으로 채우지 않게 한다."""

from insure_copilot.retrieval import search as S


def _hit(i, group, key, label):
    return S.Hit(
        id=str(i),
        document_id=f"d{label}",
        chunk_key=key,
        heading="",
        part="",
        page=None,
        text="",
        title=group,
        doc_type="terms",
        version_label=label,
        version_group_id=group,
        effective_from=None,
        effective_to=None,
        doc_status="expired",
        similarity=1.0 - i / 100,
    )


def test_keeps_first_edition_per_clause():
    hits = [
        _hit(1, "2107", "제3조-1", "2026.01"),
        _hit(2, "2107", "제3조-1", "2025.09"),
        _hit(3, "Ⅴ", "제3조-1", "2026.06"),  # 다른 상품의 같은 조 번호는 남긴다
        _hit(4, "2107", "제4조", "2025.09"),
        _hit(5, "2107", "제3조-1", "2025.06"),
    ]
    out = S.dedupe_clauses(hits)
    assert [h.id for h in out] == ["1", "3", "4"]


def test_search_off_by_default_fetches_k(monkeypatch):
    calls = {}

    class _C:
        def rpc(self, name, params):
            calls.update(params)
            return self

        def execute(self):
            return type("R", (), {"data": []})()

    monkeypatch.setattr(S, "embed_query", lambda q: [0.0])
    import dataclasses

    monkeypatch.setattr(S, "settings", dataclasses.replace(S.settings, dedupe_clauses=False))
    S.search(_C(), "q", k=5)
    # 회의록 제외(2026-12-18)로 더 받아 온 뒤 거르고 k개로 자른다. 회의록이 없으면 결과는 예전과 같다
    assert calls["match_count"] == 5 * S.EXCLUDE_OVERFETCH
    monkeypatch.setattr(S, "settings", dataclasses.replace(S.settings, dedupe_clauses=True))
    S.search(_C(), "q", k=5)
    assert calls["match_count"] == 5 * S.DEDUPE_OVERFETCH * S.EXCLUDE_OVERFETCH
