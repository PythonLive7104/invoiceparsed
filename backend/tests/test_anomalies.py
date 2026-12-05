"""Anomaly detection (P4.4).

The most important test in this file is the one asserting no finding ever
calls anything fraud. The output of this module is an accusation about a
person's work or a supplier's honesty, made on the strength of an outlier, and
the four labels the brief specifies — unusual activity, requires
investigation, potential duplicate, financial discrepancy — are the whole
ethical weight of the feature. A rule that said "fraudulent" would be
defamatory about a real supplier and a real employee.

After that: every rule fires on its trigger and stays quiet otherwise. A
safety net that flags everything is one people close, so several tests here
assert the *absence* of a finding — no history, below the floor, an
overridden discrepancy, an unsubmitted invoice — and those matter as much as
the positive cases.
"""
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest

from roles import VIEWER
from tests.conftest import auth_header, join_org, make_org, make_user, org_header


@pytest.fixture
def owner(app):
    return make_user(app, email="owner@example.com", plan="pro")


def make_supplier(app, owner, name="Acme Supplies Ltd", **extra):
    from extensions import db
    from models import Supplier
    from suppliers import match_key_for

    with app.app_context():
        row = Supplier(
            organization_id=owner["organization_id"],
            name=name,
            match_key=match_key_for(name),
            currency="NGN",
            **extra,
        )
        db.session.add(row)
        db.session.commit()
        return row.id


def make_invoice(app, owner, *, total="100000.00", number="INV-001",
                 supplier_id=None, invoice_date="2026-11-01", due_date=None,
                 subtotal=None, tax="0", currency="NGN", amount_paid=None,
                 approval_state=None):
    from documents import apply_headline_fields
    from extensions import db
    from invoice_schema import normalize
    from models import Extraction

    document = normalize({
        "vendor": {"name": "Acme Supplies Ltd"},
        "invoice_number": number,
        "invoice_date": invoice_date,
        "due_date": due_date,
        "currency": currency,
        "line_items": [{"description": "Widget", "quantity": 1,
                        "unit_price": total, "amount": total}],
        "subtotal": subtotal if subtotal is not None else total,
        "tax": tax,
        "total": total,
        "confidence": {},
    })
    with app.app_context():
        row = Extraction(
            organization_id=owner["organization_id"],
            user_id=owner["id"],
            doc_type="invoice",
            file_name=f"{number}.pdf",
            file_type="application/pdf",
            file_size=100,
            supplier_id=supplier_id,
            data="{}",
            status="completed",
        )
        apply_headline_fields(row, document)
        if amount_paid is not None:
            row.amount_paid = Decimal(amount_paid)
        if approval_state is not None:
            row.approval_state = approval_state
        db.session.add(row)
        db.session.commit()
        return row.id


def listing(client, headers, **params):
    query = "&".join(f"{k}={v}" for k, v in params.items())
    url = "/api/anomalies" + (f"?{query}" if query else "")
    return client.get(url, headers=headers).get_json()


def codes(body):
    return {item["code"] for item in body["anomalies"]}


def find(body, code):
    return next(item for item in body["anomalies"] if item["code"] == code)


# ─── The ethical boundary ────────────────────────────────────────────────────
def test_no_finding_ever_accuses_anybody_of_fraud(app, client, owner):
    """The whole weight of this feature. The product sees that an invoice is
    three times the size of its predecessors; it does not know that anybody
    did anything wrong, and saying so would be defamatory."""
    import anomalies

    headers = auth_header(app, owner)
    supplier_id = make_supplier(app, owner)
    # Enough data to make several rules fire at once.
    for i in range(6):
        make_invoice(app, owner, number=f"H-{i}", supplier_id=supplier_id,
                     total="100000.00")
    make_invoice(app, owner, number="BIG", supplier_id=supplier_id,
                 total="9000000.00")
    make_invoice(app, owner, number="FUTURE", supplier_id=supplier_id,
                 invoice_date=(date.today() + timedelta(days=40)).isoformat())
    make_invoice(app, owner, number="PAID", supplier_id=supplier_id,
                 total="100000.00", amount_paid="150000.00",
                 approval_state="rejected")

    body = listing(client, headers)
    assert body["anomalies"], "expected the fixtures to trip some rules"

    forbidden = ("fraud", "fraudulent", "criminal", "theft", "stealing",
                 "embezzl", "dishonest")
    for item in body["anomalies"]:
        text = f"{item['title']} {item['message']}".lower()
        for word in forbidden:
            assert word not in text, (item["code"], word)
        # And the label is one of the four the brief names.
        assert item["label"] in anomalies.LABELS, item["label"]


