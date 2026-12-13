"""LLM·임베딩 호출의 단일 관문. 모델 교체·fallback·토큰·비용 기록을 여기서만 한다."""

from __future__ import annotations

import json
import logging
import os
import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

import litellm

from insure_copilot.config import settings

log = logging.getLogger(__name__)
litellm.drop_params = True
litellm.suppress_debug_info = True
if os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY"):
    litellm.success_callback = ["langfuse"]
    litellm.failure_callback = ["langfuse"]


@dataclass
class LLMResult:
    """한 번의 LLM 호출 결과와 운영 지표(토큰·비용·지연)를 함께 담는다."""

    text: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0
    trace_id: str = field(default_factory=lambda: uuid.uuid4().hex)

    def add(self, other: LLMResult) -> None:
        """다른 호출의 토큰·비용·지연을 더해, 여러 번 호출한 작업의 총 사용량을 한 결과로 보게 한다."""
        self.prompt_tokens += other.prompt_tokens
        self.completion_tokens += other.completion_tokens
        self.cost_usd += other.cost_usd
        self.latency_ms += other.latency_ms


def estimate_cost(prompt_tokens: int, completion_tokens: int) -> float:
    """토큰 수를 환산 단가로 곱해 달러 비용을 계산해, 무료 티어에서도 상용 전환 시 비용을 보여 준다."""
    # 무료 티어라 실제 청구는 0원이지만, 상용 전환 시 비용을 보여주기 위해 환산 단가로 계산한다.
    return (
        prompt_tokens * settings.price_input_per_m + completion_tokens * settings.price_output_per_m
    ) / 1_000_000


def complete(
    messages: list[dict[str, Any]],
    *,
    temperature: float = 0.1,
    max_tokens: int = 1200,
    json_mode: bool = False,
    model: str | None = None,
    trace_name: str = "chat",
    trace_id: str | None = None,
) -> LLMResult:
    """주 모델로 LLM을 호출하고 실패하면 fallback 모델로 다시 시도해, 한 모델 장애에도 답변이 나가고 비용·지연이 기록되게 한다."""
    models = [model or settings.default_model, settings.fallback_model]
    last_error: Exception | None = None
    trace_id = trace_id or uuid.uuid4().hex
    for m in dict.fromkeys(models):  # 중복 제거, 순서 유지
        started = time.perf_counter()
        try:
            kwargs: dict[str, Any] = {
                "model": m,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "num_retries": 1,
                "timeout": settings.llm_timeout,
                "metadata": {"trace_name": trace_name, "trace_id": trace_id},
            }
            if json_mode:
                kwargs["response_format"] = {"type": "json_object"}
            # Gemini 3 계열은 기본으로 '생각(thinking)'에 출력 토큰을 먼저 써서, 짧은 max_tokens면 답이 잘린다.
            # (실측 2026-10-19: max_tokens 200 중 188을 생각에 써서 라우터 JSON이 잘림 → low로 6토큰에 완료)
            if settings.reasoning_effort and m.startswith("gemini/"):
                kwargs["reasoning_effort"] = settings.reasoning_effort
            resp = litellm.completion(**kwargs)
        except Exception as e:  # 주 모델 실패 → 대체 모델로
            log.warning("LLM 호출 실패 (%s, %s): %s", m, trace_name, str(e)[:300])
            last_error = e
            continue
        usage = getattr(resp, "usage", None)
        pt = int(getattr(usage, "prompt_tokens", 0) or 0)
        ct = int(getattr(usage, "completion_tokens", 0) or 0)
        return LLMResult(
            text=resp.choices[0].message.content or "",
            model=m,
            prompt_tokens=pt,
            completion_tokens=ct,
            cost_usd=estimate_cost(pt, ct),
            latency_ms=int((time.perf_counter() - started) * 1000),
            trace_id=trace_id,
        )
    raise RuntimeError(f"모든 모델 호출 실패: {last_error}")


def complete_json(messages: list[dict[str, Any]], **kwargs: Any) -> tuple[dict, LLMResult]:
    """JSON 모드로 LLM을 호출하고 응답을 dict로 풀어, 구조화된 출력이 필요한 곳에서 바로 쓰게 한다."""
    result = complete(messages, json_mode=True, **kwargs)
    return parse_json(result.text), result


def parse_json(text: str) -> dict:
    """코드 블록·앞뒤 설명이 섞인 LLM 응답에서 JSON 객체만 꺼내고, 깨졌으면 빈 dict를 돌려 호출부가 멈추지 않게 한다."""
    text = text.strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fenced:
        text = fenced.group(1)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        return {}
    try:
        return json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return {}


def embed(texts: list[str], *, task: str = "RETRIEVAL_DOCUMENT") -> list[list[float]]:
    """문서 문장들을 50개씩 묶어 임베딩해, 호출 횟수를 줄이면서 검색용 벡터를 만든다."""
    vectors: list[list[float]] = []
    batch = 50
    for i in range(0, len(texts), batch):
        resp = litellm.embedding(
            model=settings.embedding_model,
            input=texts[i : i + batch],
            dimensions=settings.embedding_dim,
            task_type=task,
            num_retries=3,
        )
        vectors.extend(item["embedding"] for item in resp.data)
    return vectors


def embed_query(text: str) -> list[float]:
    """질문 한 건을 검색 질의용(RETRIEVAL_QUERY) 벡터로 바꿔, 문서 벡터와 비교할 수 있게 한다."""
    return embed([text], task="RETRIEVAL_QUERY")[0]
