"""Session revocation: a password change or reset must kill existing JWTs."""
from datetime import UTC, datetime, timedelta

import jwt

from tests.conftest import auth_header, make_user


def _me(client, headers):
    return client.get("/api/auth/me", headers=headers).status_code


def test_change_password_revokes_other_sessions_but_keeps_this_one(client, app):
    user = make_user(app)
    old = auth_header(app, user)
    other_device = auth_header(app, user)
    assert _me(client, old) == 200

    r = client.post(
        "/api/auth/change-password",
        headers=old,
        json={"currentPassword": "password123", "newPassword": "brandnewpass1"},
    )
    assert r.status_code == 200

    # Every token issued before the change is dead, including the caller's old one.
    assert _me(client, old) == 401
    assert _me(client, other_device) == 401
    # The fresh token returned to the caller works.
    fresh = {"Authorization": f"Bearer {r.get_json()['token']}"}
    assert _me(client, fresh) == 200


def test_failed_password_change_revokes_nothing(client, app):
    user = make_user(app)
    headers = auth_header(app, user)
    r = client.post(
        "/api/auth/change-password",
        headers=headers,
        json={"currentPassword": "wrong-password", "newPassword": "brandnewpass1"},
    )
    assert r.status_code == 400
    assert _me(client, headers) == 200


def test_password_reset_revokes_existing_sessions(client, app):
    from auth import issue_reset_token
    from models import User

    user = make_user(app)
    stolen = auth_header(app, user)
    with app.app_context():
        reset = issue_reset_token(User.query.get(user["id"]))

    r = client.post("/api/auth/reset-password", json={"token": reset, "password": "resetpass123"})
    assert r.status_code == 200
    assert _me(client, stolen) == 401
    assert _me(client, {"Authorization": f"Bearer {r.get_json()['token']}"}) == 200


def test_logout_all_revokes_others_and_keeps_caller(client, app):
    user = make_user(app)
    a = auth_header(app, user)
    b = auth_header(app, user)
    r = client.post("/api/auth/logout-all", headers=a)
    assert r.status_code == 200
    assert _me(client, a) == 401
    assert _me(client, b) == 401
    assert _me(client, {"Authorization": f"Bearer {r.get_json()['token']}"}) == 200


def test_revoking_one_user_does_not_touch_another(client, app):
    alice = make_user(app, email="alice@example.com")
    bob = make_user(app, email="bob@example.com")
    bob_headers = auth_header(app, bob)
    client.post("/api/auth/logout-all", headers=auth_header(app, alice))
    assert _me(client, bob_headers) == 200


def test_tokens_issued_before_revocation_existed_still_work(client, app):
    """A token with no "tv" claim is version 0, so the deploy logs nobody out."""
    user = make_user(app)
    now = datetime.now(UTC)
    with app.app_context():
        token = jwt.encode(
            {
                "sub": user["id"],
                "email": user["email"],
                "iat": now,
                "exp": now + timedelta(days=1),
                "iss": "invoiceparsed",
            },
            app.config["JWT_SECRET"],
            algorithm="HS256",
        )
    assert _me(client, {"Authorization": f"Bearer {token}"}) == 200

    # ...but once the version moves on, the same legacy token is refused.
    client.post("/api/auth/logout-all", headers=auth_header(app, user))
    assert _me(client, {"Authorization": f"Bearer {token}"}) == 401


def test_api_keys_survive_a_password_change(client, app):
    """Keys are separate credentials with their own revoke button; a password
    change must not silently break a customer's production integration."""
    from auth import generate_api_key
    from extensions import db
    from models import ApiKey

    user = make_user(app, plan="pro")
    with app.app_context():
        full, prefix, key_hash = generate_api_key()
        db.session.add(ApiKey(
            user_id=user["id"], organization_id=user["organization_id"],
            name="ci", prefix=prefix, key_hash=key_hash,
        ))
        db.session.commit()

    client.post("/api/auth/logout-all", headers=auth_header(app, user))
    r = client.get("/api/extractions", headers={"X-API-Key": full})
    assert r.status_code == 200
