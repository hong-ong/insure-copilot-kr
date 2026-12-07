# 0번 2·3단계 — E 드라이브 교보 약관 전체를 파싱 → 조항 청킹 → 임베딩 → 로컬 벡터DB에 적재하는 배치.
#
# 저장 위치: E 드라이브의 로컬 Postgres + pgvector (포트 54329, DB "lake", 스키마 "lake").
#   서비스(Supabase)와 섞지 않는다. 서비스 데모 DB는 이 스크립트가 건드리지 않는다.
#
# 설계 원칙
#   1) 끊겨도 이어서: 파일마다 상태(lake.files.status)를 남긴다. 다시 실행하면 끝난 파일은 건너뛴다.
#   2) 중복은 한 번만: 내용이 같은 파일(sha256 동일)은 파싱하지 않고, 글이 같은 조항(임베딩 글 해시 동일)은
#      한 번만 임베딩한다. 판이 바뀌어도 대부분 조항은 그대로라서 비용이 크게 준다.
#   3) 실패는 사유와 함께: 실패한 파일은 status='failed', error에 사유를 남기고 다음 파일로 넘어간다.
#   4) 스캔본(글자가 없는 PDF)은 OCR 비용이 따로 들어서 status='needs_ocr'로 분류만 하고 나중에 처리한다.
#
# 실행 (8.3 짧은 경로에서):
#   .venv\Scripts\python.exe scripts\lake_batch.py init                    # 스키마 만들고 매니페스트 등록
#   .venv\Scripts\python.exe scripts\lake_batch.py parse  [--pilot]        # 파싱·청킹 (API 호출 없음)
#   .venv\Scripts\python.exe scripts\lake_batch.py embed  [--pilot] [--max-usd 5]   # 임베딩 (유료 API)
#   .venv\Scripts\python.exe scripts\lake_batch.py run    [--max-usd 50]   # parse + embed를 계속 반복
#   .venv\Scripts\python.exe scripts\lake_batch.py status                  # 진행률·비용·실패 요약
#
# --pilot: data/manifest.csv의 9개 판만 대상으로 한다.

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

KYOBO = Path(r"E:\insure-copilot-data\kyobo")
LAKE = Path(r"E:\insure-copilot-data\lake")
DSN = os.getenv("LAKE_DSN", "host=localhost port=54329 user=postgres dbname=lake")
PAGE_BREAK = "\f"
EMBED_BATCH = 100  # 한 번의 API 호출에 넣는 조각 수 (Gemini batchEmbedContents 한도 100)
PRICE_PER_M_TOKENS = 0.15  # gemini-embedding-001 입력 100만 토큰당 달러 (2026-12 공식 가격)
CHARS_PER_TOKEN = 1.0  # 토큰 수를 모를 때 쓰는 근사값 — scripts/lake_survey.py 측정으로 갱신

SCHEMA = """
create extension if not exists vector;
create schema if not exists lake;

-- 파일 하나 = 약관 한 판. 매니페스트 + 처리 상태.
create table if not exists lake.files (
  file text primary key,
  product_id int, product_code text, product text, category text,
  period_id int, sale_from date, sale_to date,
  bytes bigint, pages int, sha256 text, duplicate_of text,
  scanned_like boolean, pilot boolean default false,
  status text not null default 'pending',  -- pending · parsed · embedded · duplicate · needs_ocr · failed
  hangul_score real, chunks int, error text, updated_at timestamptz default now()
);
create index if not exists files_status_idx on lake.files (status);

-- 조항 조각. 판마다 따로 저장(인용·신구대비용). 벡터는 글이 같으면 공유한다(text_hash).
create table if not exists lake.chunks (
  file text references lake.files(file) on delete cascade,
  seq int, chunk_key text, section text, chapter text, article_no text, article_title text,
  paragraph_no text, heading text, page int, text text, text_hash text,
  primary key (file, seq)
);
create index if not exists chunks_hash_idx on lake.chunks (text_hash);

-- 임베딩 글(머리말+본문) 해시 → 벡터. 같은 글은 한 번만 임베딩한다.
create table if not exists lake.vectors (
  text_hash text primary key,
  tokens int,
  embedding vector(768),
  created_at timestamptz default now()
);

-- 임베딩 API 호출 장부 (비용 상한 확인용)
create table if not exists lake.embed_log (
  id bigserial primary key, at timestamptz default now(),
  n_texts int, tokens int, usd numeric(12,6), error text
);
"""


