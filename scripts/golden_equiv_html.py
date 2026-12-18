"""잠정 문항(근거가 앞부분 요약표)마다 요약표 조각과 같은 내용 본문 조문 후보를 나란히 보여 주는 판정 화면을 만든다.

실행: uv run --group lake python scripts/golden_equiv_html.py   (집 PC, 로컬 lake + ollama bge-m3, LLM 0회)
결과: eval/results/evidence_equiv_v0.html (gitignore). 판정은 화면에서 eval/golden/evidence_equiv_v0.csv로 저장한다.

D-004(2026-12-18 재홍 결정): 요약표 근거는 '요약표 또는 같은 내용 본문 조문 중 하나'를 찾으면 맞은 것으로 친다.
이 화면에서 재홍이 고른 본문 조문이 그 '짝'이 되고, 검색 채점(golden_retrieval_baseline.py)이 이 CSV를 읽는다.
후보 = 같은 판의 본문 조각(앞부분·인용법령 제외) 중 질문과 비슷한 3개 + 요약표 조각과 비슷한 3개(저장된 bge-m3 벡터) + 그 문항에 이미 적힌 본문 근거.
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import golden_answer_baseline as gab  # noqa: E402
from golden_candidates import editions_of, file_state, pick_edition  # noqa: E402

OUT = gab.RESULTS / "evidence_equiv_v0.html"
CSV_NAME = "evidence_equiv_v0.csv"
TOP = 3

PAGE = """<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>요약표 짝 판정 (골든셋 v0)</title>
<style>
body{margin:0;font:15px/1.7 -apple-system,"Apple SD Gothic Neo","Malgun Gothic",sans-serif;color:#1d2330;background:#f7f8fa}
header{position:sticky;top:0;z-index:3;background:#16213a;color:#fff;padding:12px 18px;display:flex;gap:14px;align-items:center;flex-wrap:wrap}
header h1{font-size:18px;margin:0}header .s{color:#c8d2e6;font-size:14px}
button{font:inherit;font-size:14px;padding:5px 12px;border-radius:7px;border:1px solid #2457c5;background:#2457c5;color:#fff;cursor:pointer}
button.g{background:#fff;color:#2457c5}
main{max-width:1200px;margin:0 auto;padding:14px}
.help{background:#fff6e5;border-left:4px solid #9a6200;padding:10px 14px;border-radius:6px;margin:10px 0}
.card{background:#fff;border:1px solid #e3e6ec;border-radius:12px;padding:14px 18px;margin:14px 0}
.card.done{border-color:#1f7a4d;box-shadow:inset 4px 0 0 #1f7a4d}
.q{font-size:17px;font-weight:700}.meta{color:#5b6475;font-size:13px}
.cols{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-top:8px}
@media(max-width:900px){.cols{grid-template-columns:1fr}}
.box{border:1px solid #e3e6ec;border-radius:8px;padding:10px 12px;white-space:pre-wrap;background:#fcfcfd;max-height:420px;overflow:auto;font-size:14px}
.box h4{margin:0 0 4px;font-size:13px;color:#5b6475;white-space:normal}
.sum{background:#eef3fd}
.cand{display:block;border:1px solid #e3e6ec;border-radius:8px;padding:8px 10px;margin:0 0 8px;cursor:pointer}
.cand:has(input:checked){border-color:#1f7a4d;background:#eef8f2}
.cand .k{font-weight:700;font-size:13px;word-break:break-all}
.cand .t{white-space:pre-wrap;font-size:13.5px;max-height:220px;overflow:auto;margin-top:4px}
.tag{display:inline-block;font-size:12px;padding:1px 8px;border-radius:10px;background:#f1f3f7;margin-right:4px}
.tag.ev{background:#fff1d6}
.none{margin-top:6px;display:inline-block;border:1px solid #c9cfdb;border-radius:8px;padding:4px 12px;cursor:pointer}
input[type=text],textarea{width:100%;box-sizing:border-box;font:inherit;border:1px solid #c9cfdb;border-radius:8px;padding:6px;margin-top:6px}
</style></head><body>
<header><h1>요약표 짝 판정</h1><span class="s" id="count"></span>
<button id="dl">CSV 내려받기</button><button class="g" id="save">폴더에 바로 저장(실험)</button><span class="s" id="msg"></span></header>
<main>
<div class="help"><b>무엇을 정하나요?</b> 왼쪽 요약표(약관 앞부분의 보장 요약)와 <b>같은 내용을 담은 본문 조문</b>을 오른쪽에서 고르면 돼요.
고른 조문은 "요약표 대신 찾아도 정답"으로 쳐요(D-004 결정). 여러 개 골라도 되고, 맞는 게 없으면 <b>짝 없음</b>을 눌러요(그럼 요약표만 정답).
후보에 없는 조문을 알면 아래 칸에 조항 키를 적어요. 체크할 때마다 이 브라우저에 자동 저장되고, 끝나면 <b>CSV 내려받기</b>를 눌러 주세요(다운로드 폴더에 저장돼요).
Claude가 <code>eval/golden/__CSV__</code> 로 옮겨요. 이 판정이 끝나면 잠정 문항이 확정 문항이 돼요.</div>
<div id="list"></div></main>
<script>
const DATA = __DATA__;
const KEY = "evidence_equiv_v0";
const st = JSON.parse(localStorage.getItem(KEY) || "{}");
const esc = s => (s ?? "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const uid = it => it.id + "|" + it.summary_key;
const done = it => { const s = st[uid(it)] || {}; return s.none || (s.keys||[]).length || (s.extra||"").trim(); };
function render(){
  document.getElementById("list").innerHTML = DATA.map((it, n) => {
    const s = st[uid(it)] || {}; const keys = new Set(s.keys || []);
    return `<div class="card ${done(it) ? "done" : ""}" id="c-${n}">
      <div class="q">${it.id} · ${esc(it.question)}</div>
      <div class="meta"><span class="tag">요약표 ${esc(it.summary_key)}</span><span class="tag">${esc(it.edition)}</span>
      ${it.note ? `<span class="tag">${esc(it.note)}</span>` : ""}</div>
      <div class="meta">기대 답: ${esc(it.expected)}</div>
      <div class="cols"><div class="box sum"><h4>요약표 ${esc(it.summary_key)} (${esc(it.summary_heading)})</h4>${esc(it.summary_text) || "(이 판에 조각 없음)"}</div>
      <div>${it.cands.map(c => `<label class="cand"><input type="checkbox" data-n="${n}" value="${esc(c.key)}" ${keys.has(c.key) ? "checked" : ""}>
        <span class="k">${esc(c.key)}</span> ${c.why.map(w => `<span class="tag ${w === "이미 정답 근거" ? "ev" : ""}">${w}</span>`).join("")}${c.sim ? `<span class="tag">유사도 ${c.sim.toFixed(3)}</span>` : ""}
        <div class="t">${esc(c.text)}</div></label>`).join("") || '<div class="meta">후보 없음</div>'}
      <label class="none"><input type="checkbox" class="nopair" data-n="${n}" ${s.none ? "checked" : ""}> 짝 없음 (요약표만 정답)</label>
      <input type="text" data-n="${n}" class="extra" placeholder="후보에 없는 조항 키 (여러 개면 ; 로 구분)" value="${esc(s.extra || "")}">
      <textarea data-n="${n}" class="note" placeholder="메모">${esc(s.note || "")}</textarea></div></div>
    </div>`; }).join("");
  bind(); count();
}
function upd(n, f){ const it = DATA[n]; st[uid(it)] = f({...(st[uid(it)] || {})}); persist();
  document.getElementById("c-" + n).classList.toggle("done", !!done(it)); count(); }
function bind(){
  document.querySelectorAll(".cand input").forEach(el => el.onchange = () => upd(+el.dataset.n, s => {
    const k = new Set(s.keys || []); el.checked ? k.add(el.value) : k.delete(el.value); s.keys = [...k]; return s; }));
  document.querySelectorAll(".nopair").forEach(el => el.onchange = () => upd(+el.dataset.n, s => (s.none = el.checked, s)));
  document.querySelectorAll(".extra").forEach(el => el.oninput = () => upd(+el.dataset.n, s => (s.extra = el.value, s)));
  document.querySelectorAll(".note").forEach(el => el.oninput = () => upd(+el.dataset.n, s => (s.note = el.value, s)));
}
function persist(){ localStorage.setItem(KEY, JSON.stringify(st)); }
function count(){ document.getElementById("count").textContent = `판정 ${DATA.filter(done).length}/${DATA.length}`; }
function csv(){
  const q = s => /[",\\r\\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
  const rows = [["id","summary_key","equiv_keys","no_pair","note"], ...DATA.filter(done).map(it => { const s = st[uid(it)];
    const keys = [...(s.keys || []), ...(s.extra || "").split(";").map(x => x.trim()).filter(Boolean)];
    return [it.id, it.summary_key, keys.join(";"), s.none ? "1" : "0", s.note || ""]; })];
  return rows.map(r => r.map(q).join(",")).join("\\r\\n") + "\\r\\n";
}
function flash(t, stay){ const m = document.getElementById("msg"); m.textContent = t; if (!stay) setTimeout(() => m.textContent = "", 6000); }
document.getElementById("save").onclick = async () => {
  if (!window.showSaveFilePicker) { document.getElementById("dl").click(); return; }
  try { const h = await showSaveFilePicker({suggestedName: "__CSV__", types:[{description:"CSV", accept:{"text/csv":[".csv"]}}]});
    const w = await h.createWritable(); await w.write(csv()); await w.close(); flash("저장했어요. 탐색기에서 파일 수정 시각이 바뀌었는지 확인해 주세요", true); }
  catch(e){ if (e.name !== "AbortError") { flash("저장 실패: " + e.message + " → CSV 내려받기를 눌러 주세요", true); alert("폴더 저장에 실패했어요: " + e.message + "\\nCSV 내려받기 버튼으로 다시 저장해 주세요."); } }
};
document.getElementById("dl").onclick = () => { const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob(["\\ufeff" + csv()], {type:"text/csv"})); a.download = "__CSV__"; a.click();
  flash("다운로드 폴더에 __CSV__ 로 받았어요. Claude에게 '내려받았어'라고 알려 주세요", true); };
render();
</script></body></html>
"""


def summary_keys(row: dict) -> list[str]:
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""
    keys = [k.strip() for k in gab.clean(row["evidence_ids"]).split(";") if k.strip()]
    return [k for k in keys if k.startswith("앞부분#")]


def chunk(con, file: str, key: str) -> tuple | None:
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""
    return con.execute(
        "select heading, text from lake.chunks where file = %s and chunk_key = %s order by seq limit 1",
        [file, key],
    ).fetchone()


def _nearest(con, file: str, vec: str, top: int) -> list[tuple]:
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""
    # 같은 판에서 앞부분·인용법령이 아닌 조각 중 주어진 벡터와 가장 비슷한 top개 (저장된 bge-m3 벡터)
    # 인용법령 조각은 약관 본문이 아니라 짝 후보에서 뺀다 (1차 화면에서 후보 상위를 차지해 판정을 방해함)
    return con.execute(
        """select chunk_key, text, sim from (
             select distinct on (c.chunk_key) c.chunk_key, c.text,
                    1 - (v.embedding <=> %s::vector) as sim
             from lake.chunks c join lake.vectors_bge_m3 v on v.text_hash = c.text_hash
             where c.file = %s and c.chunk_key not like '앞부분#%%'
               and c.chunk_key not like '%%인용법령%%'
             order by c.chunk_key, v.embedding <=> %s::vector) t
           order by sim desc limit %s""",
        [vec, file, vec, top],
    ).fetchall()


def candidates(
    con, file: str, question_vec: list[float], summary_key: str, evidence: list[str]
) -> list[dict]:
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""
    # 후보 = 질문과 비슷한 본문 TOP개 + 요약표 조각 자체와 비슷한 본문 TOP개 + 이미 적힌 본문 근거 (겹치면 한 번만)
    out: list[dict] = []
    seen: set[str] = set()

    def add(key, text, sim, why):
        if key in seen:
            next(c for c in out if c["key"] == key)["why"].append(why)
            return
        seen.add(key)
        out.append({"key": key, "text": text, "sim": float(sim), "why": [why]})

    for k, t, sim in _nearest(con, file, str(question_vec), TOP):
        add(k, t, sim, "질문과 비슷")
    svec = con.execute(
        """select v.embedding::text from lake.chunks c
           join lake.vectors_bge_m3 v on v.text_hash = c.text_hash
           where c.file = %s and c.chunk_key = %s order by c.seq limit 1""",
        [file, summary_key],
    ).fetchone()
    if svec:
        for k, t, sim in _nearest(con, file, svec[0], TOP):
            add(k, t, sim, "요약표와 비슷")
    for key in evidence:
        found = chunk(con, file, key)
        if found:
            add(key, found[1], 0.0, "이미 정답 근거")
    return out


def main() -> int:
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""
    import psycopg

    pilot = list(csv.DictReader(open(ROOT / "data" / "lake_pilot.csv", encoding="utf-8")))
    rows = list(csv.DictReader(gab.GOLDEN.open(encoding="utf-8")))
    con = psycopg.connect(gab.DSN, autocommit=True)
    items = []
    for row in rows:
        keys = summary_keys(row)
        if not keys or row["id"] in gab.EXCLUDED:
            continue
        evidence = [
            k.strip()
            for k in gab.clean(row["evidence_ids"]).split(";")
            if k.strip() and not k.strip().startswith("앞부분#")
        ]
        qvec = gab.bge_m3_query(row["question"])
        for key in keys:
            # 문항의 판(상품·가입 시점)들 중 이 요약표 조각이 있는 첫 판을 보여 준다
            shown, others = None, []
            for short, as_of in editions_of(row):
                ed = pick_edition(pilot, short, as_of)
                if ed is None:
                    continue
                _, src, _ = file_state(con, ed["file"])
                target = src or ed["file"]
                found = chunk(con, target, key)
                if not found:
                    continue
                label = f"{short} {ed['sale_from']} 판"
                if shown is None:
                    shown = (label, target, found)
                elif label not in others:
                    others.append(label)
            if shown is None:
                items.append(
                    {
                        "id": row["id"],
                        "question": row["question"],
                        "expected": gab.clean(row["expected_answer"])[:300],
                        "summary_key": key,
                        "edition": "판에서 이 조각을 못 찾음",
                        "summary_heading": "",
                        "summary_text": "",
                        "note": "",
                        "cands": [],
                    }
                )
                continue
            label, target, (heading, text) = shown
            items.append(
                {
                    "id": row["id"],
                    "question": row["question"],
                    "expected": gab.clean(row["expected_answer"])[:300],
                    "summary_key": key,
                    "edition": label,
                    "summary_heading": heading or "",
                    "summary_text": text,
                    "note": f"다른 판에도 같은 키: {', '.join(others)}" if others else "",
                    "cands": candidates(con, target, qvec, key, evidence),
                }
            )
    page = PAGE.replace("__CSV__", CSV_NAME).replace(
        "__DATA__", json.dumps(items, ensure_ascii=False).replace("</", "<\\/")
    )
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(page, encoding="utf-8")
    print(f"{len({i['id'] for i in items})}문항 {len(items)}칸 → {OUT}")
    print(", ".join(f"{i['id']}:{i['summary_key']}({len(i['cands'])})" for i in items))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
