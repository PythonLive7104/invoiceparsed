"""Email invoice intake (P2.8).

This is the only endpoint in the product that accepts work from outside the
authenticated application, so most of this file is about refusing things.
Three tests carry the weight:

* `test_the_endpoint_does_not_exist_without_a_signing_secret` — an
  unauthenticated route that creates documents must not be open because
  somebody forgot to set a variable.
* `test_a_leaked_address_is_not_an_upload_endpoint` — the address will leak,
  because it gets forwarded and pasted into supplier portals, and the
  allow-list is what makes that cost a quarantined message instead.
* `test_the_same_message_delivered_twice_creates_one_set_of_invoices` —
  webhook delivery is at-least-once, and a duplicate set of invoices is a
  duplicate payment waiting to happen.

The rest is the ordinary shape: the address is unguessable, every message is
recorded including the refused ones, and an accepted attachment goes through
the same pipeline an upload does rather than a second one.
"""
import base64
import hashlib
import hmac
import json

import pytest

from roles import ACCOUNTANT, VIEWER
from tests.conftest import auth_header, join_org, make_org, make_user, org_header

SECRET = "test-inbound-secret"
PDF = b"%PDF-1.4 fake invoice bytes"


@pytest.fixture
def owner(app):
    return make_user(app, email="owner@example.com", plan="pro")


@pytest.fixture(autouse=True)
def configured(monkeypatch):
    """Every test but one runs with the endpoint switched on."""
    monkeypatch.setattr("config.Config.INBOUND_EMAIL_SECRET", SECRET,
                        raising=False)
    monkeypatch.setattr("config.Config.INBOUND_EMAIL_DOMAIN",
                        "in.invoiceparsed.com", raising=False)


@pytest.fixture(autouse=True)
def no_queue(monkeypatch):
    """No Redis in tests: the rows are created and left for the sweeper,
    which is exactly what happens in a deployment with the queue down."""
    monkeypatch.setattr("jobs.enqueue_extraction", lambda *a, **k: None)


def address_of(app, client, owner):
    body = client.get("/api/inbound/settings",
                      headers=auth_header(app, owner)).get_json()
    return body["settings"]["address"]


def enable(app, client, owner, **extra):
    body = {"enabled": True}
    body.update(extra)
    return client.put("/api/inbound/settings", json=body,
                      headers=auth_header(app, owner))


def attachment(name="invoice.pdf", content=PDF, mime="application/pdf"):
    return {
        "filename": name,
        "contentType": mime,
        "content": base64.b64encode(content).decode("ascii"),
    }


def deliver(client, *, to, sender="accounts@acme.example", subject="Invoice",
            attachments=None, message_id="msg-1", sign=True, secret=SECRET):
    payload = {
        "messageId": message_id,
        "to": to,
        "from": sender,
        "subject": subject,
        "attachments": attachments if attachments is not None else [attachment()],
    }
    raw = json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if sign:
        headers["X-Signature"] = hmac.new(
            secret.encode("utf-8"), raw, hashlib.sha256
        ).hexdigest()
    return client.post("/api/inbound/email", data=raw, headers=headers)


def messages(app, client, owner, status="all"):
    return client.get(f"/api/inbound/messages?status={status}",
                      headers=auth_header(app, owner)).get_json()["messages"]


def extraction_count(app, owner):
    from models import Extraction

    with app.app_context():
        return Extraction.query.filter_by(
            organization_id=owner["organization_id"]
        ).count()


# ─── The endpoint is closed by default ───────────────────────────────────────
def test_the_endpoint_does_not_exist_without_a_signing_secret(
    app, client, owner, monkeypatch
):
    """An unauthenticated route that creates documents should not be switched
    on because somebody forgot to set a variable.

    404 rather than 503: an endpoint that is not configured is one that does
    not exist, and "not configured" tells an unauthenticated caller something
    about the deployment.
    """
    enable(app, client, owner)
    to = address_of(app, client, owner)
    monkeypatch.setattr("config.Config.INBOUND_EMAIL_SECRET", "", raising=False)

    response = deliver(client, to=to)
    assert response.status_code == 404
    assert extraction_count(app, owner) == 0


def test_an_unsigned_delivery_is_refused(app, client, owner):
    enable(app, client, owner)
    response = deliver(client, to=address_of(app, client, owner), sign=False)
    assert response.status_code == 401
    assert extraction_count(app, owner) == 0


def test_a_wrongly_signed_delivery_is_refused(app, client, owner):
    enable(app, client, owner)
    response = deliver(client, to=address_of(app, client, owner),
                       secret="not-the-secret")
    assert response.status_code == 401


