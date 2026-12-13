"""요청마다 로그인 토큰을 확인하고 사용자 프로필을 붙인다."""

from __future__ import annotations

import hashlib

from fastapi import Depends, Header, HTTPException

from insure_copilot.agent.orchestrator import UserContext
from insure_copilot.store import db


def _default_profile(user) -> dict:
    """프로필이 없는 첫 로그인 사용자에게 이름·팀·역할 기본값을 채운 프로필을 만들어, 온보딩 전에도 서비스를 쓸 수 있게 한다."""
    meta = getattr(user, "user_metadata", None) or {}
    name = meta.get("full_name") or meta.get("name") or (user.email or "").split("@")[0] or "사용자"
    return {
        "id": user.id,
        "display_name": name,
        "team": "sales",
        "role": "agent",
        "is_demo": False,
        "onboarded": False,
    }


def agent_code_for(user_id: str) -> str:
    """사용자 ID를 해시해 가상 마트의 설계사 코드 하나에 늘 같게 연결해, "내 실적" 같은 지표 질문이 동작하게 한다."""
    # 가입한 설계사를 가상 마트의 설계사 한 명(A0001~A0300)에 고정 연결 → "내 실적" 지표 질문이 동작하게 한다
    n = int(hashlib.sha256(user_id.encode()).hexdigest(), 16) % 300 + 1
    return f"A{n:04d}"


def current_user(authorization: str = Header(default="")) -> UserContext:
    """요청의 Bearer 토큰으로 사용자를 확인하고 프로필을 불러오거나 새로 만들어, 모든 API가 누가 묻는지 알고 권한을 적용하게 한다."""
    if not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "로그인이 필요합니다.")
    token = authorization.split(" ", 1)[1]
    try:
        user = db.service().auth.get_user(token).user
    except Exception as e:
        raise HTTPException(401, "로그인이 만료되었습니다. 다시 로그인해 주세요.") from e
    if user is None:
        raise HTTPException(401, "로그인이 필요합니다.")

    sb = db.service()
    rows = sb.table("profiles").select("*").eq("id", user.id).execute().data
    if rows:
        profile = rows[0]
    else:
        profile = _default_profile(user)
        profile["agent_code"] = agent_code_for(user.id)
        profile["is_demo"] = bool(getattr(user, "is_anonymous", False))
        profile = sb.table("profiles").insert(profile).execute().data[0]
    profile["is_anonymous"] = bool(getattr(user, "is_anonymous", False))
    return UserContext(user_id=user.id, access_token=token, profile=profile)


def require_member(ctx: UserContext = Depends(current_user)) -> UserContext:
    """데모(익명) 계정의 요청을 막아, 가입한 사용자만 쓸 수 있는 기능을 보호한다."""
    if ctx.profile.get("is_demo"):
        raise HTTPException(
            403, "데모 계정에서는 사용할 수 없는 기능이에요. 가입하면 모든 기능을 쓸 수 있습니다."
        )
    return ctx


def require_role(*roles: str):
    """지정한 역할만 통과시키는 의존성을 만들어, 화면·API별 접근 권한을 한 줄로 걸 수 있게 한다."""

    def checker(ctx: UserContext = Depends(current_user)) -> UserContext:
        """현재 사용자의 역할이 허용 목록에 없으면 403으로 막는다."""
        if ctx.profile.get("role") not in roles:
            raise HTTPException(403, "이 화면을 볼 권한이 없습니다.")
        return ctx

    return checker


def require_role_write(*roles: str):
    """지정한 역할이면서 데모 계정이 아닌 사용자만 통과시켜, 데이터를 바꾸는 API를 보호한다."""

    def checker(ctx: UserContext = Depends(current_user)) -> UserContext:
        """역할이 맞지 않거나 데모 계정이면 403으로 막아, 쓰기 작업을 권한 있는 실제 사용자에게만 허용한다."""
        if ctx.profile.get("role") not in roles:
            raise HTTPException(403, "권한이 없습니다.")
        if ctx.profile.get("is_demo"):
            raise HTTPException(403, "데모 계정은 읽기 전용이에요.")
        return ctx

    return checker
