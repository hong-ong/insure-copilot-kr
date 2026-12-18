"""회의록 제외 시험 — 회의록(meeting) 청크는 검색 결과(답변 출처·참고)에 들어가지 않고, 나머지 순위와 개수는 그대로인지 고정한다."""

import dataclasses

from insure_copilot.retrieval import search as S


def _row(i: int, doc_type: str) -> dict:
    return {
        "id": f"c{i}",
        "document_id": f"d{i}",
        "chunk_key": f"제{i}조",
        "heading": f"제{i}조",
        "part": "",
        "page": 1,
        "text": "본문",
        "title": f"문서{i}",
        "doc_type": doc_type,
        "version_label": None,
        "version_group_id": f"g{i}",
        "effective_from": None,
        "effective_to": None,
        "doc_status": "active",
        "similarity": 1 - i / 100,
    }


class _Client:
    def __init__(self, rows):
        self.rows, self.params = rows, None

    def rpc(self, name, params):
        self.params = params
        return self

    def execute(self):
        return type("R", (), {"data": self.rows[: self.params["match_count"]]})()


def test_meeting_chunks_are_dropped_and_k_is_kept(monkeypatch):
    monkeypatch.setattr(S, "embed_query", lambda q: [0.0])
    monkeypatch.setattr(S, "settings", dataclasses.replace(S.settings, dedupe_clauses=False))
    rows = [_row(0, "meeting"), _row(1, "terms"), _row(2, "meeting"), _row(3, "internal")]
    rows += [_row(i, "terms") for i in range(4, 10)]
    hits = S.search(_Client(rows), "q", k=3)
    assert [h.id for h in hits] == ["c1", "c3", "c4"]
    assert all(h.doc_type != "meeting" for h in hits)


def test_without_meetings_order_is_unchanged(monkeypatch):
    monkeypatch.setattr(S, "embed_query", lambda q: [0.0])
    monkeypatch.setattr(S, "settings", dataclasses.replace(S.settings, dedupe_clauses=False))
    rows = [_row(i, "terms") for i in range(10)]
    hits = S.search(_Client(rows), "q", k=4)
    assert [h.id for h in hits] == ["c0", "c1", "c2", "c3"]