def test_the_source_contains_no_accusation_either(app):
    """Checked on the source as well as the output, because a rule that only
    fires on data no test seeds would slip past the behavioural check."""
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[1]
    for name in ("anomalies.py", "routes/anomaly_routes.py"):
        source = (root / name).read_text(encoding="utf-8").lower()
        for word in ("fraudulent", "criminal", "embezzl", "stealing"):
            assert word not in source, (name, word)
        # "fraud" appears in anomalies.py only in the comment explaining why it
        # is never used, so this asserts the narrower thing.
        assert "is fraud" not in source
        assert "likely fraud" not in source


def test_no_model_is_consulted(app):
    """Rules, not a model: every finding is a query somebody can read, argue
    with and prove wrong. "The computer flagged it" is not something anybody
    can respond to."""
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[1]
    for name in ("anomalies.py", "routes/anomaly_routes.py"):
        source = (root / name).read_text(encoding="utf-8").lower()
        for forbidden in ("openai", "anthropic", "chat.completions",
                          "openai_service", "extract_document"):
            assert forbidden not in source, (name, forbidden)


def test_the_payload_says_how_the_findings_were_arrived_at(app, client, owner):
    headers = auth_header(app, owner)
    assert listing(client, headers)["method"] == "deterministic_rules"


# ─── Access ──────────────────────────────────────────────────────────────────
def test_a_viewer_can_see_the_anomalies(app, client, owner):
    """A safety net: the person who happens to notice should not need a
    permission to notice."""
    org = make_org(app, owner, plan="pro")
    watcher = make_user(app, email="watcher@example.com")
    join_org(app, org, watcher, VIEWER)
    assert client.get(
        "/api/anomalies", headers=org_header(app, watcher, org)
    ).status_code == 200


def test_a_viewer_cannot_review_one_away(app, client, owner):
    """Reviewing is deciding that a flagged payment is fine, which is the same
    authority as recording the payment."""
    org = make_org(app, owner, plan="pro")
    watcher = make_user(app, email="watcher2@example.com")
    join_org(app, org, watcher, VIEWER)
    response = client.post(
        "/api/anomalies/review",
        json={"code": "overpaid", "subjectId": "x", "note": "fine"},
        headers=org_header(app, watcher, org),
    )
    assert response.status_code == 403


def test_the_free_plan_is_refused(app, client):
    free = make_user(app, email="free@example.com", plan="free")
    assert client.get(
        "/api/anomalies", headers=auth_header(app, free)
    ).status_code == 402


# ─── Rules that fire ─────────────────────────────────────────────────────────
def test_a_repeated_invoice_number_is_flagged_on_the_later_one(
    app, client, owner
):
    headers = auth_header(app, owner)
    supplier_id = make_supplier(app, owner)
    first = make_invoice(app, owner, number="INV-1042", supplier_id=supplier_id)
    second = make_invoice(app, owner, number="INV-1042", supplier_id=supplier_id)

    body = listing(client, headers, code="repeated_invoice_number")
    subjects = {item["subjectId"] for item in body["anomalies"]}
    # The first use of a number is not the suspicious one.
    assert subjects == {second}
    assert first not in subjects
    assert find(body, "repeated_invoice_number")["label"] == "potential duplicate"


def test_an_overpaid_invoice_is_a_financial_discrepancy(app, client, owner):
    headers = auth_header(app, owner)
    make_invoice(app, owner, number="OVER", total="100000.00",
                 amount_paid="150000.00")
    item = find(listing(client, headers), "overpaid")
    assert item["label"] == "financial discrepancy"
    assert item["evidence"]["excess"] == "50000.00"


