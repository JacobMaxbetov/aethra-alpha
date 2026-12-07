"""Smoke tests for health, static shell and security headers."""


async def test_health(client):
    resp = await client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


async def test_security_headers_and_docs_disabled(client):
    resp = await client.get("/")
    assert resp.status_code == 200
    csp = resp.headers["content-security-policy"]
    assert "unsafe-inline" not in csp
    assert "script-src 'self'" in csp
    assert resp.headers["x-frame-options"] == "DENY"
    assert resp.headers["x-content-type-options"] == "nosniff"

    docs = await client.get("/docs")
    assert docs.status_code == 404


async def test_body_size_limit(client):
    oversized = "x" * (2 * 1024 * 1024 + 100)
    resp = await client.post(
        "/api/auth/login",
        content=oversized,
        headers={"Content-Type": "application/json"},
    )
    assert resp.status_code == 413
