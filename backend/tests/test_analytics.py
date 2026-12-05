"""Spending analytics and outstanding-payment intelligence (P4.1, P4.3).

Two themes.

The first is that these numbers are computed in SQL, which the brief requires
and which matters because a wrong number on a finance dashboard is worse than
no dashboard — somebody acts on it. There is a test asserting no model is
called from this path, in the same spirit as the one asserting the payments
module cannot move money.

The second is the arithmetic that makes a report disagree with the ledger it
claims to summarize. Outstanding must net off tax withheld at source, every
total must be per currency, and spend attributed to a department must add up
to the same figure as spend by month. Each of those has a test, and the
"unassigned" bucket exists so the last one can be true.
"""
from datetime import date, timedelta
from decimal import Decimal

import pytest

from roles import VIEWER
from tests.conftest import auth_header, join_org, make_org, make_user, org_header


@pytest.fixture
def owner(app):
    return make_user(app, email="owner@example.com", plan="pro")


def make_supplier(app, owner, name="Acme Supplies Ltd"):
    from extensions import db
    from models import Supplier
    from suppliers import match_key_for

    with app.app_context():
        row = Supplier(
            organization_id=owner["organization_id"],
            name=name,
            match_key=match_key_for(name),
            currency="NGN",
        )
        db.session.add(row)
        db.session.commit()
        return row.id


def make_invoice(app, owner, *, total="1000.00", subtotal=None, tax="0",
                 number="INV-001", supplier_id=None, currency="NGN",
                 invoice_date="2026-11-01", due_date=None):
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
        db.session.add(row)
        db.session.commit()
        return row.id


def spend(client, headers, **params):
    query = "&".join(f"{k}={v}" for k, v in params.items())
    url = "/api/analytics/spend" + (f"?{query}" if query else "")
    return client.get(url, headers=headers).get_json()


def payables(client, headers):
    return client.get("/api/analytics/payables", headers=headers).get_json()


def row_for(rows, **match):
    return next(
        row for row in rows
        if all(row.get(key) == value for key, value in match.items())
    )


# ─── The boundary ────────────────────────────────────────────────────────────
def test_no_figure_on_this_path_comes_from_a_model(app):
    """The brief is explicit: reporting figures are computed in SQL, never by
    an LLM. Asserted on the source, because the failure this guards against is
    a future change that ADDS a model call to "explain" a number."""
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[1]
    for name in ("analytics.py", "routes/analytics_routes.py"):
        source = (root / name).read_text(encoding="utf-8").lower()
        for forbidden in ("openai", "anthropic", "chat.completions",
                          "extract_document", "openai_service"):
            assert forbidden not in source, (name, forbidden)


def test_the_payload_says_where_the_numbers_came_from(app, client, owner):
    headers = auth_header(app, owner)
    assert spend(client, headers)["computedIn"] == "sql"
    assert payables(client, headers)["computedIn"] == "sql"


def test_reporting_is_behind_the_payables_capability(app, client):
    free = make_user(app, email="free@example.com", plan="free")
    headers = auth_header(app, free)
    for url in ("/api/analytics/spend", "/api/analytics/payables"):
        response = client.get(url, headers=headers)
        assert response.status_code == 402


def test_a_viewer_can_read_the_reports(app, client, owner):
    """Read-only access to a finance system is usually given in order to read
    the reports."""
    org = make_org(app, owner, plan="pro")
    watcher = make_user(app, email="watcher@example.com")
    join_org(app, org, watcher, VIEWER)
    headers = org_header(app, watcher, org)
    assert client.get("/api/analytics/spend", headers=headers).status_code == 200
    assert client.get("/api/analytics/payables",
                      headers=headers).status_code == 200