def test_paying_a_rejected_invoice_is_flagged(app, client, owner):
    headers = auth_header(app, owner)
    make_invoice(app, owner, number="REJ", total="100000.00",
                 amount_paid="100000.00", approval_state="rejected")
    item = find(listing(client, headers), "paid_without_authorization")
    assert item["label"] == "requires investigation"
    assert "rejected" in item["title"].lower()


def test_an_invoice_nobody_submitted_is_not_flagged_as_unauthorized(
    app, client, owner
):
    """Most spend needs no signature. Flagging every unsubmitted invoice would
    bury the two cases that matter under every receipt in the system."""
    headers = auth_header(app, owner)
    make_invoice(app, owner, number="PLAIN", total="100000.00",
                 amount_paid="100000.00")
    assert "paid_without_authorization" not in codes(listing(client, headers))


def test_a_future_dated_invoice_is_flagged(app, client, owner):
    headers = auth_header(app, owner)
    make_invoice(app, owner, number="FUT",
                 invoice_date=(date.today() + timedelta(days=30)).isoformat())
    assert "future_dated" in codes(listing(client, headers))


def test_an_unreadable_date_is_not_accused_of_being_post_dated(
    app, client, owner
):
    headers = auth_header(app, owner)
    make_invoice(app, owner, number="JUNK", invoice_date="next Thursday")
    assert "future_dated" not in codes(listing(client, headers))


def test_an_unacknowledged_bank_change_appears(app, client, owner, monkeypatch):
    monkeypatch.setattr(
        "emails.send_bank_details_changed", lambda *a, **k: True
    )
    headers = auth_header(app, owner)
    supplier_id = make_supplier(app, owner, bank_account_number="0123456789")
    client.patch(
        f"/api/suppliers/{supplier_id}",
        json={"bankDetails": {"accountNumber": "9999888877"}},
        headers=headers,
    )
    item = find(listing(client, headers), "payment_details_changed")
    assert item["label"] == "requires investigation"
    assert item["evidence"]["to"] == "•••• 8877"
    assert item["subject"]["href"] == f"/dashboard/suppliers/{supplier_id}"


def test_an_acknowledged_bank_change_does_not(app, client, owner, monkeypatch):
    monkeypatch.setattr(
        "emails.send_bank_details_changed", lambda *a, **k: True
    )
    from extensions import db
    from models import SupplierBankChange

    headers = auth_header(app, owner)
    supplier_id = make_supplier(app, owner, bank_account_number="0123456789")
    client.patch(
        f"/api/suppliers/{supplier_id}",
        json={"bankDetails": {"accountNumber": "9999888877"}},
        headers=headers,
    )
    with app.app_context():
        for row in SupplierBankChange.query.all():
            row.acknowledged_at = datetime.utcnow()
        db.session.commit()

    assert "payment_details_changed" not in codes(listing(client, headers))


def test_a_stale_unpaid_invoice_is_flagged(app, client, owner):
    headers = auth_header(app, owner)
    make_invoice(app, owner, number="OLD", total="100000.00",
                 due_date=(date.today() - timedelta(days=200)).isoformat())
    item = find(listing(client, headers), "stale_unpaid")
    assert item["label"] == "unusual activity"


def test_a_disputed_overdue_invoice_is_not_stale(app, client, owner):
    """Somebody is already arguing about it, which is the opposite of nobody
    having looked."""
    from extensions import db
    from models import Extraction

    headers = auth_header(app, owner)
    eid = make_invoice(app, owner, number="DISP", total="100000.00",
                       due_date=(date.today() - timedelta(days=200)).isoformat())
    with app.app_context():
        row = Extraction.query.get(eid)
        row.disputed_at = datetime.utcnow()
        db.session.commit()
    assert "stale_unpaid" not in codes(listing(client, headers))


def test_an_unexpected_vat_rate_is_reported(app, client, owner):
    headers = auth_header(app, owner)
    client.put("/api/tax/settings", json={"expectedVatRate": "7.5"},
               headers=headers)
    make_invoice(app, owner, number="VAT", subtotal="1000000.00",
                 tax="200000.00", total="1200000.00")
    item = find(listing(client, headers), "unexpected_tax_rate")
    assert item["label"] == "financial discrepancy"
    assert item["evidence"]["actualRate"] == "20.00"


