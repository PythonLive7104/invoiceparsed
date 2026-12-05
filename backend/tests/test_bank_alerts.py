"""Supplier bank-detail change alerts (P2.1b).

Invoice-redirection fraud does not need a breach. An email asking accounts to
"update our bank details" is the whole attack, and it works because nobody is
told the details changed. These tests pin down the telling.

Two things get the most attention. First, that the audit row holds **masked**
values and never the account number — a table of every account a supplier has
ever had would be a second copy of the most valuable data in the product, and
a test is the only thing that stops a later "make the audit trail more useful"
change from creating one. Second, that the row is written even when the email
fails, because the record is the part that has to survive.

Every fixture runs on the **Pro** plan, and bank details need
`suppliers:bank:read`, which finance managers hold and accountants do not.
"""
from datetime import datetime

import pytest

from roles import ACCOUNTANT, FINANCE_MANAGER
from tests.conftest import auth_header, join_org, make_org, make_user, org_header


@pytest.fixture
def owner(app):
    return make_user(app, email="owner@example.com", plan="pro")


@pytest.fixture
def supplier(app, owner):
    from extensions import db
    from models import Supplier
    from suppliers import match_key_for

    with app.app_context():
        row = Supplier(
            organization_id=owner["organization_id"],
            name="Acme Supplies Ltd",
            match_key=match_key_for("Acme Supplies Ltd"),
            currency="NGN",
            bank_name="First Bank",
            bank_account_name="Acme Supplies Ltd",
            bank_account_number="0123456789",
        )
        db.session.add(row)
        db.session.commit()
        return {"id": row.id, "name": row.name}


@pytest.fixture
def sent(monkeypatch):
    """Capture the alerts instead of sending them."""
    outbox = []

    def fake(to, **kwargs):
        outbox.append({"to": to, **kwargs})
        return True

    monkeypatch.setattr("emails.send_bank_details_changed", fake)
    return outbox


def patch_bank(client, headers, sid, **fields):
    return client.patch(
        f"/api/suppliers/{sid}",
        json={"bankDetails": fields},
        headers=headers,
    )


# ─── What is recorded ────────────────────────────────────────────────────────
def test_changing_an_account_number_records_a_masked_change(
    app, client, owner, supplier, sent
):
    headers = auth_header(app, owner)
    response = patch_bank(client, headers, supplier["id"],
                          accountNumber="9876543210")
    assert response.status_code == 200

    changes = response.get_json()["bankChanges"]
    assert len(changes) == 1
    assert changes[0]["field"] == "bank_account_number"
    assert changes[0]["oldMasked"] == "•••• 6789"
    assert changes[0]["newMasked"] == "•••• 3210"


def test_the_record_never_holds_the_account_number_itself(
    app, client, owner, supplier, sent
):
    """The test that stops a later "make the audit trail more useful" change
    from creating a second copy of the most valuable data here."""
    from models import SupplierBankChange

    headers = auth_header(app, owner)
    patch_bank(client, headers, supplier["id"], accountNumber="9876543210")

    with app.app_context():
        rows = SupplierBankChange.query.all()
        assert rows
        for row in rows:
            for value in (row.old_masked or "", row.new_masked or ""):
                assert "0123456789" not in value
                assert "9876543210" not in value


def test_the_account_name_is_shown_in_full(app, client, owner, supplier, sent):
    """"Acme Supplies Ltd" becoming "A Supplies Ltd" IS the attack. Masking it
    would hide the single most telling signal there is."""
    headers = auth_header(app, owner)
    response = patch_bank(client, headers, supplier["id"],
                          accountName="A Supplies Ltd")
    change = response.get_json()["bankChanges"][0]
    assert change["oldMasked"] == "Acme Supplies Ltd"
    assert change["newMasked"] == "A Supplies Ltd"


def test_several_fields_changing_at_once_record_separately(
    app, client, owner, supplier, sent
):
    headers = auth_header(app, owner)
    response = patch_bank(client, headers, supplier["id"],
                          accountNumber="1111111111", bankName="Other Bank")
    fields = {c["field"] for c in response.get_json()["bankChanges"]}
    assert fields == {"bank_account_number", "bank_name"}


def test_resaving_the_same_details_records_nothing(
    app, client, owner, supplier, sent
):
    """A control that fires on nothing teaches people to ignore it. Whitespace
    is not a bank-detail change either."""
    headers = auth_header(app, owner)
    response = patch_bank(client, headers, supplier["id"],
                          accountNumber="  0123456789  ",
                          bankName="First Bank")
    assert response.get_json()["bankChanges"] == []
    assert sent == []


