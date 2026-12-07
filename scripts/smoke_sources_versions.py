"""2번(검색·버전) 변경을 실제 데모 DB·Gemini로 확인하는 읽기 전용 점검 (대화를 저장하지 않는다).

실행: uv run python scripts/smoke_sources_versions.py
LLM 호출: 질문 5개 × (라우터 1 + 검색어 나누기 0~1 + 답 1 + 주장 판정 1) ≈ 17회
결과: 질문마다 답, 출처 칩(문서 종류·판), 거절 종류, 검색어, 가입 시점 판, 계산 결과를 출력한다.
"""

from __future__ import annotations

import json
import sys

from insure_copilot.agent import rag
from insure_copilot.agent.router import route_question
from insure_copilot.store import db

QUESTIONS = [
    "도수치료 자기부담금 몇 %야?",  # A5·A3: 영업 가이드가 출처로 나오면 안 됨, 구 가입자 안내
    "26년 5월 가입자 도수치료 10만원이면 얼마 받아? 25년 가입자와 비교해줘",  # A1·A2·S14
    "2024년 3월에 가입한 고객의 도수치료 연간 한도는?",  # A2: 그 시점 판 없음 → 등록 안 됨
    "실손 청약철회는 며칠 안에 해야 해?",  # A3: 구판과 같으면 안내 없음
    "실손 중복 가입 여부는 어디서 조회해?",  # A5: 영업 가이드에만 있음 → 근거 부족
]


def main() -> int:
    """질문마다 라우팅 → 답변을 돌리고, 사내 문서 출처가 하나라도 나오면 실패로 끝낸다."""
    client = db.service()
    leaked = 0
    only = [int(x) for x in sys.argv[1:]]  # 예: python scripts/smoke_sources_versions.py 2
    for n, q in enumerate(QUESTIONS, 1):
        if only and n not in only:
            continue
        d = route_question(q, [])
        if d.route != "rag":
            print(f"\n■ {q}\n  route={d.route} (rag 아님, 건너뜀)")
            continue
        try:
            a = rag.answer_rag(client, q, [], d.as_of)
        except Exception as e:  # 모델 과부하(503) 등: 다음 질문으로 넘어간다
            print(f"\n■ {q}\n  오류: {str(e)[:200]}")
            continue
        cites = [(h.doc_type, h.title, h.heading, h.version_label) for h in a.citations]
        leaked += sum(1 for c in cites if c[0] != "terms")
        m = a.meta
        print(f"\n■ {q}\n  as_of={d.as_of} refused={a.refused} kind={m.get('refusal_kind')}")
        print("  답:", a.content.replace("\n", "\n      "))
        print("  출처:", json.dumps(cites, ensure_ascii=False))
        for key in (
            "retried_after",
            "retrieved",
            "search_queries",
            "periods",
            "calculations",
            "reference_docs_used",
            "reference_mentions_removed",
            "old_version_notice",
        ):
            if key in m:
                print(f"  {key}:", json.dumps(m[key], ensure_ascii=False))
        v = m.get("verification") or {}
        print(f"  검증: passed={v.get('passed')} faithfulness={v.get('faithfulness')}")
        if a.refused and v:
            # 왜 막혔는지: 막힌 주장과 LLM 초안
            for c in v.get("claims") or []:
                if c.get("status") not in ("ok", "no_fact"):
                    print(f"  막힌 주장[{c.get('status')}]: {c.get('text')} → {c.get('detail')}")
            if "raw" in m:
                print("  초안:", m["raw"])
    print(f"\n사내 문서가 출처로 나온 건: {leaked}")
    return 1 if leaked else 0


if __name__ == "__main__":
    sys.exit(main())