# ─── Spend ───────────────────────────────────────────────────────────────────
def test_spend_is_bucketed_by_the_invoice_date_not_the_upload_date(
    app, client, owner
):
    """The question is when the spend happened, not when somebody got round to
    scanning it."""
    headers = auth_header(app, owner)
    make_invoice(app, owner, number="A", invoice_date="2026-09-14",
                 total="500.00")
    make_invoice(app, owner, number="B", invoice_date="2026-09-28",
                 total="250.00")
    make_invoice(app, owner, number="C", invoice_date="2026-10-02",
                 total="100.00")

    months = spend(client, headers)["byMonth"]
    assert row_for(months, period="2026-09")["invoiced"] == "750.00"
    assert row_for(months, period="2026-09")["invoices"] == 2
    assert row_for(months, period="2026-10")["invoiced"] == "100.00"


def test_an_unreadable_invoice_date_is_shown_as_unassigned_not_dropped(
    app, client, owner
):
    """Dropping it would make the months disagree with the total, and that is
    what makes somebody stop trusting a report."""
    headers = auth_header(app, owner)
    make_invoice(app, owner, number="A", invoice_date="last Tuesday",
                 total="400.00")

    months = spend(client, headers)["byMonth"]
    assert row_for(months, period="unassigned")["invoiced"] == "400.00"


def test_a_non_iso_date_is_not_silently_dropped_by_the_window(
    app, client, owner
):
    """`01/02/2026` sorts BELOW the window cutoff as a string, so a naive
    range filter would discard it and the months would stop adding up to the
    total."""
    headers = auth_header(app, owner)
    make_invoice(app, owner, number="A", invoice_date="01/02/2026",
                 total="333.00")
    months = spend(client, headers)["byMonth"]
    assert row_for(months, period="unassigned")["invoiced"] == "333.00"


def test_currencies_are_never_summed_together(app, client, owner):
    headers = auth_header(app, owner)
    make_invoice(app, owner, number="N", currency="NGN", total="1000.00")
    make_invoice(app, owner, number="U", currency="USD", total="20.00")

    months = spend(client, headers)["byMonth"]
    ngn = row_for(months, period="2026-11", currency="NGN")
    usd = row_for(months, period="2026-11", currency="USD")
    assert ngn["invoiced"] == "1000.00"
    assert usd["invoiced"] == "20.00"
    # And nothing anywhere adds them.
    assert not any(row["invoiced"] == "1020.00" for row in months)


def test_spend_by_supplier_is_biggest_first_and_names_the_unattached(
    app, client, owner
):
    headers = auth_header(app, owner)
    big = make_supplier(app, owner, "Big Vendor Ltd")
    small = make_supplier(app, owner, "Small Vendor Ltd")
    make_invoice(app, owner, number="A", supplier_id=small, total="100.00")
    make_invoice(app, owner, number="B", supplier_id=big, total="900.00")
    make_invoice(app, owner, number="C", total="50.00")   # no supplier

    rows = spend(client, headers)["bySupplier"]
    assert rows[0]["name"] == "Big Vendor Ltd"
    assert rows[0]["invoiced"] == "900.00"
    assert any(row["name"] == "No supplier on record" for row in rows)


def test_tax_charged_is_totalled_from_the_column_not_the_payload(
    app, client, owner
):
    """The whole reason `tax_total` became a column: this could not be
    answered in SQL while the figure lived inside each document's JSON."""
    headers = auth_header(app, owner)
    make_invoice(app, owner, number="A", subtotal="1000.00", tax="75.00",
                 total="1075.00")
    make_invoice(app, owner, number="B", subtotal="2000.00", tax="150.00",
                 total="2150.00")

    rows = spend(client, headers)["tax"]
    assert row_for(rows, currency="NGN")["taxCharged"] == "225.00"


