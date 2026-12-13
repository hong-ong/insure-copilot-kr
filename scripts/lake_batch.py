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
#   .venv\Scripts\python.exe scripts\lake_batch.py embed --free-tier-confirmed 2026-12-08 --rpd <AI Studio 값> [--pilot]
#                                                         # 무료 한도 안에서만 임베딩 (하루 몫·429·시간대에 닿으면 멈춤)
#   .venv\Scripts\python.exe scripts\lake_batch.py run   (embed와 같은 인자)   # 파싱 → 임베딩 → 진행 기록, 매일 새벽 예약용
#   .venv\Scripts\python.exe scripts\lake_batch.py report                  # 진행 기록 한 줄 (daily_log.md)
#   .venv\Scripts\python.exe scripts\lake_batch.py status                  # 진행률·비용·실패 요약
#
# --pilot: data/lake_pilot.csv(선정 기준으로 고른 파일럿 후보)의 판만 대상으로 한다. 없으면 data/manifest.csv.

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import os
import re
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

KYOBO = Path(r"E:\insure-copilot-data\kyobo")
LAKE = Path(r"E:\insure-copilot-data\lake")
DSN = os.getenv("LAKE_DSN", "host=localhost port=54329 user=postgres dbname=lake")
PAGE_BREAK = "\f"
EMBED_BATCH = 100  # 한 번의 API 호출에 넣는 조각 수 (Gemini batchEmbedContents 한도 100)
PRICE_PER_M_TOKENS = 0.15  # 유료였다면 낼 금액 계산용 (gemini-embedding-001, 2026-12 공식 가격). 실제로는 내지 않는다
MEASURED_CHARS_PER_TOKEN = 1.29  # Gemini countTokens로 잰 한글 약관 글자/토큰 (2026-12-07)
# 임베딩 API가 실제로 센 값: 파일럿 첫 4회 평균 약 0.95자/토큰 (2026-12-09, 위 값보다 토큰이 1.4배)
MEASURED_CHARS_PER_TOKEN_EMBED = 0.9
TPM_MARGIN = 0.75  # 분당 토큰 한도의 75%까지만 쓴다 (한 번에 한도를 넘으면 429 → 그날 멈춤)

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
-- 무료 한도 운영용 칸 (usd = 실제 청구액, est_paid_usd = 유료였다면 냈을 금액)
alter table lake.embed_log add column if not exists est_paid_usd numeric(12,6);
alter table lake.embed_log add column if not exists http429 boolean default false;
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
    from insure_copilot.ingest import clauses, formats, layout, masking, quality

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
    # 2026-12-08 재파싱: PDF는 행 복원·머리글/쪽번호 제거·겹친 글자 정리를 거친 쪽 글을 쓴다 (ingest/layout.py)
    raw_pages = layout.pdf_pages(data) if file.lower().endswith(".pdf") else extracted.pages
    if layout.is_broken_font("".join(raw_pages)):
        return {
            "file": file,
            "status": "needs_ocr",
            "score": report.score,
            "chunks": [],
            "error": "글꼴 매핑 깨짐(발생핚·읷반처럼 받침이 틀림) — 한글 인식률 검사는 통과하지만 OCR 대기",
        }
    # 약관은 질병코드·건강정보 마스킹을 끈다 (서비스 업로드와 같은 규칙)
    pages = [masking.mask(p, disease_codes=False, person_health=False).text for p in raw_pages]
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
    pilot_csv = ROOT / "data" / "lake_pilot.csv"
    if pilot_csv.exists():  # 선정 기준으로 고른 파일럿 후보 (승인 문서 "파일럿 선정 기준과 후보")
        pilot_names = {r["file"] for r in csv.DictReader(open(pilot_csv, encoding="utf-8"))}
    else:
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


