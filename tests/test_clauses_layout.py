"""조항 분할(clauses)·PDF 행 정리(layout) 회귀 테스트 — 2026-12-08 0번 재파싱 전 고친 사례 (네트워크 없이 돈다)."""

from insure_copilot.ingest import clauses, layout


def _rider(name: str, body: str) -> str:
    """특약 하나를 통합약관 모양(적용 안내문 → 약관 제목 → 제1관 → 제1조(목적))으로 만든다."""
    return (
        f"이 특약의 약관은 {name}을 선택하여 가입한 경우에 한하여 적용합니다.\n\n"
        f"{name} 약관\n제1관 목적 및 용어의 정의\n"
        "제1조(목적)\n이 특약은 보험계약자와 회사 사이에 체결됩니다.\n" + body
    )


def _doc(
    main_body: str, rider_body: str = "제2조(보장)\n회사는 보험금을 지급합니다.\n", first: int = 1
) -> str:
    """주계약 + 특약 하나짜리 통합약관 글. first는 주계약 첫 조 번호 (앞 조들은 생략했다는 뜻)."""
    main = (
        f"무배당 가온종신보험 약관\n제1관 목적\n제{first}조(목적)\n이 계약은 회사와 체결됩니다.\n"
        + main_body
    )
    return main + "\n" + _rider("무배당가온입원특약", rider_body)


def _articles(chunks, section):
    """구획 하나에서 조 번호를 나온 순서대로 (중복 없이) 모은다."""
    out = []
    for c in chunks:
        if c.section == section and c.article_no and c.article_no not in out:
            out.append(c.article_no)
    return out


def test_two_line_bracket_title_is_an_article():
    # 실손Ⅲ 2016판 제28조: [ ] 제목이 두 줄에 걸쳐 끝난다 → 예전에는 제27조에 합쳐졌다
    body = (
        "제27조 [보험료의 납입이 연체되는 경우 납입최고(독촉)와 계약의 해지]\n"
        "① 계약자가 보험료를 내지 않으면 회사는 독촉합니다.\n"
        "제28조 [“보험료의 납입연체로 인한 해지계약”의 부활(효력회\n"
        "복)]\n"
        "① 계약자는 2년 이내에 부활을 청약할 수 있습니다.\n"
        "제29조 [“강제집행 등으로 인한 해지계약”의 특별부활(효력회복)]\n"
        "① 회사는 특별부활을 승낙합니다.\n"
    )
    chunks = clauses.split_clauses(_doc(body, first=26), [0])
    arts = _articles(chunks, "주계약")
    assert arts == ["제26조", "제27조", "제28조", "제29조"]
    c28 = next(c for c in chunks if c.article_no == "제28조")
    assert "부활(효력회복)" in c28.article_title and "2년 이내" in c28.text
    assert "2년 이내" not in next(c for c in chunks if c.article_no == "제27조").text


def test_longest_chain_keeps_articles_after_quoted_law_line():
    # 제22조 본문 속 줄 첫머리 법령 인용 "제27조(요양기관)"을 먼저 잡으면 23~26조를 놓친다
    body = (
        "제22조(보험나이)\n① 보험나이는 계약일 기준입니다.\n제27조(요양기관)\n법령 인용 글입니다.\n"
    )
    body += "".join(f"제{n}조(조항{n})\n조항 {n}의 본문입니다.\n" for n in range(23, 27))
    body += "제42조(요양기관)\n국민건강보험법 인용입니다.\n제27조(소멸)\n계약이 소멸합니다.\n"
    arts = _articles(clauses.split_clauses(_doc(body, first=21), [0]), "주계약")
    assert arts == ["제21조", "제22조", "제23조", "제24조", "제25조", "제26조", "제27조"]


def test_appendix_chunks_carry_appendix_number():
    rider = "제2조(보장)\n회사는 (별표1)에 따라 지급합니다.\n(별표1) 보험금 지급기준표\n구분 | 지급금액\n입원 | 3만원\n"
    chunks = clauses.split_clauses(_doc("", rider), [0])
    table = [c for c in chunks if c.part == "별표"]
    assert table and all(c.article_no == "별표1" for c in table)
    assert table[0].section == "무배당가온입원특약"


