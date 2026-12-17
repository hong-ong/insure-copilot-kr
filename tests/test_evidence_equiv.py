"""요약표 짝 판정(evidence_equiv_v0.csv)을 검색 채점에 반영하는 규칙을 고정한다."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import golden_retrieval_baseline as g  # noqa: E402


def _csv(tmp_path, body):
    p = tmp_path / "e.csv"
    p.write_text("id,summary_key,equiv_keys,no_pair,note\n" + body, encoding="utf-8")
    return p


def test_pairs_join_summary_group_and_mark_firm(tmp_path):
    eq = g.load_equiv(_csv(tmp_path, "G17,앞부분#7,주계약|제3조-1;주계약|제6조,0,\n"))
    row = {"evidence_ids": "앞부분#7", **{"evidence_equiv": eq["G17"]["pairs"]}}
    row["_equiv_judged"] = eq["G17"]["judged"]
    assert g.gold_groups(row) == [{"앞부분#7", "주계약|제3조-1", "주계약|제6조"}]
    assert not g.is_provisional(row)


def test_no_pair_is_firm_with_summary_only(tmp_path):
    eq = g.load_equiv(_csv(tmp_path, "G03,앞부분#7,,1,요약표에만 있음\n"))
    row = {
        "evidence_ids": "앞부분#7",
        "evidence_equiv": eq["G03"]["pairs"],
        "_equiv_judged": eq["G03"]["judged"],
    }
    assert g.gold_groups(row) == [{"앞부분#7"}]
    assert not g.is_provisional(row)


def test_unjudged_summary_key_stays_provisional(tmp_path):
    eq = g.load_equiv(_csv(tmp_path, "G20,앞부분#8,주계약|제6조,0,\n"))
    row = {
        "evidence_ids": "앞부분#8;앞부분#7",
        "evidence_equiv": eq["G20"]["pairs"],
        "_equiv_judged": eq["G20"]["judged"],
    }
    assert g.is_provisional(row)  # 앞부분#7은 아직 판정 전
    assert g.is_provisional({"evidence_ids": "앞부분#6;주계약|제1조"})
    assert not g.is_provisional({"evidence_ids": "주계약|제19조"})


def test_missing_file_means_no_judgments(tmp_path):
    assert g.load_equiv(tmp_path / "없음.csv") == {}