def _pending_texts(
    con, pilot: bool, limit: int, only: list[str] | None = None
) -> list[tuple[str, str]]:
    """아직 벡터가 없는 임베딩 글을 (해시, 글) 목록으로 가져온다. 같은 글은 하나만, 저장된 조각에서 글을 다시 만든다."""
    from types import SimpleNamespace

    q = """select distinct on (c.text_hash) c.text_hash, coalesce(f.product, f.file),
                  c.section, c.chapter, c.heading, c.text
           from lake.chunks c join lake.files f using (file)
           where f.status = 'parsed'
             and f.hangul_score >= 0.9                -- 규칙 3: 인식률 90퍼센트 이상만 (보류 판 제외)
             and f.file not like '%%변경대비%%'         -- 규칙 1: 변경대비표는 목록에만
             and not exists (select 1 from lake.vectors v where v.text_hash = c.text_hash)""" + (
        " and f.pilot" if pilot else ""
    )
    params: tuple = ()
    if only is not None:
        q += " and c.text_hash = any(%s)"
        params = (only,)
    out = []
    for h, product, section, chapter, heading, text in con.execute(
        q + f" limit {limit}", params
    ).fetchall():
        c = SimpleNamespace(section=section, chapter=chapter, heading=heading, text=text)
        out.append((h, lake_embedding_text(product, c)))
    return out


def _spent_usd(con) -> float:
    """지금까지 실제로 청구된 비용(달러)을 장부에서 합산한다. 무료 등급에서는 늘 0이어야 한다."""
    return float(con.execute("select coalesce(sum(usd),0) from lake.embed_log").fetchone()[0])


# ---------- 무료 한도 운영 (2026-12-07 재홍 결정: 무료 한도 안에서만, 여러 날에 걸쳐, 추가 비용 절대 없음) ----------

KST = ZoneInfo("Asia/Seoul")
PACIFIC = ZoneInfo(
    "America/Los_Angeles"
)  # Gemini 하루 한도는 태평양 시간 자정에 초기화 (KST 오후 5시, 서머타임엔 4시)
DEMO_RESERVE_RATIO = 0.3  # 하루 요청 한도 중 데모 질문용으로 남겨 둘 몫
DEMO_RESERVE_MIN = 200


def quota_day_start(now_utc: datetime) -> datetime:
    """지금이 속한 '한도 하루'가 시작된 시각(태평양 시간 자정)을 UTC로 돌려준다."""
    local = now_utc.astimezone(PACIFIC)
    return local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)


def batch_budget(rpd: int) -> int:
    """하루 요청 한도(RPD) 가운데 배치가 쓸 수 있는 글 수. 30%(최소 200개)는 데모 질문용으로 남긴다."""
    reserve = max(DEMO_RESERVE_MIN, math.ceil(rpd * DEMO_RESERVE_RATIO))
    return max(0, rpd - reserve)


def in_window(now_utc: datetime, window: str) -> bool:
    """지금이 배치 실행 시간대(KST, 예: "01-07" = 새벽 1시~7시) 안인지 본다."""
    start, end = (int(x) for x in window.split("-"))
    return start <= now_utc.astimezone(KST).hour < end


