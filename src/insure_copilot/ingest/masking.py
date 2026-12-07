"""개인정보·건강정보 마스킹. 질문(대화 저장·사이드바 제목)·업로드 문서·회의록에 공통으로 적용한다.

가리는 것
- 식별번호: 주민등록번호, 휴대전화·전화번호, 계좌번호, 카드번호, 이메일
- 이름: "김민수 고객", "홍길동님", "고객 김민수"처럼 호칭·역할어와 붙어 나온 사람 이름 → "김OO"
- 건강정보(민감정보): 질병분류코드(KCD, 예: C34.9), 그리고 **특정인과 연결된** 병명
  ("김민수 고객이 위암 진단" → "김OO 고객이 [병명] 진단")

가리지 않는 것 (일부러)
- 사람과 연결되지 않은 병명: "위암 진단비 얼마예요?"는 상품 질문이라 병명을 가리면 검색이 안 된다.
- 약관·법규 본문: "C00~C97 악성신생물", "피보험자가 … 입원" 같은 일반 문장 (doc_type이 terms·law면 꺼 둔다).

한계 (규칙 기반이라 생기는 것, 화면 안내 문구에도 그대로 적는다)
- 호칭·역할어 없이 이름만 쓰면("김민수 수술비") 이름으로 알아보지 못한다. NER 모델을 붙이면 줄일 수 있다.
- 병명은 사전(_DISEASES)에 있는 것과 "○○암"만 찾는다.
측정: tests/test_masking.py 시험 문장 세트, docs/planning/safety-report.md
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    ("주민등록번호", re.compile(r"\b\d{6}\s*-\s*[1-8]\d{6}\b"), "[주민번호]"),
    ("카드번호", re.compile(r"\b\d{4}[- ]\d{4}[- ]\d{4}[- ]\d{4}\b"), "[카드번호]"),
    ("휴대전화", re.compile(r"\b01[016789][- .]?\d{3,4}[- .]?\d{4}\b"), "[연락처]"),
    ("전화번호", re.compile(r"\b0(?:2|[3-6]\d)[- .]\d{3,4}[- .]\d{4}\b"), "[연락처]"),
    # 날짜(2026-10-12)는 계좌번호 모양과 같아서 먼저 제외한다 (실측: 회의록 날짜가 [계좌번호]로 가려짐)
    (
        "계좌번호",
        re.compile(r"\b(?!(?:19|20)\d{2}-\d{1,2}-\d{1,2}\b)\d{3,6}-\d{2,6}-\d{2,8}(?:-\d{1,3})?\b"),
        "[계좌번호]",
    ),
    ("이메일", re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"), "[이메일]"),
]
_KCD = re.compile(r"\b[A-TV-Z]\d{2}(?:\.\d{1,2})?\b(?=[^a-zA-Z]|$)")

# 흔한 성씨 (첫 글자가 성씨가 아니면 이름으로 보지 않는다 → "회사 고객", "상담 고객" 같은 오탐을 줄인다)
_SURNAMES = set(
    "김이박최정강조윤장임한오서신권황안송류유전홍고문양손배백허남심노하곽성차주우구민진나지엄채원천방공현함변염여추도소석선설마길연위표명기반왕금옥육인맹제모탁국어은편용예봉경사부"
)
# 성씨로 시작하지만 이름이 아닌 말 (호칭·역할어 앞에 자주 오는 낱말)
_NOT_NAMES = {
    "이번",
    "이전",
    "이분",
    "이런",
    "이미",
    "이상",
    "이하",
    "이후",
    "이용",
    "이름",
    "이의",
    "신규",
    "기존",
    "기타",
    "우수",
    "우리",
    "주요",
    "주계",
    "장기",
    "고령",
    "고액",
    "일반",
    "정보",
    "정상",
    "정기",
    "전체",
    "전화",
    "전담",
    "방문",
    "모든",
    "해당",
    "다른",
    "대상",
    "선생",
    "부모",
    "어머",
    "아버",
    "사장",
    "부장",
    "과장",
    "차장",
    "대리",
    "주임",
    "팀장",
    "실장",
    "원장",
    "지점",
    "본부",
    "상담",
    "민원",
    "보험",
    "계약",
    "가입",
    "남성",
    "여성",
    "문의",
    "성인",
    "연금",
    "변액",
    "종신",
    "실손",
    "공동",
    "개인",
    "법인",
    "단체",
    "유병",
    "소비",
    "금융",
    "경력",
    "표준",
    "명의",
    "한도",
    "지급",
    "심사",
    "구버",
    "현행",
    "최근",
    "동일",
    "각각",
    "모두",
    "여러",
    "어느",
    "반복",
    "인근",
    "현재",
    "임신",
    "노인",
    "환자",
    "고객",
    "사모",
    "기사",
    "변호",
    "소장",
    "장모",
    "기명",
    "이사",
    "전무",
    "부사",
    "설계",
    "선배",
    "하나",
    "부처",
    "주피",
    "종피",
    "보험계",
}
_PARTICLE_END = set("을를은는이가의에도과와로")
_HONORIFIC = r"(?:고객님|고객|님|씨|환자|피보험자|계약자|수익자)"
_ROLE = r"(?:고객|피보험자|계약자|수익자|환자)"
# "김민수 고객" / "홍길동님" / "이씨"는 제외(1글자)
_NAME_BEFORE = re.compile(rf"(?<![가-힣])([가-힣]{{2,3}})\s?(?={_HONORIFIC})")
# "고객 김민수," / "피보험자 홍길동이" → 이름은 3글자만 (2글자는 "고객 정보" 같은 낱말과 구분이 안 된다)
_NAME_AFTER = re.compile(rf"({_ROLE})(\s)([가-힣]{{3}})(?=[\s,.)]|님|씨|[이가은는의을를께]|$)")

# 특정인을 가리키는 표현 (이것이 있어야 병명을 가린다)
_PERSON_REF = re.compile(
    r"[가-힣]OO|(?<![가-힣])[가-힣]씨(?![가-힣])|"
    r"(?:제|저희|우리)\s?(?:어머니|아버지|어머님|아버님|엄마|아빠|남편|아내|와이프|배우자|아들|딸|자녀|아이|"
    r"부모님|동생|형|누나|언니|오빠|할머니|할아버지|친구|장모님|시어머니|시아버지)|"
    r"(?:이|그|해당|저)\s?(?:고객님?|분|환자|피보험자|계약자)|고객님"
)

# 병명 사전 (특정인과 연결될 때만 가린다). 긴 이름부터 맞도록 정렬해서 쓴다.
_DISEASES = [
    "당뇨병",
    "당뇨",
    "고혈압",
    "고지혈증",
    "뇌졸중",
    "뇌경색",
    "뇌출혈",
    "심근경색",
    "협심증",
    "부정맥",
    "심부전",
    "치매",
    "알츠하이머",
    "파킨슨병",
    "파킨슨",
    "우울증",
    "공황장애",
    "조현병",
    "양극성장애",
    "불안장애",
    "ADHD",
    "자폐",
    "알코올 의존증",
    "디스크",
    "추간판탈출증",
    "척추관협착증",
    "골절",
    "골다공증",
    "관절염",
    "류마티스",
    "통풍",
    "오십견",
    "회전근개파열",
    "십자인대파열",
    "간경화",
    "간경변",
    "간염",
    "B형간염",
    "C형간염",
    "지방간",
    "신부전",
    "만성콩팥병",
    "투석",
    "결핵",
    "폐렴",
    "천식",
    "만성폐쇄성폐질환",
    "COPD",
    "아토피",
    "건선",
    "백내장",
    "녹내장",
    "황반변성",
    "갑상선기능저하증",
    "갑상선기능항진증",
    "갑상선결절",
    "대상포진",
    "HIV",
    "에이즈",
    "성병",
    "백혈병",
    "림프종",
    "다발골수종",
    "뇌종양",
    "용종",
    "난임",
    "불임",
    "유산",
    "자궁근종",
    "자궁내막증",
    "전립선비대증",
    "크론병",
    "궤양성대장염",
    "위궤양",
    "역류성식도염",
    "충수염",
    "맹장염",
    "담석",
    "요로결석",
    "비염",
    "편도염",
    "중이염",
    "이명",
    "수면무호흡",
    "비만",
    "빈혈",
    "패혈증",
    "코로나19",
    "독감",
]
_DISEASE = re.compile(
    "|".join(re.escape(d) for d in sorted(_DISEASES, key=len, reverse=True))
    # "위암·폐암·갑상선암·유방암" 같은 ○○암, 그리고 "암" 한 글자
    + r"|[가-힣]{0,4}암(?=[\s,.)·을를이가은는의에도과와으로진수판]|$)"
)
# 질문처럼 짧은 글은 글 전체를 한 덩어리로 본다 ("김민수 고객 문의예요. 위암 진단받았는데요")
_SHORT_TEXT = 300


@dataclass
class MaskResult:
    """마스킹된 텍스트와 무엇을 몇 개 가렸는지 (파싱 리포트·로그에 남긴다)."""

    text: str
    counts: dict[str, int] = field(default_factory=dict)

    @property
    def total(self) -> int:
        """가린 항목 수의 합계를 돌려준다 (로그·리포트에 한 숫자로 보여 주기 위해)."""
        return sum(self.counts.values())


def _is_name(token: str) -> bool:
    """호칭 앞뒤의 낱말이 사람 이름처럼 생겼는지 성씨·금지어로 판단한다 (오탐을 줄이기 위해)."""
    if token in _NOT_NAMES or token[:2] in _NOT_NAMES or token[0] not in _SURNAMES:
        return False
    if _DISEASE.fullmatch(token):  # "이 고객 백내장" — 병명이 이름 자리에 온 경우
        return False
    if len(token) == 3 and token[-1] in _PARTICLE_END:  # "정보를", "이번에"
        return False
    return True


def _mask_names(text: str, counts: dict[str, int]) -> str:
    """호칭·역할어와 붙어 나온 이름을 성만 남기고 가린다 (사이드바 제목·저장 대화에 이름이 남지 않게)."""

    def before(m: re.Match[str]) -> str:
        """'김민수 고객'의 이름 부분을 '김OO'으로 바꾼다."""
        name = m.group(1)
        if not _is_name(name):
            return m.group(0)
        counts["이름"] = counts.get("이름", 0) + 1
        return f"{name[0]}OO" + m.group(0)[len(name) :]

    def after(m: re.Match[str]) -> str:
        """'고객 김민수'의 이름 부분을 '김OO'으로 바꾼다."""
        name = m.group(3)
        if not _is_name(name):
            return m.group(0)
        counts["이름"] = counts.get("이름", 0) + 1
        return f"{m.group(1)}{m.group(2)}{name[0]}OO"

    text = _NAME_BEFORE.sub(before, text)
    return _NAME_AFTER.sub(after, text)


def _mask_diseases(text: str, counts: dict[str, int]) -> str:
    """특정인을 가리키는 표현이 있는 범위에서만 병명을 가린다 (상품 질문의 병명은 살리기 위해)."""

    def sub(segment: str) -> str:
        """한 범위(글 전체 또는 한 문장) 안에서 병명을 [병명]으로 바꾼다."""
        if not _PERSON_REF.search(segment):
            return segment
        new, n = _DISEASE.subn("[병명]", segment)
        if n:
            counts["병명"] = counts.get("병명", 0) + n
        return new

    if len(text) <= _SHORT_TEXT:
        return sub(text)
    # 긴 문서는 문장·줄 단위로 본다 (문서 앞쪽 이름 하나 때문에 문서 전체 병명이 지워지지 않게)
    return "".join(sub(s) for s in re.split(r"(?<=[.!?\n])", text))


def mask(text: str, *, disease_codes: bool = True, person_health: bool = True) -> MaskResult:
    """식별번호·이름·특정인 병명을 가린 텍스트를 돌려준다 (저장·로그·LLM 전송 전에 개인정보를 지우기 위해)."""
    # 약관·법규에는 "C00~C97 악성신생물" 질병코드 표, "피보험자가 … 입원" 같은 일반 문장이 정상 내용으로 있다
    # → 약관·법규 문서는 disease_codes=False, person_health=False 로 호출해 개인 식별번호만 가린다.
    counts: dict[str, int] = {}
    for name, pattern, token in _PATTERNS:
        text, n = pattern.subn(token, text)
        if n:
            counts[name] = counts.get(name, 0) + n
    if disease_codes:
        text, n = _KCD.subn("[질병코드]", text)
        if n:
            counts["질병코드"] = n
    if person_health:
        text = _mask_names(text, counts)
        text = _mask_diseases(text, counts)
    return MaskResult(text=text, counts=counts)