def test_intake_is_off_until_somebody_turns_it_on(app, client, owner):
    """Reading the settings screen creates the address but does not open an
    inbox."""
    to = address_of(app, client, owner)
    response = deliver(client, to=to,
                       sender="allowed@acme.example")
    assert response.status_code == 200
    assert response.get_json()["status"] == "rejected"
    assert "switched off" in response.get_json()["reason"]
    assert extraction_count(app, owner) == 0


# ─── The address ─────────────────────────────────────────────────────────────
def test_the_address_is_not_guessable_from_the_organization_name(
    app, client, owner
):
    """An organization called Acme must not be reachable at acme@in...,
    because then anybody who knows the company exists knows where to push
    documents into its books."""
    address = address_of(app, client, owner)
    local = address.split("@")[0]
    assert address.endswith("@in.invoiceparsed.com")
    assert local.startswith("inv-")
    assert len(local) > 12
    assert "acme" not in local.lower()
    assert owner["organization_id"][:8] not in local


def test_mail_to_another_domain_routes_nowhere(app, client, owner):
    """Routing on the local part alone would let any domain's mail reach an
    organization."""
    enable(app, client, owner)
    local = address_of(app, client, owner).split("@")[0]
    response = deliver(client, to=f"{local}@somewhere-else.example")
    assert response.get_json()["status"] == "rejected"
    assert "does not belong" in response.get_json()["reason"]


def test_a_display_name_and_plus_addressing_still_route(app, client, owner):
    enable(app, client, owner)
    client.post("/api/inbound/senders",
                json={"pattern": "accounts@acme.example"},
                headers=auth_header(app, owner))
    address = address_of(app, client, owner)
    local, host = address.split("@")

    response = deliver(
        client,
        to=f"Accounts Inbox <{local}+forwarded@{host}>",
        sender="Acme Accounts <accounts@acme.example>",
    )
    assert response.get_json()["status"] == "processed"


def test_rotating_the_address_stops_the_old_one_routing(app, client, owner):
    """An address leaked somewhere awkward is only fixable by replacing it,
    and a rotation that left the old one working would fix nothing."""
    enable(app, client, owner)
    headers = auth_header(app, owner)
    client.post("/api/inbound/senders", json={"pattern": "@acme.example"},
                headers=headers)
    old = address_of(app, client, owner)

    new = client.post("/api/inbound/settings/rotate",
                      headers=headers).get_json()["settings"]["address"]
    assert new != old

    assert deliver(client, to=old, message_id="m-old").get_json()["status"] == (
        "rejected"
    )
    assert deliver(client, to=new, message_id="m-new").get_json()["status"] == (
        "processed"
    )


# ─── The allow-list ──────────────────────────────────────────────────────────
def test_a_leaked_address_is_not_an_upload_endpoint(app, client, owner):
    """The address WILL leak. The allow-list is what makes that cost a
    quarantined message rather than an arbitrary upload endpoint."""
    enable(app, client, owner)
    response = deliver(client, to=address_of(app, client, owner),
                       sender="stranger@elsewhere.example")
    assert response.get_json()["status"] == "quarantined"
    assert extraction_count(app, owner) == 0


def test_an_allowed_address_is_processed(app, client, owner):
    enable(app, client, owner)
    client.post("/api/inbound/senders",
                json={"pattern": "accounts@acme.example"},
                headers=auth_header(app, owner))
    response = deliver(client, to=address_of(app, client, owner))
    assert response.get_json()["status"] == "processed"
    assert response.get_json()["accepted"] == 1
    assert extraction_count(app, owner) == 1


def test_a_whole_domain_can_be_allowed(app, client, owner):
    enable(app, client, owner)
    client.post("/api/inbound/senders", json={"pattern": "@acme.example"},
                headers=auth_header(app, owner))
    response = deliver(client, to=address_of(app, client, owner),
                       sender="someone.new@acme.example")
    assert response.get_json()["status"] == "processed"


def test_one_address_can_be_blocked_inside_an_allowed_domain(
    app, client, owner
):
    """The only reason to have both kinds of entry."""
    enable(app, client, owner)
    headers = auth_header(app, owner)
    client.post("/api/inbound/senders", json={"pattern": "@acme.example"},
                headers=headers)
    client.post("/api/inbound/senders",
                json={"pattern": "spam@acme.example", "kind": "blocked"},
                headers=headers)

    assert deliver(client, to=address_of(app, client, owner),
                   sender="spam@acme.example",
                   message_id="m-blocked").get_json()["status"] == "quarantined"
    assert deliver(client, to=address_of(app, client, owner),
                   sender="real@acme.example",
                   message_id="m-ok").get_json()["status"] == "processed"


