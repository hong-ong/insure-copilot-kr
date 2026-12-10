# insure-copilot-kr — 가온생명 AX 어시스턴트

> 보험 설계사·창구 직원·본사 법무팀이 약관·규정을 **출처(약관명·조항·판)와 함께** 확인하고, 실적·교육 지표를 **권한 범위 안에서** 조회하는 사내 AI 어시스턴트 (개인 포트폴리오 프로젝트)

🚧 **진행 중 — 10 → 1 방식: 서비스 1차 완성 → 기능별 갭 체크·실험 단계**
가온생명은 가상 보험사입니다. 약관은 교보생명이 공시한 실제 약관을 기준으로 하고, 사내 문서·실적 데이터는 가상입니다.

## 무엇을 하나

| 질문 유형 | 예시 | 처리 |
| --- | --- | --- |
| 약관·규정 | "실비로 도수치료 몇 번까지 돼?" | 검색(RAG) → 근거 조항·약관 판 표시, 출처 클릭 시 원문 해당 조항 하이라이트. 개정 전 가입자 안내 자동 추가 |
| 지표 | "이번 분기 지점별 보수교육 이수율" | LLM은 지표·차원·기간만 고르고 계산은 정의된 SQL(시맨틱 레이어). 설계사는 본인 실적만 |
| 판단 요구 | "이 고객 보험금 받을 수 있어?" | 판단은 거절, 관련 조문만 안내 → `법무팀에 문의` |
| 회의록 | 회의 메모 붙여 넣기 | 표준 양식(결정 사항·액션아이템) AI 초안 → 사람이 확정 → 검색 근거로 편입 |
| 파일 업로드 | 약관 개정안 PDF·HWP | 자체 파서 → 한글 인식률 90% 이상 자동 승인 → 이전 판 보존 + 신구대비표 자동 생성 |

```
질문 → 마스킹 → 라우터 ─┬─ 약관·규정 RAG ─┐
                        ├─ GenBI ──────────┼─→ 답변 검증(문장마다 인용 조항과 숫자 대조, 안 맞으면 거절) → 사용자
                        └─ 거절 ───────────┘
공통 층: LiteLLM 게이트웨이(fallback·비용) · Supabase RLS 권한 · 토큰·비용·지연 로그 · 피드백 → 골든셋 후보
```

## 화면

- ChatGPT형 레이아웃 — 사이드바 1행 **검색 · 파일 업로드 · 회의록**, 2행 **최근 검색**, 우측 **원문 뷰어**
- 로그인: 이메일 · Google · Kakao(Supabase Auth) + 가입 없이 **데모 체험 3종**(설계사 / 본사 법무팀 / AX 관리자, 하루 10회)
- 법무팀: 판단 문의함 · 개정 영향 분석 · 신구대비표 검토 · 👎 피드백 검토 / AX 관리자: 평가 대시보드 · 비용·토큰·로그
- AI 사용 고지: 첫 진입 동의 모달 · 입력창 하단 상시 문구 · 답변 'AI 생성' 라벨 · 회의록 'AI 생성 초안'

## 진행 현황

| 단계 | 상태 |
| --- | --- |
| 0부 준비 | 🟡 |
| 1부 RAG 경로 이해 (Ch01~07) | ⬜ |
| 2부 골든셋·베이스라인 | ⬜ |
| 3부 실험 | ⬜ |
| 4부 확장·패키징 | ⬜ |

2026-11-11 기능 동결 — 평가 수치가 나올 때까지 새 기능을 추가하지 않는다.

`[임시-AI작성 → 직접 작성으로 교체]` 표시가 붙은 파일은 커리큘럼의 "직접 작성" 항목을 서비스가 돌아가도록 AI가 임시로 만든 것입니다. 해당 주차 공부 때 직접 다시 씁니다.

## 평가 결과

골든셋을 직접 작성한 뒤 실제 실행한 값만 채웁니다.

| 지표 | 베이스라인 | 현재 |
| --- | --- | --- |
| Recall@5 | — | — |
| MRR | — | — |
| Faithfulness | — | — |
| 거절 정확도 | — | — |
| 라우팅 정확도 | — | — |
| p95 응답시간 | — | — |
| 질의당 비용 | — | — |

## 실행 방법

자세한 순서(Supabase 설정, OAuth, 배포)는 [`docs/setup.md`](docs/setup.md).