def connect():
    """로컬 벡터DB에 연결한다. 서비스 Supabase가 아니라 E 드라이브의 Postgres다."""
    import psycopg

    return psycopg.connect(DSN, autocommit=True)


def lake_embedding_text(product: str, chunk) -> str:
    """임베딩할 글을 만든다. 상품명은 넣고 판(시행일)은 뺀다 — 판이 바뀌어도 조항 글이 같으면 벡터를 재사용하려고.

    판 구분은 벡터가 아니라 lake.files.sale_from 메타데이터로 거른다(시점 필터).
    서비스의 clauses.embedding_text와 머리말 모양은 같고, 판 표시만 없다.
    """
    head = f"[{product}]"
    if chunk.section and chunk.section not in chunk.heading:
        head += f" [{chunk.section}]"
    if chunk.chapter:
        head += f" [{chunk.chapter}]"
    return f"{head} {chunk.heading}\n{chunk.text}"


def parse_file(file: str, product: str) -> dict:
    """PDF 한 판을 서비스와 같은 파서·마스킹·조항 분할로 처리해 조각 목록과 품질 점수를 돌려준다(DB는 건드리지 않음)."""
    from insure_copilot.config import settings
    from insure_copilot.ingest import clauses, formats, masking, quality

    data = (KYOBO / "terms" / file).read_bytes()
    extracted = formats.extract(file, data)
    report = quality.hangul_recognition(extracted.text)
    verdict = quality.judge(report.score, settings.approve_threshold, settings.hold_threshold)
    if report.total_words == 0 or extracted.is_scanned_like:
        return {"file": file, "status": "needs_ocr", "score": report.score, "chunks": []}
    if verdict == "rejected":
        return {
            "file": file,
            "status": "failed",
            "score": report.score,
            "chunks": [],
            "error": f"한글 인식률 {report.score:.1%} (반려 기준 미만) — 깨진 예: "
            + ", ".join(report.broken_samples[:5]),
        }
    # 약관은 질병코드·건강정보 마스킹을 끈다 (서비스 업로드와 같은 규칙)
    pages = [
        masking.mask(p, disease_codes=False, person_health=False).text for p in extracted.pages
    ]
    text = PAGE_BREAK.join(pages)
    page_starts, pos = [], 0
    for p in pages:
        page_starts.append(pos)
        pos += len(p) + len(PAGE_BREAK)
    out = []
    for c in clauses.split_clauses(text, page_starts):
        # PDF에 섞인 NUL 문자는 Postgres 글 칸에 못 들어가서 지운다 (실제로 파싱이 멈췄던 원인)
        c.text = c.text.replace(PAGE_BREAK, "\n").replace("\x00", "")
        c.heading = (c.heading or "").replace("\x00", "")
        c.article_title = c.article_title and c.article_title.replace("\x00", "")
        c.section = c.section and c.section.replace("\x00", "")
        c.chapter = c.chapter and c.chapter.replace("\x00", "")
        etext = lake_embedding_text(product, c)
        out.append(
            {
                "seq": c.seq,
                "chunk_key": c.chunk_key,
                "section": c.section,
                "chapter": c.chapter,
                "article_no": c.article_no,
                "article_title": c.article_title,
                "paragraph_no": c.paragraph_no,
                "heading": c.heading,
                "page": c.page,
                "text": c.text,
                "etext": etext,
                "text_hash": hashlib.sha1(etext.encode("utf-8")).hexdigest(),
            }
        )
    return {"file": file, "status": "parsed", "score": report.score, "chunks": out}