def test_no_expected_rate_means_no_tax_findings(app, client, owner):
    headers = auth_header(app, owner)
    make_invoice(app, owner, number="VAT", subtotal="1000000.00",
                 tax="200000.00", total="1200000.00")
    assert "unexpected_tax_rate" not in codes(listing(client, headers))


def test_withheld_tax_past_its_deadline_is_flagged(app, client, owner):
    from extensions import db
    from models import Extraction

    headers = auth_header(app, owner)
    client.put("/api/tax/settings", json={"withholdingEnabled": True},
               headers=headers)
    eid = make_invoice(app, owner, number="WHT", total="1000000.00")
    client.post(f"/api/tax/invoices/{eid}/withhold", json={"rate": "5"},
                headers=headers)
    with app.app_context():
        row = Extraction.query.get(eid)
        row.withholding_applied_at = datetime.utcnow() - timedelta(days=200)
        db.session.commit()

    item = find(listing(client, headers), "unremitted_tax")
    assert item["label"] == "requires investigation"
    assert item["evidence"]["daysLate"] > 0


def test_remitted_tax_is_not_flagged(app, client, owner):
    headers = auth_header(app, owner)
    client.put("/api/tax/settings", json={"withholdingEnabled": True},
               headers=headers)
    eid = make_invoice(app, owner, number="WHT2", total="1000000.00")
    client.post(f"/api/tax/invoices/{eid}/withhold", json={"rate": "5"},
                headers=headers)
    client.post(f"/api/tax/invoices/{eid}/remit",
                json={"reference": "FIRS-1"}, headers=headers)
    assert "unremitted_tax" not in codes(listing(client, headers))


# ─── The statistics, and their restraint ─────────────────────────────────────
def test_an_outlier_is_flagged_against_the_suppliers_own_history(
    app, client, owner
):
    headers = auth_header(app, owner)
    supplier_id = make_supplier(app, owner)
    for i in range(6):
        make_invoice(app, owner, number=f"N-{i}", supplier_id=supplier_id,
                     total="100000.00")
    make_invoice(app, owner, number="BIG", supplier_id=supplier_id,
                 total="9000000.00")

    item = find(listing(client, headers), "unusual_amount")
    assert item["label"] == "unusual activity"
    assert item["evidence"]["sampleSize"] == 7
    # The message explains itself in terms somebody can argue with.
    assert "average" in item["message"]


def test_no_outlier_is_claimed_without_enough_history(app, client, owner):
    """Two invoices do not have an average, and "this is unlike the one before
    it" is noise that teaches people to close the page."""
    headers = auth_header(app, owner)
    supplier_id = make_supplier(app, owner)
    make_invoice(app, owner, number="A", supplier_id=supplier_id,
                 total="100000.00")
    make_invoice(app, owner, number="B", supplier_id=supplier_id,
                 total="9000000.00")
    assert "unusual_amount" not in codes(listing(client, headers))


def test_small_amounts_are_not_outliers_however_large_the_multiple(
    app, client, owner
):
    """Three times the average of a stack of taxi receipts is still a taxi
    receipt."""
    headers = auth_header(app, owner)
    supplier_id = make_supplier(app, owner, name="Taxi Co")
    for i in range(6):
        make_invoice(app, owner, number=f"T-{i}", supplier_id=supplier_id,
                     total="1000.00")
    make_invoice(app, owner, number="T-BIG", supplier_id=supplier_id,
                 total="8000.00")
    assert "unusual_amount" not in codes(listing(client, headers))


def test_currencies_are_compared_against_their_own_history(app, client, owner):
    """A 500 USD invoice is not an outlier because the naira invoices average
    100,000."""
    headers = auth_header(app, owner)
    supplier_id = make_supplier(app, owner)
    for i in range(6):
        make_invoice(app, owner, number=f"N-{i}", supplier_id=supplier_id,
                     total="100000.00", currency="NGN")
    make_invoice(app, owner, number="U-1", supplier_id=supplier_id,
                 total="500.00", currency="USD")
    assert "unusual_amount" not in codes(listing(client, headers))


