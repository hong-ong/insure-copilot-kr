# 골든셋

| 파일 | 내용 | 상태 |
| --- | --- | --- |
| `golden_v0_draft.csv` | 파일럿 13판 범위 30문항 초안 ([D-004](../../docs/decisions/D-004-golden-set-v0-30-pilot-ai-draft-human-judge.md)) | 확인 필요 — 재홍 판정 전에는 점수 계산에 쓰지 않음 |

자동 생성 질문 200개(모델 1차 선별용)는 여기에 넣지 않는다. 점수도 합치지 않는다.

## 재홍 판정 방법 (행마다 1분)

1. 집 PC에서 후보 조문 뽑기 (읽기 전용, API 호출 0회):
   `.venv\Scripts\python.exe scripts\golden_candidates.py` → `eval/results/golden_candidates_v0.md`
2. 행마다 `judge` 칸에 하나만 적는다.
   - `O` — 기대 답이 맞음. 후보 조문 중 맞는 것의 chunk_key를 `evidence_ids`에 옮긴다(여러 개면 `;`).
   - `X` — 기대 답이 틀림. 이유를 `judge_note`에.
   - `수정` — 고친 답을 `judge_note`에.
3. 판정이 끝난 행은 `status`를 `확정`으로 바꾼다. 확정 행만 채점에 쓴다.

## 컬럼 (eval/README.md 기본 컬럼 + 추가)

| 컬럼 | 설명 |
| --- | --- |
| evidence_hint | 정답 조문이 있을 것 같은 곳 (사람이 읽는 설명) |
| search_terms | 후보 검색 키워드 (`;` = 모두 포함) |
| product · as_of | 상품 약칭과 가입 시점. 비교 문항은 `;`로 두 개 |
| category | 단일 조항 / 비교·시점 / 금액 / 거절 / 근거 없음 |
| expected_behavior | answer / refuse_judgment / insufficient / version_missing |
| status · source | 확인 필요·확정 / manual_draft |
| judge · judge_note | 재홍 판정 칸 |
