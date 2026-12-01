"""Group and user administration acceptance checks. Run like test_identity_live.py.

Each test provisions a temporary superadmin role for its own registered account.
The suite creates five synthetic users. Only the group test creates groups.
"""
from uuid import uuid4

import pytest

from test_identity_live import live, pytestmark, rejected, success


def own_user_id(live, account):
    user_id, = live.db.execute(
        "SELECT user_id FROM local_credential WHERE email_key = %s", (account.email,)
    ).fetchone()
    return user_id


@pytest.fixture
def admin(live):
    account = live.register()
    user_id = own_user_id(live, account)
    role_id, = live.db.execute(
        """INSERT INTO platform_user_role (user_id, role_id)
           SELECT %s, id FROM platform_role WHERE code = 'superadmin'
           RETURNING role_id""", (user_id,),
    ).fetchone()
    try:
        yield user_id, live.login(account, account.username)
    finally:
        live.db.execute("DELETE FROM platform_user_role WHERE user_id=%s AND role_id=%s", (user_id, role_id))


def page(live, path, headers, query, number=1):
    result = success(live.api.get(path, headers=headers, params={
        "q": query, "page": number, "page_size": 1,
    }), 200)
    assert result["page"] == number
    assert result["page_size"] == 1
    assert len(result["items"]) <= 1
    return result


def test_new_user_can_login_without_groups_and_status_controls_sessions(live, admin):
    _, headers = admin
    user = live.register()
    user_id = own_user_id(live, user)
    count, = live.db.execute("SELECT count(*) FROM group_member WHERE user_id=%s", (user_id,)).fetchone()
    assert count == 0
    old_session = live.login(user, user.username)
    assert success(live.api.get("me/profile", headers=old_session), 200)["user_id"] == user_id
    url = f"users/{user_id}"
    for query in (user.username, user.email):
        result = page(live, "users", headers, query)
        assert result["total"] == 1
        row, = result["items"]
        assert (row["id"], row["username"], row["display_name"], row["email"], row["enabled"]) == (
            user_id, user.username, user.display_name, user.email, True,
        )
    beyond = page(live, "users", headers, user.username, number=2)
    assert (beyond["items"], beyond["total"]) == ([], 1)

    success(live.api.patch(url, headers=headers, json={"enabled": False}), 200)
    assert page(live, "users", headers, user.username)["items"][0]["enabled"] is False
    rejected(live.api.get("me/profile", headers=old_session), 401)
    rejected(live.api.post("auth/sessions", json={"identifier": user.username, "password": user.password}), 401)
    success(live.api.patch(url, headers=headers, json={"enabled": True}), 200)
    assert page(live, "users", headers, user.username)["items"][0]["enabled"] is True
    rejected(live.api.get("me/profile", headers=old_session), 401)
    new_session = live.login(user, user.username)
    assert success(live.api.get("me/profile", headers=new_session), 200)["user_id"] == user_id


def test_superadmin_cannot_disable_self(live, admin):
    user_id, headers = admin
    rejected(live.api.patch(f"users/{user_id}", headers=headers, json={"enabled": False}), 409)
    profile = success(live.api.get("me/profile", headers=headers), 200)
    assert profile["user_id"] == user_id and profile["is_superadmin"] is True


def test_group_lifecycle_membership_and_access(live, admin):
    _, headers = admin
    member = live.register()
    user_id = own_user_id(live, member)
    ordinary = live.login(member, member.username)
    prefix = "icospqa_group_" + uuid4().hex
    names = [prefix + suffix for suffix in ("_a", "_b", "_renamed", "_denied")]
    group_api = live.api
    try:
        first = success(group_api.post("groups", headers=headers, json={"name": names[0]}), 201)
        second = success(group_api.post("groups", headers=headers, json={"name": names[1]}), 201)
        for group, name in zip((first, second), names):
            assert group["name"] == name and group["member_count"] == 0
        one = "groups/" + first["id"]
        two = "groups/" + second["id"]
        rejected(group_api.post("groups", headers=headers, json={"name": names[0]}), 409)
        rejected(group_api.patch(one, headers=headers, json={"name": names[1]}), 409)
        assert success(group_api.get(one, headers=headers), 200)["name"] == names[0]
        success(group_api.patch(one, headers=headers, json={"name": names[2]}), 200)
        assert success(group_api.get(one, headers=headers), 200)["name"] == names[2]
        groups = [page(live, "groups", headers, prefix, n) for n in (1, 2)]
        assert all(result["total"] == 2 for result in groups)
        assert {result["items"][0]["id"] for result in groups} == {first["id"], second["id"]}

        member_url = one + "/members/" + user_id
        for method, path, data in (
            ("GET", "users", None), ("PATCH", "users/" + user_id, {"enabled": False}),
            ("GET", "groups", None), ("POST", "groups", {"name": names[3]}),
            ("GET", one, None), ("PATCH", one, {"name": names[3]}),
            ("GET", one + "/members", None), ("PUT", member_url, None), ("DELETE", member_url, None),
        ):
            rejected(group_api.request(method, path, headers=ordinary, json=data), 403)

        for group in (first, first, second):
            path = f"groups/{group['id']}/members/{user_id}"
            result = success(group_api.put(path, headers=headers), 200)
            assert (result["group_id"], result["user_id"], result["member"]) == (group["id"], user_id, True)
        for url in (one, two):
            members = page(live, url + "/members", headers, member.username)
            assert members["total"] == 1 and members["items"][0]["id"] == user_id
            assert success(group_api.get(url, headers=headers), 200)["member_count"] == 1

        for _ in range(2):
            result = success(group_api.delete(member_url, headers=headers), 200)
            assert (result["group_id"], result["user_id"], result["member"]) == (first["id"], user_id, False)
        assert page(live, one + "/members", headers, member.username)["total"] == 0
        assert success(group_api.get(one, headers=headers), 200)["member_count"] == 0
        assert page(live, two + "/members", headers, member.username)["total"] == 1
        success(group_api.delete(two + "/members/" + user_id, headers=headers), 200)
        count, = live.db.execute("SELECT count(*) FROM group_member WHERE user_id=%s", (user_id,)).fetchone()
        assert count == 0
        fresh_session = live.login(member, member.username)
        assert success(group_api.get("me/profile", headers=fresh_session), 200)["user_id"] == user_id
    finally:
        live.db.execute("DELETE FROM user_group WHERE name = ANY(%s)", (names,))
