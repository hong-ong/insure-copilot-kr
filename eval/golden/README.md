# 골든셋

| 파일 | 내용 | 상태 |
| --- | --- | --- |
| `golden_v0_draft.csv` | 파일럿 13판 범위 30문항 초안 ([D-004](../../docs/decisions/D-004-golden-set-v0-30-pilot-ai-draft-human-judge.md)) | 확인 필요 — 재홍 판정 전에는 점수 계산에 쓰지 않음 |

자동 생성 질문 200개(모델 1차 선별용)는 여기에 넣지 않는다. 점수도 합치지 않는다.

## 재홍 판정 방법 (행마다 1분)

판정은 저장소 폴더 **안의** 전용 작업 폴더에서 한다: `C:\develop\gaon-ax\.worktrees\golden` (main 기준).
`C:\develop` 바로 아래에는 작업 폴더를 만들지 않는다. `.worktrees/`는 gitignore 대상이라 원래 폴더의 git status에 나오지 않는다.

> **원래 폴더가 다른 브랜치에 있어도 그대로 둔다.** (예: 0번이 `data/lake-pipeline`에서 미커밋 작업 중)
> 원래 폴더에서 `git checkout main`을 하지 않는다. `.worktrees\golden`은 원래 폴더와 같은 저장소(.git)를 쓰지만 브랜치·파일은 따로라서,
> 원래 폴더의 브랜치·미커밋 변경과 서로 영향이 없다. 최신 main이 필요하면 `.worktrees\golden` 안에서만:
> `git fetch origin main` → `git checkout --detach origin/main` (판정 중인 CSV가 있으면 먼저 커밋하거나 따로 저장).
> 처음 만들 때(원래 폴더에서): `git worktree add .worktrees/golden origin/main`

1. **판정 화면 만들기** (읽기 전용, API 호출 0회). `.worktrees\golden` 안에서:
   `"..\..\.venv\Scripts\python.exe" scripts\golden_review_html.py` → `eval\results\golden_review_v0.html`
   (DB 연결 설정이 필요하면 원래 폴더의 `.env`를 `.worktrees\golden`에 복사. `.env`는 gitignore라 커밋되지 않는다)
2. **`golden_review_v0.html`을 Chrome이나 Edge로 연다.** 문항마다 기대 답·근거 힌트·대조 주의점·후보 조문(검색어 노란색)을 한 화면에서 본다.
   - `O`(맞음) / `X`(틀림 → 이유를 메모에) / `수정`(고친 답을 메모에) 중 하나를 누른다. 단축키 1·2·3, 다음 문항 J.
   - 정답 근거 조항은 후보 옆 체크박스로 고르거나, 후보 밖 조항은 직접 입력한다(여러 개면 `;`).
   - 후보는 키워드 점수 상위 5개뿐이다. 그래서 판마다 "검색어가 모두 들어간 조각 총 N개"를 함께 보여 주고,
     **판 전체에서 직접 찾기** 칸으로 그 판의 모든 조각을 낱말로 찾아 근거로 고를 수 있다(후보 검색이 놓친 조항 대비).
     성능 실측(2026-12-12, 실제와 같은 조각 수의 가짜 데이터, HTML 18.6MB, headless Chrome): 첫 화면 0.55초, 문항 이동 평균 25ms,
     간편암 4,826조각 직접 찾기 3ms(입력→결과 표시 69ms), JS 메모리 40MB.
   - 누를 때마다 브라우저에 자동 보관된다. 창을 닫아도 남는다.
3. **[CSV에 저장]** 을 누른다. 처음 한 번만 파일 선택 창에서 `eval\golden\golden_v0_draft.csv`를 고르면, 그다음부터는 누르는 즉시
   `judge`·`judge_note`·`evidence_ids`·`status` 칸에 바로 써진다. 다른 칸은 바꾸지 않는다.
   - status: `O`와 메모가 있는 `수정`은 `확정`, `X`와 메모 없는 `수정`은 `확인 필요`로 둔다. 확정 행만 채점에 쓴다.
     답해야 하는 조문 문항은 근거 조항이 비어 있으면 `O`여도 `확인 필요`로 두고 '근거 필요' 필터에 보인다(거절·근거 없음·판 선택 문항은 예외).
   - Chrome·Edge가 아닌 브라우저는 고친 CSV를 내려받으니, 그 파일로 `eval\golden\golden_v0_draft.csv`를 덮어쓴다.

