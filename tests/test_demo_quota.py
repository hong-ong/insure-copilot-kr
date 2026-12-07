"""데모 질문 한도: 판정 2층 실패로 답을 보류한 질문은 한도에서 빼는지."""

from datetime import UTC, datetime

from insure_copilot.agent import orchestrator


def test_quota_exempt_questions_are_not_counted(fake_db):
    now = datetime.now(UTC).isoformat()
    for meta in ({}, {"quota_exempt": True}, {"masked": {}}):
        fake_db.table("messages").insert(
            {"user_id": "u1", "role": "user", "created_at": now, "meta": meta}
        ).execute()
    fake_db.table("messages").insert(
        {"user_id": "u1", "role": "assistant", "created_at": now, "meta": {}}
    ).execute()
    assert orchestrator.demo_usage_today("u1") == 2
