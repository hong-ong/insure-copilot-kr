"""0번 데이터 파이프라인(scripts/lake_*.py)의 핵심 약속 세 가지를 고정한다.

1) 중복: 내용이 같은 파일은 한 번만, 판만 다른 같은 조항 글은 같은 해시(=벡터 하나)
2) 재개: 다시 실행하면 이미 처리한 파일은 건너뛴다
3) 무료 한도: 결제 미연결 확인 없이는 실행 거부, 하루 몫(데모용 30% 남김)·429·청구액 $0 상한에서 멈춤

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

from datetime import UTC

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
def lake_db(monkeypatch, tmp_path):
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
    approval = tmp_path / "approval.json"  # 임베딩 테스트는 '전체 승인' 상태에서 돈다
    approval.write_text(
        '{"rules_approved_on": "2026-12-09", "approved_by": "test", "scope": "full"}',
        encoding="utf-8",
    )
    monkeypatch.setattr(lake_batch, "APPROVAL", approval)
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


def _embed_args(**kw):
    """무료 한도 운영 인자 기본값 (테스트는 시간대 제한을 끈다)."""
    base = dict(
        pilot=False,
        max_usd=0.0,
        free_tier_confirmed="2026-12-08",
        rpd=1000,
        rpm=6000,
        tpm=10_000_000,
        window="01-07",
        any_time=True,
    )
    base.update(kw)
    return SimpleNamespace(**base)


def _fake_ok(calls):
    def fake(texts):
        calls.append(len(texts))
        return [[0.0] * 768 for _ in texts], 10

    return fake


def test_refuses_to_run_without_free_tier_confirmation(lake_db, monkeypatch):
    """결제 계정 미연결을 확인한 날짜가 없으면 API를 한 번도 부르지 않는다."""
    with lake_db() as con:
        _seed_chunks(con, 5)
    calls: list[int] = []
    monkeypatch.setattr(lake_batch, "_embed_once", _fake_ok(calls))
    assert lake_batch.cmd_embed(_embed_args(free_tier_confirmed="")) == 0
    assert lake_batch.cmd_embed(_embed_args(rpd=0)) == 0
    assert calls == []


def test_billed_cost_above_zero_stops_immediately(lake_db, monkeypatch):
    """장부에 실제 청구액이 한 건이라도 있으면(상한 $0) API를 부르지 않는다."""
    with lake_db() as con:
        _seed_chunks(con, 5)
        con.execute("insert into lake.embed_log (n_texts, tokens, usd) values (1, 1, 0.01)")
    calls: list[int] = []
    monkeypatch.setattr(lake_batch, "_embed_once", _fake_ok(calls))
    assert lake_batch.cmd_embed(_embed_args()) == 0
    assert calls == []


def test_daily_budget_leaves_demo_share(lake_db, monkeypatch):
    """하루 한도 1,000개면 배치는 700개까지만 쓰고(30% 데모용), 그 몫에 닿으면 멈춘다. 한도는 글 수로 센다."""
    assert lake_batch.batch_budget(1000) == 700
    assert lake_batch.batch_budget(500) == 300  # 30%=150 < 최소 200 → 200을 남김
    assert lake_batch.batch_budget(150) == 0
    with lake_db() as con:
        _seed_chunks(con, 30)
    calls: list[int] = []
    monkeypatch.setattr(lake_batch, "_embed_once", _fake_ok(calls))
    monkeypatch.setattr(lake_batch, "batch_size_for", lambda tpm, avg, cap=100: 5)
    lake_batch.cmd_embed(_embed_args(rpd=212))  # 배치 몫 = 212 - 200 = 12개
    assert calls == [5, 5, 2]  # 마지막 묶음은 남은 몫만큼 줄인다


def test_429_stops_for_the_day_without_retry(lake_db, monkeypatch):
    """429가 나면 재시도하지 않고 멈추며, 같은 날 다시 실행해도 API를 부르지 않는다."""
    with lake_db() as con:
        _seed_chunks(con, 30)
    calls: list[int] = []

    def fake(texts):
        calls.append(len(texts))
        if len(calls) == 2:
            raise RuntimeError("429 RESOURCE_EXHAUSTED: quota exceeded")
        return [[0.0] * 768 for _ in texts], 10

    monkeypatch.setattr(lake_batch, "_embed_once", fake)
    monkeypatch.setattr(lake_batch, "batch_size_for", lambda tpm, avg, cap=100: 5)
    lake_batch.cmd_embed(_embed_args())
    assert len(calls) == 2  # 성공 1번 + 429 1번, 재시도 없음
    lake_batch.cmd_embed(_embed_args())  # 같은 한도 하루에 다시 실행
    assert len(calls) == 2
    with lake_db() as con:
        assert con.execute("select count(*) from lake.vectors").fetchone()[0] == 5
        assert con.execute("select count(*) from lake.embed_log where http429").fetchone()[0] == 1


def test_quota_day_and_window_in_korean_time():
    """한도 하루는 태평양 자정(KST 오후 5시, 겨울 기준)에 바뀌고, 실행 시간대는 KST 새벽 1~7시다."""
    from datetime import datetime

    kst = lake_batch.KST
    before = datetime(2026, 12, 8, 16, 59, tzinfo=kst).astimezone(UTC)
    after = datetime(2026, 12, 8, 17, 0, tzinfo=kst).astimezone(UTC)
    assert lake_batch.quota_day_start(before) != lake_batch.quota_day_start(after)
    assert lake_batch.quota_day_start(after) == after
    assert lake_batch.in_window(datetime(2026, 12, 9, 1, 30, tzinfo=kst), "01-07")
    assert not lake_batch.in_window(datetime(2026, 12, 9, 7, 0, tzinfo=kst), "01-07")
    assert not lake_batch.in_window(datetime(2026, 12, 9, 23, 0, tzinfo=kst), "01-07")


def test_batch_size_fits_tokens_per_minute():
    """분당 토큰 한도의 75% 안에 들어가게 한 번에 보낼 조각 수를 줄인다 (2026-12-09 429 뒤 90% → 75%)."""
    assert lake_batch.batch_size_for(30_000, 400) == 56
    assert lake_batch.batch_size_for(10_000_000, 400) == 100
    assert lake_batch.batch_size_for(100, 400) == 1


def test_refuses_without_rules_approval_and_respects_scope(lake_db, monkeypatch, tmp_path):
    """규칙 승인 기록이 없으면 거부하고, 파일럿만 승인됐으면 전체 실행(예약 작업)은 거부한다."""
    with lake_db() as con:
        _seed_chunks(con, 5)
        con.execute("update lake.files set pilot = true")
    calls: list[int] = []
    monkeypatch.setattr(lake_batch, "_embed_once", _fake_ok(calls))
    monkeypatch.setattr(lake_batch, "APPROVAL", tmp_path / "none.json")
    assert lake_batch.cmd_embed(_embed_args()) == 0
    pilot_only = tmp_path / "pilot.json"
    pilot_only.write_text('{"rules_approved_on": "2026-12-09", "scope": "pilot"}', encoding="utf-8")
    monkeypatch.setattr(lake_batch, "APPROVAL", pilot_only)
    assert lake_batch.cmd_embed(_embed_args()) == 0  # 전체 실행 거부
    assert calls == []
    assert lake_batch.cmd_embed(_embed_args(pilot=True)) == 5  # 파일럿은 허용


def test_wait_token_window_waits_until_last_minute_fits():
    """지난 60초 토큰 합 + 이번 묶음이 예산을 넘으면 가장 오래된 요청이 창을 벗어날 때까지 기다린다 (2026-12-10 429)."""
    clock = [100.0]
    slept = []

    def sleep(s):
        slept.append(s)
        clock[0] += s

    recent = [(50.0, 21_000)]
    lake_batch.wait_token_window(recent, 20_000, 22_500, lambda: clock[0], sleep)
    assert slept == [pytest.approx(12.0)] and recent == []
    recent = [(clock[0], 1_000)]
    lake_batch.wait_token_window(recent, 20_000, 22_500, lambda: clock[0], sleep)
    assert len(slept) == 1  # 합이 예산 안이면 바로 보낸다


def test_classify_429_tells_minute_from_day():
    """분당 한도 429는 기다릴 시간과 함께 minute, 하루 한도는 day, 단서가 없으면 unknown으로 본다."""
    minute = (
        'litellm.RateLimitError: 429 RESOURCE_EXHAUSTED "quotaId": '
        '"EmbedContentTokensPerMinutePerProjectPerModel-FreeTier" ... "retryDelay": "52s"'
    )
    assert lake_batch.classify_429(minute) == ("minute", 52.0)
    day = '429 "quotaId": "EmbedContentRequestsPerDayPerProjectPerModel-FreeTier" retry in 3600s'
    assert lake_batch.classify_429(day) == ("day", 3600.0)
    assert lake_batch.classify_429("429 Too Many Requests") == ("unknown", 0.0)
    # 분당인데 대기 시간이 안 적혀 있으면 1분을 기다린다
    assert lake_batch.classify_429('"quotaId": "x-PerMinute-y"') == ("minute", 60.0)
