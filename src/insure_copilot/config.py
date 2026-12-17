"""환경변수(.env)에서 설정을 읽어 한 곳에서 관리한다."""

import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

load_dotenv()


def _split(value: str | None) -> list[str]:
    """쉼표로 구분된 환경변수 값을 목록으로 나눠, 여러 값을 한 줄 설정으로 받을 수 있게 한다."""
    return [v.strip() for v in (value or "").split(",") if v.strip()]


@dataclass(frozen=True)
class Settings:
    """모델 이름 등 실행 설정을 코드 곳곳에 하드코딩하지 않기 위해 모아 둔다."""

    # LLM (LiteLLM 모델 문자열)
    default_model: str = os.getenv("DEFAULT_MODEL", "gemini/gemini-flash-lite-latest")
    fallback_model: str = os.getenv("FALLBACK_MODEL", "gemini/gemini-3.5-flash-lite")
    llm_timeout: float = float(os.getenv("LLM_TIMEOUT", "25"))  # 초. 넘으면 대체 모델로
    embedding_model: str = os.getenv("EMBEDDING_MODEL", "gemini/gemini-embedding-001")
    embedding_dim: int = int(os.getenv("EMBEDDING_DIM", "768"))
    # Gemini 생각(thinking) 수준. 비우면 모델 기본값(생각을 많이 해서 느리고 토큰을 더 씀)
    reasoning_effort: str = os.getenv("REASONING_EFFORT", "low")
    local_model: str = os.getenv("LOCAL_MODEL", "ollama/qwen2.5:7b")
    # 무료 티어여도 "상용 전환 시 비용"을 보여주기 위해 환산 단가를 둔다 (USD / 1M tokens)
    price_input_per_m: float = float(os.getenv("PRICE_INPUT_PER_M", "0.30"))
    price_output_per_m: float = float(os.getenv("PRICE_OUTPUT_PER_M", "2.50"))

    # Supabase
    supabase_url: str = os.getenv("SUPABASE_URL", "")
    supabase_anon_key: str = os.getenv("SUPABASE_ANON_KEY", "")
    supabase_service_key: str = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")

    # 서비스 정책
    max_upload_bytes: int = 10 * 1024 * 1024
    approve_threshold: float = float(os.getenv("PARSE_APPROVE_THRESHOLD", "0.90"))
    hold_threshold: float = float(os.getenv("PARSE_HOLD_THRESHOLD", "0.70"))
    ocr_max_pages: int = int(os.getenv("OCR_MAX_PAGES", "30"))
    demo_daily_limit: int = int(os.getenv("DEMO_DAILY_LIMIT", "10"))
    top_k: int = int(os.getenv("TOP_K", "6"))
    # 실험 ②(2026-12-18): 같은 상품·같은 조항이 판마다 상위 k를 중복으로 채우지 않게 (기본 꺼짐, 골든셋 비교 후 결정)
    dedupe_clauses: bool = os.getenv("DEDUPE_CLAUSES", "0") == "1"
    # 실험 ③(2026-12-18): 질문에 상품 계열(실손·암·종신·연금)이 보이면 그 계열 약관만 검색 (기본 꺼짐).
    # 켜려면 match_chunks에 title_patterns 인자를 더한 마이그레이션 20261218000000이 먼저 적용돼 있어야 한다
    product_filter: bool = os.getenv("PRODUCT_FILTER", "0") == "1"
    # 답변 검증 2층(LLM 주장 판정). off면 1층(숫자·인용 규칙)만 돈다. 질문당 LLM 호출 1회 추가
    claim_judge: bool = os.getenv("CLAIM_JUDGE", "on").lower() in ("1", "on", "true")
    # 지급 판단 거절 시 지급 요건·면책 사유 체크리스트를 조항 출처와 함께 붙일지 (거절 경로 LLM 호출 1회 추가)
    refuse_checklist: bool = os.getenv("REFUSE_CHECKLIST", "on").lower() in ("1", "on", "true")
    # 다조항 검색: 비교·금액 계산·여러 시점 질문을 조항별 검색어 2~4개로 나눠 찾고 합친다 (LLM 호출 1회 추가)
    multi_query: bool = os.getenv("MULTI_QUERY", "on").lower() in ("1", "on", "true")
    # 답 초안이 검증(숫자·계산 재료)에서 막히면 이유를 알려 주고 한 번 다시 쓰게 한다 (실패할 때만 LLM 호출 +1)
    answer_retry: bool = os.getenv("ANSWER_RETRY", "on").lower() in ("1", "on", "true")
    # 사내 참고 자료(영업 가이드 등)를 LLM에 넘길 최대 개수. 출처로는 표시하지 않는다. 0이면 참고도 안 함
    reference_k: int = int(os.getenv("REFERENCE_K", "2"))
    cors_origins: list[str] = field(
        default_factory=lambda: _split(os.getenv("CORS_ORIGINS", "http://localhost:3000"))
    )

    # 정보계
    mart_path: str = os.getenv("MART_PATH", "data/processed/mart.duckdb")

    law_api_oc: str | None = os.getenv("LAW_API_OC") or None


settings = Settings()
