"""테스트 공용 도구: 가짜 검색 근거(Hit)와 메모리 안에서 도는 가짜 Supabase 클라이언트."""

from __future__ import annotations

import itertools

import pytest

from insure_copilot.retrieval.search import Hit


def make_hit(
    i: int,
    text: str = "t",
    *,
    status: str = "active",
    version: str | None = "2026.04 판",
    effective_from: str | None = "2026-04-01",
    effective_to: str | None = None,
) -> Hit:
    """번호와 본문만 주면 나머지 필드를 채운 검색 근거를 만든다."""
    return Hit(
        id=f"c{i}",
        document_id=f"d{i}",
        chunk_key=f"k{i}",
        heading=f"제{i}조",
        part="본문",
        page=1,
        text=text,
        title="실손의료비 특약",
        doc_type="terms",
        version_label=version,
        version_group_id="g",
        effective_from=effective_from,
        effective_to=effective_to,
        doc_status=status,
        similarity=0.9,
    )


@pytest.fixture
def hit():
    """테스트 안에서 make_hit을 쓰게 해 준다."""
    return make_hit


class _Query:
    """supabase-py 쿼리 체인을 흉내 낸다 (eq·neq·in_·order·limit·single + select/insert/update/delete)."""

    def __init__(self, db: FakeDB, table: str):
        self.db, self.table = db, table
        self.op, self.payload, self.filters = "select", None, []
        self._single, self._limit = False, None

    def select(self, *_a, **_k):
        return self

    def insert(self, payload):
        self.op, self.payload = "insert", payload
        return self

    def update(self, payload):
        self.op, self.payload = "update", payload
        return self

    def delete(self):
        self.op = "delete"
        return self

    def eq(self, k, v):
        if "->>" in k:  # jsonb 경로 (예: meta->>quota_exempt): Postgres처럼 값을 문자열로 비교
            col, key = k.split("->>")

            def match(r):
                val = (r.get(col) or {}).get(key)
                return val is not None and str(val).lower() == str(v).lower()

            self.filters.append(match)
        else:
            self.filters.append(lambda r: r.get(k) == v)
        return self

    def gte(self, k, v):
        self.filters.append(lambda r: r.get(k) is not None and r.get(k) >= v)
        return self

    def lt(self, k, v):
        self.filters.append(lambda r: r.get(k) is not None and r.get(k) < v)
        return self

    def neq(self, k, v):
        self.filters.append(lambda r: r.get(k) != v)
        return self

    def in_(self, k, vs):
        self.filters.append(lambda r: r.get(k) in vs)
        return self

    def like(self, k, pattern):
        import fnmatch

        glob = pattern.replace("%", "*").replace("_", "?")
        self.filters.append(lambda r: fnmatch.fnmatchcase(str(r.get(k) or ""), glob))
        return self

    def order(self, *_a, **_k):
        return self

    def limit(self, n):
        self._limit = n
        return self

    def single(self):
        self._single = True
        return self

    def execute(self):
        rows = self.db.tables.setdefault(self.table, [])
        match = [r for r in rows if all(f(r) for f in self.filters)]
        if self.op == "insert":
            items = self.payload if isinstance(self.payload, list) else [self.payload]
            out = []
            for it in items:
                row = {"id": f"{self.table}-{next(self.db.ids)}", **it}
                rows.append(row)
                out.append(row)
            data = out
        elif self.op == "update":
            for r in match:
                r.update(self.payload)
            data = match
        elif self.op == "delete":
            for r in match:
                rows.remove(r)
            data = match
        else:
            data = match[: self._limit] if self._limit else match
        if self._single:
            data = data[0] if data else None
        return type("Res", (), {"data": data, "count": len(match)})()


class FakeDB:
    """테이블을 파이썬 리스트로 들고 있는 가짜 Supabase 서비스 클라이언트."""

    def __init__(self):
        self.tables: dict[str, list[dict]] = {}
        self.ids = itertools.count(1)

    def table(self, name: str) -> _Query:
        return _Query(self, name)


@pytest.fixture
def fake_db(monkeypatch):
    """db.service()가 가짜 클라이언트를 돌려주게 바꾼다."""
    from insure_copilot.store import db

    fake = FakeDB()
    monkeypatch.setattr(db, "service", lambda: fake)
    return fake