def test_setting_details_for_the_first_time_is_still_a_change(
    app, client, owner, sent
):
    """A supplier going from no account to an account is exactly the event
    worth seeing, and "not set" is an honest old value."""
    from extensions import db
    from models import Supplier
    from suppliers import match_key_for

    headers = auth_header(app, owner)
    with app.app_context():
        row = Supplier(
            organization_id=owner["organization_id"],
            name="New Vendor Ltd",
            match_key=match_key_for("New Vendor Ltd"),
        )
        db.session.add(row)
        db.session.commit()
        sid = row.id

    change = patch_bank(client, headers, sid,
                        accountNumber="5555666677").get_json()["bankChanges"][0]
    assert change["oldMasked"] is None
    assert change["newMasked"] == "•••• 6677"


def test_clearing_the_details_is_recorded_too(
    app, client, owner, supplier, sent
):
    headers = auth_header(app, owner)
    response = client.patch(
        f"/api/suppliers/{supplier['id']}",
        json={"bankDetails": None},
        headers=headers,
    )
    fields = {c["field"] for c in response.get_json()["bankChanges"]}
    assert "bank_account_number" in fields
    change = next(c for c in response.get_json()["bankChanges"]
                  if c["field"] == "bank_account_number")
    assert change["newMasked"] is None


def test_editing_the_rest_of_the_record_raises_no_alert(
    app, client, owner, supplier, sent
):
    headers = auth_header(app, owner)
    response = client.patch(
        f"/api/suppliers/{supplier['id']}",
        json={"email": "accounts@acme.example"},
        headers=headers,
    )
    assert response.status_code == 200
    assert response.get_json()["bankChanges"] == []
    assert sent == []


# ─── Who is told ─────────────────────────────────────────────────────────────
def test_the_people_trusted_with_payment_details_are_emailed(
    app, client, owner, sent
):
    from extensions import db
    from models import Supplier
    from suppliers import match_key_for

    org = make_org(app, owner, plan="pro")
    finance = make_user(app, email="finance@example.com")
    clerk = make_user(app, email="clerk@example.com")
    join_org(app, org, finance, FINANCE_MANAGER)
    join_org(app, org, clerk, ACCOUNTANT)

    with app.app_context():
        row = Supplier(
            organization_id=org["id"],
            name="Shared Vendor Ltd",
            match_key=match_key_for("Shared Vendor Ltd"),
            bank_account_number="0123456789",
        )
        db.session.add(row)
        db.session.commit()
        sid = row.id

    patch_bank(client, org_header(app, finance, org), sid,
               accountNumber="9999888877")

    recipients = {message["to"] for message in sent}
    # The owner can see payment details, so they hear about it.
    assert owner["email"] in recipients
    # The accountant cannot see payment details, so they are not told what
    # they are not trusted with.
    assert "clerk@example.com" not in recipients


def test_the_person_who_made_the_change_is_not_emailed_about_it(
    app, client, owner, supplier, sent
):
    """Self-notification is noise, and noise is what makes people filter the
    alert that matters."""
    headers = auth_header(app, owner)
    patch_bank(client, headers, supplier["id"], accountNumber="9876543210")
    assert owner["email"] not in {message["to"] for message in sent}


def test_the_email_names_the_old_and_new_masked_values(
    app, client, owner, sent
):
    from extensions import db
    from models import Supplier
    from suppliers import match_key_for

    org = make_org(app, owner, plan="pro")
    finance = make_user(app, email="finance2@example.com")
    join_org(app, org, finance, FINANCE_MANAGER)

    with app.app_context():
        row = Supplier(
            organization_id=org["id"], name="Vendor Two Ltd",
            match_key=match_key_for("Vendor Two Ltd"),
            bank_account_number="0123456789",
        )
        db.session.add(row)
        db.session.commit()
        sid = row.id

    patch_bank(client, org_header(app, finance, org), sid,
               accountNumber="9999888877")

    message = sent[0]
    assert message["supplier_name"] == "Vendor Two Ltd"
    assert ("Account number", "•••• 6789", "•••• 8877") in message["changes"]


def test_a_failed_send_still_leaves_the_record(
    app, client, owner, supplier, monkeypatch
):
    """Email is the least reliable part of this and the record is the part
    that matters: if the provider is down, the change still has to be visible
    on the supplier's page tomorrow."""
    from models import SupplierBankChange

    def explode(*args, **kwargs):
        raise RuntimeError("resend is down")

    monkeypatch.setattr("emails.send_bank_details_changed", explode)

    headers = auth_header(app, owner)
    response = patch_bank(client, headers, supplier["id"],
                          accountNumber="9876543210")
    assert response.status_code == 200

    with app.app_context():
        row = SupplierBankChange.query.first()
        assert row is not None
        assert row.notified_at is None


