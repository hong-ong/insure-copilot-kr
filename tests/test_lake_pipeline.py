"""0번 데이터 파이프라인(scripts/lake_*.py)의 핵심 약속 세 가지를 고정한다.

1) 중복: 내용이 같은 파일은 한 번만, 판만 다른 같은 조항 글은 같은 해시(=벡터 하나)
2) 재개: 다시 실행하면 이미 처리한 파일은 건너뛴다
3) 비용 상한: 장부 합계가 상한에 닿으면 API를 더 부르지 않는다

2)·3)은 로컬 Postgres(+pgvector)가 있어야 돌아서, 연결이 안 되면 건너뛴다.
테스트는 운영 DB(lake)가 아니라 별도 DB(lake_test)를 쓴다.
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import lake_batch  # noqa: E402
import lake_survey  # noqa: E402

TEST_DSN = "host=localhost port=54329 user=postgres dbname=lake_test"


# ---------- 1) 중복 ----------


def test_same_content_files_keep_earliest_as_original():
    """해시가 같은 파일들 중 판매 시작이 가장 이른 파일이 원본이 되고, 나머지는 그 파일을 가리킨다."""
    rows = [
        {"file": "b_2025.pdf", "sha256": "H1"},
        {"file": "a_2024.pdf", "sha256": "H1"},
        {"file": "c_2025.pdf", "sha256": "H2"},
    ]
    sale_from = {"a_2024.pdf": "2024-07-01", "b_2025.pdf": "2025-01-01", "c_2025.pdf": "2025-01-01"}
    first = lake_survey.first_file_by_hash(rows, sale_from)
    assert first == {"H1": "a_2024.pdf", "H2": "c_2025.pdf"}


def _chunk(text: str, section: str | None = "주계약"):
    return SimpleNamespace(section=section, chapter="제2관", heading="제3조(보장내용)", text=text)


def test_same_clause_in_other_edition_shares_embedding_text():
    """판(시행일)만 다르고 글이 같은 조항은 임베딩 글이 같다 → 해시가 같아 벡터를 한 번만 만든다."""
    a = lake_batch.lake_embedding_text("교보실손Ⅲ", _chunk("도수치료는 연 10회 한도"))
    b = lake_batch.lake_embedding_text("교보실손Ⅲ", _chunk("도수치료는 연 10회 한도"))
    assert a == b
    assert "판" not in a.split("\n")[0]  # 머리말에 판 표시가 없어야 공유된다


def test_different_product_or_text_gets_different_hash():
    """상품이 다르거나 글이 한 글자라도 다르면 다른 벡터를 만든다(다른 상품 조항이 섞이지 않게)."""

    def h(product, text):
        return hashlib.sha1(
            lake_batch.lake_embedding_text(product, _chunk(text)).encode()
        ).hexdigest()

    base = h("교보실손Ⅲ", "도수치료는 연 10회 한도")
    assert base != h("교보암보험", "도수치료는 연 10회 한도")
    assert base != h("교보실손Ⅲ", "도수치료는 연 8회 한도")


# ---------- 2)·3) 로컬 DB가 필요한 테스트 ----------


@pytest.fixture
def lake_db(monkeypatch):
    """테스트 전용 DB(lake_test)를 비우고 스키마를 만든다. 로컬 Postgres가 없으면 건너뛴다."""
    psycopg = pytest.importorskip("psycopg")
    try:
        admin = psycopg.connect(
            TEST_DSN.replace("lake_test", "postgres"), autocommit=True, connect_timeout=2
        )
    except Exception:
        pytest.skip("로컬 Postgres(포트 54329)가 없음")
    with admin:
        if not admin.execute("select 1 from pg_database where datname='lake_test'").fetchone():
            admin.execute("create database lake_test")
    monkeypatch.setattr(lake_batch, "DSN", TEST_DSN)
    with lake_batch.connect() as con:
        con.execute("drop schema if exists lake cascade")
        con.execute(lake_batch.SCHEMA)
    yield lake_batch.connect


def _add_file(con, name: str, status: str, pilot: bool = False):
    con.execute(
        "insert into lake.files (file, product, pages, status, pilot) values (%s, '테스트상품', 1, %s, %s)",
        (name, status, pilot),
    )


def test_rerun_skips_files_already_processed(lake_db, monkeypatch):
    """대기 파일만 파싱하고, 같은 명령을 다시 돌리면 아무 파일도 다시 파싱하지 않는다."""
    with lake_db() as con:
        _add_file(con, "pending.pdf", "pending")
        _add_file(con, "done.pdf", "parsed")
        _add_file(con, "dup.pdf", "duplicate")

    calls: list[str] = []

    def fake_parse(file, product):
        calls.append(file)
        text = "제1조 본문"
        etext = lake_batch.lake_embedding_text(product, _chunk(text))
        return {
            "file": file,
            "status": "parsed",
            "score": 0.99,
            "chunks": [
                {
                    "seq": 0,
                    "chunk_key": "k0",
                    "section": "주계약",
                    "chapter": None,
                    "article_no": "1",
                    "article_title": None,
                    "paragraph_no": None,
                    "heading": "제1조",
                    "page": 1,
                    "text": text,
                    "etext": etext,
                    "text_hash": hashlib.sha1(etext.encode()).hexdigest(),
                }
            ],
        }

    monkeypatch.setattr(lake_batch, "parse_file", fake_parse)
    args = SimpleNamespace(pilot=False, workers=1)
    lake_batch.cmd_parse(args)
    assert calls == ["pending.pdf"]

    lake_batch.cmd_parse(args)  # 두 번째 실행
    assert calls == ["pending.pdf"]
    with lake_db() as con:
        assert (
            con.execute("select status from lake.files where file='pending.pdf'").fetchone()[0]
            == "parsed"
        )


def test_failed_parse_is_recorded_and_run_continues(lake_db, monkeypatch):
    """한 파일이 실패해도 사유를 남기고 다음 파일을 계속 처리한다."""
    with lake_db() as con:
        _add_file(con, "bad.pdf", "pending")
        _add_file(con, "good.pdf", "pending")

    def fake_parse(file, product):
        if file == "bad.pdf":
            raise ValueError("깨진 PDF")
        return {"file": file, "status": "parsed", "score": 0.99, "chunks": []}

    monkeypatch.setattr(lake_batch, "parse_file", fake_parse)
    lake_batch.cmd_parse(SimpleNamespace(pilot=False, workers=1))
    with lake_db() as con:
        rows = dict(con.execute("select file, status from lake.files").fetchall())
        err = con.execute("select error from lake.files where file='bad.pdf'").fetchone()[0]
    assert rows == {"bad.pdf": "failed", "good.pdf": "parsed"}
    assert "깨진 PDF" in err


def _seed_chunks(con, n: int):
    """파싱 완료 파일 하나에 서로 다른 조각 n개를 넣는다 (임베딩 대기 상태)."""
    con.execute(
        "insert into lake.files (file, product, pages, status, hangul_score) values ('f.pdf','테스트상품',1,'parsed',0.99)"
    )
    for i in range(n):
        con.execute(
            "insert into lake.chunks (file, seq, heading, text, text_hash) values ('f.pdf', %s, '제1조', %s, %s)",
            (i, f"본문 {i}", f"h{i:04d}"),
        )


def test_cost_cap_already_reached_makes_no_api_call(lake_db, monkeypatch):
    """장부 합계가 이미 상한 이상이면 임베딩 API를 한 번도 부르지 않는다."""
    with lake_db() as con:
        _seed_chunks(con, 5)
        con.execute("insert into lake.embed_log (n_texts, tokens, usd) values (1, 1, 1.0)")

    def boom(texts):
        raise AssertionError("상한을 넘었는데 API를 불렀다")

    monkeypatch.setattr(lake_batch, "_embed_batch", boom)
    assert lake_batch.cmd_embed(SimpleNamespace(pilot=False, max_usd=0.5)) == 0


def test_cost_cap_stops_between_batches(lake_db, monkeypatch):
    """호출마다 비용을 장부에 적고, 합계가 상한에 닿으면 다음 호출 전에 멈춘다."""
    with lake_db() as con:
        _seed_chunks(con, 350)  # 100개씩 4번 호출할 분량

    calls: list[int] = []

    def fake_embed(texts):
        calls.append(len(texts))
        return [[0.0] * 768 for _ in texts], 4_000_000  # 호출 1번 = 400만 토큰 = $0.60

    monkeypatch.setattr(lake_batch, "_embed_batch", fake_embed)
    lake_batch.cmd_embed(SimpleNamespace(pilot=False, max_usd=1.0))
    assert calls == [100, 100]  # $0.60 → $1.20에서 멈춤, 3번째 호출 없음
    with lake_db() as con:
        assert con.execute("select count(*) from lake.vectors").fetchone()[0] == 200