# ─── Purchase-order discrepancies ────────────────────────────────────────────
def _blocked_match(app, owner, supplier_id, eid, *, overridden=False):
    from extensions import db
    from models import InvoiceMatch, PurchaseOrder

    with app.app_context():
        po = PurchaseOrder(
            organization_id=owner["organization_id"],
            created_by_user_id=owner["id"],
            supplier_id=supplier_id,
            po_number="PO-0001",
            currency="NGN",
            status="approved",
        )
        db.session.add(po)
        db.session.flush()
        match = InvoiceMatch(
            organization_id=owner["organization_id"],
            extraction_id=eid,
            purchase_order_id=po.id,
            status=InvoiceMatch.CONFIRMED,
            outcome=InvoiceMatch.DISCREPANCY,
            blocking_count=2,
            review_count=1,
        )
        if overridden:
            match.overridden_at = datetime.utcnow()
            match.override_note = "Agreed with the supplier in writing."
        db.session.add(match)
        db.session.commit()


def test_a_blocked_match_is_a_financial_discrepancy(app, client, owner):
    headers = auth_header(app, owner)
    supplier_id = make_supplier(app, owner)
    eid = make_invoice(app, owner, number="MM", supplier_id=supplier_id)
    _blocked_match(app, owner, supplier_id, eid)

    item = find(listing(client, headers), "order_discrepancy")
    assert item["label"] == "financial discrepancy"
    assert item["evidence"]["blocking"] == 2


def test_an_accepted_discrepancy_is_the_system_working_not_an_anomaly(
    app, client, owner
):
    headers = auth_header(app, owner)
    supplier_id = make_supplier(app, owner)
    eid = make_invoice(app, owner, number="MM2", supplier_id=supplier_id)
    _blocked_match(app, owner, supplier_id, eid, overridden=True)
    assert "order_discrepancy" not in codes(listing(client, headers))


# ─── Reviewing ───────────────────────────────────────────────────────────────
def test_reviewing_a_finding_takes_it_off_the_list(app, client, owner):
    headers = auth_header(app, owner)
    eid = make_invoice(app, owner, number="OVER", total="100000.00",
                       amount_paid="150000.00")

    assert "overpaid" in codes(listing(client, headers))
    response = client.post(
        "/api/anomalies/review",
        json={"code": "overpaid", "subjectId": eid,
              "note": "Supplier is holding the difference as a credit."},
        headers=headers,
    )
    assert response.status_code == 200
    assert "overpaid" not in codes(listing(client, headers))


def test_a_review_needs_a_reason(app, client, owner):
    """"Reviewed by somebody, no reason given" carries the same information as
    nobody having looked."""
    headers = auth_header(app, owner)
    eid = make_invoice(app, owner, number="OVER", total="100000.00",
                       amount_paid="150000.00")
    response = client.post(
        "/api/anomalies/review",
        json={"code": "overpaid", "subjectId": eid, "note": "  "},
        headers=headers,
    )
    assert response.status_code == 400
    assert response.get_json()["code"] == "NOTE_REQUIRED"


def test_reviewed_findings_can_be_audited(app, client, owner):
    """How you check the explanations rather than just the findings."""
    headers = auth_header(app, owner)
    eid = make_invoice(app, owner, number="OVER", total="100000.00",
                       amount_paid="150000.00")
    client.post(
        "/api/anomalies/review",
        json={"code": "overpaid", "subjectId": eid, "note": "Credit on account."},
        headers=headers,
    )
    body = listing(client, headers, includeReviewed=1)
    item = find(body, "overpaid")
    assert item["review"]["note"] == "Credit on account."
    assert item["review"]["reviewedBy"] is not None


def test_a_review_can_be_reopened(app, client, owner):
    """Because a review can be wrong, and a control nobody can reopen is one
    people route around."""
    headers = auth_header(app, owner)
    eid = make_invoice(app, owner, number="OVER", total="100000.00",
                       amount_paid="150000.00")
    client.post(
        "/api/anomalies/review",
        json={"code": "overpaid", "subjectId": eid, "note": "Looks fine."},
        headers=headers,
    )
    response = client.delete(
        "/api/anomalies/review",
        json={"code": "overpaid", "subjectId": eid},
        headers=headers,
    )
    assert response.get_json()["reopened"] is True
    assert "overpaid" in codes(listing(client, headers))