def test_a_recorded_supplier_email_is_trusted_when_configured(
    app, client, owner
):
    """Those are businesses the organization already buys from — but it is a
    decision, so it is a setting rather than behaviour."""
    from extensions import db
    from models import Supplier
    from suppliers import match_key_for

    enable(app, client, owner)
    with app.app_context():
        db.session.add(Supplier(
            organization_id=owner["organization_id"],
            name="Acme Supplies Ltd",
            match_key=match_key_for("Acme Supplies Ltd"),
            email="billing@acme.example",
        ))
        db.session.commit()

    assert deliver(client, to=address_of(app, client, owner),
                   sender="billing@acme.example").get_json()["status"] == (
        "processed"
    )


def test_turning_that_trust_off_quarantines_the_same_supplier(
    app, client, owner
):
    from extensions import db
    from models import Supplier
    from suppliers import match_key_for

    enable(app, client, owner, trustKnownSuppliers=False)
    with app.app_context():
        db.session.add(Supplier(
            organization_id=owner["organization_id"],
            name="Acme Supplies Ltd",
            match_key=match_key_for("Acme Supplies Ltd"),
            email="billing@acme.example",
        ))
        db.session.commit()

    assert deliver(client, to=address_of(app, client, owner),
                   sender="billing@acme.example").get_json()["status"] == (
        "quarantined"
    )


def test_an_organization_can_choose_to_reject_rather_than_quarantine(
    app, client, owner
):
    enable(app, client, owner, unknownSenderAction="reject")
    assert deliver(client, to=address_of(app, client, owner),
                   sender="stranger@elsewhere.example").get_json()["status"] == (
        "rejected"
    )


# ─── Idempotency ─────────────────────────────────────────────────────────────
def test_the_same_message_delivered_twice_creates_one_set_of_invoices(
    app, client, owner
):
    """Webhook delivery is at-least-once. A duplicate set of invoices is a
    duplicate payment waiting to happen."""
    enable(app, client, owner)
    client.post("/api/inbound/senders", json={"pattern": "@acme.example"},
                headers=auth_header(app, owner))
    to = address_of(app, client, owner)

    first = deliver(client, to=to, message_id="same-id")
    second = deliver(client, to=to, message_id="same-id")

    assert first.get_json()["status"] == "processed"
    assert second.get_json()["status"] == "processed"
    assert extraction_count(app, owner) == 1
    assert len(messages(app, client, owner)) == 1


def test_a_message_with_no_id_is_refused_outright(app, client, owner):
    """It cannot be made idempotent, and a retry of the same malformed
    delivery will fail the same way, so the provider should stop."""
    enable(app, client, owner)
    payload = {"to": address_of(app, client, owner), "from": "a@b.example"}
    raw = json.dumps(payload).encode("utf-8")
    response = client.post(
        "/api/inbound/email",
        data=raw,
        headers={
            "Content-Type": "application/json",
            "X-Signature": hmac.new(
                SECRET.encode("utf-8"), raw, hashlib.sha256
            ).hexdigest(),
        },
    )
    assert response.status_code == 400
    assert response.get_json()["code"] == "NO_MESSAGE_ID"


# ─── Attachments ─────────────────────────────────────────────────────────────
def test_each_attachment_becomes_its_own_invoice(app, client, owner):
    """A supplier emailing three invoices has sent three invoices. Combining
    them would make one record that can only be approved or paid as a unit."""
    enable(app, client, owner)
    client.post("/api/inbound/senders", json={"pattern": "@acme.example"},
                headers=auth_header(app, owner))
    response = deliver(
        client, to=address_of(app, client, owner),
        attachments=[attachment("a.pdf"), attachment("b.pdf"),
                     attachment("c.pdf")],
    )
    assert response.get_json()["accepted"] == 3
    assert extraction_count(app, owner) == 3


def test_a_message_with_no_usable_attachment_is_recorded_as_such(
    app, client, owner
):
    enable(app, client, owner)
    client.post("/api/inbound/senders", json={"pattern": "@acme.example"},
                headers=auth_header(app, owner))
    response = deliver(client, to=address_of(app, client, owner),
                       attachments=[])
    assert response.get_json()["status"] == "no_attachments"
    assert extraction_count(app, owner) == 0