def cmd_init(args) -> None:
    """스키마를 만들고, 1단계 매니페스트(manifest_full.csv)를 lake.files에 등록한다. 이미 있는 행의 상태는 그대로 둔다."""
    pilot_names = {
        r["file_name"]
        for r in csv.DictReader(open(ROOT / "data" / "manifest.csv", encoding="utf-8"))
    }
    with connect() as con:
        con.execute(SCHEMA)
        rows = list(csv.DictReader(open(LAKE / "manifest_full.csv", encoding="utf-8-sig")))
        with con.cursor() as cur:
            for r in rows:
                status = "duplicate" if r["duplicate_of"] else "pending"
                cur.execute(
                    """insert into lake.files (file, product_id, product_code, product, category, period_id,
                         sale_from, sale_to, bytes, pages, sha256, duplicate_of, scanned_like, pilot, status)
                       values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                       on conflict (file) do update set pilot = excluded.pilot""",
                    (
                        r["file"],
                        r["product_id"] or None,
                        r["product_code"],
                        r["product"],
                        r["category"],
                        r["period_id"] or None,
                        r["sale_from"] or None,
                        r["sale_to"] or None,
                        r["bytes"],
                        r["pages"] or None,
                        r["sha256"],
                        r["duplicate_of"] or None,
                        r["scanned_like"] == "True",
                        r["file"] in pilot_names,
                        status,
                    ),
                )
    print(f"등록 {len(rows)}개 (파일럿 {len(pilot_names)}개)")


def _save_parsed(con, res: dict) -> None:
    """파싱 결과 하나를 DB에 저장한다. 한 트랜잭션이라 중간에 끊기면 그 파일은 통째로 다시 처리된다."""
    with con.transaction(), con.cursor() as cur:
        cur.execute("delete from lake.chunks where file = %s", (res["file"],))
        if res["chunks"]:
            with cur.copy(
                "copy lake.chunks (file, seq, chunk_key, section, chapter, article_no, article_title,"
                " paragraph_no, heading, page, text, text_hash) from stdin"
            ) as cp:
                for c in res["chunks"]:
                    cp.write_row(
                        (
                            res["file"],
                            c["seq"],
                            c["chunk_key"],
                            c["section"],
                            c["chapter"],
                            c["article_no"],
                            c["article_title"],
                            c["paragraph_no"],
                            c["heading"],
                            c["page"],
                            c["text"],
                            c["text_hash"],
                        )
                    )
        cur.execute(
            "update lake.files set status=%s, hangul_score=%s, chunks=%s, error=%s, updated_at=now() where file=%s",
            (res["status"], res.get("score"), len(res["chunks"]), res.get("error"), res["file"]),
        )


def _run_parse(todo: list[tuple[str, str]], workers: int):
    """파싱을 돌려 (파일, 결과, 오류)를 끝나는 순서대로 내놓는다. workers가 1 이하면 병렬 없이 이 프로세스에서 돈다(테스트용)."""
    if workers <= 1:
        for f, p in todo:
            try:
                yield f, parse_file(f, p), None
            except Exception as e:
                yield f, None, e
        return
    with ProcessPoolExecutor(workers) as ex:
        futs = {ex.submit(parse_file, f, p): f for f, p in todo}
        for fut in as_completed(futs):
            try:
                yield futs[fut], fut.result(), None
            except Exception as e:
                yield futs[fut], None, e


def cmd_parse(args) -> None:
    """대기(pending) 파일을 병렬로 파싱·청킹해 lake.chunks에 넣는다. API 호출이 없어 비용이 들지 않는다."""
    with connect() as con:
        where = "status = 'pending'" + (" and pilot" if args.pilot else "")
        todo = con.execute(
            f"select file, coalesce(product, file) from lake.files where {where} order by pages"
        ).fetchall()
        print(f"파싱 대상 {len(todo)}개", flush=True)
        started, done = time.time(), 0
        for f, res, err in _run_parse(todo, args.workers):
            if err is not None:
                res = {
                    "file": f,
                    "status": "failed",
                    "chunks": [],
                    "error": f"{type(err).__name__}: {err}"[:500],
                }
            try:
                _save_parsed(con, res)
            except Exception as e:  # 저장 실패도 파일 하나의 실패로 기록하고 계속한다
                _save_parsed(
                    con,
                    {
                        "file": f,
                        "status": "failed",
                        "chunks": [],
                        "error": f"save: {type(e).__name__}: {e}"[:500],
                    },
                )
            done += 1
            if done % 50 == 0 or done == len(todo):
                print(f"  {done}/{len(todo)} · {time.time() - started:,.0f}초", flush=True)


