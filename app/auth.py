"""Password sign-in through Supabase; tokens are only stored in HttpOnly cookies."""

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.cloud import ACCESS_COOKIE, REFRESH_COOKIE
from app.document_view import PRIVATE_HEADERS


class Credentials(BaseModel):
    email: str = Field(
        min_length=3, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$"
    )
    password: str = Field(min_length=1, max_length=256)


def session_response(settings, cloud, data):
    token = data.get("access_token")
    if not token or not data.get("refresh_token"):
        raise HTTPException(401, "Sign-in could not establish a session")
    identity = cloud.identify(token)
    response = JSONResponse(
        {"authenticated": True, "email": identity.email}, headers=PRIVATE_HEADERS
    )
    for name, value, age in (
        (ACCESS_COOKIE, token, min(int(data.get("expires_in", 3600)), 86400)),
        (REFRESH_COOKIE, data["refresh_token"], 30 * 86400),
    ):
        response.set_cookie(
            name,
            value,
            max_age=age,
            httponly=True,
            secure=settings.cookie_secure,
            samesite="lax",
            path="/",
        )
    return response


def install_auth(application, settings):
    def cloud(request):
        if request.app.state.cloud is None:
            raise HTTPException(404, "Cloud sign-in is not enabled")
        return request.app.state.cloud

    @application.get("/v1/auth/config", include_in_schema=False)
    def config():
        return JSONResponse(
            {"enabled": settings.auth_mode == "supabase"}, headers=PRIVATE_HEADERS
        )

    @application.get("/healthz", include_in_schema=False)
    def health():
        return {"status": "ok", "app": "DOC.ai"}

    @application.post("/v1/auth/login", include_in_schema=False)
    def login(credentials: Credentials, request: Request):
        provider = cloud(request)
        request.app.state.tenants.rate_limit(
            ("login", request.client.host if request.client else "unknown"), limit=10
        )
        return session_response(
            settings, provider, provider.login(credentials.email, credentials.password)
        )

    @application.post("/v1/auth/signup", include_in_schema=False)
    def signup(credentials: Credentials, request: Request):
        provider = cloud(request)
        if len(credentials.password) < 12:
            raise HTTPException(422, "Use a password with at least 12 characters")
        request.app.state.tenants.rate_limit(
            ("signup", request.client.host if request.client else "unknown"),
            limit=3,
            window=3600,
        )
        data = provider.signup(credentials.email, credentials.password)
        if data.get("access_token"):
            return session_response(settings, provider, data)
        return JSONResponse(
            {
                "authenticated": False,
                "message": "Check your email to confirm your account, then sign in.",
            },
            headers=PRIVATE_HEADERS,
        )

    @application.get("/v1/auth/session", include_in_schema=False)
    def session(request: Request):
        provider = cloud(request)
        token = request.cookies.get(ACCESS_COOKIE)
        if token:
            try:
                identity = provider.identify(token)
                return JSONResponse(
                    {"authenticated": True, "email": identity.email},
                    headers=PRIVATE_HEADERS,
                )
            except HTTPException as exc:
                if exc.status_code != 401:
                    raise
        refresh = request.cookies.get(REFRESH_COOKIE)
        if not refresh:
            return JSONResponse({"authenticated": False}, headers=PRIVATE_HEADERS)
        try:
            return session_response(settings, provider, provider.refresh(refresh))
        except HTTPException as exc:
            if exc.status_code != 401:
                raise
            response = JSONResponse({"authenticated": False}, headers=PRIVATE_HEADERS)
            response.delete_cookie(ACCESS_COOKIE, path="/")
            response.delete_cookie(REFRESH_COOKIE, path="/")
            return response

    @application.post("/v1/auth/logout", include_in_schema=False)
    def logout(request: Request):
        provider = cloud(request)
        token = request.cookies.get(ACCESS_COOKIE)
        if token:
            provider.call("POST", "auth/v1/logout?scope=local", token)
        response = JSONResponse({"authenticated": False}, headers=PRIVATE_HEADERS)
        response.delete_cookie(ACCESS_COOKIE, path="/")
        response.delete_cookie(REFRESH_COOKIE, path="/")
        return response