def test_a_signature_image_is_ignored_with_a_reason(app, client, owner):
    """The quarantine screen should be able to say what it skipped rather than
    silently dropping half a message."""
    enable(app, client, owner)
    client.post("/api/inbound/senders", json={"pattern": "@acme.example"},
                headers=auth_header(app, owner))
    response = deliver(
        client, to=address_of(app, client, owner),
        attachments=[
            attachment("invoice.pdf"),
            {"filename": "signature.docx",
             "contentType": "application/msword",
             "content": base64.b64encode(b"nope").decode("ascii")},
        ],
    )
    body = response.get_json()
    assert body["accepted"] == 1
    assert "signature.docx" in body["reason"]


def test_an_oversized_attachment_is_refused(app, client, owner):
    enable(app, client, owner)
    client.post("/api/inbound/senders", json={"pattern": "@acme.example"},
                headers=auth_header(app, owner))
    huge = attachment("big.pdf", b"x" * (10 * 1024 * 1024 + 10))
    response = deliver(client, to=address_of(app, client, owner),
                       attachments=[huge])
    body = response.get_json()
    assert body["status"] == "no_attachments"
    assert "over 10MB" in body["reason"]


def test_undecodable_attachment_content_does_not_crash_the_webhook(
    app, client, owner
):
    enable(app, client, owner)
    client.post("/api/inbound/senders", json={"pattern": "@acme.example"},
                headers=auth_header(app, owner))
    response = deliver(
        client, to=address_of(app, client, owner),
        attachments=[{"filename": "x.pdf", "contentType": "application/pdf",
                      "content": {"unexpected": "shape"}}],
    )
    assert response.status_code == 200
    assert response.get_json()["status"] == "no_attachments"


# ─── The plan allowance ──────────────────────────────────────────────────────
def test_the_plan_allowance_still_applies(app, client, owner, monkeypatch):
    """An inbox that bypasses usage limits is an inbox somebody points a
    mailing list at. Held rather than rejected: it is a real invoice from an
    allowed supplier, and they will want it once the allowance resets."""
    enable(app, client, owner)
    client.post("/api/inbound/senders", json={"pattern": "@acme.example"},
                headers=auth_header(app, owner))
    monkeypatch.setattr(
        "usage.usage_for", lambda organization: {"used": 100, "limit": 100}
    )
    response = deliver(client, to=address_of(app, client, owner))
    body = response.get_json()
    assert body["status"] == "quarantined"
    assert "plan allows" in body["reason"]
    assert extraction_count(app, owner) == 0


# ─── The log ─────────────────────────────────────────────────────────────────
def test_every_message_is_recorded_including_the_refused_ones(
    app, client, owner
):
    """A rejected message that leaves no trace is indistinguishable from one
    that never arrived, and "we emailed it to you" is the most common thing a
    supplier says."""
    enable(app, client, owner)
    to = address_of(app, client, owner)
    deliver(client, to=to, sender="stranger@elsewhere.example", message_id="m1")
    deliver(client, to=to, sender="other@elsewhere.example", message_id="m2",
            attachments=[])

    rows = messages(app, client, owner)
    assert len(rows) == 2
    assert {r["status"] for r in rows} == {"quarantined"}
    assert all(r["from"] for r in rows)


def test_the_log_opens_on_quarantine_because_that_is_the_work(
    app, client, owner
):
    enable(app, client, owner)
    headers = auth_header(app, owner)
    client.post("/api/inbound/senders", json={"pattern": "@acme.example"},
                headers=headers)
    to = address_of(app, client, owner)
    deliver(client, to=to, message_id="ok")
    deliver(client, to=to, sender="stranger@elsewhere.example",
            message_id="held")

    default = client.get("/api/inbound/messages",
                         headers=headers).get_json()["messages"]
    assert [r["status"] for r in default] == ["quarantined"]


def test_releasing_a_message_allows_the_sender_and_says_what_it_did(
    app, client, owner
):
    """Honest about what it cannot do: attachments are never stored, so this
    cannot resurrect the documents."""
    enable(app, client, owner)
    headers = auth_header(app, owner)
    to = address_of(app, client, owner)
    deliver(client, to=to, sender="newsupplier@elsewhere.example",
            message_id="held")
    held = messages(app, client, owner, status="quarantined")[0]

    response = client.post(f"/api/inbound/messages/{held['id']}/release",
                           headers=headers)
    assert response.status_code == 200
    body = response.get_json()
    assert body["message"]["released"] is True
    assert body["message"]["releasedBy"] is not None
    assert "resend" in body["note"]

    # And the next message from them lands.
    assert deliver(client, to=to, sender="newsupplier@elsewhere.example",
                   message_id="next").get_json()["status"] == "processed"


