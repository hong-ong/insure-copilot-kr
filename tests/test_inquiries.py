"""판단 문의: 법무팀 전원 알림과 동료 답변 덮어쓰기 방지 (SCRUM-6)."""

import pytest
from fastapi.testclient import TestClient

from insure_copilot.agent.orchestrator import UserContext
from insure_copilot.api import main
from insure_copilot.api.deps import current_user


@pytest.fixture
def client(fake_db):
    """법무팀 2명·데모 법무 1명·관리자 1명과, 설계사가 거절당한 대화를 준비한다."""
    for uid, role, is_demo in (
        ("agent-1", "agent", False),
        ("legal-1", "legal", False),
        ("legal-2", "legal", False),
        ("legal-demo", "legal", True),
        ("admin-1", "ax_admin", False),
    ):
        fake_db.tables.setdefault("profiles", []).append(
            {"id": uid, "role": role, "is_demo": is_demo}
        )
    base = {"conversation_id": "c1", "user_id": "agent-1"}
    fake_db.tables["messages"] = [
        {
            "id": "m1",
            "role": "user",
            "content": "이 고객 보험금 나와요?",
            "created_at": "1",
            **base,
        },
        {"id": "m2", "role": "assistant", "content": "판단 불가", "created_at": "2", **base},
    ]
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()


def _login(uid, role, is_demo=False):
    main.app.dependency_overrides[current_user] = lambda: UserContext(
        uid, "t", {"id": uid, "role": role, "is_demo": is_demo}
    )


def test_inquiry_notifies_every_legal_member(client, fake_db):
    _login("agent-1", "agent")
    assert client.post("/inquiries", json={"message_id": "m2"}).status_code == 200
    notis = fake_db.tables["notifications"]
    assert sorted(n["user_id"] for n in notis) == ["legal-1", "legal-2"]
    assert {n["link"] for n in notis} == {"/legal/inquiries"}
    # 질문 원문은 알림에 싣지 않는다 (개인정보·건강정보가 퍼지지 않게)
    assert all("보험금 나와요" not in n["body"] for n in notis)


def test_inquiry_is_saved_without_legal_members(client, fake_db):
    fake_db.tables["profiles"] = []
    _login("agent-1", "agent")
    assert client.post("/inquiries", json={"message_id": "m2"}).status_code == 200
    assert len(fake_db.tables["legal_inquiries"]) == 1
    assert not fake_db.tables.get("notifications")


def test_inquiry_survives_notification_failure(client, fake_db, monkeypatch):
    def boom(_):
        raise RuntimeError("db down")

    monkeypatch.setattr(main, "notify_legal_team", boom)
    _login("agent-1", "agent")
    assert client.post("/inquiries", json={"message_id": "m2"}).status_code == 200
    assert len(fake_db.tables["legal_inquiries"]) == 1


def test_second_answer_does_not_overwrite_first(client, fake_db):
    fake_db.tables["legal_inquiries"] = [
        {"id": "q1", "user_id": "agent-1", "question": "q", "status": "open", "answer": None}
    ]
    _login("legal-1", "legal")
    assert client.post("/inquiries/q1/answer", json={"answer": "첫 답변"}).status_code == 200
    _login("legal-2", "legal")
    assert client.post("/inquiries/q1/answer", json={"answer": "늦은 답변"}).status_code == 409
    row = fake_db.tables["legal_inquiries"][0]
    assert (row["answer"], row["answered_by"]) == ("첫 답변", "legal-1")
    # 질문자 알림도 한 번만 간다
    assert [n["user_id"] for n in fake_db.tables["notifications"]] == ["agent-1"]
