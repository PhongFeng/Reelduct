"""Operator login, logout, and session status endpoints."""
from __future__ import annotations

import hmac

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

from reelduct.server.auth import SESSION_COOKIE_NAME, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str
    password: str


@router.get("/me")
async def auth_me(request: Request) -> dict[str, object]:
    auth = request.app.state.auth
    user = auth.get_current_user(request)
    return {
        "authenticated": bool(user),
        "auth_required": auth.config.auth_required,
        "login_configured": auth.can_login(),
        "user": user,
    }


@router.post("/login")
async def auth_login(body: LoginRequest, request: Request, response: Response) -> dict[str, object]:
    auth = request.app.state.auth
    if not auth.config.auth_required:
        return {"authenticated": True, "user": auth.config.operator_user}
    ip = auth.client_ip(request)
    if auth.rate_limiter.is_blocked(ip):
        raise HTTPException(status_code=429, detail="Too many failed login attempts. Try again later.")
    if not auth.can_login():
        raise HTTPException(status_code=503, detail="Operator login is not configured on server")
    user_ok = hmac.compare_digest(body.username.strip(), auth.config.operator_user)
    pass_ok = verify_password(body.password, auth.config.operator_pass_hash)
    if not (user_ok and pass_ok):
        auth.rate_limiter.check_and_record_failure(ip)
        raise HTTPException(status_code=401, detail="Invalid username or password")
    token = auth.create_session_token(auth.config.operator_user)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=auth.config.session_ttl_sec,
        httponly=True,
        samesite="lax",
        secure=auth.config.secure_cookie,
        path="/",
    )
    return {"authenticated": True, "user": auth.config.operator_user}


@router.post("/logout")
async def auth_logout(request: Request, response: Response) -> dict[str, object]:
    auth = request.app.state.auth
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=auth.config.secure_cookie,
    )
    return {"authenticated": False}
