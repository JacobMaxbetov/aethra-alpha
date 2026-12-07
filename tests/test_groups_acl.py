"""Group roles, kick ACL, invites and admin handover."""

from tests.helpers import create_chat, register, send_message


async def _group(client):
    a = await register(client)
    b = await register(client)
    c = await register(client)
    chat = await create_chat(client, a["headers"], [b["id"], c["id"]], name="Team")
    assert chat["chat_type"] == "group"
    assert chat["my_role"] == "admin"
    return a, b, c, chat


async def test_roles_and_rename_require_admin(client):
    a, b, _c, chat = await _group(client)

    members = await client.get(
        f"/api/chats/{chat['id']}/members", headers=b["headers"]
    )
    assert members.status_code == 200
    roles = {m["id"]: m["role"] for m in members.json()}
    assert roles[a["id"]] == "admin"
    assert roles[b["id"]] == "member"

    denied = await client.patch(
        f"/api/chats/{chat['id']}", json={"name": "Hijacked"}, headers=b["headers"]
    )
    assert denied.status_code == 403

    renamed = await client.patch(
        f"/api/chats/{chat['id']}", json={"name": "Renamed"}, headers=a["headers"]
    )
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "Renamed"


async def test_promote_demote_and_last_admin_guard(client):
    a, b, _c, chat = await _group(client)

    promote = await client.patch(
        f"/api/chats/{chat['id']}/members/{b['id']}/role",
        json={"role": "admin"},
        headers=a["headers"],
    )
    assert promote.status_code == 200
    assert promote.json()["role"] == "admin"

    demote_self = await client.patch(
        f"/api/chats/{chat['id']}/members/{a['id']}/role",
        json={"role": "member"},
        headers=a["headers"],
    )
    assert demote_self.status_code == 200

    # Now B is the only admin; demoting B must be rejected.
    last_admin = await client.patch(
        f"/api/chats/{chat['id']}/members/{b['id']}/role",
        json={"role": "member"},
        headers=b["headers"],
    )
    assert last_admin.status_code == 400


async def test_kick_immediately_blocks_access_and_rejoin(client):
    a, b, c, chat = await _group(client)
    msg = await send_message(client, a["headers"], chat["id"], "hello group")
    assert msg.status_code == 200

    kicked = await client.delete(
        f"/api/chats/{chat['id']}/members/{b['id']}", headers=a["headers"]
    )
    assert kicked.status_code == 204

    read = await client.get(
        f"/api/messages/chat/{chat['id']}", headers=b["headers"]
    )
    assert read.status_code == 403
    send = await send_message(client, b["headers"], chat["id"], "still here?")
    assert send.status_code == 403

    # C is still a member.
    still_read = await client.get(
        f"/api/messages/chat/{chat['id']}", headers=c["headers"]
    )
    assert still_read.status_code == 200

    invite = await client.post(
        f"/api/chats/{chat['id']}/invites",
        json={"max_uses": 5},
        headers=a["headers"],
    )
    assert invite.status_code == 200, invite.text
    token = invite.json()["token"]

    banned = await client.post(
        f"/api/chats/invites/join/{token}", headers=b["headers"]
    )
    assert banned.status_code == 403


async def test_invite_max_uses_and_join_acl(client):
    a, _b, _c, chat = await _group(client)
    d = await register(client)
    e = await register(client)

    invite = await client.post(
        f"/api/chats/{chat['id']}/invites",
        json={"max_uses": 1},
        headers=a["headers"],
    )
    token = invite.json()["token"]

    joined = await client.post(
        f"/api/chats/invites/join/{token}", headers=d["headers"]
    )
    assert joined.status_code == 200, joined.text
    assert d["id"] in joined.json()["participants"]

    exhausted = await client.post(
        f"/api/chats/invites/join/{token}", headers=e["headers"]
    )
    assert exhausted.status_code == 410


async def test_last_admin_leave_promotes_next_member(client):
    a = await register(client)
    b = await register(client)
    c = await register(client)
    # Two other participants make this a real group; a 1:1 chat is private.
    chat = await create_chat(
        client, a["headers"], [b["id"], c["id"]], name="Handover"
    )

    left = await client.delete(
        f"/api/chats/{chat['id']}/members/me", headers=a["headers"]
    )
    assert left.status_code == 204

    members = await client.get(
        f"/api/chats/{chat['id']}/members", headers=b["headers"]
    )
    roles = {m["id"]: m["role"] for m in members.json()}
    assert a["id"] not in roles
    assert roles[b["id"]] == "admin"
    assert roles[c["id"]] == "member"

    renamed = await client.patch(
        f"/api/chats/{chat['id']}", json={"name": "B is admin"}, headers=b["headers"]
    )
    assert renamed.status_code == 200

    gone = await client.get(
        f"/api/messages/chat/{chat['id']}", headers=a["headers"]
    )
    assert gone.status_code == 403