def test_a_rejected_edit_records_no_change(app, client, owner, supplier, sent):
    """The alert is written in the same transaction as the change, so a
    validation failure must take both with it — an alert for a change that
    never happened is worse than none."""
    from models import SupplierBankChange

    headers = auth_header(app, owner)
    response = client.patch(
        f"/api/suppliers/{supplier['id']}",
        json={"bankDetails": {"accountNumber": "9876543210"},
              "country": "NIGERIA"},
        headers=headers,
    )
    assert response.status_code == 400

    with app.app_context():
        assert SupplierBankChange.query.count() == 0


# ─── Reading and acknowledging ───────────────────────────────────────────────
def test_the_pending_list_is_reachable_and_not_read_as_a_supplier_id(
    app, client, owner, supplier, sent
):
    """`/api/suppliers/bank-changes` sits beside `/api/suppliers/<sid>`, so
    this also pins down that the static route wins."""
    headers = auth_header(app, owner)
    patch_bank(client, headers, supplier["id"], accountNumber="9876543210")

    response = client.get("/api/suppliers/bank-changes", headers=headers)
    assert response.status_code == 200
    body = response.get_json()
    assert len(body["changes"]) == 1
    assert body["changes"][0]["supplierName"] == "Acme Supplies Ltd"


def test_acknowledging_clears_it_from_the_pending_list_with_a_name_on_it(
    app, client, owner, supplier, sent
):
    headers = auth_header(app, owner)
    patch_bank(client, headers, supplier["id"], accountNumber="9876543210")
    change_id = client.get(
        "/api/suppliers/bank-changes", headers=headers
    ).get_json()["changes"][0]["id"]

    response = client.post(
        f"/api/suppliers/bank-changes/{change_id}/acknowledge", headers=headers
    )
    assert response.status_code == 200
    assert response.get_json()["change"]["acknowledgedBy"] is not None

    assert client.get(
        "/api/suppliers/bank-changes", headers=headers
    ).get_json()["changes"] == []


def test_acknowledging_twice_keeps_the_first_name(
    app, client, owner, supplier, sent
):
    """Whoever actually looked at it is the fact worth keeping."""
    from models import SupplierBankChange

    headers = auth_header(app, owner)
    patch_bank(client, headers, supplier["id"], accountNumber="9876543210")
    with app.app_context():
        change_id = SupplierBankChange.query.first().id

    first = client.post(
        f"/api/suppliers/bank-changes/{change_id}/acknowledge", headers=headers
    ).get_json()["change"]["acknowledgedAt"]
    second = client.post(
        f"/api/suppliers/bank-changes/{change_id}/acknowledge", headers=headers
    ).get_json()["change"]["acknowledgedAt"]
    assert first == second


def test_the_history_survives_acknowledgement(
    app, client, owner, supplier, sent
):
    """"These details have changed four times this year" is a different and
    more interesting fact than any one of the four changes."""
    from models import SupplierBankChange

    headers = auth_header(app, owner)
    patch_bank(client, headers, supplier["id"], accountNumber="1111111111")
    patch_bank(client, headers, supplier["id"], accountNumber="2222222222")
    with app.app_context():
        for row in SupplierBankChange.query.all():
            row.acknowledged_at = datetime.utcnow()
        from extensions import db
        db.session.commit()

    body = client.get(
        f"/api/suppliers/{supplier['id']}/bank-changes", headers=headers
    ).get_json()
    assert len(body["changes"]) == 2


def test_an_accountant_cannot_read_the_alerts(app, client, owner, supplier):
    """The masked values still say whose details moved and roughly to what."""
    org = make_org(app, owner, plan="pro")
    clerk = make_user(app, email="clerk2@example.com")
    join_org(app, org, clerk, ACCOUNTANT)
    headers = org_header(app, clerk, org)

    assert client.get("/api/suppliers/bank-changes",
                      headers=headers).status_code == 403


def test_alerts_do_not_leak_between_organizations(
    app, client, owner, supplier, sent
):
    headers = auth_header(app, owner)
    patch_bank(client, headers, supplier["id"], accountNumber="9876543210")

    other = make_user(app, email="other@example.com", plan="pro")
    assert client.get(
        "/api/suppliers/bank-changes", headers=auth_header(app, other)
    ).get_json()["changes"] == []


# ─── Masking ─────────────────────────────────────────────────────────────────
def test_masking_keeps_the_last_four_and_nothing_else(app):
    from bank_alerts import mask

    assert mask("0123456789") == "•••• 6789"
    assert mask("GB29NWBK60161331926819") == "•••• 6819"
    assert mask(None) is None
    assert mask("   ") is None
    # Too short to mask meaningfully: hidden entirely rather than leaked in
    # full, and the length is still visible so the record stays readable.
    assert mask("12") == "••"
    assert mask("First Bank", "full") == "First Bank"


