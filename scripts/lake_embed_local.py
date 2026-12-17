"""임베딩 모델 선정 시험용: 파일럿 판 조각을 로컬 오픈 모델(ollama)로 임베딩해 따로 저장한다.

재홍 2026-12-10 제안 "전체 임베딩 전에 약관에 맞는 임베딩 모델을 먼저 정하자"에 따른 시험.
Gemini 벡터(lake.vectors)와 같은 조각·같은 임베딩 글(lake_embedding_text)을 쓰고,
결과는 모델별 표 lake.vectors_<모델>에 넣어 Gemini 벡터를 건드리지 않는다. API 비용 0원(집 PC 그래픽카드).

실행: uv run python scripts/lake_embed_local.py --model bge-m3 --dim 1024
전체: uv run python scripts/lake_embed_local.py --model bge-m3 --dim 1024 --all
     (재홍 2026-12-18 결정: 전체 임베딩은 bge-m3로 집 PC에서. 판매 중·최신 판 조각부터, 끊겨도 이어서)
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent))
from lake_batch import connect, lake_embedding_text  # noqa: E402

OLLAMA = "http://127.0.0.1:11434/api/embed"


def table_for(model: str) -> str:
    """모델 이름으로 벡터 표 이름을 만든다 (bge-m3 → lake.vectors_bge_m3)."""
    return "lake.vectors_" + re.sub(r"[^a-z0-9]+", "_", model.lower()).strip("_")


def embed_local(model: str, texts: list[str]) -> list[list[float]]:
    """ollama로 글 묶음을 임베딩한다 (집 PC에서 돌아 API 비용이 없다)."""
    req = urllib.request.Request(
        OLLAMA,
        data=json.dumps({"model": model, "input": texts}).encode(),
        headers={"Content-Type": "application/json"},
    )
    return json.loads(urllib.request.urlopen(req, timeout=600).read())["embeddings"]


def main() -> None:
    """파일럿 판의 중복 뺀 조각 중 아직 이 모델 벡터가 없는 것만 임베딩해 저장한다."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="bge-m3")
    ap.add_argument("--dim", type=int, default=1024)
    ap.add_argument("--batch", type=int, default=32)
    ap.add_argument("--all", action="store_true", help="파일럿만이 아니라 전체 판")
    a = ap.parse_args()
    if a.all:
        embed_all(a.model, a.dim, a.batch)
        return
    table = table_for(a.model)
    with connect() as con:
        con.execute(
            f"create table if not exists {table} (text_hash text primary key, embedding vector({a.dim}))"
        )
        rows = con.execute(
            f"""select distinct on (c.text_hash) c.text_hash, coalesce(f.product, f.file),
                       c.section, c.chapter, c.heading, c.text
                from lake.chunks c join lake.files f using (file)
                where f.pilot and f.status in ('parsed', 'embedded') and f.hangul_score >= 0.9
                  and f.file not like '%%변경대비%%'
                  and not exists (select 1 from {table} v where v.text_hash = c.text_hash)"""
        ).fetchall()
        print(f"{a.model}: 임베딩할 조각 {len(rows):,}개", flush=True)
        started = time.time()
        for i in range(0, len(rows), a.batch):
            part = rows[i : i + a.batch]
            texts = [
                lake_embedding_text(p, SimpleNamespace(section=s, chapter=ch, heading=hd, text=t))
                for _, p, s, ch, hd, t in part
            ]
            vecs = embed_local(a.model, texts)
            with con.transaction(), con.cursor() as cur:
                cur.executemany(
                    f"insert into {table} (text_hash, embedding) values (%s, %s::vector) on conflict do nothing",
                    [
                        (r[0], "[" + ",".join(f"{x:.6f}" for x in v) + "]")
                        for r, v in zip(part, vecs, strict=True)
                    ],
                )
            if (i // a.batch) % 50 == 0:
                print(f"  {i + len(part):,}개 · {time.time() - started:,.0f}초", flush=True)
        print(f"끝: {len(rows):,}개 · {time.time() - started:,.0f}초", flush=True)


ELIGIBLE = """f.status in ('parsed', 'embedded') and f.hangul_score >= 0.9
              and f.file not like '%%변경대비%%'"""


def _vec_text(v: list[float]) -> str:
    """벡터를 pgvector 입력 글로 바꾼다."""
    return "[" + ",".join(f"{x:.6f}" for x in v) + "]"


def build_todo(con, model: str) -> str:
    """전체 임베딩 할 일 표를 한 번 만든다: 중복 뺀 조각마다 대표 위치 하나와 우선순위 번호.

    판매 중인 판(sale_to 없음·미래) → 최신 판 순서로 번호를 매겨, 중간에 끊겨도 중요한 조각이 먼저 끝나게 한다.
    """
    todo = table_for(model).replace("vectors_", "todo_")
    exists = con.execute("select to_regclass(%s)", (todo,)).fetchone()[0]
    if not exists:
        print("할 일 표 만드는 중 (처음 한 번)...", flush=True)
        con.execute(
            f"""create table {todo} as
                select row_number() over (order by on_sale desc, sale_from desc nulls last, text_hash) id,
                       text_hash, file, seq
                from (select distinct on (c.text_hash) c.text_hash, c.file, c.seq,
                             (f.sale_to is null or f.sale_to >= current_date) on_sale, f.sale_from
                      from lake.chunks c join lake.files f using (file)
                      where {ELIGIBLE}
                      order by c.text_hash, (f.sale_to is null or f.sale_to >= current_date) desc,
                               f.sale_from desc nulls last) x"""
        )
        con.execute(f"create unique index on {todo} (id)")
        con.commit()
    return todo


def embed_all(model: str, dim: int, batch: int) -> None:
    """전체 판의 중복 뺀 조각을 우선순위대로 임베딩한다. 이미 벡터가 있으면 건너뛰어 몇 번이고 이어서 돌릴 수 있다."""
    table = table_for(model)
    page = batch * 64
    with connect() as con, connect() as wcon, ThreadPoolExecutor(1) as writer:
        con.execute(
            f"create table if not exists {table} (text_hash text primary key, embedding vector({dim}))"
        )
        con.commit()
        todo = build_todo(con, model)
        total, done0 = con.execute(
            f"select count(*), count(v.text_hash) from {todo} t left join {table} v using (text_hash)"
        ).fetchone()
        print(
            f"{model}: 전체 {total:,}개 · 이미 {done0:,}개 · 남은 {total - done0:,}개", flush=True
        )

        def save(rows):
            with wcon.transaction(), wcon.cursor() as cur:
                cur.executemany(
                    f"insert into {table} (text_hash, embedding) values (%s, %s::vector) on conflict do nothing",
                    rows,
                )

        last, n, started, pending = 0, 0, time.time(), None
        while True:
            rows = con.execute(
                f"""select t.id, t.text_hash, coalesce(f.product, f.file), c.section, c.chapter, c.heading, c.text
                    from {todo} t join lake.chunks c using (file, seq) join lake.files f using (file)
                    where t.id > %s and not exists (select 1 from {table} v where v.text_hash = t.text_hash)
                    order by t.id limit %s""",
                (last, page),
            ).fetchall()
            con.commit()
            if not rows:
                break
            last = rows[-1][0]
            for i in range(0, len(rows), batch):
                part = rows[i : i + batch]
                texts = [
                    lake_embedding_text(
                        p, SimpleNamespace(section=s, chapter=ch, heading=hd, text=t)
                    )
                    for _, _, p, s, ch, hd, t in part
                ]
                vecs = embed_local(model, texts)
                if pending:
                    pending.result()  # 앞 묶음 저장이 끝나야 다음 저장 (그래픽카드는 그동안 다음 묶음 계산)
                pending = writer.submit(
                    save, [(r[1], _vec_text(v)) for r, v in zip(part, vecs, strict=True)]
                )
                n += len(part)
            el = time.time() - started
            left = total - done0 - n
            print(
                f"  {done0 + n:,}/{total:,} · {n / el:,.1f}개/초 · 남은 시간 약 {left / max(n / el, 0.1) / 3600:,.1f}시간",
                flush=True,
            )
        if pending:
            pending.result()
        print(f"끝: 이번 실행 {n:,}개 · {time.time() - started:,.0f}초", flush=True)


if __name__ == "__main__":
    main()