def test_a_processed_message_cannot_be_released(app, client, owner):
    enable(app, client, owner)
    headers = auth_header(app, owner)
    client.post("/api/inbound/senders", json={"pattern": "@acme.example"},
                headers=headers)
    deliver(client, to=address_of(app, client, owner), message_id="done")
    row = messages(app, client, owner, status="processed")[0]

    response = client.post(f"/api/inbound/messages/{row['id']}/release",
                           headers=headers)
    assert response.status_code == 400
    assert response.get_json()["code"] == "NOT_QUARANTINED"


def test_a_processed_message_links_to_the_documents_it_made(
    app, client, owner
):
    enable(app, client, owner)
    headers = auth_header(app, owner)
    client.post("/api/inbound/senders", json={"pattern": "@acme.example"},
                headers=headers)
    deliver(client, to=address_of(app, client, owner),
            attachments=[attachment("from-email.pdf")], message_id="done")
    row = messages(app, client, owner, status="processed")[0]

    body = client.get(f"/api/inbound/messages/{row['id']}",
                      headers=headers).get_json()
    assert [e["fileName"] for e in body["message"]["extractions"]] == [
        "from-email.pdf"
    ]


# ─── Permissions and tenancy ─────────────────────────────────────────────────
def test_an_accountant_cannot_change_who_may_email_in(app, client, owner):
    """An intake address is an ingress into the books, and who may send to it
    is not a decision for whoever happens to process invoices."""
    org = make_org(app, owner, plan="pro")
    clerk = make_user(app, email="clerk@example.com")
    join_org(app, org, clerk, ACCOUNTANT)
    headers = org_header(app, clerk, org)

    assert client.get("/api/inbound/settings", headers=headers).status_code == 200
    assert client.put("/api/inbound/settings", json={"enabled": True},
                      headers=headers).status_code == 403
    assert client.post("/api/inbound/senders", json={"pattern": "@x.example"},
                       headers=headers).status_code == 403
    assert client.post("/api/inbound/settings/rotate",
                       headers=headers).status_code == 403


def test_a_viewer_can_read_the_log(app, client, owner):
    org = make_org(app, owner, plan="pro")
    watcher = make_user(app, email="watcher@example.com")
    join_org(app, org, watcher, VIEWER)
    assert client.get("/api/inbound/messages",
                      headers=org_header(app, watcher, org)).status_code == 200


def test_the_free_plan_has_no_inbox(app, client):
    free = make_user(app, email="free@example.com", plan="free")
    assert client.get("/api/inbound/settings",
                      headers=auth_header(app, free)).status_code == 402


def test_messages_do_not_leak_between_organizations(app, client, owner):
    enable(app, client, owner)
    deliver(client, to=address_of(app, client, owner),
            sender="stranger@elsewhere.example")
    assert len(messages(app, client, owner)) == 1

    other = make_user(app, email="other@example.com", plan="pro")
    assert client.get(
        "/api/inbound/messages?status=all", headers=auth_header(app, other)
    ).get_json()["messages"] == []


def test_one_organizations_allow_list_does_not_open_anothers_inbox(
    app, client, owner
):
    other = make_user(app, email="other2@example.com", plan="pro")
    enable(app, client, other)
    client.post("/api/inbound/senders", json={"pattern": "@acme.example"},
                headers=auth_header(app, other))

    enable(app, client, owner)
    assert deliver(client, to=address_of(app, client, owner)).get_json()[
        "status"
    ] == "quarantined"


# ─── Shape ───────────────────────────────────────────────────────────────────
def test_the_settings_payload_says_whether_the_endpoint_is_configured(
    app, client, owner, monkeypatch
):
    """So the screen can tell somebody their address will not receive anything
    yet, rather than showing them an address that silently goes nowhere."""
    headers = auth_header(app, owner)
    assert client.get("/api/inbound/settings",
                      headers=headers).get_json()["configured"] is True

    monkeypatch.setattr("config.Config.INBOUND_EMAIL_SECRET", "", raising=False)
    assert client.get("/api/inbound/settings",
                      headers=headers).get_json()["configured"] is False


def test_reading_the_settings_does_not_open_the_inbox(app, client, owner):
    body = client.get("/api/inbound/settings",
                      headers=auth_header(app, owner)).get_json()
    assert body["settings"]["enabled"] is False
    assert body["settings"]["address"]