def test_a_scanned_document_cannot_change_details_that_already_exist(app, owner):
    """The other half of this defence, asserted here so the two stay together.

    An upload may FILL payment details that are missing - that is a record
    being created - but it must never REPLACE details that are already there,
    which is what invoice-redirection fraud needs.
    """
    from extensions import db
    from models import Supplier
    from suppliers import match_key_for, upsert_from_invoice

    with app.app_context():
        existing = Supplier(
            organization_id=owner["organization_id"],
            name="Held Vendor Ltd",
            match_key=match_key_for("Held Vendor Ltd"),
            bank_account_number="0123456789",
            bank_name="First Bank",
        )
        db.session.add(existing)
        db.session.commit()

        upsert_from_invoice(owner["organization_id"], {
            "name": "Held Vendor Ltd",
            "bank_details": {
                "bank_name": "Attacker Bank",
                "account_number": "9999999999",
            },
        })
        db.session.commit()

        kept = Supplier.query.filter_by(id=existing.id).first()
        assert kept.bank_account_number == "0123456789"
        assert kept.bank_name == "First Bank"


def test_details_a_document_fills_raise_an_alert_attributed_to_it(app, owner):
    """The alert that matters most: nobody chose this account. A person
    changing details at least decided something."""
    from extensions import db
    from models import Supplier, SupplierBankChange
    from suppliers import match_key_for, upsert_from_invoice

    with app.app_context():
        blank = Supplier(
            organization_id=owner["organization_id"],
            name="Blank Vendor Ltd",
            match_key=match_key_for("Blank Vendor Ltd"),
        )
        db.session.add(blank)
        db.session.commit()

        upsert_from_invoice(owner["organization_id"], {
            "name": "Blank Vendor Ltd",
            "bank_details": {"account_number": "4444555566"},
        })
        db.session.commit()

        row = SupplierBankChange.query.filter_by(
            supplier_id=blank.id, field="bank_account_number"
        ).first()
        assert row is not None
        assert row.source == "document"
        # No person decided it, so nobody is credited with deciding it.
        assert row.changed_by_user_id is None
        assert row.new_masked == "•••• 5566"
        assert row.notified_at is None


def test_a_brand_new_supplier_from_a_document_alerts_on_its_details(app, owner):
    from extensions import db
    from models import SupplierBankChange
    from suppliers import upsert_from_invoice

    with app.app_context():
        supplier, created = upsert_from_invoice(owner["organization_id"], {
            "name": "Fresh Vendor Ltd",
            "bank_details": {"account_number": "7777888899"},
        })
        db.session.commit()
        assert created is True

        row = SupplierBankChange.query.filter_by(supplier_id=supplier.id).first()
        assert row is not None
        assert row.source == "document"


def test_a_document_with_no_bank_details_raises_nothing(app, owner):
    from extensions import db
    from models import SupplierBankChange
    from suppliers import upsert_from_invoice

    with app.app_context():
        upsert_from_invoice(owner["organization_id"], {"name": "Quiet Vendor Ltd"})
        db.session.commit()
        assert SupplierBankChange.query.count() == 0


def test_the_sweep_sends_what_an_earlier_failure_left_unsent(app, owner, sent):
    """A provider outage delays the alert rather than losing it."""
    import bank_alerts
    from extensions import db
    from models import Supplier, SupplierBankChange
    from suppliers import match_key_for, upsert_from_invoice

    with app.app_context():
        blank = Supplier(
            organization_id=owner["organization_id"],
            name="Swept Vendor Ltd",
            match_key=match_key_for("Swept Vendor Ltd"),
        )
        db.session.add(blank)
        db.session.commit()

        upsert_from_invoice(owner["organization_id"], {
            "name": "Swept Vendor Ltd",
            "bank_details": {"account_number": "1212343456"},
        })
        db.session.commit()
        assert sent == []

        count = bank_alerts.notify_pending(owner["organization_id"])
        assert count >= 1
        # A document-sourced change has no actor to exclude, so the owner -
        # who can see payment details - is told.
        assert owner["email"] in {m["to"] for m in sent}
        assert sent[0]["from_document"] is True

        row = SupplierBankChange.query.filter_by(supplier_id=blank.id).first()
        assert row.notified_at is not None

        # And a second sweep does not send it again.
        before = len(sent)
        bank_alerts.notify_pending(owner["organization_id"])
        assert len(sent) == before
