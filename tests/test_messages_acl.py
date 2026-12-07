"""Message ACL, idempotency, edit/delete, reactions and pins."""

from tests.helpers import create_chat, register, send_message


async def _pair(client):
    a = await register(client)
    b = await register(client)
    chat = await create_chat(client, a["headers"], [b["id"]])
    return a, b, chat


async def test_non_member_cannot_read_or_send(client):
    a, b, chat = await _pair(client)
    outsider = await register(client)

    sent = await send_message(client, a["headers"], chat["id"], "hello")
    assert sent.status_code == 200, sent.text

    read = await client.get(
        f"/api/messages/chat/{chat['id']}", headers=outsider["headers"]
    )
    assert read.status_code == 403

    denied = await send_message(client, outsider["headers"], chat["id"], "intruder")
    assert denied.status_code == 403

    member_read = await client.get(
        f"/api/messages/chat/{chat['id']}", headers=b["headers"]
    )
    assert member_read.status_code == 200
    assert len(member_read.json()) == 1


async def test_client_msg_id_is_idempotent_http(client):
    a, _b, chat = await _pair(client)

    first = await send_message(
        client, a["headers"], chat["id"], "once", client_msg_id="outbox-1"
    )
    second = await send_message(
        client, a["headers"], chat["id"], "once", client_msg_id="outbox-1"
    )
    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert first.json()["id"] == second.json()["id"]

    history = await client.get(
        f"/api/messages/chat/{chat['id']}", headers=a["headers"]
    )
    assert len(history.json()) == 1


async def test_edit_and_delete_ownership(client):
    a, b, chat = await _pair(client)
    msg = (await send_message(client, a["headers"], chat["id"], "original")).json()

    edit_by_other = await client.patch(
        f"/api/messages/message/{msg['id']}",
        json={"encrypted_payload": "hijacked"},
        headers=b["headers"],
    )
    assert edit_by_other.status_code == 403

    edited = await client.patch(
        f"/api/messages/message/{msg['id']}",
        json={"encrypted_payload": "edited"},
        headers=a["headers"],
    )
    assert edited.status_code == 200
    assert edited.json()["encrypted_payload"] == "edited"
    assert edited.json()["edited_at"]

    delete_by_other = await client.delete(
        f"/api/messages/message/{msg['id']}", headers=b["headers"]
    )
    assert delete_by_other.status_code == 403

    deleted = await client.delete(
        f"/api/messages/message/{msg['id']}", headers=a["headers"]
    )
    assert deleted.status_code == 200

    history = await client.get(
        f"/api/messages/chat/{chat['id']}", headers=a["headers"]
    )
    row = history.json()[0]
    assert row["is_deleted"] == 1
    assert row["encrypted_payload"] == ""


async def test_reactions_toggle_and_hydrate(client):
    a, b, chat = await _pair(client)
    msg = (await send_message(client, a["headers"], chat["id"], "react me")).json()

    added = await client.post(
        f"/api/messages/message/{msg['id']}/reactions",
        json={"emoji": "👍"},
        headers=b["headers"],
    )
    assert added.status_code == 200, added.text
    assert added.json()["status"] == "added"
    assert added.json()["reactions"][0]["count"] == 1
    assert added.json()["reactions"][0]["me"] is True

    hydrated = await client.get(
        f"/api/messages/chat/{chat['id']}/reactions", headers=a["headers"]
    )
    assert hydrated.status_code == 200
    assert hydrated.json()["messages"][str(msg["id"])][0]["emoji"] == "👍"

    removed = await client.post(
        f"/api/messages/message/{msg['id']}/reactions",
        json={"emoji": "👍"},
        headers=b["headers"],
    )
    assert removed.status_code == 200
    assert removed.json()["status"] == "removed"
    assert removed.json()["reactions"] == []


async def test_pin_and_unpin(client):
    a, _b, chat = await _pair(client)
    msg = (await send_message(client, a["headers"], chat["id"], "pin me")).json()

    pinned = await client.post(
        f"/api/messages/message/{msg['id']}/pin", headers=a["headers"]
    )
    assert pinned.status_code == 200
    assert pinned.json()["status"] == "pinned"

    pins = await client.get(
        f"/api/messages/chat/{chat['id']}/pins", headers=a["headers"]
    )
    assert [p["message_id"] for p in pins.json()["pins"]] == [msg["id"]]

    unpinned = await client.delete(
        f"/api/messages/message/{msg['id']}/pin", headers=a["headers"]
    )
    assert unpinned.status_code == 200
    assert unpinned.json()["status"] == "unpinned"


async def test_block_prevents_private_messages(client):
    a, b, chat = await _pair(client)
    block = await client.post(
        f"/api/users/me/block/{b['id']}", headers=a["headers"]
    )
    assert block.status_code == 204

    denied = await send_message(client, b["headers"], chat["id"], "blocked")
    assert denied.status_code == 403
