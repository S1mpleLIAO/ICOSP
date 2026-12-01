"""Group approval acceptance using disposable users and real HTTP/PostgreSQL."""
import hashlib
import os
import secrets
from uuid import uuid4

import httpx
import psycopg
import pytest
from argon2 import PasswordHasher

from test_identity_live import rejected, submit_together, success


pytestmark = pytest.mark.skipif(os.getenv("ICOSP_RUN_LIVE_TESTS") != "1", reason="requires development services")


@pytest.fixture
def scenario():
    assert (os.getenv("PGDATABASE"), os.getenv("PGUSER"), os.getenv("PGHOST"), os.getenv("PGPORT")) == (
        "icosp", "icosp", "127.0.0.1", "55435")
    ids = [uuid4().hex for _ in range(3)]
    names = ["qa_gr_" + uid[:19] for uid in ids]
    groups = ["qa_group_request_" + uuid4().hex for _ in range(3)]
    password = secrets.token_urlsafe(24)
    encoded = PasswordHasher().hash(password)
    with (psycopg.connect(autocommit=True) as db,
          httpx.Client(base_url="http://127.0.0.1:18080/api/v1/", trust_env=False, timeout=10) as api):
        assert db.execute("SELECT current_database(),current_user,inet_server_port()").fetchone() == (
            "icosp", "icosp", 55435)
        try:
            with db.transaction():
                for uid, name in zip(ids, names):
                    db.execute("""INSERT INTO platform_user (id,issuer,external_subject,login_name,display_name)
                                  VALUES (%s,'local',%s,%s,%s)""", (uid, uid, name, "同名测试用户"))
                    db.execute("INSERT INTO local_credential (user_id,password_hash) VALUES (%s,%s)", (uid, encoded))
                    db.execute("INSERT INTO user_profile (user_id) VALUES (%s)", (uid,))
                db.execute("""INSERT INTO platform_user_role (user_id,role_id)
                              SELECT %s,id FROM platform_role WHERE code='superadmin'""", (ids[0],))
            auth = []
            for name in names:
                token = success(api.post("auth/sessions", json={"identifier": name, "password": password}), 201)
                auth.append({"Authorization": "Bearer " + token["access_token"]})
            yield api, db, ids, names, groups, auth
        finally:
            with db.transaction():
                db.execute("DELETE FROM group_request WHERE applicant_id=ANY(%s)", (ids,))
                db.execute("DELETE FROM user_group WHERE lower(name)=ANY(%s)", (groups,))
                db.execute("DELETE FROM platform_user WHERE id=ANY(%s) AND login_name=ANY(%s)", (ids, names))
                keys = ["login-account:" + hashlib.sha256(("id:" + uid).encode()).hexdigest() for uid in ids]
                db.execute("DELETE FROM auth_rate_limit WHERE bucket_key=ANY(%s)", (keys,))
            for table, column in (("group_request","applicant_id"), ("local_credential","user_id"),
                                  ("platform_user_role","user_id"), ("login_session","user_id"),
                                  ("group_member","user_id"), ("user_profile","user_id"), ("platform_user","id")):
                assert db.execute(f"SELECT count(*) FROM {table} WHERE {column}=ANY(%s)", (ids,)).fetchone() == (0,)
            assert db.execute("SELECT count(*) FROM user_group WHERE lower(name)=ANY(%s)", (groups,)).fetchone() == (0,)


