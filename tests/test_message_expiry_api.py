"""Disappearing-message API: TTL surfaced to the client and expired pins hidden."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.models.message import Message
from tests.helpers import create_chat, register, send_message


async def _pair(client):
    a = await register(client)
    b = await register(client)
    chat = await create_chat(client, a["headers"], [b["id"]])
    return a, b, chat


async def test_relay_response_and_duplicate_include_expiry(client):
    a, _b, chat = await _pair(client)
    set_ttl = await client.patch(
        f"/api/chats/{chat['id']}/disappear",
        json={"disappear_after_sec": 30},
        headers=a["headers"],
    )
    assert set_ttl.status_code == 200, set_ttl.text

    body = {
        "mls_group_id": chat["mls_group_id"],
        "chat_id": chat["id"],
        "payload": "ciphertext",
        "message_type": "application",
        "client_msg_id": "ttl-1",
    }
    sent = await client.post("/api/messages/mls/relay", json=body, headers=a["headers"])
    assert sent.status_code == 200, sent.text
    assert sent.json()["expires_at"], "client needs the TTL to render the ⏱ badge"

    replay = await client.post("/api/messages/mls/relay", json=body, headers=a["headers"])
    assert replay.status_code == 200
    assert replay.json().get("duplicate") is True
    assert replay.json()["expires_at"] == sent.json()["expires_at"]


async def test_pins_hide_expired_messages(client, db_session):
    a, _b, chat = await _pair(client)
    msg = (await send_message(client, a["headers"], chat["id"], "pin then expire")).json()

    pinned = await client.post(
        f"/api/messages/message/{msg['id']}/pin", headers=a["headers"]
    )
    assert pinned.status_code == 200

    row = (
        await db_session.execute(select(Message).where(Message.id == msg["id"]))
    ).scalar_one()
    row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    await db_session.commit()

    pins = await client.get(
        f"/api/messages/chat/{chat['id']}/pins", headers=a["headers"]
    )
    assert pins.status_code == 200
    assert pins.json()["pins"] == []
