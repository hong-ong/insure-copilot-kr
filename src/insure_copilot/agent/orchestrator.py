"""질문 하나를 처리하는 전체 흐름: 마스킹 → 라우터 → 경로별 답변 → 답변 검증 → 저장(토큰·비용·지연·출처)."""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import UTC, datetime

from supabase import Client

from insure_copilot.agent import policy, rag
from insure_copilot.agent.router import UNAVAILABLE, route_question
from insure_copilot.genbi.engine import answer_metric
from insure_copilot.ingest.masking import mask
from insure_copilot.llm.gateway import LLMResult
from insure_copilot.store import db


class DemoLimitExceeded(Exception):
    """데모 계정 일일 질의 한도 초과."""


@dataclass
class UserContext:
    """요청한 사용자 정보 (토큰 검증 후 만들어짐)."""

    user_id: str
    access_token: str
    profile: dict

    @property
    def client(self) -> Client:
        """사용자 토큰으로 Supabase 클라이언트를 만들어, 모든 조회에 그 사용자의 RLS 권한이 적용되게 한다."""
        return db.as_user(self.access_token)


def demo_usage_today(user_id: str) -> int:
    """데모 계정이 오늘 쓴 질문 수를 센다 (시스템 쪽 실패로 답을 보류한 질문은 빼고)."""
    start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0).isoformat()

    def count(exempt_only: bool) -> int:
        """오늘 사용자 질문 수(또는 그중 한도 제외 표시된 질문 수)를 센다."""
        q = (
            db.service()
            .table("messages")
            .select("id", count="exact")
            .eq("user_id", user_id)
            .eq("role", "user")
            .gte("created_at", start)
        )
        if exempt_only:
            q = q.eq("meta->>quota_exempt", "true")
        return q.execute().count or 0

    # 검증 판정이 실패해 답을 보류한 질문은 사용자 탓이 아니므로 한도에서 뺀다 (quota_exempt)
    return max(count(False) - count(True), 0)