후보 조문만 글로 보고 싶으면 `scripts\golden_candidates.py` → `eval\results\golden_candidates_v0.md` (같은 후보).

## 컬럼 (eval/README.md 기본 컬럼 + 추가)

| 컬럼 | 설명 |
| --- | --- |
| model_answer | 기대 답이 맞다고 가정했을 때 사용자가 받을 답 예시 (AI 초안, 판정 화면에 기대 답과 나란히 표시. `[ ]`는 약관 숫자 확인 자리) |
| evidence_hint | 정답 조문이 있을 것 같은 곳 (사람이 읽는 설명) |
| search_terms | 후보 검색 키워드 (`;` = 모두 포함) |
| product · as_of | 상품 약칭과 가입 시점. 비교 문항은 `;`로 두 개 |
| category | 단일 조항 / 비교·시점 / 금액 / 거절 / 근거 없음 |
| expected_behavior | answer / refuse_judgment / insufficient / version_missing |
| status · source | 확인 필요·확정 / manual_draft |
| judge · judge_note | 재홍 판정 칸 |

## 폴더 이름을 바꿀 때 (예: `ai pm 8주 완성` → `gaon-ax`)

git worktree는 서로를 **절대 경로**로 기억한다. 이름을 바꾼 뒤 원래 폴더에서 `git worktree repair .worktrees/golden`을 한 번 실행하고
`git worktree list`로 경로가 새 이름인지 확인한다. `.venv`도 안에 옛 경로가 박혀 있으므로 `uv sync`로 다시 만든다.

## 수정 기록

| 날짜 | 문항·칸 | 고치기 전 → 고친 뒤 | 근거 | 확인 |
| --- | --- | --- | --- | --- |
| 2026-12-18 | G11 model_answer | "두 상품 모두 통원 최소 자기부담금(3만원)…" → "실손 Ⅴ 비중증 비급여는 5만원과 50% 중 큰 금액, 2107 비급여는 3만원과 30% 중 큰 금액" | 실손Ⅴ[D] 2026.06.29판 비중증비급여특약 제3조[비중증질병비급여형보상내용]-1#2 | Claude 원문 대조로 발견, 웹 확인(금융위원회 보도자료: 5세대 비중증 통원 최소 부담 50% 또는 5만원 중 큰 금액)으로 일치 확인. **재홍 최종 확인 대기** |

## answer_judgments_v0.csv (답변 정답률 판정)

- **Claude가 약관 원문과 대조해 판정함(재홍 위임, 2026-12-18).** 재홍이 판정한 것이 아니다. 메모마다 "Claude 원문 대조:"를 붙였다.
- 대상은 answer-baseline-20261218-0139-bge-m3에서 답이 나간 12문항이다. 정답률의 분모는 기대 동작이 answer인 10문항이다(맞음 3·부분 5·틀림 2, 완전 30%·부분 포함 80%). G24·G26은 판단 거절 문항이라 판단 거절 재현율에서 세므로 정답률에서 뺀다(판정 행은 참고로 남김). refused=1 행은 거절된 문항이라 판정하지 않았다. G25는 베이스라인 제외(D-004)라 행이 없다.
- 한계: 답을 만든 것도 판정한 것도 LLM이라 같은 맹점이 겹칠 수 있다. 사람 판정으로 바꾸기 전까지는 관찰 지표로만 쓴다.

## evidence_equiv_v0.csv (요약표 짝 판정)

- 재홍 판정이다(2026-12-18). 화면은 scripts/golden_equiv_html.py로 만들었다. 9문항 10칸(G20은 #7·#8)이고 짝 없음은 0건이다.
- 검색 채점(golden_retrieval_baseline.py)에서 요약표 키와 같은 묶음으로 센다. 판정이 없는 요약표 키는 '잠정'으로 둔다.