def test_bare_rider_preamble_makes_no_chunk():
    chunks = clauses.split_clauses(_doc(""), [0])
    assert not any("머리" in c.chunk_key for c in chunks)
    assert all(c.article_no for c in chunks if c.part in ("주계약", "특약"))


def test_law_appendix_split_by_law_article():
    rider = (
        "제2조(보장)\n회사는 보험금을 지급합니다.\n"
        "▪ 아래 법령은 약관에서 인용된 법령으로 고객의 이해를 돕기 위해 마련되었습니다.\n"
        "제1관 감염병의 예방 및 관리에 관한 법률\n"
        "제2조(정의)\n이 법에서 사용하는 용어의 뜻은 다음과 같다.\n"
        "제16조의2(감염병병원체 확인기관)\n① 다음 각 호의 기관은 확인할 수 있다.\n"
        "제2관 의료법\n제3조(의료기관)\n① 이 법에서 의료기관이란 의료인이 의료업을 하는 곳을 말한다.\n"
    )
    chunks = clauses.split_clauses(_doc("", rider), [0])
    law = [c for c in chunks if c.part == "부록"]
    assert [c.article_no for c in law] == ["제2조", "제16조의2", "제3조"]
    assert law[0].chapter == "제1관 감염병의 예방 및 관리에 관한 법률"
    assert law[2].chapter == "제2관 의료법" and "의료법 제3조(의료기관)" in law[2].heading
    assert not any(
        "인용된 법령으로" in c.text for c in law
    )  # 안내문만 있는 앞부분은 조각을 안 만든다


def test_flat_reference_line_is_not_an_article():
    # 표 칸의 "제7조(…)제3항에 따라" 줄을 조 시작으로 보면 조각 경계가 틀린다 (눈 검수 Q05)
    text = (
        "제1조(목적)\n이 약관은 목적을 정합니다.\n"
        "제2조(정의)\n① 용어를 정의합니다.\n② 다음과 같습니다.\n"
        "제7조(보험금 지급)제3항에 따라 지급하는 금액\n"
        "제3조(지급)\n회사는 지급합니다.\n"
    )
    arts = [c.article_no for c in clauses.split_clauses(text, [0])]
    assert "제7조" not in arts and arts[-1] == "제3조"


def test_clean_pages_removes_margin_page_numbers_and_running_headers():
    head = ("무배당 가온종신보험 약관", 0.03, 0.05)
    pages = []
    for p in range(1, 5):
        pages.append(
            [head, ("제3조(보장)", 0.2, 0.22), ("같은 본문 줄", 0.5, 0.52), (str(p), 0.95, 0.97)]
        )
    out = layout.clean_pages(pages)
    assert out[0] == ["제3조(보장)", "같은 본문 줄"]  # 여백의 머리글·쪽번호만 지운다


def test_clean_pages_keeps_running_title_before_new_section():
    # 특약 첫 쪽의 제목은 머리글과 글이 같아도 바로 아래 "제1관"이 있으면 남긴다 (구획 이름을 찾는 데 쓴다)
    pages = [[("가온입원특약 약관", 0.03, 0.05), ("본문", 0.5, 0.52)] for _ in range(3)]
    pages.append(
        [("가온입원특약 약관", 0.03, 0.05), ("제1관 목적", 0.08, 0.09), ("본문", 0.5, 0.52)]
    )
    out = layout.clean_pages(pages)
    assert out[0] == ["본문"] and out[3][0] == "가온입원특약 약관"


def test_collapse_repeated_overprinted_lines():
    rows = ["제5조(보험금을 지급하지 않는 사유)"] * 4 + ["① 회사는 지급하지 않습니다."]
    assert layout._collapse_repeats(rows) == rows[-2:]


