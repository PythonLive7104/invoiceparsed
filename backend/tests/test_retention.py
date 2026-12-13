"""Retention of uploaded originals: only files go, and never ones still needed."""
import os
from datetime import datetime, timedelta

import pytest

import retention
from documents import extraction_dir, save_files
from extensions import db
from models import Extraction, Organization
from tests.conftest import auth_header, make_user


@pytest.fixture(autouse=True)
def _reset_throttle():
    retention._last_run.clear()
    yield
    retention._last_run.clear()


@pytest.fixture
def account(app):
    user = make_user(app, email="ret@example.com", plan="pro")
    return user, auth_header(app, user)


def _seed(app, user, *, age_days, status="completed", approval_state=None, with_file=True):
    with app.app_context():
        row = Extraction(
            organization_id=user["organization_id"], user_id=user["id"],
            doc_type="invoice", file_name="inv.pdf", file_type="application/pdf",
            file_size=3, data='{"vendor": {"name": "Acme"}}', status=status,
            approval_state=approval_state,
            created_at=datetime.utcnow() - timedelta(days=age_days),
        )
        db.session.add(row)
        db.session.commit()
        if with_file:
            save_files(row.id, [{"name": "inv.pdf", "bytes": b"abc"}])
        return row.id


def _set_days(app, user, days):
    with app.app_context():
        Organization.query.get(user["organization_id"]).document_retention_days = days
        db.session.commit()


def _file_exists(app, eid):
    with app.app_context():
        return os.path.isdir(extraction_dir(eid))


def _purge(app, user):
    with app.app_context():
        org = Organization.query.get(user["organization_id"])
        n = retention.purge_organization(org)
        db.session.commit()
        return n


def test_nothing_is_purged_by_default(app, account):
    user, _ = account
    eid = _seed(app, user, age_days=4000)
    assert _purge(app, user) == 0
    assert _file_exists(app, eid)


def test_expired_originals_go_and_recent_ones_stay(app, account):
    user, _ = account
    _set_days(app, user, 90)
    old = _seed(app, user, age_days=120)
    fresh = _seed(app, user, age_days=10)
    assert _purge(app, user) == 1
    assert not _file_exists(app, old)
    assert _file_exists(app, fresh)


def test_the_row_and_its_data_survive_a_purge(app, account):
    user, _ = account
    _set_days(app, user, 90)
    eid = _seed(app, user, age_days=120)
    _purge(app, user)
    with app.app_context():
        row = Extraction.query.get(eid)
        assert row is not None
        assert row.deleted_at is None
        assert row.files_purged_at is not None
        assert "Acme" in row.data
        assert row.status == "completed"  # still counts toward usage


def test_purge_is_idempotent(app, account):
    user, _ = account
    _set_days(app, user, 90)
    _seed(app, user, age_days=120)
    assert _purge(app, user) == 1
    assert _purge(app, user) == 0


@pytest.mark.parametrize("status", ["processing", "queued"])
def test_documents_still_in_flight_are_never_purged(app, account, status):
    """A retry needs the bytes, however old the row looks."""
    user, _ = account
    _set_days(app, user, 90)
    eid = _seed(app, user, age_days=400, status=status)
    assert _purge(app, user) == 0
    assert _file_exists(app, eid)


def test_a_pending_approval_keeps_its_original(app, account):
    user, _ = account
    _set_days(app, user, 90)
    pending = _seed(app, user, age_days=400, approval_state="pending")
    approved = _seed(app, user, age_days=400, approval_state="approved")
    _purge(app, user)
    assert _file_exists(app, pending)
    assert not _file_exists(app, approved)


def test_another_organizations_documents_are_untouched(app, account):
    user, _ = account
    other = make_user(app, email="other@example.com")
    _set_days(app, user, 90)
    theirs = _seed(app, other, age_days=4000)
    _purge(app, user)
    assert _file_exists(app, theirs)


def test_platform_default_applies_until_an_org_chooses(app, account, monkeypatch):
    user, _ = account
    monkeypatch.setattr(retention.Config, "DEFAULT_RETENTION_DAYS", 90)
    eid = _seed(app, user, age_days=120)
    assert _purge(app, user) == 1
    assert not _file_exists(app, eid)


def test_purge_all_skips_organizations_without_a_policy(app, account):
    user, _ = account
    other = make_user(app, email="other2@example.com")
    _set_days(app, user, 90)
    mine = _seed(app, user, age_days=120)
    theirs = _seed(app, other, age_days=4000)
    with app.app_context():
        assert retention.purge_all() == 1
    assert not _file_exists(app, mine)
    assert _file_exists(app, theirs)


# ─── Setting it ──────────────────────────────────────────────────────────────
@pytest.mark.parametrize("value,expected", [
    (90, 90), ("365", 365), (None, None), ("", None), (0, None),
])
def test_valid_settings_are_accepted(client, account, value, expected):
    _, headers = account
    r = client.patch("/api/organizations/current", headers=headers,
                     json={"documentRetentionDays": value})
    assert r.status_code == 200
    assert r.get_json()["organization"]["documentRetentionDays"] == expected


@pytest.mark.parametrize("value", [1, 29, -5, 99999, "abc", 1.5e9])
def test_unsafe_settings_are_refused(client, account, value):
    _, headers = account
    r = client.patch("/api/organizations/current", headers=headers,
                     json={"documentRetentionDays": value})
    assert r.status_code == 400
    assert "documentRetentionDays" in r.get_json()["fields"]


def test_changing_retention_needs_settings_permission(client, app):
    viewer = make_user(app, email="viewer@example.com", role="viewer")
    r = client.patch("/api/organizations/current", headers=auth_header(app, viewer),
                     json={"documentRetentionDays": 90})
    assert r.status_code == 403


# ─── Triggers and what the user sees ─────────────────────────────────────────
def test_opening_history_purges_expired_originals(client, app, account):
    user, headers = account
    _set_days(app, user, 90)
    eid = _seed(app, user, age_days=120)
    assert client.get("/api/extractions", headers=headers).status_code == 200
    assert not _file_exists(app, eid)


def test_the_file_list_says_when_originals_were_purged(client, app, account):
    user, headers = account
    _set_days(app, user, 90)
    eid = _seed(app, user, age_days=120)
    client.get("/api/extractions", headers=headers)
    body = client.get(f"/api/extractions/{eid}/files", headers=headers).get_json()
    assert body == {"files": [], "purged": True}

    fresh = _seed(app, user, age_days=1)
    body = client.get(f"/api/extractions/{fresh}/files", headers=headers).get_json()
    assert body["purged"] is False
    assert len(body["files"]) == 1
