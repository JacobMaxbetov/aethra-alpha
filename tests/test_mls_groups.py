"""Server-side MLS group consistency for multi-device / Welcome / Remove flows.

The MLS crypto itself runs in the browser (OpenMLS WASM). What the server owns
is ACL and opaque storage, so that is what these tests pin down:

* a Welcome stored for a user survives reload (F5) and is readable from every
  device/session of that user, but from nobody else;
* after a kick/leave the removed user instantly loses Welcome, relay and
  history-key access, even though old rows may still exist in the DB;
* history-key envelopes have a per-owner overwrite policy (a member cannot
  plant or destroy another member's key).
"""

from tests.helpers import DEFAULT_PASSWORD, create_chat, register

WELCOME = "d2VsY29tZQ=="
RATCHET = "cmF0Y2hldA=="


async def _group(client):
    a = await register(client)
    b = await register(client)
    c = await register(client)
    chat = await create_chat(client, a["headers"], [b["id"], c["id"]], name="MLS team")
    assert chat["chat_type"] == "group"
    assert chat["mls_group_id"]
    return a, b, c, chat


async def _login(client, user):
    """Second session/device for an existing account."""
    resp = await client.post(
        "/api/auth/login",
        json={"username": user["username"], "password": DEFAULT_PASSWORD},
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def _send_welcome(client, headers, mls_group_id, target_user_id,
                       welcome=WELCOME, ratchet=RATCHET, leaf=None):
    body = {
        "mls_group_id": mls_group_id,
        "target_user_id": target_user_id,
        "welcome_message": welcome,
        "ratchet_tree": ratchet,
    }
    if leaf is not None:
        body["target_leaf_index"] = leaf
    return await client.post("/api/mls/welcome", json=body, headers=headers)


async def _get_welcomes(client, headers, mls_group_id):
    return await client.get(
        f"/api/mls/group/{mls_group_id}/welcome", headers=headers
    )


async def _get_leaves(client, headers, mls_group_id):
    return await client.get(
        f"/api/mls/group/{mls_group_id}/leaves", headers=headers
    )


async def _relay(client, headers, mls_group_id, message_type="application", payload="cGF5bG9hZA=="):
    return await client.post(
        "/api/mls/relay",
        json={
            "mls_group_id": mls_group_id,
            "payload": payload,
            "message_type": message_type,
        },
        headers=headers,
    )


async def test_welcome_is_per_target_and_multi_device(client):
    a, b, c, chat = await _group(client)
    gid = chat["mls_group_id"]

    sent = await _send_welcome(client, a["headers"], gid, b["id"])
    assert sent.status_code == 200, sent.text
    welcome_id = sent.json()["welcome_id"]

    # Device 1 and device 2 of the same user both see the same server-stored
    # Welcome (the client may join from either; rows are only cleared by the
    # client/consume flow).
    for headers in (b["headers"], await _login(client, b)):
        got = await _get_welcomes(client, headers, gid)
        assert got.status_code == 200, got.text
        rows = got.json()
        assert [r["id"] for r in rows] == [welcome_id]
        assert rows[0]["welcome_message"] == WELCOME
        assert rows[0]["ratchet_tree"] == RATCHET

    # Reload/F5: reading is idempotent, nothing is consumed server-side.
    again = await _get_welcomes(client, b["headers"], gid)
    assert [r["id"] for r in again.json()] == [welcome_id]

    # Another member of the same group must not see B's Welcome.
    other = await _get_welcomes(client, c["headers"], gid)
    assert other.status_code == 200
    assert other.json() == []

    # Non-member cannot read or write Welcome.
    outsider = await register(client)
    denied = await _get_welcomes(client, outsider["headers"], gid)
    assert denied.status_code == 403
    denied = await _send_welcome(client, outsider["headers"], gid, b["id"])
    assert denied.status_code == 403

    # Target must be a member of the MLS group.
    bad_target = await _send_welcome(client, a["headers"], gid, outsider["id"])
    assert bad_target.status_code == 400

    # Unknown group is indistinguishable from "not a member".
    missing = await _get_welcomes(client, a["headers"], "mls_" + "0" * 16)
    assert missing.status_code == 403


async def test_multiple_welcomes_are_newest_first(client):
    """Re-invite/Welcome resend: the client must see the latest Welcome first.

    created_at can tie (same second, SQLite), so ordering falls back to id.
    """
    a, b, _c, chat = await _group(client)
    gid = chat["mls_group_id"]

    first = await _send_welcome(client, a["headers"], gid, b["id"], welcome="Zmlyc3Q=")
    second = await _send_welcome(client, a["headers"], gid, b["id"], welcome="c2Vjb25k")
    assert first.status_code == second.status_code == 200
    first_id = first.json()["welcome_id"]
    second_id = second.json()["welcome_id"]

    rows = (await _get_welcomes(client, b["headers"], gid)).json()
    assert [r["id"] for r in rows] == [second_id, first_id]
    assert rows[0]["welcome_message"] == "c2Vjb25k"


async def test_welcome_and_relay_locked_out_after_kick(client):
    a, b, c, chat = await _group(client)
    gid = chat["mls_group_id"]

    assert (await _send_welcome(client, a["headers"], gid, b["id"])).status_code == 200
    assert (await _get_welcomes(client, b["headers"], gid)).json()

    # B can relay commits/applications while a member.
    assert (await _relay(client, b["headers"], gid, "commit")).status_code == 200

    kicked = await client.delete(
        f"/api/chats/{chat['id']}/members/{b['id']}", headers=a["headers"]
    )
    assert kicked.status_code == 204

    # Welcome rows may still exist, but the removed user can no longer read
    # them, nor relay a Remove commit / application message.
    assert (await _get_welcomes(client, b["headers"], gid)).status_code == 403
    assert (await _relay(client, b["headers"], gid, "commit")).status_code == 403
    assert (await _relay(client, b["headers"], gid, "application")).status_code == 403

    # Remaining members keep working.
    assert (await _relay(client, a["headers"], gid, "commit")).status_code == 200
    assert (await _relay(client, c["headers"], gid, "application")).status_code == 200

    # A second device of the kicked user is blocked too (ACL is per user).
    b2 = await _login(client, b)
    assert (await _get_welcomes(client, b2, gid)).status_code == 403
    assert (await _relay(client, b2, gid)).status_code == 403


async def test_relay_acl_and_payload_validation(client):
    a, b, _c, chat = await _group(client)
    gid = chat["mls_group_id"]
    outsider = await register(client)

    assert (await _relay(client, outsider["headers"], gid)).status_code == 403
    assert (await _relay(client, a["headers"], gid, "proposal")).status_code == 200
    assert (await _relay(client, b["headers"], gid, "welcome")).status_code == 200

    # Opaque payload bounds / enum are enforced by the schema.
    assert (await _relay(client, a["headers"], gid, payload="")).status_code == 422
    assert (await _relay(client, a["headers"], gid, message_type="bogus")).status_code == 422
    too_big = "A" * 262_145
    assert (await _relay(client, a["headers"], gid, payload=too_big)).status_code == 422

    # Legacy direct group creation stays closed.
    legacy = await client.post(
        "/api/mls/group",
        json={"name": "x", "participant_ids": [b["id"]]},
        headers=a["headers"],
    )
    assert legacy.status_code == 410


async def test_history_key_envelope_acl_and_overwrite_policy(client):
    a, b, c, chat = await _group(client)
    gid = chat["mls_group_id"]
    outsider = await register(client)

    async def upload(headers, envelopes):
        return await client.post(
            "/api/history_keys/", json={"envelopes": envelopes}, headers=headers
        )

    async def get(headers):
        return await client.get(f"/api/history_keys/{gid}", headers=headers)

    # Creator wraps the history key for B.
    r = await upload(a["headers"], [{
        "mls_group_id": gid, "user_id": b["id"], "encrypted_key": "env-for-b-v1",
    }])
    assert r.status_code == 200, r.text
    assert r.json()["count"] == 1

    # B reads it from both devices; C has no envelope; outsider is denied.
    assert (await get(b["headers"])).json()["encrypted_key"] == "env-for-b-v1"
    assert (await get(await _login(client, b))).json()["encrypted_key"] == "env-for-b-v1"
    assert (await get(c["headers"])).status_code == 404
    assert (await get(outsider["headers"])).status_code == 403

    # Owner may rotate their own envelope (new device bootstrap).
    r = await upload(b["headers"], [{
        "mls_group_id": gid, "user_id": b["id"], "encrypted_key": "env-for-b-v2",
    }])
    assert r.status_code == 200 and r.json()["count"] == 1
    assert (await get(b["headers"])).json()["encrypted_key"] == "env-for-b-v2"

    # Non-creator cannot replace somebody else's envelope...
    r = await upload(c["headers"], [{
        "mls_group_id": gid, "user_id": b["id"], "encrypted_key": "evil",
    }])
    assert r.status_code == 403
    # ...but every member may bootstrap their own missing envelope.
    r = await upload(c["headers"], [{
        "mls_group_id": gid, "user_id": c["id"], "encrypted_key": "self",
    }])
    assert r.status_code == 200 and r.json()["count"] == 1
    assert (await get(c["headers"])).json()["encrypted_key"] == "self"
    assert (await get(b["headers"])).json()["encrypted_key"] == "env-for-b-v2"

    # Creator cannot overwrite an existing peer envelope either (skipped).
    r = await upload(a["headers"], [{
        "mls_group_id": gid, "user_id": b["id"], "encrypted_key": "creator-overwrite",
    }])
    assert r.status_code == 200 and r.json()["skipped"] == 1
    assert (await get(b["headers"])).json()["encrypted_key"] == "env-for-b-v2"

    # Non-member target is rejected.
    r = await upload(a["headers"], [{
        "mls_group_id": gid, "user_id": outsider["id"], "encrypted_key": "x",
    }])
    assert r.status_code == 400

    # After a kick the envelope is gone and the user is locked out.
    kicked = await client.delete(
        f"/api/chats/{chat['id']}/members/{b['id']}", headers=a["headers"]
    )
    assert kicked.status_code == 204
    assert (await get(b["headers"])).status_code == 403
    assert (await get(await _login(client, b))).status_code == 403
    r = await upload(a["headers"], [{
        "mls_group_id": gid, "user_id": b["id"], "encrypted_key": "late",
    }])
    assert r.status_code == 400


async def test_leaf_registry_roundtrip_and_acl(client):
    """Leaf registry lets any member/device rebuild userId → leaf for Remove."""
    a, b, c, chat = await _group(client)
    gid = chat["mls_group_id"]
    outsider = await register(client)

    # Founder is always leaf 0: chat creation seeds the registry.
    leaves = (await _get_leaves(client, a["headers"], gid)).json()["leaves"]
    assert leaves == [{"user_id": a["id"], "leaf_index": 0}]

    # The Welcome that adds B carries the leaf OpenMLS gave B.
    sent = await _send_welcome(client, a["headers"], gid, b["id"], leaf=1)
    assert sent.status_code == 200, sent.text

    expected = [
        {"user_id": a["id"], "leaf_index": 0},
        {"user_id": b["id"], "leaf_index": 1},
    ]
    # Every member reads it, from any device (F5 / second session).
    for headers in (a["headers"], b["headers"], await _login(client, b), c["headers"]):
        got = await _get_leaves(client, headers, gid)
        assert got.status_code == 200, got.text
        assert got.json()["leaves"] == expected
    # Non-member and unknown group are denied the same way.
    assert (await _get_leaves(client, outsider["headers"], gid)).status_code == 403
    assert (await _get_leaves(client, a["headers"], "mls_" + "0" * 16)).status_code == 403

    # Retry of the same Welcome for the same target is allowed...
    assert (await _send_welcome(client, a["headers"], gid, b["id"], leaf=1)).status_code == 200
    # ...but a leaf cannot be assigned to two members.
    clash = await _send_welcome(client, a["headers"], gid, c["id"], leaf=1)
    assert clash.status_code == 409
    # Target must belong to the MLS group, and the leaf must be sane.
    assert (await _send_welcome(client, a["headers"], gid, outsider["id"], leaf=2)).status_code == 400
    assert (await _send_welcome(client, a["headers"], gid, c["id"], leaf=-1)).status_code == 422

    # Legacy Welcome without a leaf does not corrupt the registry.
    assert (await _send_welcome(client, a["headers"], gid, c["id"])).status_code == 200
    assert len((await _get_leaves(client, a["headers"], gid)).json()["leaves"]) == 2


async def test_leaf_registry_cleared_on_kick_and_leave(client):
    a, b, c, chat = await _group(client)
    gid = chat["mls_group_id"]
    for user, leaf in ((b, 1), (c, 2)):
        assert (await _send_welcome(client, a["headers"], gid, user["id"], leaf=leaf)).status_code == 200
    assert len((await _get_leaves(client, a["headers"], gid)).json()["leaves"]) == 3

    kicked = await client.delete(
        f"/api/chats/{chat['id']}/members/{b['id']}", headers=a["headers"]
    )
    assert kicked.status_code == 204
    left = await client.delete(
        f"/api/chats/{chat['id']}/members/me", headers=c["headers"]
    )
    assert left.status_code == 204

    leaves = (await _get_leaves(client, a["headers"], gid)).json()["leaves"]
    assert leaves == [{"user_id": a["id"], "leaf_index": 0}]
