"""@username lookup used by the «Новый чат» modal."""

from tests.helpers import register


async def test_username_lookup_accepts_at_and_any_case(client):
    owner = await register(client, username="MixedCase")
    viewer = await register(client)

    for raw in ("MixedCase", "@MixedCase", "mixedcase", "@mixedcase"):
        res = await client.get(
            f"/api/users/by-username/{raw}", headers=viewer["headers"]
        )
        assert res.status_code == 200, (raw, res.text)
        assert res.json()["id"] == owner["id"], raw

    unknown = await client.get(
        "/api/users/by-username/@NoSuchUser", headers=viewer["headers"]
    )
    assert unknown.status_code == 404

    invalid = await client.get(
        "/api/users/by-username/ab", headers=viewer["headers"]
    )
    assert invalid.status_code == 400