def handle_question(
    ctx: UserContext, question: str, conversation_id: str | None, limit: int
) -> dict:
    """질문 하나를 마스킹 → 분류 → 답변·검증 → 저장까지 처리하고 화면에 보낼 결과를 돌려준다."""
    started = time.perf_counter()
    sb = db.service()
    if ctx.profile.get("is_demo") and demo_usage_today(ctx.user_id) >= limit:
        raise DemoLimitExceeded()

    masked = mask(question)
    q = masked.text

    if conversation_id:
        rows = (
            sb.table("conversations")
            .select("id, user_id")
            .eq("id", conversation_id)
            .limit(1)
            .execute()
            .data
        )
        if not rows or rows[0]["user_id"] != ctx.user_id:
            raise PermissionError("대화를 찾지 못했거나 다른 사용자의 대화입니다.")
    else:
        conv = (
            sb.table("conversations")
            .insert({"user_id": ctx.user_id, "title": q[:40]})
            .execute()
            .data[0]
        )
        conversation_id = conv["id"]

    history = (
        sb.table("messages")
        .select("role, content")
        .eq("conversation_id", conversation_id)
        .order("created_at", desc=True)
        .limit(6)
        .execute()
        .data
        or []
    )[::-1]

    user_msg = (
        sb.table("messages")
        .insert(
            {
                "conversation_id": conversation_id,
                "user_id": ctx.user_id,
                "role": "user",
                "content": q,
                "meta": {"masked": masked.counts},
            }
        )
        .execute()
        .data[0]
    )

    decision = route_question(q, history)
    usage = LLMResult(text="", model="")
    if decision.llm:
        usage.add(decision.llm)
        usage.model = decision.llm.model
        usage.trace_id = decision.llm.trace_id

    if decision.route == UNAVAILABLE:
        answer = rag.answer_router_failed()
    elif decision.route == "genbi":
        metric = answer_metric(q, ctx.profile)
        answer = rag.Answer(
            content=metric.content,
            route="genbi",
            refused=not metric.ok,
            llm=metric.llm,
            meta=metric.meta,
        )
    elif decision.route == "refuse":
        answer = rag.answer_refuse(ctx.client, q)
    elif decision.route == "out_of_scope":
        answer = rag.answer_out_of_scope(decision.refusal_kind or "out_of_scope")
    else:
        answer = rag.answer_rag(ctx.client, q, history, decision.as_of)
        # 라우터를 빠져나간 판단 답: 특정 대상 질문에 "지급됩니다"처럼 확정한 답이면 거절로 바꾼다
        if not answer.refused and policy.judgment_leak(q, answer.content):
            leaked = answer
            answer = rag.answer_refuse(ctx.client, q)
            answer.meta["reason"] = "judgment_leak"
            if leaked.llm and answer.llm:
                answer.llm.add(leaked.llm)
            elif leaked.llm:
                answer.llm = leaked.llm

    # 마지막 관문: 사용자에게 보이는 출처는 약관 원문뿐 (어느 경로에서 사내 문서가 섞여 와도 여기서 뺀다)
    answer.citations = [h for h in answer.citations if h.is_displayable]

    if answer.llm:
        usage.add(answer.llm)
        usage.model = answer.llm.model
    latency_ms = int((time.perf_counter() - started) * 1000)

    if answer.meta.get("quota_exempt"):
        # 시스템 쪽 실패(판정 2층 실패)로 보류한 질문 → 질문 메시지에 표시해 데모 한도에서 뺀다
        sb.table("messages").update(
            {"meta": {**(user_msg.get("meta") or {}), "quota_exempt": True}}
        ).eq("id", user_msg["id"]).execute()

    meta = dict(answer.meta)
    meta.update({"router_reason": decision.reason, "as_of": decision.as_of})
    if decision.rule:
        meta["router_rule"] = decision.rule
    assistant = (
        sb.table("messages")
        .insert(
            {
                "conversation_id": conversation_id,
                "user_id": ctx.user_id,
                "role": "assistant",
                "content": answer.content,
                "route": answer.route,
                "refused": answer.refused,
                "model": usage.model or None,
                "prompt_tokens": usage.prompt_tokens,
                "completion_tokens": usage.completion_tokens,
                "cost_usd": round(usage.cost_usd, 8),
                "latency_ms": latency_ms,
                "trace_id": usage.trace_id,
                "meta": meta,
            }
        )
        .execute()
        .data[0]
    )

    citations = [
        {
            "message_id": assistant["id"],
            "chunk_id": h.id,
            "document_id": h.document_id,
            "chunk_key": h.chunk_key,
            "label": h.label,
            "rank": i,
        }
        for i, h in enumerate(answer.citations, 1)
    ]
    if citations:
        sb.table("citations").insert(citations).execute()
    sb.table("conversations").update({"updated_at": datetime.now(UTC).isoformat()}).eq(
        "id", conversation_id
    ).execute()

    return {
        "conversation_id": conversation_id,
        "user_message_id": user_msg["id"],
        "message": {
            "id": assistant["id"],
            "role": "assistant",
            "content": answer.content,
            "route": answer.route,
            "refused": answer.refused,
            "meta": meta,
            "created_at": assistant["created_at"],
            "citations": [citation_view(h, i) for i, h in enumerate(answer.citations, 1)],
            "usage": {
                "model": usage.model,
                "prompt_tokens": usage.prompt_tokens,
                "completion_tokens": usage.completion_tokens,
                "cost_usd": usage.cost_usd,
                "latency_ms": latency_ms,
            },
        },
        "masked": masked.counts,
    }


def citation_view(h, rank: int) -> dict:
    """검색 근거 하나를 화면 출처 칩에 필요한 필드만 담은 dict로 바꾼다."""
    return {
        "rank": rank,
        "chunk_id": h.id,
        "document_id": h.document_id,
        "chunk_key": h.chunk_key,
        "label": h.label,
        "title": h.title,
        "heading": h.heading,
        "version_label": h.version_label,
        "is_expired": h.is_expired,
        "page": h.page,
        "snippet": h.text[:160],
    }