def test_tax_withheld_and_remitted_are_reported_separately(
    app, client, owner
):
    headers = auth_header(app, owner)
    client.put("/api/tax/settings", json={"withholdingEnabled": True},
               headers=headers)
    first = make_invoice(app, owner, number="A", subtotal="1000.00",
                         tax="0", total="1000.00")
    second = make_invoice(app, owner, number="B", subtotal="1000.00",
                          tax="0", total="1000.00")
    for eid in (first, second):
        client.post(f"/api/tax/invoices/{eid}/withhold", json={"rate": "5"},
                    headers=headers)
    client.post(f"/api/tax/invoices/{first}/remit",
                json={"reference": "FIRS-1"}, headers=headers)

    row = row_for(spend(client, headers)["tax"], currency="NGN")
    assert row["withheld"] == "100.00"
    assert row["remitted"] == "50.00"
    assert row["toRemit"] == "50.00"


def test_spend_by_department_is_inherited_from_the_matched_order(
    app, client, owner
):
    """Departments live on the purchase order. The department that committed
    the spend is the one it belongs to."""
    from extensions import db
    from models import Extraction, InvoiceMatch, PurchaseOrder

    headers = auth_header(app, owner)
    supplier_id = make_supplier(app, owner)
    eid = make_invoice(app, owner, number="A", supplier_id=supplier_id,
                       total="600.00")
    make_invoice(app, owner, number="B", total="400.00")   # no order

    with app.app_context():
        po = PurchaseOrder(
            organization_id=owner["organization_id"],
            created_by_user_id=owner["id"],
            supplier_id=supplier_id,
            po_number="PO-0001",
            currency="NGN",
            department="Operations",
            status="approved",
        )
        db.session.add(po)
        db.session.flush()
        db.session.add(InvoiceMatch(
            organization_id=owner["organization_id"],
            extraction_id=eid,
            purchase_order_id=po.id,
            status=InvoiceMatch.CONFIRMED,
        ))
        db.session.commit()

    rows = spend(client, headers)["byDimension"]["department"]
    assert row_for(rows, value="Operations")["invoiced"] == "600.00"
    # The unattributed invoice is shown rather than hidden, so the dimension
    # still adds up to the monthly total.
    assert row_for(rows, value="unassigned")["invoiced"] == "400.00"


def test_a_rejected_match_attributes_nothing(app, client, owner):
    from extensions import db
    from models import InvoiceMatch, PurchaseOrder

    headers = auth_header(app, owner)
    supplier_id = make_supplier(app, owner)
    eid = make_invoice(app, owner, number="A", supplier_id=supplier_id,
                       total="600.00")

    with app.app_context():
        po = PurchaseOrder(
            organization_id=owner["organization_id"],
            created_by_user_id=owner["id"],
            supplier_id=supplier_id,
            po_number="PO-0001",
            currency="NGN",
            department="Operations",
            status="approved",
        )
        db.session.add(po)
        db.session.flush()
        db.session.add(InvoiceMatch(
            organization_id=owner["organization_id"],
            extraction_id=eid,
            purchase_order_id=po.id,
            status=InvoiceMatch.REJECTED,
        ))
        db.session.commit()

    rows = spend(client, headers)["byDimension"]["department"]
    assert row_for(rows, value="unassigned")["invoiced"] == "600.00"
    assert not any(row["value"] == "Operations" for row in rows)


def test_an_unknown_dimension_is_refused_rather_than_guessed(app):
    import analytics

    with pytest.raises(ValueError):
        analytics.spend_by_dimension("org", "salary")


def test_receipts_are_not_counted_as_spend(app, client, owner):
    """A receipt is usually money already spent, not a liability, and mixing
    the two double-counts anything that arrives as both."""
    from documents import apply_headline_fields
    from extensions import db
    from models import Extraction
    from receipt_schema import normalize as normalize_receipt

    headers = auth_header(app, owner)
    make_invoice(app, owner, number="A", total="100.00")

    document = normalize_receipt({
        "merchant": {"name": "Corner Shop"},
        "receipt_number": "R-1",
        "receipt_date": "2026-11-02",
        "currency": "NGN",
        "line_items": [],
        "subtotal": "900.00", "tax": "0", "tip": "0", "total": "900.00",
        "confidence": {},
    })
    with app.app_context():
        row = Extraction(
            organization_id=owner["organization_id"], user_id=owner["id"],
            doc_type="receipt", file_name="r.pdf",
            file_type="application/pdf", file_size=10, data="{}",
            status="completed",
        )
        apply_headline_fields(row, document)
        db.session.add(row)
        db.session.commit()

    months = spend(client, headers)["byMonth"]
    assert row_for(months, period="2026-11")["invoiced"] == "100.00"


