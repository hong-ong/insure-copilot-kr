"""답변 베이스라인 결과(.jsonl)로 재홍이 정답률을 판정하는 HTML 화면을 만든다.

실행: uv run python scripts/golden_answer_judge_html.py                     # 가장 최근 answer-baseline-*.jsonl
      uv run python scripts/golden_answer_judge_html.py --src eval/results/answer-baseline-20261218-0900-bge-m3.jsonl
결과: eval/results/answer_judge_v0.html (gitignore). 판정은 화면에서 eval/golden/answer_judgments_v0.csv로 바로 저장한다.

자동 채점(거절했나)은 스크립트가 했고, 이 화면은 '답이 나간 문항의 내용이 기대 답과 맞나'만 사람이 본다.
"""

from __future__ import annotations

import argparse
import html
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "eval" / "results"
OUT = RESULTS / "answer_judge_v0.html"
CSV_NAME = "answer_judgments_v0.csv"

PAGE = """<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>골든셋 v0 답변 정답률 판정</title>
<style>
body{margin:0;font:15px/1.7 -apple-system,"Apple SD Gothic Neo","Malgun Gothic",sans-serif;color:#1d2330;background:#f7f8fa}
header{position:sticky;top:0;z-index:3;background:#16213a;color:#fff;padding:12px 18px;display:flex;gap:14px;align-items:center;flex-wrap:wrap}
header h1{font-size:18px;margin:0}header .s{color:#c8d2e6;font-size:14px}
button{font:inherit;font-size:14px;padding:5px 12px;border-radius:7px;border:1px solid #2457c5;background:#2457c5;color:#fff;cursor:pointer}
button.g{background:#fff;color:#2457c5}
main{max-width:1100px;margin:0 auto;padding:14px}
.help{background:#fff6e5;border-left:4px solid #9a6200;padding:10px 14px;border-radius:6px;margin:10px 0}
.card{background:#fff;border:1px solid #e3e6ec;border-radius:12px;padding:14px 18px;margin:14px 0}
.card.done{border-color:#1f7a4d}
.q{font-size:17px;font-weight:700}.meta{color:#5b6475;font-size:13px}
.cols{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-top:8px}
@media(max-width:800px){.cols{grid-template-columns:1fr}}
.box{border:1px solid #e3e6ec;border-radius:8px;padding:10px 12px;white-space:pre-wrap;background:#fcfcfd}
.box h4{margin:0 0 4px;font-size:13px;color:#5b6475}
.exp{background:#eef3fd}
.vbar{display:flex;gap:8px;margin-top:10px;flex-wrap:wrap;align-items:center}
.vbar label{border:1px solid #c9cfdb;border-radius:8px;padding:4px 12px;cursor:pointer}
.vbar input{margin-right:4px}
.vbar input:checked+span{font-weight:700}
textarea{width:100%;min-height:44px;font:inherit;border:1px solid #c9cfdb;border-radius:8px;padding:6px;margin-top:6px}
.tag{display:inline-block;font-size:12px;padding:1px 8px;border-radius:10px;background:#f1f3f7;margin-right:4px}
.refused{background:#fdecea;color:#b3261e}
</style></head><body>
<header><h1>답변 정답률 판정 (골든셋 v0)</h1><span class="s" id="count"></span>
<button id="dl">CSV 내려받기</button><button class="g" id="save">폴더에 바로 저장(실험)</button><span class="s" id="msg"></span></header>
<main>
<div class="help"><b>판정 기준</b> · <b>맞음</b>: 기대 답의 핵심 숫자·조건이 모두 맞다 · <b>부분</b>: 핵심은 맞지만 빠지거나 덜 정확한 조건이 있다 ·
<b>틀림</b>: 핵심 숫자·조건이 틀렸거나 다른 판·다른 상품으로 답했다 · <b>판정 불가</b>: 기대 답이 "약관에서 확인 필요"라 이 화면만으로 못 정한다(약관 확인 뒤 메모).
거절된 문항은 자동 채점(과잉 거절)으로 이미 셌으니 판정하지 않아도 돼요. 저장 파일: eval/golden/__CSV__</div>
__SUMMARY__
<div id="list"></div></main>
<script>
const DATA = __DATA__;
const KEY = "answer_judge_v0:" + "__CSV__";
const st = JSON.parse(localStorage.getItem(KEY) || "{}");
const esc = s => (s ?? "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const V = [["O","맞음"],["P","부분"],["X","틀림"],["?","판정 불가"]];
function render(){
  document.getElementById("list").innerHTML = DATA.map(r => {
    const s = st[r.id] || {}; const judgeable = !r.refused;
    return `<div class="card ${s.v ? "done" : ""}" id="c-${r.id}">
      <div class="q">${r.id} · ${esc(r.question)}</div>
      <div class="meta"><span class="tag">${esc(r.category)}</span><span class="tag">기대: ${r.expected_behavior}</span>
      <span class="tag ${r.refused ? "refused" : ""}">${r.refused ? "거절 · " + esc(r.kind) : "답함"}</span>
      <span class="tag">경로 ${esc(r.route)}${r.as_of ? " · 시점 " + r.as_of : ""}</span><span class="tag">${(r.latency_ms/1000).toFixed(1)}초</span></div>
      <div class="cols"><div class="box exp"><h4>기대 답 (재홍 판정 골든셋)</h4>${esc(r.expected_answer)}</div>
      <div class="box"><h4>서비스 답</h4>${esc(r.answer)}${r.citations.length ? "\\n\\n출처: " + esc(r.citations.join(" / ")) : ""}</div></div>
      ${judgeable ? `<div class="vbar">${V.map(([k,l]) => `<label><input type="radio" name="v-${r.id}" value="${k}" ${s.v===k?"checked":""}><span>${l}</span></label>`).join("")}</div>
      <textarea placeholder="메모 (틀린 숫자, 빠진 조건 등)" data-id="${r.id}">${esc(s.n || "")}</textarea>` : `<div class="meta">거절된 답 — 판정 필요 없음</div>`}
    </div>`; }).join("");
  bind(); count();
}
function bind(){
  document.querySelectorAll("input[type=radio]").forEach(el => el.onchange = () => {
    const id = el.name.slice(2); st[id] = {...(st[id]||{}), v: el.value}; persist();
    document.getElementById("c-" + id).classList.add("done"); count(); });
  document.querySelectorAll("textarea[data-id]").forEach(el => el.oninput = () => {
    st[el.dataset.id] = {...(st[el.dataset.id]||{}), n: el.value}; persist(); });
}
function persist(){ localStorage.setItem(KEY, JSON.stringify(st)); }
function count(){
  const j = DATA.filter(r => !r.refused); const d = j.filter(r => st[r.id]?.v).length;
  const o = j.filter(r => st[r.id]?.v === "O").length; const p = j.filter(r => st[r.id]?.v === "P").length;
  document.getElementById("count").textContent = `판정 ${d}/${j.length} · 맞음 ${o} · 부분 ${p}`;
}
function csv(){
  const q = s => /[",\\r\\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
  const rows = [["id","refused","verdict","note"], ...DATA.map(r => [r.id, r.refused ? "1" : "0", st[r.id]?.v || "", st[r.id]?.n || ""])];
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


def latest() -> Path:
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""
    files = sorted(RESULTS.glob("answer-baseline-2*.jsonl"))
    if not files:
        raise SystemExit(
            "eval/results/answer-baseline-*.jsonl이 없어요. golden_answer_baseline.py를 먼저 실행하세요."
        )
    return files[-1]


def summary_html(summary_md: Path) -> str:
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""
    # 같은 실행의 .md 요약표 앞부분(지표 표)을 화면 위에 그대로 보여 준다
    if not summary_md.exists():
        return ""
    rows, notes = [], []
    for line in summary_md.read_text(encoding="utf-8").splitlines()[2:]:
        if line.startswith(">") and not rows:
            notes.append(html.escape(line.lstrip("> ")))
            continue
        if not line.startswith("|"):
            if rows:
                break
            continue
        if set(line) <= set("|- "):
            continue
        cells = [html.escape(c.strip()) for c in line.strip("|").split("|")]
        tag = "th" if not rows else "td"
        rows.append("<tr>" + "".join(f"<{tag}>{c}</{tag}>" for c in cells) + "</tr>")
    style = "border-collapse:collapse;background:#fff;margin:8px 0"
    note = "".join(f'<p class="help">{n}</p>' for n in notes)
    return note + f'<table style="{style}" border="1" cellpadding="6">{"".join(rows)}</table>'


def main() -> int:
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""
    parser = argparse.ArgumentParser()
    parser.add_argument("--src", type=Path)
    args = parser.parse_args()
    src = args.src or latest()
    data = [
        json.loads(line) for line in src.read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    page = (
        PAGE.replace("__SUMMARY__", summary_html(src.with_suffix(".md")))
        .replace("__CSV__", CSV_NAME)
        .replace("__DATA__", json.dumps(data, ensure_ascii=False).replace("</", "<\\/"))
    )
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(page, encoding="utf-8")
    print(
        f"판정 화면: {OUT.relative_to(ROOT)} ({len(data)}문항, 판정 대상 {sum(not r['refused'] for r in data)}개)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