def batch_size_for(tpm: int, avg_tokens: float, cap: int = EMBED_BATCH) -> int:
    """분당 토큰 한도(TPM)의 90% 안에 들어가도록 한 번에 보낼 조각 수를 정한다."""
    return max(1, min(cap, int(tpm * TPM_MARGIN // max(avg_tokens, 1))))


TOKEN_WINDOW_SEC = 62.0  # 분당 토큰 한도를 "지난 60초"로 세는 것으로 보고 2초 여유를 둔다


def wait_token_window(recent: list[tuple[float, int]], est: int, budget: float, now, sleep) -> None:
    """지난 60초 동안 보낸 토큰과 이번 묶음 추정 토큰의 합이 budget 이하가 될 때까지 기다린다."""
    while True:
        t = now()
        recent[:] = [(s, k) for s, k in recent if t - s < TOKEN_WINDOW_SEC]
        if not recent or sum(k for _, k in recent) + est <= budget:
            return
        sleep(recent[0][0] + TOKEN_WINDOW_SEC - t)


class QuotaStop(Exception):
    """오늘 배치를 멈춰야 하는 사유 (한도 소진·429·시간대 밖 등). 다음 실행에서 이어서 한다."""


def _is_rate_limited(e: Exception) -> bool:
    """오류가 속도·하루 한도 초과(429)인지 본다."""
    msg = str(e)
    return "429" in msg or "RESOURCE_EXHAUSTED" in msg or "RateLimit" in type(e).__name__


MAX_MINUTE_RETRIES = 5  # 분당 429가 연달아 이만큼 나면 분당 한도가 아닌 것으로 보고 그날 멈춘다


def classify_429(msg: str) -> tuple[str, float]:
    """429 오류 글에서 한도 종류(minute·day·unknown)와 안내된 대기 초를 뽑는다.

    분당 한도면 기다렸다 계속하고, 하루 한도·모르는 한도면 그날 멈추기 위해서다 (재홍 결정 2026-12-13).
    """
    m = re.search(r'"retryDelay"\s*:\s*"(\d+(?:\.\d+)?)s"', msg) or re.search(
        r"retry in (\d+(?:\.\d+)?)\s*s", msg, re.IGNORECASE
    )
    delay = float(m.group(1)) if m else 0.0
    if "PerDay" in msg:
        return "day", delay
    if "PerMinute" in msg:
        return "minute", delay or 60.0
    return "unknown", delay


def _embed_once(texts: list[str]) -> tuple[list[list[float]], int]:
    """LiteLLM을 거쳐 Gemini 임베딩을 정확히 한 번 호출한다. 재시도하지 않는다(429는 그날 멈춤 신호)."""
    import litellm

    from insure_copilot.config import settings

    resp = litellm.embedding(
        model=settings.embedding_model,
        input=texts,
        dimensions=settings.embedding_dim,
        task_type="RETRIEVAL_DOCUMENT",
        num_retries=0,
    )
    tokens = (resp.usage.prompt_tokens if resp.usage else 0) or 0
    return [d["embedding"] for d in resp.data], tokens


def _quota_state(con, now_utc: datetime) -> tuple[int, bool]:
    """오늘(한도 하루 기준) 배치가 보낸 글 수와 429를 맞은 적이 있는지 돌려준다.

    무료 등급의 하루 요청 한도는 호출 수가 아니라 글(조각) 수로 센다.
    40개씩 묶어 25번 불렀더니 약 1,000개에서 하루 한도(1,000) 429가 났다 (2026-12-14).
    """
    since = quota_day_start(now_utc)
    n, hit = con.execute(
        "select coalesce(sum(n_texts), 0), coalesce(bool_or(http429), false)"
        " from lake.embed_log where at >= %s",
        (since,),
    ).fetchone()
    return int(n), bool(hit)


def _check_can_call(con, args, now_utc: datetime) -> int:
    """API를 한 번 부르기 전에 멈춰야 할 이유가 있는지 확인하고(있으면 QuotaStop), 오늘 더 보낼 수 있는 글 수를 돌려준다."""
    billed = _spent_usd(con)
    if billed > args.max_usd:
        raise QuotaStop(
            f"청구 비용 ${billed:.4f}이 상한 ${args.max_usd:.2f}을 넘음 — 즉시 멈추고 매니저에게 보고"
        )
    if not args.any_time and not in_window(now_utc, args.window):
        raise QuotaStop(f"실행 시간대(KST {args.window}시) 밖")
    used, hit429 = _quota_state(con, now_utc)
    if hit429:
        raise QuotaStop("오늘 429를 이미 맞음 — 다음 한도 하루(KST 오후 5시 이후 첫 새벽)에 이어서")
    if used >= batch_budget(args.rpd):
        raise QuotaStop(f"오늘 배치 몫 {batch_budget(args.rpd)}개 소진 (데모용 몫은 남겨 둠)")
    return batch_budget(args.rpd) - used


APPROVAL = LAKE / "approval.json"  # 재홍의 임베딩 규칙 승인 기록 (승인 전에는 파일이 없다)


def approval_problem(pilot: bool) -> str | None:
    """임베딩 규칙 승인 기록을 확인한다. 승인 범위가 이번 실행을 덮지 않으면 거부 사유를 돌려준다.

    approval.json 예: {"rules_approved_on": "2026-12-09", "approved_by": "재홍", "scope": "pilot"}
    scope: "pilot"이면 --pilot 실행만, "full"이면 전체 실행까지 허용한다.
    """
    if not APPROVAL.exists():
        return "임베딩 규칙 승인 기록(approval.json)이 없음 — 재홍 승인 전에는 임베딩하지 않음"
    try:
        rec = json.loads(APPROVAL.read_text(encoding="utf-8"))
    except Exception as e:
        return f"승인 기록을 읽을 수 없음: {e}"
    scope = rec.get("scope")
    if not rec.get("rules_approved_on") or scope not in ("pilot", "full"):
        return "승인 기록에 날짜나 범위(pilot/full)가 없음"
    if not pilot and scope != "full":
        return "승인 범위가 파일럿뿐이라 전체 실행은 하지 않음"
    return None


def cmd_embed(args) -> int:
    """무료 한도 안에서만 임베딩한다: 하루 몫·시간대·분당 한도를 지키고, 429면 재시도 없이 그날 멈춘다."""
    if not args.free_tier_confirmed:
        print(
            "실행 거부: AI Studio에서 결제 계정이 연결되지 않은 무료 등급인지 확인한 날짜를 "
            "--free-tier-confirmed YYYY-MM-DD 로 넘겨야 합니다.",
            flush=True,
        )
        return 0
    problem = approval_problem(args.pilot)
    if problem:
        print(f"실행 거부: {problem}", flush=True)
        return 0
    if not args.rpd:
        print(
            "실행 거부: AI Studio에서 확인한 임베딩 모델의 하루 요청 한도를 --rpd 로 넘겨야 합니다.",
            flush=True,
        )
        return 0
    total_new = 0
    chars_per_token = MEASURED_CHARS_PER_TOKEN_EMBED
    recent: list[tuple[float, int]] = []  # (요청 시작 시각, 토큰) — 지난 60초 합을 보려고
    min_gap = 60.0 / max(args.rpm, 1)
    minute_retries = 0  # 분당 429로 같은 묶음을 연달아 다시 보낸 횟수
    only = None
    if getattr(args, "hashes", ""):  # 모델 비교처럼 정해 둔 조각만 임베딩할 때
        only = [
            h.strip() for h in Path(args.hashes).read_text(encoding="utf-8").split() if h.strip()
        ]
    with connect() as con:
        try:
            while True:
                items = _pending_texts(con, args.pilot, 2000, only)
                if not items:
                    print(f"임베딩할 조각 없음 · 이번 실행 {total_new}개", flush=True)
                    break
                i = 0
                while i < len(items):
                    # 묶음 크기는 직전 호출에서 실제로 잰 글자/토큰 비율로 다시 정한다.
                    # 고정값(1.29)으로 정했더니 실제 토큰이 1.4배라 한 번에 3만 토큰을 넘어 429가 났다 (2026-12-09)
                    rest = items[i : i + EMBED_BATCH]
                    avg_tokens = sum(len(t) for _, t in rest) / len(rest) / chars_per_token
                    size = batch_size_for(args.tpm, avg_tokens)
                    now = datetime.now(UTC)
                    left = _check_can_call(con, args, now)
                    part = items[i : i + min(size, left)]
                    i += len(part)
                    # 지난 60초에 보낸 토큰 + 이번 묶음이 한도의 75%를 넘지 않을 때까지 기다린다.
                    # 직전 요청 시작부터 57초 뒤에 보냈다가 "지난 60초" 합이 3만을 넘어 429가 났다 (2026-12-10)
                    est = int(sum(len(t) for _, t in part) / chars_per_token)
                    wait_token_window(
                        recent, est, args.tpm * TPM_MARGIN, time.monotonic, time.sleep
                    )
                    started = time.monotonic()
                    try:
                        vecs, tokens = _embed_once([t for _, t in part])
                    except Exception as e:
                        limited = _is_rate_limited(e)
                        kind, delay = classify_429(str(e)) if limited else ("", 0.0)
                        # 분당 한도 429는 그날 멈춤 표시(http429)를 남기지 않는다 — 기다렸다 같은 묶음을 다시 보낸다
                        minute = kind == "minute" and minute_retries < MAX_MINUTE_RETRIES
                        con.execute(
                            "insert into lake.embed_log (n_texts, tokens, usd, est_paid_usd, http429, error)"
                            " values (%s,0,0,0,%s,%s)",
                            (
                                len(part),
                                limited and not minute,
                                ("[분당 429 — 기다렸다 계속] " if minute else "") + str(e)[:2000],
                            ),  # 한도 종류(분·일)를 알 수 있게 길게 남긴다
                        )
                        if minute:
                            minute_retries += 1
                            wait = delay + 5
                            print(
                                f"  분당 한도 429 — {wait:.0f}초 기다렸다 계속 ({minute_retries}/{MAX_MINUTE_RETRIES})",
                                flush=True,
                            )
                            i -= len(part)
                            recent.clear()
                            time.sleep(wait)
                            continue
                        raise QuotaStop(
                            (
                                "429 — 오늘은 여기서 멈춤: "
                                if limited
                                else "API 오류 — 다음 실행에서 이어서: "
                            )
                            + str(e)[:160]
                        ) from e
                    minute_retries = 0
                    if tokens:
                        chars_per_token = sum(len(t) for _, t in part) / tokens
                    else:
                        tokens = int(sum(len(t) for _, t in part) / chars_per_token)
                    with con.transaction(), con.cursor() as cur:
                        cur.executemany(
                            "insert into lake.vectors (text_hash, tokens, embedding) values (%s,%s,%s::vector)"
                            " on conflict do nothing",
                            [
                                (h, None, "[" + ",".join(f"{x:.6f}" for x in v) + "]")
                                for (h, _), v in zip(part, vecs, strict=True)
                            ],
                        )
                        # usd = 실제 청구액(무료 등급이면 0), est_paid_usd = 유료였다면 냈을 금액(기록용)
                        cur.execute(
                            "insert into lake.embed_log (n_texts, tokens, usd, est_paid_usd, http429)"
                            " values (%s,%s,0,%s,false)",
                            (len(part), tokens, tokens / 1e6 * PRICE_PER_M_TOKENS),
                        )
                    total_new += len(part)
                    if total_new % 1000 < size:
                        print(f"  임베딩 {total_new}개", flush=True)
                    recent.append((started, tokens))
                    # 분당 요청 한도를 넘지 않게 쉬어 간다 (토큰 한도는 다음 묶음 전에 wait_token_window가 맞춘다)
                    time.sleep(max(0.0, min_gap - (time.monotonic() - started)))
        except QuotaStop as stop:
            print(f"멈춤: {stop}", flush=True)
        # 벡터가 다 생긴 파일은 embedded로 올린다
        con.execute(
            """update lake.files f set status='embedded', updated_at=now()
               where f.status='parsed' and not exists (
                 select 1 from lake.chunks c left join lake.vectors v using (text_hash)
                 where c.file=f.file and v.text_hash is null)"""
        )
    return total_new


def cmd_report(args) -> None:
    """매일 아침 진행 기록을 daily_log.md에 한 줄 덧붙인다: 처리·남은 조각, 예상 남은 날, 429 여부."""
    now = datetime.now(UTC)
    with connect() as con:
        done_total = con.execute("select count(*) from lake.vectors").fetchone()[0]
        last24 = con.execute(
            "select coalesce(sum(n_texts) filter (where error is null),0), count(*),"
            " coalesce(bool_or(http429),false) from lake.embed_log where at >= now() - interval '24 hours'"
        ).fetchone()
        remaining = con.execute(
            """select count(distinct c.text_hash) from lake.chunks c join lake.files f using (file)
               where f.status='parsed' and f.hangul_score >= 0.9 and f.file not like '%%변경대비%%'
                 and not exists (select 1 from lake.vectors v where v.text_hash = c.text_hash)"""
        ).fetchone()[0]
        per_night = con.execute(
            "select coalesce(sum(n_texts) filter (where error is null),0) / 3.0 from lake.embed_log"
            " where at >= now() - interval '3 days'"
        ).fetchone()[0]
        billed = _spent_usd(con)
    days = (
        f"{math.ceil(remaining / float(per_night))}일" if per_night else "계산 불가(최근 처리 없음)"
    )
    line = (
        f"| {now.astimezone(KST):%Y-%m-%d %H:%M} | {last24[0]:,} | {done_total:,} | {remaining:,} | {days} "
        f"| {'예' if last24[2] else '아니오'} | 서비스 로그 확인 | ${billed:.2f} |\n"
    )
    log = LAKE / "daily_log.md"
    if not log.exists():
        log.write_text(
            "# 0번 임베딩 진행 기록 (무료 한도 운영)\n\n"
            "| 기록 시각(KST) | 지난 24시간 처리 조각 | 누적 벡터 | 남은 조각 | 예상 남은 날 | 배치 429 | 데모 429 | 청구액 |\n"
            "| --- | --- | --- | --- | --- | --- | --- | --- |\n",
            encoding="utf-8",
        )
    with open(log, "a", encoding="utf-8") as f:
        f.write(line)
    print(line, end="")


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
    """남은 파싱을 마치고 무료 한도 안에서 임베딩한 뒤, 그날 진행 기록을 남기고 끝낸다 (매일 새벽 예약 실행용)."""
    cmd_parse(args)  # API 비용 없음
    cmd_embed(args)  # 하루 몫·429·시간대에 닿으면 스스로 멈춤 → 다음 날 이어서
    cmd_report(args)
    cmd_status(args)


if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", line_buffering=True)
    os.environ.pop("SSLKEYLOGFILE", None)  # Avast가 넣는 값 — OpenSSL이 죽는 문제 회피
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["init", "parse", "embed", "run", "status", "report"])
    ap.add_argument("--pilot", action="store_true")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--max-usd", type=float, default=0.0, help="실제 청구액 상한. 무료 운영이라 0")
    ap.add_argument(
        "--free-tier-confirmed", default="", help="AI Studio에서 결제 계정 미연결을 확인한 날짜"
    )
    ap.add_argument(
        "--rpd", type=int, default=0, help="임베딩 하루 요청 한도 (무료 등급은 글 수로 셈: 1,000)"
    )
    ap.add_argument("--rpm", type=int, default=60, help="임베딩 분당 요청 한도")
    ap.add_argument("--tpm", type=int, default=30000, help="임베딩 분당 토큰 한도")
    ap.add_argument("--window", default="01-07", help="실행 시간대 KST (시작-끝 시)")
    ap.add_argument(
        "--any-time",
        action="store_true",
        help="시간대 제한 없이 (파일럿처럼 사용자가 따로 승인한 경우만)",
    )
    ap.add_argument("--hashes", default="", help="이 파일에 적힌 text_hash만 임베딩 (모델 비교용)")
    a = ap.parse_args()
    {
        "init": cmd_init,
        "parse": cmd_parse,
        "embed": cmd_embed,
        "run": cmd_run,
        "status": cmd_status,
        "report": cmd_report,
    }[a.cmd](a)