# ─── Outstanding payments ────────────────────────────────────────────────────
def test_the_ageing_buckets_split_by_how_late_each_invoice_is(
    app, client, owner
):
    headers = auth_header(app, owner)
    today = date.today()
    for days, number, total in (
        (-10, "FUTURE", "100.00"),   # not yet due
        (5, "RECENT", "200.00"),     # 5 days late
        (45, "MID", "300.00"),       # 31-60
        (200, "OLD", "400.00"),      # 90+
    ):
        make_invoice(app, owner, number=number, total=total,
                     due_date=(today - timedelta(days=days)).isoformat())

    rows = payables(client, headers)["ageing"]
    assert row_for(rows, bucket="current")["outstanding"] == "100.00"
    assert row_for(rows, bucket="d1_30")["outstanding"] == "200.00"
    assert row_for(rows, bucket="d31_60")["outstanding"] == "300.00"
    assert row_for(rows, bucket="d90_plus")["outstanding"] == "400.00"


def test_an_invoice_with_no_due_date_is_current_not_ancient(app, client, owner):
    """An invoice nobody gave a date is not late, and putting it in the oldest
    bucket would invent a problem."""
    headers = auth_header(app, owner)
    make_invoice(app, owner, number="A", total="500.00", due_date=None)
    rows = payables(client, headers)["ageing"]
    assert row_for(rows, bucket="current")["outstanding"] == "500.00"
    assert not any(row["bucket"] == "d90_plus" for row in rows)


def test_an_unparseable_due_date_falls_through_to_current(app, client, owner):
    """The same decision `payments.refresh_overdue` makes when it cannot parse
    one: do not invent a lateness nobody can evidence."""
    headers = auth_header(app, owner)
    make_invoice(app, owner, number="A", total="500.00", due_date="on delivery")
    rows = payables(client, headers)["ageing"]
    assert row_for(rows, bucket="current")["outstanding"] == "500.00"


def test_ageing_nets_off_payments_and_withheld_tax(app, client, owner):
    """The report must agree with the ledger on the next screen: tax withheld
    at source is not owed to the supplier."""
    headers = auth_header(app, owner)
    client.put("/api/tax/settings", json={"withholdingEnabled": True},
               headers=headers)
    overdue = (date.today() - timedelta(days=10)).isoformat()
    eid = make_invoice(app, owner, number="A", subtotal="1000.00", tax="0",
                       total="1000.00", due_date=overdue)
    client.post(f"/api/tax/invoices/{eid}/withhold", json={"rate": "5"},
                headers=headers)
    client.post(f"/api/payments/invoices/{eid}", json={"amount": "300.00"},
                headers=headers)

    rows = payables(client, headers)["ageing"]
    # 1000 invoiced - 300 paid - 50 withheld.
    assert row_for(rows, bucket="d1_30")["outstanding"] == "650.00"


def test_a_settled_invoice_is_in_no_ageing_bucket(app, client, owner):
    headers = auth_header(app, owner)
    overdue = (date.today() - timedelta(days=10)).isoformat()
    eid = make_invoice(app, owner, number="A", total="1000.00",
                       due_date=overdue)
    client.post(f"/api/payments/invoices/{eid}", json={"amount": "1000.00"},
                headers=headers)
    assert payables(client, headers)["ageing"] == []


