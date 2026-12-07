"""이름·병명 마스킹 시험 문장 세트 (3사 리뷰 B1: 화면엔 '자동으로 가려진다'고 썼는데 이름·병명이 남았음).

LEAK_CASES: 저장된 대화·사이드바 제목에 남으면 안 되는 문장 → 가린 뒤 금지어가 0건이어야 한다.
KEEP_CASES: 사람과 연결되지 않은 일반 질문 → 한 글자도 바뀌면 안 된다 (과잉 마스킹으로 검색이 깨지지 않게).
"""

import pytest

from insure_copilot.ingest.masking import mask

# (입력, 남으면 안 되는 말들)
LEAK_CASES = [
    ("김민수 고객이 위암 진단받았는데 보험금 받을 수 있나요?", ["김민수", "위암"]),
    ("홍길동님 당뇨 병력 있음, 010-1234-5678", ["홍길동", "당뇨", "010-1234-5678"]),
    ("고객 김민수, 고혈압으로 입원했어요", ["김민수", "고혈압"]),
    ("고객 홍길동이 대장암 진단", ["홍길동", "대장암"]),
    ("피보험자 이영희의 뇌경색 입원비 문의", ["이영희", "뇌경색"]),
    ("박지성 씨 골절 수술 보상 되나요?", ["박지성", "골절"]),
    ("제 어머니가 갑상선암 수술 받았어요", ["갑상선암"]),
    ("고객님이 디스크 수술했는데 실비 돼요?", ["디스크"]),
    ("이 고객 백내장 수술 보상 되나요?", ["백내장"]),
    ("최지우 고객님 우울증 치료 이력 있음", ["최지우", "우울증"]),
    ("정우성 환자 치매 진단, 주민번호 900101-1234567", ["정우성", "치매", "900101-1234567"]),
    ("김씨 폐렴 입원", ["폐렴"]),
    ("상담 메모: 강동원 고객 C34.9 진단", ["강동원", "C34.9"]),
    ("윤아 고객 유방암 수술, 계좌 110-123-456789", ["윤아", "유방암", "110-123-456789"]),
]

KEEP_CASES = [
    "위암 진단비 얼마예요?",
    "신규 고객 도수치료 한도 알려줘",
    "고객 정보를 어디서 봐요?",
    "백내장 수술은 실손에서 보장돼?",
    "암보험 가입 조건이 뭐예요?",
    "선생님 질문 있어요",
    "설계사님 수당 얼마예요",
    "기명피보험자 변경 절차",
    "보험계약자 변경은 어떻게 해요?",
    "26년 5월 가입자 도수치료 10만원이면 얼마 받아요?",
    "회의일 2026-10-12에 결정된 내용",
]


@pytest.mark.parametrize(("text", "forbidden"), LEAK_CASES)
def test_names_and_diseases_are_masked(text, forbidden):
    out = mask(text).text
    left = [w for w in forbidden if w in out]
    assert not left, f"{text!r} → {out!r} 에 남음: {left}"


@pytest.mark.parametrize("text", KEEP_CASES)
def test_general_questions_are_not_masked(text):
    assert mask(text).text == text


def test_masked_name_keeps_surname_and_honorific():
    r = mask("김민수 고객이 위암 진단")
    assert r.text == "김OO 고객이 [병명] 진단"
    assert r.counts == {"이름": 1, "병명": 1}


def test_terms_mode_keeps_disease_words():
    terms = "피보험자가 암으로 진단 확정되었을 때 C00~C97 악성신생물 진단비를 지급합니다."
    assert mask(terms, disease_codes=False, person_health=False).text == terms


def test_long_document_masks_only_person_linked_sentences():
    doc = (
        "홍길동 고객은 당뇨 진단을 받았다.\n"
        + "일반 안내: 당뇨 환자도 가입 가능한 상품이 있다. " * 20
    )
    out = mask(doc).text
    assert out.startswith("홍OO 고객은 [병명] 진단")
    assert out.count("당뇨") == 20  # 사람과 연결되지 않은 일반 문장은 그대로
