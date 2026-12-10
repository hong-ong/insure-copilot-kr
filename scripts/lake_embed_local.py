"""임베딩 모델 선정 시험용: 파일럿 판 조각을 로컬 오픈 모델(ollama)로 임베딩해 따로 저장한다.

재홍 2026-12-10 제안 "전체 임베딩 전에 약관에 맞는 임베딩 모델을 먼저 정하자"에 따른 시험.
Gemini 벡터(lake.vectors)와 같은 조각·같은 임베딩 글(lake_embedding_text)을 쓰고,
결과는 모델별 표 lake.vectors_<모델>에 넣어 Gemini 벡터를 건드리지 않는다. API 비용 0원(집 PC 그래픽카드).

실행: uv run python scripts/lake_embed_local.py --model bge-m3 --dim 1024
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.request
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
    a = ap.parse_args()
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


if __name__ == "__main__":
    main()