def test_self_service_directory_and_concurrent_join(scenario):
    api, db, ids, names, groups, (admin, member, other) = scenario
    name = groups[0]
    group = success(api.post("groups", headers=admin, json={"name": name}), 201)["id"]
    profile = success(api.get("me/profile", headers=member), 200)
    assert profile["username"] == names[1] and profile["display_name"] != names[1]

    def directory(headers):
        result = success(api.get("me/group-directory", headers=headers,
                                 params={"q": name.upper(), "page": 1, "page_size": 1}), 200)
        assert result["total"] == 1 and result["page_size"] == 1
        return result["items"][0]

    before = {"id": group, "name": name, "is_member": False, "has_pending_request": False}
    assert directory(member) == before
    rejected(api.get("me/group-directory"), 401)
    rejected(api.get("admin/group-requests", headers=member), 403)

    def apply(_):
        return api.post("me/group-requests", headers=member, json={"kind": "join", "group_id": group, "reason": "项目合作"})

    responses = submit_together(apply, 1, 2)
    assert sorted(r.status_code for r in responses) == [201, 409]
    created = next(success(r, 201) for r in responses if r.status_code == 201)
    assert (created["status"],created["applicant_name"],created["applicant_username"]) == (
        "pending", profile["display_name"], names[1])
    assert set(created) == {"id","kind","group_id","group_name","applicant_name","applicant_username",
                            "status","reason","review_note","created_at","reviewed_at"}
    assert directory(member) == dict(before, has_pending_request=True) and directory(other) == before
    assert success(api.get("me/group-requests", headers=other), 200)["total"] == 0
    assert success(api.get("me/group-requests", headers=member), 200)["items"] == [created]
    assert success(api.get("admin/group-requests", headers=admin, params={"q": name}), 200)["items"] == [created]
    path = f"admin/group-requests/{created['id']}/review"
    rejected(api.post(path, headers=member, json={"decision": "approve"}), 403)
    assert rejected(api.post(path, headers=admin, json={"decision":"reject","review_note":" "}), 400) == "INVALID_FIELD"

    def approve(_):
        return api.post(path, headers=admin, json={"decision": "approve", "review_note": "同意"})

    results = submit_together(approve, 1, 2)
    assert sorted(r.status_code for r in results) == [200, 409]
    reviewed = next(success(r, 200) for r in results if r.status_code == 200)
    assert reviewed["status"] == "approved" and reviewed["reviewed_at"] and reviewed["review_note"] == "同意"
    assert directory(member) == dict(before, is_member=True)
    assert rejected(apply(1), 409) == "ALREADY_MEMBER"
    assert success(api.get("admin/group-requests", headers=admin, params={"q": name}), 200)["total"] == 0
    assert success(api.get("admin/group-requests", headers=admin, params={"q": name, "status": "approved"}), 200)["items"] == [reviewed]
    rejected(api.get("users", headers=member), 403)
    assert db.execute("SELECT count(*) FROM group_member WHERE group_id=%s AND user_id=%s", (group,ids[1])).fetchone() == (1,)


def test_create_group_approval_conflict_rejection_and_disabled_applicant(scenario):
    api, db, ids, names, groups, (admin, member, other) = scenario

    def create(who, name, **fields):
        return api.post("me/group-requests", headers=who, json={"kind": "create", "group_name": name, **fields})

    def review(req, decision, note=None):
        return api.post(f"admin/group-requests/{req['id']}/review", headers=admin,
                        json={"decision": decision, "review_note": note})

    rejected(create(member, "   "), 400)
    rejected(create(member, groups[0], reason="x"*501), 400)
    rejected(create(member, groups[0], applicant_id=ids[2]), 400)
    a = success(create(member, groups[0]), 201)
    assert a["group_id"] is None and a["reason"] is None
    assert rejected(create(member, groups[0].upper()), 409) == "REQUEST_PENDING"
    b = success(create(other, groups[0].upper()), 201)
    assert (a["applicant_name"], b["applicant_name"]) == ("同名测试用户", "同名测试用户")
    assert a["applicant_username"] != b["applicant_username"]
    assert db.execute("SELECT count(*) FROM user_group WHERE name=%s", (groups[0],)).fetchone() == (0,)
    assert rejected(review(a,"approve","x"*501), 400) == "INVALID_FIELD"
    approved = success(review(a, "approve"), 200)
    assert approved["group_id"] and approved["status"] == "approved"
    assert rejected(review(b, "approve"), 409) == "GROUP_NAME_TAKEN"
    assert rejected(create(other, groups[0]), 409) == "GROUP_NAME_TAKEN"
    denied = success(review(b, "reject", "请申请加入已有用户组"), 200)
    assert denied["group_id"] is None and denied["review_note"] == "请申请加入已有用户组"
    assert success(api.get("me/group-requests", headers=other), 200)["items"] == [denied]
    assert success(api.get("admin/group-requests", headers=admin,
                           params={"status":"rejected","q":groups[0]}), 200)["items"] == [denied]
    assert db.execute("SELECT user_id FROM group_member WHERE group_id=%s", (approved["group_id"],)).fetchall() == [(ids[1],)]
    assert db.execute("SELECT count(*) FROM platform_user_role WHERE user_id=ANY(%s)", (ids[1:],)).fetchone() == (0,)
    pending = success(create(other, groups[1]), 201)
    success(api.patch("users/" + ids[2], headers=admin, json={"enabled": False}), 200)
    rejected(create(other, groups[2]), 401)
    assert rejected(review(pending, "approve"), 409) == "USER_DISABLED"
    assert success(review(pending, "reject", "申请人已停用"), 200)["status"] == "rejected"
    assert db.execute("SELECT count(*) FROM user_group WHERE name=%s", (groups[1],)).fetchone() == (0,)