def _pending_texts(con, pilot: bool, limit: int) -> list[tuple[str, str]]:
    """아직 벡터가 없는 임베딩 글을 (해시, 글) 목록으로 가져온다. 같은 글은 하나만, 저장된 조각에서 글을 다시 만든다."""
    from types import SimpleNamespace

    q = """select distinct on (c.text_hash) c.text_hash, coalesce(f.product, f.file),
                  c.section, c.chapter, c.heading, c.text
           from lake.chunks c join lake.files f using (file)
           where f.status = 'parsed'
             and f.hangul_score >= 0.9                -- 규칙 3: 인식률 90% 이상만 (보류 판 제외)
             and f.file not like '%%변경대비%%'         -- 규칙 1: 변경대비표는 목록에만
             and not exists (select 1 from lake.vectors v where v.text_hash = c.text_hash)""" + (
        " and f.pilot" if pilot else ""
    )
    out = []
    for h, product, section, chapter, heading, text in con.execute(
        q + f" limit {limit}"
    ).fetchall():
        c = SimpleNamespace(section=section, chapter=chapter, heading=heading, text=text)
        out.append((h, lake_embedding_text(product, c)))
    return out


def _spent_usd(con) -> float:
    """지금까지 임베딩에 쓴 비용(달러)을 장부에서 합산한다."""
    return float(con.execute("select coalesce(sum(usd),0) from lake.embed_log").fetchone()[0])


def _embed_batch(texts: list[str]) -> tuple[list[list[float]], int]:
    """LiteLLM을 거쳐 Gemini 임베딩을 한 번 호출한다. 429(속도 제한)면 기다렸다가 다시 시도한다."""
    import litellm

    from insure_copilot.config import settings

    delay = 5.0
    for attempt in range(8):
        try:
            resp = litellm.embedding(
                model=settings.embedding_model,
                input=texts,
                dimensions=settings.embedding_dim,
                task_type="RETRIEVAL_DOCUMENT",
            )
            tokens = (resp.usage.prompt_tokens if resp.usage else 0) or 0
            return [d["embedding"] for d in resp.data], tokens
        except Exception as e:
            if attempt == 7:
                raise
            msg = str(e)
            wait = delay * (2 if "429" in msg or "RESOURCE_EXHAUSTED" in msg else 1)
            print(f"    재시도 {attempt + 1} ({wait:.0f}초 후): {msg[:120]}", flush=True)
            time.sleep(wait)
            delay = min(delay * 2, 300)
    raise RuntimeError("unreachable")