def test_due_within_covers_the_future_not_the_past(app, client, owner):
    """Merging what is late with what is coming hides whichever is smaller."""
    headers = auth_header(app, owner)
    today = date.today()
    make_invoice(app, owner, number="SOON", total="100.00",
                 due_date=(today + timedelta(days=3)).isoformat())
    make_invoice(app, owner, number="LATER", total="200.00",
                 due_date=(today + timedelta(days=20)).isoformat())
    make_invoice(app, owner, number="LATE", total="400.00",
                 due_date=(today - timedelta(days=5)).isoformat())

    windows = payables(client, headers)["dueWithin"]
    assert row_for(windows["7"], currency="NGN")["outstanding"] == "100.00"
    assert row_for(windows["30"], currency="NGN")["outstanding"] == "300.00"


def test_supplier_balances_separate_what_is_overdue(app, client, owner):
    headers = auth_header(app, owner)
    supplier_id = make_supplier(app, owner, "Late Vendor Ltd")
    today = date.today()
    make_invoice(app, owner, number="LATE", supplier_id=supplier_id,
                 total="700.00",
                 due_date=(today - timedelta(days=9)).isoformat())
    make_invoice(app, owner, number="SOON", supplier_id=supplier_id,
                 total="300.00",
                 due_date=(today + timedelta(days=9)).isoformat())

    rows = payables(client, headers)["bySupplier"]
    row = row_for(rows, name="Late Vendor Ltd")
    assert row["outstanding"] == "1000.00"
    assert row["overdue"] == "700.00"


def test_the_headline_counts_by_state(app, client, owner):
    headers = auth_header(app, owner)
    today = date.today()
    make_invoice(app, owner, number="A", total="100.00")
    make_invoice(app, owner, number="B", total="100.00",
                 due_date=(today - timedelta(days=5)).isoformat())
    paid = make_invoice(app, owner, number="C", total="100.00")
    client.post(f"/api/payments/invoices/{paid}", json={"amount": "100.00"},
                headers=headers)

    headline = payables(client, headers)["headline"]
    assert headline["unpaid"] == 1
    assert headline["overdue"] == 1
    assert headline["open"] == 2


def test_reports_do_not_leak_between_organizations(app, client, owner):
    make_invoice(app, owner, number="A", total="1000.00")

    other = make_user(app, email="other@example.com", plan="pro")
    rows = spend(client, auth_header(app, other))["byMonth"]
    assert rows == []


# ─── The denormalized columns ────────────────────────────────────────────────
def test_the_subtotal_and_tax_columns_are_written_on_upload(app, owner):
    from models import Extraction

    eid = make_invoice(app, owner, number="A", subtotal="1000.00",
                       tax="75.00", total="1075.00")
    with app.app_context():
        row = Extraction.query.get(eid)
        assert row.subtotal == Decimal("1000.0000")
        assert row.tax_total == Decimal("75.0000")


def test_a_statement_gets_no_subtotal_or_tax(app, owner):
    """A closing balance is not a supply, and writing its figures there would
    make it appear in a tax report as though it were."""
    from documents import apply_headline_fields
    from models import Extraction

    with app.app_context():
        row = Extraction(
            organization_id=owner["organization_id"], user_id=owner["id"],
            doc_type="statement", file_name="s.pdf",
            file_type="application/pdf", file_size=10, data="{}",
        )
        apply_headline_fields(row, {
            "bank_name": "A Bank", "account_number": "123",
            "period_start": "2026-10-01", "period_end": "2026-10-31",
            "closing_balance": "5000.00", "subtotal": "1", "tax": "2",
            "currency": "NGN",
        })
        assert row.subtotal is None
        assert row.tax_total is None


def test_the_tax_engine_prefers_the_columns_over_the_payload(app, owner):
    """Both are kept because a row written before P4.1 has only the payload,
    but the column is the fast path and must win where it is present."""
    import tax
    from extensions import db
    from models import Extraction

    eid = make_invoice(app, owner, number="A", subtotal="1000.00",
                       tax="75.00", total="1075.00")
    with app.app_context():
        row = Extraction.query.get(eid)
        row.subtotal = Decimal("900.00")
        db.session.commit()
        figures = tax.document_figures(row)
        assert figures["subtotal"] == Decimal("900.00")
