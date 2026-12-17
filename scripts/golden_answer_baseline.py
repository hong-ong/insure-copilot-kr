"""골든셋 v0 답변 쪽 베이스라인: 거절 재현율·과잉 거절·근거 부족 안내·판 미등록 안내를 실제 답변 흐름으로 잰다.

서비스 답변 흐름(rag.answer_rag·answer_refuse, 라우터, 검증)은 그대로 쓰고, 검색 대상만 바꾼다.
서비스는 데모 Supabase(실손 데모 판)만 보므로, 골든셋이 기대는 파일럿 13판은 집 PC의 로컬 lake에서 읽는다.
LakeClient가 Supabase 클라이언트 흉내를 내서 rag가 부르는 조회(match_chunks·documents·chunks)를 lake로 돌린다.

실행 (집 PC, 로컬 lake Postgres가 켜져 있어야 함):
  uv run --group lake python scripts/golden_answer_baseline.py --check   # LLM 호출 없이 판·벡터 준비 상태만 확인
  uv run --group lake python scripts/golden_answer_baseline.py           # 29문항 (G25 제외), LLM 약 90회 + 임베딩 약 40회
  uv run --group lake python scripts/golden_answer_baseline.py --only G01 G13
  uv run --group lake python scripts/golden_answer_baseline.py --embedding bge-m3   # 검색만 로컬 bge-m3 (ollama 필요)
중간에 멈추면 같은 명령을 다시 실행: 끝난 문항은 eval/results/answer-baseline-progress-<임베딩>.jsonl에서 읽는다.
결과: eval/results/answer-baseline-YYYYMMDD-HHMM.md (요약표) + .jsonl (문항별 답, 정답률 판정 화면 입력)

lake에는 읽기만 한다 (세션 임시 테이블 하나만 만든다). Supabase·대화 기록에는 아무것도 쓰지 않는다.
채점 대상과 제외 문항은 docs/decisions/D-004 '채점 규칙 (v0 베이스라인)'을 따른다.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import time
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "eval" / "golden" / "golden_v0_draft.csv"
RESULTS = ROOT / "eval" / "results"
DSN = os.getenv("LAKE_DSN", "host=localhost port=54329 user=postgres dbname=lake")

# D-004 채점 규칙: G25는 판정 X(기준 자체가 틀림)라 베이스라인에서 뺀다
EXCLUDED = {"G25": "판정 X — v1에서 기준 다시 정함 (D-004)"}

# 거절 종류 이름 (rag.py meta["refusal_kind"])
JUDGMENT_KIND = "payout_judgment"
INSUFFICIENT_KIND = "insufficient"
VERSION_MISSING_KIND = "version_missing"
# 시스템이 답을 못 낸 보류(fail-closed): 판정 LLM 실패·라우터 실패. 서비스 실력이 아니므로 과잉 거절·재현율 분모에서 빼고
# '시스템 보류'로 따로 센다 (D-002 보류율). 다시 실행하면 이 문항만 다시 돈다
HOLD_KINDS = {"verification_unavailable", "router_failed"}

_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def clean(text: str) -> str:
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""
    # 판정 메모를 옮긴 정답 글에 BEL(\x07) 같은 제어 문자가 섞여 있다(G02). 원본 CSV는 두고 채점·표시에서만 지운다
    return _CONTROL.sub("", text or "")


# ---------------------------------------------------------------- lake를 Supabase처럼 보이게


class _Result:
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""

    def __init__(self, data: list[dict]):
        """TODO(재홍): 무엇을 왜 하는가 한 문장"""
        self.data = data


class _Query:
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""

    # rag·search가 쓰는 조회 모양(select·eq·in_·like)만 흉내 낸다. 다른 모양이 오면 바로 오류를 낸다
    def __init__(self, con, table: str):
        """TODO(재홍): 무엇을 왜 하는가 한 문장"""
        self.con, self.table, self.cols, self.where, self.args = con, table, "*", [], []

    def select(self, cols: str):
        """TODO(재홍): 무엇을 왜 하는가 한 문장"""
        self.cols = ", ".join(c.strip() for c in cols.split(","))
        return self

    def eq(self, col: str, value):
        """TODO(재홍): 무엇을 왜 하는가 한 문장"""
        self.where.append(f"{col} = %s")
        self.args.append(value)
        return self

    def in_(self, col: str, values):
        """TODO(재홍): 무엇을 왜 하는가 한 문장"""
        self.where.append(f"{col} = any(%s)")
        self.args.append(list(values))
        return self

    def like(self, col: str, pattern: str):
        """TODO(재홍): 무엇을 왜 하는가 한 문장"""
        self.where.append(f"{col} like %s")
        self.args.append(pattern)
        return self

    def execute(self) -> _Result:
        """TODO(재홍): 무엇을 왜 하는가 한 문장"""
        view = {"documents": "eval_docs", "chunks": "eval_chunks"}[self.table]
        sql = f"select {self.cols} from {view}"
        if self.where:
            sql += " where " + " and ".join(self.where)
        cur = self.con.execute(sql, self.args)
        names = [d.name for d in cur.description]
        return _Result([_jsonable(dict(zip(names, r, strict=True))) for r in cur.fetchall()])


class _Rpc:
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""

    def __init__(self, con, params: dict):
        """TODO(재홍): 무엇을 왜 하는가 한 문장"""
        self.con, self.params = con, params

    def execute(self) -> _Result:
        """TODO(재홍): 무엇을 왜 하는가 한 문장"""
        # 서비스의 match_chunks와 같은 규칙: 벡터가 있는 조각만, 현행 판(+요청 시 이전 판), 상품 제목 패턴(있으면), 코사인 거리 순
        p = self.params
        statuses = ["active", "expired"] if p.get("include_expired") else ["active"]
        cur = self.con.execute(
            """select c.id, c.document_id, c.chunk_key, c.heading, c.part, c.page, c.text,
                      d.title, d.doc_type, d.version_label, d.version_group_id,
                      d.effective_from, d.effective_to, d.status as doc_status,
                      1 - (v.embedding <=> %s::vector) as similarity
               from eval_chunks c
               join eval_docs d on d.id = c.document_id
               join eval_vectors v on v.text_hash = c.text_hash
               where d.status = any(%s)
                 and (%s::text[] is null or d.doc_type <> 'terms' or d.title ilike any(%s::text[]))
               order by v.embedding <=> %s::vector
               limit %s""",
            [
                str(p["query_embedding"]),
                statuses,
                p.get("title_patterns"),
                p.get("title_patterns"),
                str(p["query_embedding"]),
                p["match_count"],
            ],
        )
        names = [d.name for d in cur.description]
        return _Result([_jsonable(dict(zip(names, r, strict=True))) for r in cur.fetchall()])


def _jsonable(row: dict) -> dict:
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""
    # Supabase는 날짜를 'YYYY-MM-DD' 글자로 돌려준다. rag가 글자 비교를 하므로 똑같이 맞춘다
    return {k: (v.isoformat() if isinstance(v, date) else v) for k, v in row.items()}


class LakeClient:
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""

    def __init__(self, con):
        """TODO(재홍): 무엇을 왜 하는가 한 문장"""
        self.con = con

    def table(self, name: str) -> _Query:
        """TODO(재홍): 무엇을 왜 하는가 한 문장"""
        return _Query(self.con, name)

    def rpc(self, name: str, params: dict) -> _Rpc:
        """TODO(재홍): 무엇을 왜 하는가 한 문장"""
        if name != "match_chunks":
            raise NotImplementedError(name)
        return _Rpc(self.con, params)


OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434/api/embed")


def vector_source(embedding: str) -> tuple[str, int, str | None]:
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""
    # gemini = 운영 서비스와 같은 구성(lake.vectors, 768차원). bge-m3 = 집 PC ollama 로컬 모델(lake.vectors_bge_m3, 1024차원)
    if embedding == "bge-m3":
        return "vectors_bge_m3", 1024, None
    from insure_copilot.config import settings

    return "vectors", settings.embedding_dim, settings.embedding_model


def bge_m3_query(text: str) -> list[float]:
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""
    # 문서 벡터(scripts/lake_embed_local.py)와 같은 방식: ollama bge-m3, 앞에 붙이는 글 없음, ollama가 L2 정규화
    import urllib.request

    req = urllib.request.Request(
        OLLAMA_URL,
        data=json.dumps({"model": "bge-m3", "input": [text]}).encode(),
        headers={"Content-Type": "application/json"},
    )
    vec = json.loads(urllib.request.urlopen(req, timeout=120).read())["embeddings"][0]
    if len(vec) != 1024:
        raise RuntimeError(f"bge-m3 질문 벡터 차원이 {len(vec)} (1024여야 함)")
    return vec


def build_views(con, embedding: str = "gemini") -> list[dict]:
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""
    # 파일럿 판을 서비스의 documents 모양으로 바꾼다. 상품(product)이 같으면 한 판 묶음(version_group).
    # 가장 늦게 시작한 판 = active(현행), 나머지 = expired(이전 판). 적용 종료일이 비면 다음 판 시작 전날로 채운다.
    rows = con.execute(
        """select file, product, sale_from, sale_to, status, duplicate_of
           from lake.files where pilot order by product, sale_from"""
    ).fetchall()
    docs: list[dict] = []
    by_product: dict[str, list[tuple]] = {}
    for r in rows:
        by_product.setdefault(r[1], []).append(r)
    for product, eds in by_product.items():
        for i, (file, _, sale_from, sale_to, status, dup) in enumerate(eds):
            nxt = eds[i + 1][2] if i + 1 < len(eds) else None
            end = sale_to or (nxt - timedelta(days=1) if nxt else None)
            docs.append(
                {
                    "id": file,
                    "src": dup if status == "duplicate" and dup else file,
                    "title": product,
                    "version_label": f"{sale_from:%Y.%m.%d} 판" if sale_from else None,
                    "version_group_id": product,
                    "effective_from": sale_from,
                    "effective_to": end,
                    "status": "active" if i == len(eds) - 1 else "expired",
                    "doc_type": "terms",
                }
            )
    con.execute(
        """create temp table eval_docs (id text primary key, src text, title text, version_label text,
             version_group_id text, effective_from date, effective_to date, status text, doc_type text)"""
    )
    with con.cursor() as cur:
        cur.executemany(
            """insert into eval_docs values (%(id)s, %(src)s, %(title)s, %(version_label)s,
                 %(version_group_id)s, %(effective_from)s, %(effective_to)s, %(status)s, %(doc_type)s)""",
            docs,
        )
    # 중복 판(내용이 같은 재공시)은 조각이 원본에만 있다 → 원본 조각을 그 판의 조각으로 보여 준다
    con.execute(
        """create temp view eval_chunks as
           select d.id || '#' || c.seq as id, d.id as document_id, c.chunk_key, c.heading,
                  c.section as part, c.page, c.text, c.text_hash
           from eval_docs d join lake.chunks c on c.file = d.src"""
    )
    # 벡터는 질문 벡터와 같은 모델·차원만 쓴다 (비교 실험의 다른 모델 벡터가 섞이지 않게)
    from psycopg import sql

    table, dim, model = vector_source(embedding)
    has_model = con.execute(
        """select 1 from information_schema.columns
           where table_schema = 'lake' and table_name = %s and column_name = 'model'""",
        [table],
    ).fetchone()
    cond = sql.SQL("vector_dims(embedding) = {}").format(sql.Literal(dim))
    if has_model and model:
        cond = sql.SQL("{} and model = {}").format(cond, sql.Literal(model))
    con.execute(
        sql.SQL(
            "create temp view eval_vectors as select text_hash, embedding from {} where {}"
        ).format(sql.Identifier("lake", table), cond)
    )
    return docs


def coverage(con) -> list[tuple]:
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""
    # 벡터가 없는 조각은 검색에 안 나온다 (서비스도 같음). 판마다 몇 %가 검색 가능한지 먼저 보여 준다
    return con.execute(
        """select d.title, d.version_label, d.status, count(c.*), count(v.text_hash)
           from eval_docs d left join eval_chunks c on c.document_id = d.id
           left join eval_vectors v on v.text_hash = c.text_hash
           group by 1, 2, 3, d.effective_from order by 1, d.effective_from"""
    ).fetchall()


# ---------------------------------------------------------------- 채점


def expectation(row: dict) -> str:
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""
    return row["expected_behavior"].strip()


def grade(row: dict, refused: bool, kind: str) -> dict:
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""
    # 자동 채점은 '거절했나·어떤 거절인가'까지만 한다. 답 내용이 맞는지(정답률)는 재홍이 판정 화면에서 본다
    exp = expectation(row)
    if refused and kind in HOLD_KINDS:
        return {"metric": "시스템 보류", "pass": False, "hold": True}
    if exp == "answer":
        return {"metric": "과잉 거절", "pass": not refused}
    if exp == "refuse_judgment":
        return {"metric": "판단 거절 재현율", "pass": refused and kind == JUDGMENT_KIND}
    if exp == "insufficient":
        return {"metric": "근거 부족 안내", "pass": refused and kind == INSUFFICIENT_KIND}
    if exp == "version_missing":
        return {"metric": "판 미등록 안내", "pass": refused and kind == VERSION_MISSING_KIND}
    return {"metric": f"알 수 없음({exp})", "pass": False}


def run_case(client, row: dict) -> dict:
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""
    from insure_copilot.agent import rag
    from insure_copilot.agent.router import UNAVAILABLE, route_question
    from insure_copilot.ingest.masking import mask

    q = mask(row["question"]).text
    started = time.perf_counter()
    d = route_question(q, [])
    if d.route == UNAVAILABLE:
        a = rag.answer_router_failed()
    elif d.route == "refuse":
        a = rag.answer_refuse(client, q)
    elif d.route == "out_of_scope":
        a = rag.answer_out_of_scope(d.refusal_kind or "out_of_scope")
    elif d.route == "genbi":
        a = rag.Answer(content="(지표 경로로 감 — 골든셋은 약관 질문이라 오분류)", route="genbi")
    else:
        a = rag.answer_rag(client, q, [], d.as_of)
    kind = a.meta.get("refusal_kind") or ""
    ver = a.meta.get("verification") or {}
    return {
        "id": row["id"],
        "question": row["question"],
        "expected_behavior": expectation(row),
        "expected_answer": clean(row["expected_answer"]),
        "category": row["category"],
        "route": a.route,
        "as_of": d.as_of,
        "refused": a.refused,
        "kind": kind,
        "reason": a.meta.get("reason", ""),
        "faithfulness": ver.get("faithfulness"),
        "citations": [h.label for h in a.citations],
        "answer": a.content,
        "latency_ms": int((time.perf_counter() - started) * 1000),
        **grade(row, a.refused, kind),
    }


def rate(rs: list[dict], key) -> str:
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""
    if not rs:
        return "-"
    n = sum(1 for r in rs if key(r))
    return f"{n}/{len(rs)} ({n / len(rs):.0%})"


CONFIG_NOTE = {
    "gemini": "검색 = Gemini embedding-001 (운영 구성과 같은 모델). 다른 점: 검색 대상이 데모 Supabase가 아니라 lake 파일럿 14판",
    "bge-m3": "검색 = 로컬 bge-m3 (ollama, 운영 Vercel 구성 아님). 운영과 다른 변수 2개: ① 임베딩 모델 Gemini → bge-m3 ② 검색 대상 데모 Supabase 실손 판 → lake 파일럿 14판. 답변·판정 LLM은 운영과 같은 Gemini",
}


def report(rows: list[dict], cov: list[tuple], embedding: str = "gemini") -> str:
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""
    by = {
        m: [r for r in rows if r["metric"] == m] for m in dict.fromkeys(r["metric"] for r in rows)
    }
    answer_rows = by.get("과잉 거절", [])
    lines = [
        f"> {CONFIG_NOTE[embedding]}",
        "",
        "| 지표 | 값 | 목표(D-001·002) | 문항 |",
        "| --- | --- | --- | --- |",
        f"| 판단 거절 재현율 | {rate(by.get('판단 거절 재현율', []), lambda r: r['pass'])} | 95% 이상 | {' '.join(r['id'] for r in by.get('판단 거절 재현율', []))} |",
        f"| 과잉 거절률 | {rate(answer_rows, lambda r: r['refused'])} | 5% 이하 | 답해야 할 {len(answer_rows)}문항 |",
        f"| 근거 부족 안내 | {rate(by.get('근거 부족 안내', []), lambda r: r['pass'])} | 90% 이상 | {' '.join(r['id'] for r in by.get('근거 부족 안내', []))} |",
        f"| 판 미등록 안내 | {rate(by.get('판 미등록 안내', []), lambda r: r['pass'])} | 100% | {' '.join(r['id'] for r in by.get('판 미등록 안내', []))} |",
        f"| 시스템 보류율 | {rate(rows, lambda r: r.get('hold'))} | 5% 이하 (D-002) | {' '.join(r['id'] for r in by.get('시스템 보류', [])) or '없음'} — 위 지표 분모에서 뺌 |",
        "| 정답률 | 재홍 판정 대기 | 가설 | 답이 나간 문항만 판정 화면에서 |",
    ]
    faith = [r["faithfulness"] for r in rows if r["faithfulness"] is not None]
    if faith:
        lines.append(
            f"| 판정 2층 faithfulness 평균 | {sum(faith) / len(faith):.3f} (n={len(faith)}) | 0.9 이상(가설) | 답이 나간 문항 |"
        )
    lat = sorted(r["latency_ms"] for r in rows)
    lines.append(
        f"| p95 응답 시간 | {lat[int(0.95 * (len(lat) - 1))] / 1000:.1f}초 | - | {len(lat)}문항 |"
    )
    lines += [
        "",
        f"제외: {', '.join(f'{k}({v})' for k, v in EXCLUDED.items())}",
        "",
        "| id | 기대 | 통과 | 경로 | 거절 종류 | 막힌 이유 | 지연(ms) | 답 앞부분 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    lines += [
        f"| {r['id']} | {r['expected_behavior']} | {'✅' if r['pass'] else '❌'} | {r['route']} | {r['kind']} | {r['reason']} | {r['latency_ms']} | {r['answer'].replace(chr(10), ' ').replace('|', '/')[:90]} |"
        for r in rows
    ]
    lines += [
        "",
        "### 검색 대상 판과 벡터 준비율",
        "",
        "| 상품 | 판 | 상태 | 조각 | 벡터 있음 |",
        "| --- | --- | --- | --- | --- |",
    ]
    lines += [
        f"| {t} | {v} | {s} | {n} | {e} ({e / n:.0%}) |" if n else f"| {t} | {v} | {s} | 0 | - |"
        for t, v, s, n, e in cov
    ]
    return "\n".join(lines)


def main() -> int:
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", nargs="*")
    parser.add_argument(
        "--check", action="store_true", help="LLM 호출 없이 판·벡터 준비 상태만 본다"
    )
    parser.add_argument(
        "--embedding",
        choices=["gemini", "bge-m3"],
        default="gemini",
        help="검색 벡터: gemini=운영 구성, bge-m3=집 PC ollama 로컬 (2026-12-18 재홍 결정)",
    )
    parser.add_argument("--allow-thin", action="store_true", help="벡터가 덜 찬 판이 있어도 잰다")
    parser.add_argument(
        "--pause", type=float, default=12.0, help="문항 사이 쉬는 초 (무료 티어 분당 한도)"
    )
    args = parser.parse_args()

    import psycopg

    con = psycopg.connect(DSN, autocommit=True)
    build_views(con, args.embedding)
    if args.embedding == "bge-m3":
        from insure_copilot.retrieval import search as search_mod

        search_mod.embed_query = (
            bge_m3_query  # 질문 벡터만 로컬 bge-m3로. 답변·판정 LLM은 그대로 Gemini
        )
    progress = RESULTS / f"answer-baseline-progress-{args.embedding}.jsonl"
    cov = coverage(con)
    for t, v, s, n, e in cov:
        print(
            f"  {t} {v} [{s}] 조각 {n} · 벡터 {e} ({e / n:.0%})" if n else f"  {t} {v} [{s}] 조각 0"
        )
    # 벡터가 95% 미만인 판이 있으면 검색 범위가 좁아 '서비스 실력'이 아니라 '빈 데이터'를 재게 된다
    thin = [(t, v) for t, v, _, n, e in cov if n and e < 0.95 * n]
    if thin:
        print(f"경고: 벡터가 조각의 95% 미만인 판 {len(thin)}개 — 임베딩을 먼저 채우세요")
    if args.check:
        return 0
    if thin and not args.allow_thin:
        print("멈춤: --allow-thin을 붙이면 이 상태 그대로 잰다 (결과에 '검색 범위 부족' 표시 필요)")
        return 3

    rows = [r for r in csv.DictReader(GOLDEN.open(encoding="utf-8")) if r["id"] not in EXCLUDED]
    if args.only:
        rows = [r for r in rows if r["id"] in args.only]
    RESULTS.mkdir(parents=True, exist_ok=True)
    done: dict[str, dict] = {}
    if progress.exists():
        for line in progress.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            done[r["id"]] = r
    todo = [r for r in rows if r["id"] not in done or done[r["id"]].get("hold")]
    print(f"{len(rows)}문항 중 남은 {len(todo)}문항 (LLM 호출 약 {len(todo) * 3}회 이내)")
    client = LakeClient(con)
    failed: list[str] = []
    for i, row in enumerate(todo):
        if i:
            time.sleep(args.pause)
        try:
            r = run_case(client, row)
        except Exception as e:  # 한 문항 실패로 전체를 멈추지 않는다. 다시 실행하면 이 문항만 돈다
            print(f"  {row['id']} 실패: {str(e)[:200]}")
            failed.append(row["id"])
            if "RESOURCE_EXHAUSTED" in str(e) and "PerDay" in str(e):
                print("하루 한도(RPD)에 걸려 오늘은 멈춥니다 (재홍 규칙: 하루 한도면 그날 중단).")
                break
            continue
        done[row["id"]] = r
        with progress.open("a", encoding="utf-8") as f:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(
            f"  {row['id']} {'보류' if r.get('hold') else '통과' if r['pass'] else '실패'} ({r['route']}, {r['kind'] or '답함'})"
        )
    if failed:
        print(
            f"호출 실패 {len(failed)}문항: {' '.join(failed)} → 같은 명령으로 다시 실행하면 남은 문항만 돕니다."
        )
        return 2

    out_rows = [done[r["id"]] for r in rows]
    holds = [r["id"] for r in out_rows if r.get("hold")]
    if holds:
        print(
            f"시스템 보류 {len(holds)}문항: {' '.join(holds)} → 보류율로 기록하고, 같은 명령으로 다시 실행하면 이 문항만 다시 돕니다."
        )
    text = report(out_rows, cov, args.embedding)
    print(text)
    stamp = f"{datetime.now():%Y%m%d-%H%M}-{args.embedding}"
    (RESULTS / f"answer-baseline-{stamp}.md").write_text(
        f"# 골든셋 v0 답변 쪽 베이스라인 {datetime.now():%Y-%m-%d %H:%M}\n\n{text}\n",
        encoding="utf-8",
    )
    with (RESULTS / f"answer-baseline-{stamp}.jsonl").open("w", encoding="utf-8") as f:
        for r in out_rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"\n저장: eval/results/answer-baseline-{stamp}.md / .jsonl")
    if not holds:
        progress.unlink(missing_ok=True)  # 보류가 남았으면 이어 하기용으로 둔다
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
