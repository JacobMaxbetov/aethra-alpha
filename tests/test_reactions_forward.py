"""Reactions / forward production edge cases (Sprint E2 block C)."""

from tests.helpers import create_chat, register, send_message


async def _pair(client):
    a = await register(client)
    b = await register(client)
    chat = await create_chat(client, a["headers"], [b["id"]])
    return a, b, chat


async def _react(client, headers, message_id, emoji):
    return await client.post(
        f"/api/messages/message/{message_id}/reactions",
        json={"emoji": emoji},
        headers=headers,
    )


async def _get_reactions(client, headers, message_id):
    return await client.get(
        f"/api/messages/message/{message_id}/reactions", headers=headers
    )


async def _get_chat_reactions(client, headers, chat_id):
    return await client.get(
        f"/api/messages/chat/{chat_id}/reactions", headers=headers
    )


async def test_reaction_toggle_aggregation_and_me_per_viewer(client):
    a = await register(client)
    b = await register(client)
    c = await register(client)
    chat = await create_chat(client, a["headers"], [b["id"], c["id"]], name="R")
    msg = (await send_message(client, a["headers"], chat["id"], "react")).json()
    mid = msg["id"]

    # Add/remove is a true toggle, and removing the last row clears the summary.
    first = await _react(client, b["headers"], mid, "❤️")
    assert first.status_code == 200 and first.json()["status"] == "added"
    second = await _react(client, b["headers"], mid, "❤️")
    assert second.status_code == 200 and second.json()["status"] == "removed"
    assert second.json()["reactions"] == []

    # Different users/emoji aggregate by emoji.
    assert (await _react(client, b["headers"], mid, "👍")).status_code == 200
    assert (await _react(client, c["headers"], mid, "👍")).status_code == 200
    assert (await _react(client, a["headers"], mid, "🔥")).status_code == 200

    as_a = (await _get_reactions(client, a["headers"], mid)).json()["reactions"]
    assert [(r["emoji"], r["count"], r["me"]) for r in as_a] == [
        ("👍", 2, False),
        ("🔥", 1, True),
    ]
    assert set(as_a[0]["user_ids"]) == {b["id"], c["id"]}

    as_b = (await _get_reactions(client, b["headers"], mid)).json()["reactions"]
    assert [(r["emoji"], r["count"], r["me"]) for r in as_b] == [
        ("👍", 2, True),
        ("🔥", 1, False),
    ]

    # Bulk hydrate (chat open) returns the same aggregate, per viewer.
    hydrated = (await _get_chat_reactions(client, b["headers"], chat["id"])).json()
    assert [r["emoji"] for r in hydrated["messages"][str(mid)]] == ["👍", "🔥"]

    # Removing one of two 👍 leaves count=1.
    left = await _react(client, b["headers"], mid, "👍")
    assert left.json()["reactions"][0] == {
        "emoji": "👍", "count": 1, "user_ids": [c["id"]], "me": False,
    }


async def test_reaction_validation_and_acl(client):
    a = await register(client)
    b = await register(client)
    c = await register(client)
    chat = await create_chat(client, a["headers"], [b["id"], c["id"]], name="ACL")
    msg = (await send_message(client, a["headers"], chat["id"], "react")).json()
    mid = msg["id"]
    outsider = await register(client)

    assert (await _react(client, a["headers"], mid, "🚀")).status_code == 400
    assert (await _react(client, a["headers"], mid, "")).status_code == 422
    assert (await _react(client, a["headers"], mid, "x" * 17)).status_code == 422
    assert (await _react(client, outsider["headers"], mid, "👍")).status_code == 403
    assert (await _get_reactions(client, outsider["headers"], mid)).status_code == 403
    assert (await _get_chat_reactions(client, outsider["headers"], chat["id"])).status_code == 403
    assert (await _react(client, a["headers"], 999_999, "👍")).status_code == 404
    assert (await _get_reactions(client, a["headers"], 999_999)).status_code == 404

    # Kicked member loses reaction read/write immediately.
    assert (await _react(client, b["headers"], mid, "👍")).status_code == 200
    kicked = await client.delete(
        f"/api/chats/{chat['id']}/members/{b['id']}", headers=a["headers"]
    )
    assert kicked.status_code == 204
    assert (await _react(client, b["headers"], mid, "👍")).status_code == 403
    assert (await _get_reactions(client, b["headers"], mid)).status_code == 403
    assert (await _get_chat_reactions(client, b["headers"], chat["id"])).status_code == 403


async def test_reactions_of_deleted_messages_are_not_hydrated(client):
    a, b, chat = await _pair(client)
    msg = (await send_message(client, a["headers"], chat["id"], "bye")).json()
    mid = msg["id"]
    assert (await _react(client, b["headers"], mid, "😂")).status_code == 200

    deleted = await client.delete(
        f"/api/messages/message/{mid}", headers=a["headers"]
    )
    assert deleted.status_code == 200

    assert (await _get_reactions(client, a["headers"], mid)).status_code == 404
    hydrated = (await _get_chat_reactions(client, a["headers"], chat["id"])).json()
    assert str(mid) not in hydrated["messages"]
    # Toggling on a tombstone is a 404, not a resurrected reaction row.
    assert (await _react(client, b["headers"], mid, "😂")).status_code == 404


async def test_forward_metadata_roundtrip_and_idempotency(client):
    a, b, chat = await _pair(client)
    source = (await send_message(client, a["headers"], chat["id"], "source")).json()

    fwd = await send_message(
        client,
        b["headers"],
        chat["id"],
        "forwarded-ciphertext",
        forwarded_from_message_id=source["id"],
        forwarded_from_chat_id=chat["id"],
        client_msg_id="fwd-1",
    )
    assert fwd.status_code == 200, fwd.text
    body = fwd.json()
    assert body["forwarded_from_message_id"] == source["id"]
    assert body["forwarded_from_chat_id"] == chat["id"]

    # Outbox replay with the same client_msg_id must not create a second bubble.
    replay = await send_message(
        client,
        b["headers"],
        chat["id"],
        "forwarded-ciphertext",
        forwarded_from_message_id=source["id"],
        forwarded_from_chat_id=chat["id"],
        client_msg_id="fwd-1",
    )
    assert replay.status_code == 200
    assert replay.json()["id"] == body["id"]

    history = await client.get(
        f"/api/messages/chat/{chat['id']}", headers=a["headers"]
    )
    rows = [m for m in history.json() if m["id"] == body["id"]]
    assert len(rows) == 1
    assert rows[0]["forwarded_from_message_id"] == source["id"]
    assert rows[0]["forwarded_from_chat_id"] == chat["id"]


async def test_empty_payload_is_rejected_before_it_becomes_an_empty_bubble(client):
    a, _b, chat = await _pair(client)
    for payload in ("", None):
        body = {"chat_id": chat["id"], "encrypted_payload": payload}
        r = await client.post("/api/messages/", json=body, headers=a["headers"])
        assert r.status_code == 422, (payload, r.text)