def cmd_embed(args) -> int:
    """벡터가 없는 조각을 100개씩 임베딩해 lake.vectors에 저장한다. 비용 상한(--max-usd)에 닿으면 멈춘다."""
    total_new = 0
    with connect() as con:
        while True:
            spent = _spent_usd(con)
            if spent >= args.max_usd:
                print(f"비용 상한 도달: ${spent:.2f} ≥ ${args.max_usd:.2f} — 멈춤", flush=True)
                return total_new
            items = _pending_texts(con, args.pilot, 2000)
            if not items:
                print(
                    f"임베딩할 조각 없음 · 이번 실행 {total_new}개 · 누적 ${spent:.2f}", flush=True
                )
                break
            for i in range(0, len(items), EMBED_BATCH):
                # 비용 상한은 호출마다 확인한다 (2,000개 묶음 단위로만 보면 상한을 넘겨 쓸 수 있다)
                spent = _spent_usd(con)
                if spent >= args.max_usd:
                    print(f"비용 상한 도달: ${spent:.2f} ≥ ${args.max_usd:.2f} — 멈춤", flush=True)
                    return total_new
                part = items[i : i + EMBED_BATCH]
                try:
                    vecs, tokens = _embed_batch([t for _, t in part])
                except Exception as e:
                    con.execute(
                        "insert into lake.embed_log (n_texts, tokens, usd, error) values (%s,0,0,%s)",
                        (len(part), str(e)[:500]),
                    )
                    print(f"  임베딩 실패, 다음 실행 때 다시: {str(e)[:200]}", flush=True)
                    return total_new
                if not tokens:
                    tokens = int(sum(len(t) for _, t in part) / CHARS_PER_TOKEN)
                usd = tokens / 1e6 * PRICE_PER_M_TOKENS
                with con.transaction(), con.cursor() as cur:
                    cur.executemany(
                        "insert into lake.vectors (text_hash, tokens, embedding) values (%s,%s,%s::vector)"
                        " on conflict do nothing",
                        [
                            (h, None, "[" + ",".join(f"{x:.6f}" for x in v) + "]")
                            for (h, _), v in zip(part, vecs, strict=True)
                        ],
                    )
                    cur.execute(
                        "insert into lake.embed_log (n_texts, tokens, usd) values (%s,%s,%s)",
                        (len(part), tokens, usd),
                    )
                total_new += len(part)
                if total_new % 1000 < EMBED_BATCH:
                    print(f"  임베딩 {total_new}개 · 누적 ${_spent_usd(con):.2f}", flush=True)
        # 벡터가 다 생긴 파일은 embedded로 올린다
        con.execute(
            """update lake.files f set status='embedded', updated_at=now()
               where f.status='parsed' and not exists (
                 select 1 from lake.chunks c left join lake.vectors v using (text_hash)
                 where c.file=f.file and v.text_hash is null)"""
        )
    return total_new


def cmd_status(args) -> None:
    """파일 상태별 개수, 조각·벡터 수, 누적 비용, 실패 사유 상위를 보여 준다."""
    with connect() as con:
        for st, n, pages in con.execute(
            "select status, count(*), coalesce(sum(pages),0) from lake.files group by 1 order by 2 desc"
        ):
            print(f"{st:10s} {n:6d}개 · {pages:,}쪽")
        nc, nh = con.execute(
            "select count(*), count(distinct text_hash) from lake.chunks"
        ).fetchone()
        nv = con.execute("select count(*) from lake.vectors").fetchone()[0]
        tok, usd = con.execute(
            "select coalesce(sum(tokens),0), coalesce(sum(usd),0) from lake.embed_log"
        ).fetchone()
        print(f"조각 {nc:,} · 서로 다른 글 {nh:,} · 벡터 {nv:,} · 토큰 {tok:,} · ${float(usd):.2f}")
        for err, n in con.execute(
            "select left(error, 80), count(*) from lake.files where status='failed' group by 1 order by 2 desc limit 5"
        ):
            print(f"  실패 {n}개: {err}")


def cmd_run(args) -> None:
    """파싱과 임베딩을 번갈아 계속 돌린다. PC가 켜져 있는 동안 남은 일이 없을 때까지 이어서 처리한다."""
    while True:
        cmd_parse(args)
        n = cmd_embed(args)
        with connect() as con:
            left = con.execute("select count(*) from lake.files where status='pending'").fetchone()[
                0
            ]
            spent = _spent_usd(con)
        if spent >= args.max_usd or (left == 0 and n == 0):
            break
        if n == 0:
            time.sleep(60)  # 속도 제한·네트워크 오류로 멈췄으면 잠시 쉬고 다시
    cmd_status(args)


if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", line_buffering=True)
    os.environ.pop("SSLKEYLOGFILE", None)  # Avast가 넣는 값 — OpenSSL이 죽는 문제 회피
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["init", "parse", "embed", "run", "status"])
    ap.add_argument("--pilot", action="store_true")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--max-usd", type=float, default=1.0)
    a = ap.parse_args()
    {
        "init": cmd_init,
        "parse": cmd_parse,
        "embed": cmd_embed,
        "run": cmd_run,
        "status": cmd_status,
    }[a.cmd](a)
