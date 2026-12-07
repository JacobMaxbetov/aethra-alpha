"""Regression tests for the one-time KeyPackage lifecycle (H-1)."""

from tests.helpers import register


async def _upload(client, headers, payload: str = "a" * 64):
    resp = await client.post(
        "/api/key_packages/",
        json={"key_package": payload, "ecdh_public_key": "b" * 64},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text


async def _fetch(client, headers, user_id: int):
    resp = await client.get(
        f"/api/key_packages/?user_ids={user_id}", headers=headers
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


async def test_upload_fetch_consume_marks_used_once(client):
    owner = await register(client)
    adder = await register(client)

    await _upload(client, owner["headers"])
    packages = await _fetch(client, adder["headers"], owner["id"])
    assert len(packages) == 1
    kp_id = packages[0]["key_package_id"]

    consumed = await client.post(
        "/api/key_packages/consume",
        json={"key_package_id": kp_id, "owner_user_id": owner["id"]},
        headers=adder["headers"],
    )
    assert consumed.status_code == 200, consumed.text
    assert consumed.json()["status"] == "consumed"

    # Consumed package must never be handed out again.
    assert await _fetch(client, adder["headers"], owner["id"]) == []

    again = await client.post(
        "/api/key_packages/consume",
        json={"key_package_id": kp_id, "owner_user_id": owner["id"]},
        headers=adder["headers"],
    )
    assert again.status_code == 404


async def test_consume_with_wrong_owner_does_not_burn_package(client):
    owner = await register(client)
    other = await register(client)
    adder = await register(client)

    await _upload(client, owner["headers"])
    packages = await _fetch(client, adder["headers"], owner["id"])
    kp_id = packages[0]["key_package_id"]

    wrong = await client.post(
        "/api/key_packages/consume",
        json={"key_package_id": kp_id, "owner_user_id": other["id"]},
        headers=adder["headers"],
    )
    assert wrong.status_code == 404

    # Still available for the real owner.
    assert len(await _fetch(client, adder["headers"], owner["id"])) == 1


async def test_duplicate_kp_endpoint_removed(client):
    """/api/mls/key_packages was merged into /api/key_packages."""
    resp = await client.get("/api/mls/key_packages?user_ids=1")
    assert resp.status_code in (404, 405)
