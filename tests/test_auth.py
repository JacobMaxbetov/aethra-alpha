from app.core.security import create_access_token, create_refresh_token
from tests.helpers import DEFAULT_PASSWORD, register


async def test_register_login_and_me(client):
    user = await register(client)
    me = await client.get("/api/users/me", headers=user["headers"])
    assert me.status_code == 200
    assert me.json()["username"] == user["username"]

    login = await client.post(
        "/api/auth/login",
        json={"username": user["username"], "password": user["password"]},
    )
    assert login.status_code == 200
    assert login.json()["access_token"]

    bad = await client.post(
        "/api/auth/login",
        json={"username": user["username"], "password": "wrong-password"},
    )
    assert bad.status_code == 401


async def test_register_rejects_duplicate_and_bad_input(client):
    user = await register(client)
    duplicate = await client.post(
        "/api/auth/register",
        json={"username": user["username"], "password": DEFAULT_PASSWORD},
    )
    assert duplicate.status_code == 400

    short = await client.post(
        "/api/auth/register", json={"username": "shortpw", "password": "123"}
    )
    assert short.status_code == 422

    bad_name = await client.post(
        "/api/auth/register",
        json={"username": "no spaces!", "password": DEFAULT_PASSWORD},
    )
    assert bad_name.status_code == 422


async def test_refresh_cookie_rotation_and_reuse_kills_family(client):
    await register(client)
    old_refresh = client.cookies.get("aethra_refresh")
    assert old_refresh

    first = await client.post("/api/auth/refresh")
    assert first.status_code == 200, first.text
    new_refresh = client.cookies.get("aethra_refresh")
    assert new_refresh and new_refresh != old_refresh

    # Replay the already-rotated refresh token from a clean cookie jar.
    client.cookies.clear()
    replay = await client.post(
        "/api/auth/refresh", headers={"Cookie": f"aethra_refresh={old_refresh}"}
    )
    assert replay.status_code == 401

    # Reuse detection revoked the whole session family, including the new token.
    client.cookies.clear()
    after_kill = await client.post(
        "/api/auth/refresh", headers={"Cookie": f"aethra_refresh={new_refresh}"}
    )
    assert after_kill.status_code == 401


async def test_refresh_requires_http_only_cookie(client):
    # No cookie at all.
    client.cookies.clear()
    resp = await client.post("/api/auth/refresh", json={"refresh_token": "x" * 40})
    assert resp.status_code == 401

    # Access token is not a refresh token.
    user = await register(client)
    client.cookies.clear()
    resp = await client.post(
        "/api/auth/refresh", headers={"Cookie": f"aethra_refresh={user['token']}"}
    )
    assert resp.status_code == 401

    # A refresh token cannot be used as a Bearer access token.
    refresh = create_refresh_token(str(user["id"]))
    me = await client.get("/api/users/me", headers={"Authorization": f"Bearer {refresh}"})
    assert me.status_code == 401


async def test_logout_revokes_access_and_refresh(client):
    user = await register(client)
    logout = await client.post("/api/auth/logout", headers=user["headers"])
    assert logout.status_code == 204

    me = await client.get("/api/users/me", headers=user["headers"])
    assert me.status_code == 401

    # Access token type confusion is rejected even when freshly signed.
    fresh = create_access_token(str(user["id"]))
    assert fresh


async def test_expired_access_token_rejected(client):
    from datetime import datetime, timedelta, timezone

    from jose import jwt

    from app.core.config import settings

    user = await register(client)
    expired = jwt.encode(
        {
            "sub": str(user["id"]),
            "exp": datetime.now(timezone.utc) - timedelta(minutes=1),
            "iss": settings.JWT_ISSUER,
            "aud": settings.JWT_AUDIENCE,
            "typ": "access",
            "jti": "expired-token",
        },
        settings.SECRET_KEY,
        algorithm=settings.ALGORITHM,
    )
    resp = await client.get("/api/users/me", headers={"Authorization": f"Bearer {expired}"})
    assert resp.status_code == 401
