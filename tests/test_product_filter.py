"""실험 ③ 시험 — 질문에서 상품 계열을 알아내는 규칙과, 상품을 모를 때 필터 없이 검색하는 동작을 고정한다."""

import dataclasses

import pytest

from insure_copilot.retrieval import search as S


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("실손 Ⅴ에서 도수치료는 1년에 몇 번까지 보장돼?", ["%실손%"]),
        ("4세대 실손(2107) 비급여 자기부담금 비율이 몇 %야?", ["%실손%"]),
        ("실비 청구 서류 뭐 필요해?", ["%실손%"]),
        ("2107 가입자가 의원에서 도수치료 10만원(비급여) 냈으면 얼마 돌려받아?", ["%실손%"]),
        ("2021년 7월에 가입했어", None),  # 날짜 '2021년 7월'은 코드 2107이 아니다
        ("간편통합암보험은 가입하고 언제부터 암 보장이 시작돼?", ["%암%"]),
        ("이 고객 지난주 암 진단 받았는데 진단비 지급 대상 맞죠?", ["%암%"]),
        ("뉴프리미어종신에서 보험계약대출은 얼마까지 받을 수 있어?", ["%종신%"]),
        ("바로받는연금보험은 연금을 언제부터 받아?", ["%연금%"]),
        # 비교 질문은 두 계열 모두 남긴다
        ("이 고객은 종신 해지하고 바로받는연금으로 갈아타는 게 유리하죠?", ["%종신%", "%연금%"]),
        # 같은 계열 안의 판·세대(2016 Ⅲ vs 2107)는 자르지 않는다
        (
            "2016년에 실손 가입한 고객이랑 2107 가입자, 도수치료 보장 방식이 어떻게 달라?",
            ["%실손%"],
        ),
    ],
)
def test_detects_product_line(question, expected):
    assert S.product_title_patterns(question) == expected


@pytest.mark.parametrize(
    "question",
    [
        "의원에서 도수치료 10만원(비급여) 냈으면 얼마 돌려받아?",  # 상품명 없음
        "청약 철회는 며칠 안에 할 수 있어?",
        "보험료 납입 면제 조건 알려줘",
        "암호 바꾸는 법",  # '암'만으로는 계열로 보지 않는다
    ],
)
def test_unknown_product_means_no_filter(question):
    assert S.product_title_patterns(question) is None


class _Client:
    def __init__(self):
        self.params = None

    def rpc(self, name, params):
        self.params = params
        return self

    def execute(self):
        return type("R", (), {"data": []})()


def test_search_sends_patterns_only_when_given(monkeypatch):
    monkeypatch.setattr(S, "embed_query", lambda q: [0.0])
    c = _Client()
    S.search(c, "q", k=5)
    assert "title_patterns" not in c.params  # 옛 match_chunks(인자 3개)와도 그대로 동작
    S.search(c, "q", k=5, title_patterns=["%실손%"])
    assert c.params["title_patterns"] == ["%실손%"]


def test_answer_refuse_off_by_default_sends_no_patterns(monkeypatch):
    from insure_copilot.agent import rag

    monkeypatch.setattr(S, "embed_query", lambda q: [0.0])
    monkeypatch.setattr(rag, "settings", dataclasses.replace(rag.settings, product_filter=False))
    c = _Client()
    try:
        rag.answer_refuse(c, "실손 이 고객 보험금 나와요?")
    except Exception:
        pass
    assert c.params is not None and "title_patterns" not in c.params


def test_answer_refuse_filter_on_sends_patterns(monkeypatch):
    from insure_copilot.agent import rag

    monkeypatch.setattr(S, "embed_query", lambda q: [0.0])
    monkeypatch.setattr(rag, "settings", dataclasses.replace(rag.settings, product_filter=True))
    c = _Client()
    try:
        rag.answer_refuse(c, "실손 이 고객 보험금 나와요?")
    except Exception:
        pass
    assert c.params["title_patterns"] == ["%실손%"]