def test_circled_number_drawn_as_circle_plus_digits():
    chars = [
        {"c": "○", "bbox": (10, 0, 22, 10)},
        {"c": "1", "bbox": (12, 1, 16, 9)},
        {"c": "6", "bbox": (16, 1, 20, 9)},
        {"c": "회", "bbox": (24, 0, 34, 10)},
    ]
    assert "".join(ch["c"] for ch in layout._fix_circled(chars)) == "⑯회"


def test_table_cells_on_one_row_are_joined_with_bars():
    row = [layout.Seg("입원", 10, 30, 0, 10, 10), layout.Seg("3만원", 100, 130, 0, 10, 10)]
    assert layout._row_text(row) == "입원 | 3만원"


def test_broken_font_document_is_detected():
    assert layout.is_broken_font("보험기갂중 사망핚 경우 읷반사망보험금 " * 10)
    assert not layout.is_broken_font("보험기간 중 사망한 경우 일반사망보험금 " * 10)


def test_toc_entry_tail_on_next_line():
    """목차 별표 줄의 점선·쪽번호가 다음 줄에 있어도 별표 시작으로 보지 않는다 (눈 검수 R24)."""
    toc = "( 별표 4 ) 적립이율 계산\n(제9조 제2항 관련)……..………..…..…… 121\n"
    assert clauses._is_toc_entry(toc, 0)
    assert not clauses._is_toc_entry("( 별표 4 )\n보험금을 지급할 때의 적립이율 계산\n1. 사망\n", 0)


def test_section_title_start_is_title_line_not_previous_sentence():
    """구획 제목 위치는 멈춘 앞 문장이 아니라 제목 줄 시작이다 (눈 검수 R22)."""
    text = "적용하지 않습니다.\n\n무배당 갑특약\n약관\n제1관 목적\n"
    title, pos = clauses._section_title(text, text.index("제1관"), 0)
    assert title and title.startswith("무배당")
    assert text[pos:].startswith("무배당")


def test_real_start_ignores_reference_at_line_start():
    """줄 첫머리의 본문 참조("제5조(…)에서 정한")를 다음 조 제목으로 보지 않는다 (눈 검수 2차 R24)."""
    text = (
        "제1조 (목적)\n이 보험계약은 계약자와 회사 사이에\n"
        "제5조(보험금의 지급사유)에서 정한 위험을 보장\n하기 위하여 체결됩니다.\n제2조 (용어의 정의)\n"
    )
    m = clauses.SECTION_START_RE.search(text)
    assert clauses._is_real_start(text, m)


def test_clean_pages_keeps_body_line_repeated_far_apart():
    """여러 벌 실린 특약의 같은 본문 줄이 수십 쪽 간격으로 쪽 맨 위에 오면 머리글이 아니다 (눈 검수 3차 R07)."""
    pages = [[("본문 가운데", 0.5, 0.52)] for _ in range(40)]
    for p in (3, 18, 33):
        pages[p] = [("합니다.", 0.03, 0.05), ("본문 가운데", 0.5, 0.52)]
    out = layout.clean_pages(pages)
    assert out[18][0] == "합니다."


def test_bare_preamble_with_split_rider_name():
    """특약 이름이 "무배당" / "(연간30회한)(간편N)" 줄로 나뉜 머리말도 제목뿐인 머리말이다 (눈 검수 3차 R22)."""
    head = (
        "무배당\n뇌혈관질환통원특약L(연간30회한)(간편N)\n약 관\n"
        "이 특약의 약관은 무배당 뇌혈관질환통원특약L(연간30회한)(간편N)을 선택하여 가입한 경우에 한하여 적\n용합니다.\n"
        "무배당 뇌혈관질환통원특약L\n(연간30회한)(간편N)\n약관\n제1관 목적 및 용어의 정의"
    )
    assert clauses._is_bare_preamble(head)


def test_section_title_stops_at_table_row():
    """구획 제목을 모을 때 위쪽 표 행은 넣지 않는다 (눈 검수 3차 R20)."""
    text = "해지공제금 | 16 | 13 | 11\n가온연금특약\n제1관 목적\n"
    title, _ = clauses._section_title(text, text.index("제1관"), 0)
    assert title == "가온연금특약"