```bash
uv sync && uv run pytest                                   # 백엔드 테스트 (네트워크 없이 돈다)
uv run python scripts/seed_demo.py                          # 가상 문서·개정안·회의록 적재
uv run uvicorn insure_copilot.api.main:app --reload         # AI 백엔드 :8000
cd web && npm install && npm run dev                        # 화면 :3000
```

## 저장소 구조

```
web/                  Next.js 화면 (App Router · Tailwind)
src/insure_copilot/   AI 백엔드 — api · ingest(파서·품질·조항·마스킹·신구대비) · retrieval · agent(라우터·RAG) · genbi · meetings · llm
supabase/migrations/  DB 스키마 · RLS · 벡터 검색 함수
data/samples/         가온생명 가상 문서 (약관 2개 판 · 사내 문서 · 회의 기록)
scripts/              시드 · 배포 · 주차별 스크립트
eval/                 골든셋과 평가 결과
docs/                 커리큘럼 · 기획 산출물 · 기획 결정 기록 · ADR · 학습 노트 · 학습 로그
```

## 주요 결정

결정 기록은 두 곳에 나눠 둡니다. **기획 결정**(무엇을 보여 주고, 언제 답하지 않고, 무엇부터 할지)은 [`docs/decisions/`](docs/decisions/README.md),
**기술 결정 ADR**(그걸 어떻게 구현할지)은 [`docs/adr/`](docs/adr/)에 있습니다.

### 기획 결정

- [D-001](docs/decisions/D-001-display-sources-public-originals-only.md) 화면 출처는 약관 원문(공개 원문)만, 사내 문서는 출처로 쓰지 않음
- [D-002](docs/decisions/D-002-judge-failure-fail-closed.md) 답변 검증이 실패하면 답을 내보내지 않음 (fail-closed)
- [D-003](docs/decisions/D-003-embedding-model-first-then-on-sale-182.md) 임베딩 모델을 먼저 정하고, 판매 중 182판부터 임베딩

### 기술 결정 (ADR)

- [0001](docs/adr/0001-web-stack-nextjs-supabase.md) 화면을 Streamlit 대신 Next.js + Supabase로
- [0002](docs/adr/0002-vector-store-pgvector.md) 벡터 저장소를 pgvector로 — 권한 필터를 RLS로 강제
- [0003](docs/adr/0003-lightweight-ai-backend.md) Gemini 임베딩 + 자체 파서, 무료 배포 조합
- [0004](docs/adr/0004-kyobo-terms-as-gaon-corpus.md) 가온생명 RAG의 약관 원문을 교보생명 공시 약관으로 교체
- [0005](docs/adr/0005-terms-only-sources-and-enrollment-versions.md) 출처 필터 세 겹 · 가입 시점 판으로만 답하기 (D-001 구현)

## 데이터 출처

- **약관:** 교보생명 공시실에 공개된 약관을 기준으로 합니다. 실습 범위는 실손·암·종신 3개 상품의 판 9개입니다 → [data/manifest.csv](data/manifest.csv)
  비영리 포트폴리오이고 광고를 붙이지 않으며, 공개 약관을 출처와 함께 인용하는 공익적 학습 목적으로 사용합니다.
  이 프로젝트는 교보생명과 관계가 없으며, 교보생명이 검토하거나 보증하지 않았습니다.
- **사내 문서·실적 데이터:** 직접 만든 가상 데이터입니다 (`data/samples/`, DuckDB 마트).
- 원문 파일(약관·표준약관·법령·분쟁조정사례)은 저장소에 넣지 않습니다 → [data/SOURCES.md](data/SOURCES.md)

## 한계

8주차에 정리합니다. (현재 알고 있는 것: 권한은 전체/팀 2단계로 단순화, 음성 회의 전사 미지원, 이름 마스킹은 호칭·역할어가 붙은 경우만 잡는 규칙 기반)

안전장치(주장 단위 인용 검증 · 거절 기준표 · 이름·병명 마스킹 · 법무 승인 전 문서 차단 · 프롬프트 인젝션 방어)의 설계와 시험 결과: [docs/planning/safety-report.md](docs/planning/safety-report.md), 거절 경계 예시: [docs/planning/refusal-policy.md](docs/planning/refusal-policy.md)