def test_reviewing_the_same_finding_twice_is_harmless(app, client, owner):
    from models import AnomalyReview

    headers = auth_header(app, owner)
    eid = make_invoice(app, owner, number="OVER", total="100000.00",
                       amount_paid="150000.00")
    for _ in range(2):
        client.post(
            "/api/anomalies/review",
            json={"code": "overpaid", "subjectId": eid, "note": "Fine."},
            headers=headers,
        )
    with app.app_context():
        assert AnomalyReview.query.count() == 1


# ─── Shape and resilience ────────────────────────────────────────────────────
def test_the_summary_counts_by_label(app, client, owner):
    headers = auth_header(app, owner)
    make_invoice(app, owner, number="OVER", total="100000.00",
                 amount_paid="150000.00")
    make_invoice(app, owner, number="FUT",
                 invoice_date=(date.today() + timedelta(days=5)).isoformat())

    summary = listing(client, headers)["summary"]
    assert summary["financial discrepancy"] >= 1
    assert summary["requires investigation"] >= 1
    assert summary["total"] == sum(
        summary[label] for label in listing(client, headers)["labels"]
    )


def test_a_finding_names_the_document_it_is_about(app, client, owner):
    headers = auth_header(app, owner)
    supplier_id = make_supplier(app, owner, name="Named Vendor Ltd")
    eid = make_invoice(app, owner, number="OVER", supplier_id=supplier_id,
                       total="100000.00", amount_paid="150000.00")
    item = find(listing(client, headers), "overpaid")
    assert item["subject"]["id"] == eid
    assert item["subject"]["invoiceNumber"] == "OVER"
    assert item["subject"]["vendorName"] == "Named Vendor Ltd"
    assert item["subject"]["href"] == f"/dashboard/extractions/{eid}"


def test_one_broken_rule_does_not_empty_the_page(app, client, owner, monkeypatch):
    """A safety net that disappears when one strand breaks is worse than one
    with a hole in it."""
    import anomalies

    def explode(*args, **kwargs):
        raise RuntimeError("bad query")

    monkeypatch.setattr(anomalies, "RULES", (explode, anomalies.overpaid))

    headers = auth_header(app, owner)
    make_invoice(app, owner, number="OVER", total="100000.00",
                 amount_paid="150000.00")
    assert "overpaid" in codes(listing(client, headers))


def test_a_clean_organization_has_nothing_to_say(app, client, owner):
    headers = auth_header(app, owner)
    make_invoice(app, owner, number="FINE", total="100000.00")
    body = listing(client, headers)
    assert body["anomalies"] == []
    assert body["summary"]["total"] == 0


def test_findings_do_not_leak_between_organizations(app, client, owner):
    headers = auth_header(app, owner)
    make_invoice(app, owner, number="OVER", total="100000.00",
                 amount_paid="150000.00")
    assert "overpaid" in codes(listing(client, headers))

    other = make_user(app, email="other@example.com", plan="pro")
    assert listing(client, auth_header(app, other))["anomalies"] == []


def test_a_review_from_another_organization_does_not_clear_ours(
    app, client, owner
):
    headers = auth_header(app, owner)
    eid = make_invoice(app, owner, number="OVER", total="100000.00",
                       amount_paid="150000.00")

    other = make_user(app, email="other2@example.com", plan="pro")
    client.post(
        "/api/anomalies/review",
        json={"code": "overpaid", "subjectId": eid, "note": "Not mine."},
        headers=auth_header(app, other),
    )
    assert "overpaid" in codes(listing(client, headers))


def test_the_per_invoice_endpoint_returns_only_that_invoices_findings(
    app, client, owner
):
    headers = auth_header(app, owner)
    mine = make_invoice(app, owner, number="OVER", total="100000.00",
                        amount_paid="150000.00")
    make_invoice(app, owner, number="OVER2", total="100000.00",
                 amount_paid="200000.00")

    body = client.get(
        f"/api/anomalies/invoices/{mine}", headers=headers
    ).get_json()
    assert {item["subjectId"] for item in body["anomalies"]} == {mine}
