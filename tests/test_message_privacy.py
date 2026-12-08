"""«Кто может писать мне первым»: per-user privacy on starting new chats."""

from tests.helpers import create_chat, register



async def _set_privacy(client, headers, value):
    return await client.patch(
        "/api/users/me/privacy/messages",
        json={"message_privacy": value},
        headers=headers,
    )


async def _create_private(client, headers, peer_id):
    return await client.post(
        "/api/chats/", json={"participant_ids": [peer_id]}, headers=headers
    )


async def test_default_everyone_and_visibility_of_the_setting(client):
    a = await register(client)
    b = await register(client)

    me = await client.get("/api/users/me", headers=a["headers"])
    assert me.status_code == 200
    assert me.json()["message_privacy"] == "everyone"

    # Other users never learn my policy.
    other = await client.get(f"/api/users/{a['id']}", headers=b["headers"])
    assert other.status_code == 200
    assert other.json()["message_privacy"] is None

    chat = await create_chat(client, a["headers"], [b["id"]])
    assert chat["chat_type"] == "private"


async def test_nobody_blocks_new_chats_but_not_existing_or_outgoing(client):
    a = await register(client)
    b = await register(client)
    c = await register(client)

    existing = await create_chat(client, a["headers"], [b["id"]])

    r = await _set_privacy(client, b["headers"], "nobody")
    assert r.status_code == 200
    assert r.json()["message_privacy"] == "nobody"

    denied = await _create_private(client, c["headers"], b["id"])
    assert denied.status_code == 403
    assert "первым" in denied.json()["detail"]

    # Existing 1:1 chat is returned (dedupe) instead of being blocked.
    again = await _create_private(client, a["headers"], b["id"])
    assert again.status_code == 200
    assert again.json()["id"] == existing["id"]

    # The restriction is about incoming chats: B can still start one with C.
    outgoing = await _create_private(client, b["headers"], c["id"])
    assert outgoing.status_code == 200

    # Continue messaging in the existing chat works.
    sent = await client.post(
        "/api/messages/",
        json={"chat_id": existing["id"], "encrypted_payload": "ciphertext"},
        headers=a["headers"],
    )
    assert sent.status_code == 200

    bad = await _set_privacy(client, b["headers"], "friends")
    assert bad.status_code == 422


async def test_contacts_requires_a_shared_chat(client):
    a = await register(client)
    b = await register(client)
    stranger = await register(client)
    contact = await register(client)

    r = await _set_privacy(client, b["headers"], "contacts")
    assert r.status_code == 200

    denied = await _create_private(client, stranger["headers"], b["id"])
    assert denied.status_code == 403

    # A shared group makes `contact` a contact even without a private chat.
    group = await create_chat(client, contact["headers"], [b["id"], a["id"]], name="Shared")
    assert group["chat_type"] == "group"

    allowed = await _create_private(client, contact["headers"], b["id"])
    assert allowed.status_code == 200, allowed.text
    assert allowed.json()["chat_type"] == "private"


async def test_block_wins_over_everyone(client):
    a = await register(client)
    b = await register(client)

    blocked = await client.post(f"/api/users/me/block/{a['id']}", headers=b["headers"])
    assert blocked.status_code == 204

    denied = await _create_private(client, a["headers"], b["id"])
    assert denied.status_code == 403
    assert "блокировке" in denied.json()["detail"]
