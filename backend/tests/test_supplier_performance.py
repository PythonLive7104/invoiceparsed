"""Supplier performance (P4.2).

The test this file is really about is `test_the_scorecard_also_grades_us`.
A supplier scorecard that only grades the supplier is a document for winning
arguments, not for running a relationship — so days-to-pay is measured
against our own due dates and reported in the same card, and there is a note
that says so in as many words.

Everything else is about not overclaiming. A price that changed between two
sightings is not a trend; an average over three invoices is not a pattern; and
a supplier whose dates cannot be read has no cadence rather than a guessed
one. Several tests assert absence for that reason.
"""
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest

from roles import VIEWER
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
            payment_terms="Net 30",
        )
        db.session.add(row)
        db.session.commit()
        return row.id


def make_invoice(app, owner, supplier_id, *, total="100000.00", number="INV-001",
                 invoice_date="2026-11-01", due_date=None, currency="NGN",
                 lines=None):
    from documents import apply_headline_fields
    from extensions import db
    from invoice_schema import normalize
    from models import Extraction

    items = lines or [{"description": "Widget", "quantity": 1,
                       "unit_price": total, "amount": total}]
    document = normalize({
        "vendor": {"name": "Acme Supplies Ltd"},
        "invoice_number": number,
        "invoice_date": invoice_date,
        "due_date": due_date,
        "currency": currency,
        "line_items": items,
        "subtotal": total, "tax": 0, "total": total,
        "confidence": {},
    })
    with app.app_context():
        row = Extraction(
            organization_id=owner["organization_id"],
            user_id=owner["id"], doc_type="invoice",
            file_name=f"{number}.pdf", file_type="application/pdf",
            file_size=100, supplier_id=supplier_id, data="{}",
            status="completed",
        )
        apply_headline_fields(row, document)
        db.session.add(row)
        db.session.commit()
        return row.id


def card(client, headers, sid):
    return client.get(
        f"/api/performance/suppliers/{sid}", headers=headers
    ).get_json()["scorecard"]


def league(client, headers):
    return client.get(
        "/api/performance/suppliers", headers=headers
    ).get_json()["suppliers"]


def row_for(rows, **match):
    return next(
        r for r in rows if all(r.get(k) == v for k, v in match.items())
    )


# ─── Access and shape ────────────────────────────────────────────────────────
def test_the_figures_are_computed_in_sql(app, client, owner, supplier):
    headers = auth_header(app, owner)
    body = client.get("/api/performance/suppliers", headers=headers).get_json()
    assert body["computedIn"] == "sql"


def test_no_model_is_consulted(app):
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[1]
    for name in ("supplier_performance.py", "routes/performance_routes.py"):
        source = (root / name).read_text(encoding="utf-8").lower()
        for forbidden in ("openai", "anthropic", "chat.completions",
                          "extract_document"):
            assert forbidden not in source, (name, forbidden)


def test_a_viewer_can_read_a_scorecard(app, client, owner, supplier):
    org = make_org(app, owner, plan="pro")
    watcher = make_user(app, email="watcher@example.com")
    join_org(app, org, watcher, VIEWER)
    assert client.get(
        "/api/performance/suppliers", headers=org_header(app, watcher, org)
    ).status_code == 200


def test_the_free_plan_is_refused(app, client):
    free = make_user(app, email="free@example.com", plan="free")
    assert client.get(
        "/api/performance/suppliers", headers=auth_header(app, free)
    ).status_code == 402


def test_an_unknown_supplier_is_a_404(app, client, owner):
    headers = auth_header(app, owner)
    assert client.get(
        "/api/performance/suppliers/nope", headers=headers
    ).status_code == 404


def test_another_organizations_supplier_is_not_found(app, client, owner, supplier):
    other = make_user(app, email="other@example.com", plan="pro")
    assert client.get(
        f"/api/performance/suppliers/{supplier}",
        headers=auth_header(app, other),
    ).status_code == 404


def test_amounts_cross_the_wire_as_strings(app, client, owner, supplier):
    """Nested inside blocks and lists, which is where one of them ends up as a
    float if the serialization is written key by key."""
    headers = auth_header(app, owner)
    make_invoice(app, owner, supplier, total="123456.78")
    body = card(client, headers, supplier)
    assert body["volume"][0]["invoiced"] == "123456.78"
    assert isinstance(body["volume"][0]["average"], str)


# ─── Volume and position ─────────────────────────────────────────────────────
def test_volume_reports_the_sample_size_with_the_average(
    app, client, owner, supplier
):
    """"Average invoice 2.4m" from three documents is a different claim from
    the same figure out of two hundred."""
    headers = auth_header(app, owner)
    for i, total in enumerate(("100000.00", "200000.00", "300000.00")):
        make_invoice(app, owner, supplier, number=f"A-{i}", total=total)

    block = row_for(card(client, headers, supplier)["volume"], currency="NGN")
    assert block["invoices"] == 3
    assert block["invoiced"] == "600000.00"
    assert block["average"] == "200000.00"
    assert block["largest"] == "300000.00"


def test_currencies_are_reported_separately(app, client, owner, supplier):
    headers = auth_header(app, owner)
    make_invoice(app, owner, supplier, number="N", total="100000.00",
                 currency="NGN")
    make_invoice(app, owner, supplier, number="U", total="500.00",
                 currency="USD")
    volume = card(client, headers, supplier)["volume"]
    assert {row["currency"] for row in volume} == {"NGN", "USD"}
    assert not any(row["invoiced"] == "100500.00" for row in volume)


def test_the_position_separates_what_is_overdue(app, client, owner, supplier):
    headers = auth_header(app, owner)
    today = date.today()
    make_invoice(app, owner, supplier, number="LATE", total="700000.00",
                 due_date=(today - timedelta(days=10)).isoformat())
    make_invoice(app, owner, supplier, number="SOON", total="300000.00",
                 due_date=(today + timedelta(days=10)).isoformat())
    # Deliberately NOT opening the payables ledger first. An earlier version
    # of this test did, to make the figures appear - which hid that nothing
    # initialised `payment_state` at all.

    block = row_for(card(client, headers, supplier)["position"], currency="NGN")
    assert block["outstanding"] == "1000000.00"
    assert block["overdue"] == "700000.00"


def test_a_settled_invoice_leaves_the_position(app, client, owner, supplier):
    headers = auth_header(app, owner)
    eid = make_invoice(app, owner, supplier, total="100000.00")
    client.post(f"/api/payments/invoices/{eid}",
                json={"amount": "100000.00"}, headers=headers)
    assert card(client, headers, supplier)["position"] == []


# ─── Cadence ─────────────────────────────────────────────────────────────────
def test_cadence_comes_from_the_invoice_dates(app, client, owner, supplier):
    headers = auth_header(app, owner)
    for i, when in enumerate(("2026-09-01", "2026-09-20", "2026-10-05",
                              "2026-11-02")):
        make_invoice(app, owner, supplier, number=f"C-{i}", invoice_date=when)

    block = card(client, headers, supplier)["cadence"]
    assert block["firstInvoice"] == "2026-09-01"
    assert block["lastInvoice"] == "2026-11-02"
    assert block["activeMonths"] == 3
    assert block["datedInvoices"] == 4


def test_a_supplier_with_unreadable_dates_has_no_cadence(
    app, client, owner, supplier
):
    """Rather than a guessed one."""
    headers = auth_header(app, owner)
    make_invoice(app, owner, supplier, number="X", invoice_date="last Tuesday")
    block = card(client, headers, supplier)["cadence"]
    assert block["firstInvoice"] is None
    assert block["invoicesPerMonth"] is None


# ─── The part that grades us ─────────────────────────────────────────────────
def test_the_scorecard_also_grades_us(app, client, owner, supplier):
    """The point of the whole file. A scorecard that only grades the supplier
    is a document for winning arguments, not for running a relationship."""
    headers = auth_header(app, owner)
    due = (date.today() - timedelta(days=30)).isoformat()
    paid_late = (date.today() - timedelta(days=10)).isoformat()

    eid = make_invoice(app, owner, supplier, total="100000.00", due_date=due)
    client.post(f"/api/payments/invoices/{eid}",
                json={"amount": "100000.00", "paidOn": paid_late},
                headers=headers)

    block = card(client, headers, supplier)["payment"]
    assert block["measured"] == 1
    assert block["late"] == 1
    assert block["onTime"] == 0
    assert block["averageDaysLate"] == 20


def test_paying_on_time_is_recorded_as_such(app, client, owner, supplier):
    headers = auth_header(app, owner)
    due = (date.today() - timedelta(days=5)).isoformat()
    early = (date.today() - timedelta(days=12)).isoformat()

    eid = make_invoice(app, owner, supplier, total="100000.00", due_date=due)
    client.post(f"/api/payments/invoices/{eid}",
                json={"amount": "100000.00", "paidOn": early}, headers=headers)

    block = card(client, headers, supplier)["payment"]
    assert block["onTime"] == 1
    assert block["late"] == 0
    assert block["averageDaysLate"] is None


def test_paying_late_more_often_than_not_raises_a_note_about_us(
    app, client, owner, supplier
):
    headers = auth_header(app, owner)
    due = (date.today() - timedelta(days=60)).isoformat()
    late = (date.today() - timedelta(days=10)).isoformat()
    for i in range(6):
        eid = make_invoice(app, owner, supplier, number=f"L-{i}",
                           total="100000.00", due_date=due)
        client.post(f"/api/payments/invoices/{eid}",
                    json={"amount": "100000.00", "paidOn": late},
                    headers=headers)

    notes = card(client, headers, supplier)["notes"]
    note = next(n for n in notes if n["code"] == "we_pay_late")
    assert "about us, not them" in note["message"]


def test_an_unpaid_invoice_is_not_counted_as_late_payment(
    app, client, owner, supplier
):
    """Not yet paid and paid late are different facts."""
    headers = auth_header(app, owner)
    make_invoice(app, owner, supplier, total="100000.00",
                 due_date=(date.today() - timedelta(days=30)).isoformat())
    block = card(client, headers, supplier)["payment"]
    assert block["measured"] == 0
    assert block["late"] == 0


def test_a_voided_payment_does_not_count_as_paying_them(
    app, client, owner, supplier
):
    from extensions import db
    from models import SupplierPayment

    headers = auth_header(app, owner)
    due = (date.today() - timedelta(days=30)).isoformat()
    eid = make_invoice(app, owner, supplier, total="100000.00", due_date=due)
    client.post(f"/api/payments/invoices/{eid}",
                json={"amount": "100000.00",
                      "paidOn": (date.today() - timedelta(days=1)).isoformat()},
                headers=headers)
    with app.app_context():
        row = SupplierPayment.query.first()
        row.voided_at = datetime.utcnow()
        db.session.commit()

    assert card(client, headers, supplier)["payment"]["measured"] == 0


# ─── Billing accuracy ────────────────────────────────────────────────────────
def _match(app, owner, supplier_id, eid, outcome, *, blocking=0):
    from extensions import db
    from models import InvoiceMatch, PurchaseOrder

    with app.app_context():
        po = PurchaseOrder(
            organization_id=owner["organization_id"],
            created_by_user_id=owner["id"], supplier_id=supplier_id,
            po_number=f"PO-{eid[:6]}", currency="NGN", status="approved",
        )
        db.session.add(po)
        db.session.flush()
        db.session.add(InvoiceMatch(
            organization_id=owner["organization_id"],
            extraction_id=eid, purchase_order_id=po.id,
            status=InvoiceMatch.CONFIRMED, outcome=outcome,
            blocking_count=blocking,
        ))
        db.session.commit()


def test_recurring_discrepancies_raise_a_note(app, client, owner, supplier):
    from models import InvoiceMatch

    headers = auth_header(app, owner)
    for i in range(3):
        eid = make_invoice(app, owner, supplier, number=f"D-{i}")
        _match(app, owner, supplier, eid, InvoiceMatch.DISCREPANCY, blocking=1)
    for i in range(3):
        eid = make_invoice(app, owner, supplier, number=f"G-{i}")
        _match(app, owner, supplier, eid, InvoiceMatch.MATCHED)

    body = card(client, headers, supplier)
    assert body["billing"]["discrepancies"] == 3
    assert body["billing"]["matchedInvoices"] == 6
    assert body["billing"]["discrepancyRate"] == 50
    assert any(n["code"] == "recurring_discrepancies" for n in body["notes"])


def test_one_discrepancy_out_of_many_raises_no_note(app, client, owner, supplier):
    """A net that flags everything is one people close."""
    from models import InvoiceMatch

    headers = auth_header(app, owner)
    eid = make_invoice(app, owner, supplier, number="D-0")
    _match(app, owner, supplier, eid, InvoiceMatch.DISCREPANCY, blocking=1)
    for i in range(9):
        other = make_invoice(app, owner, supplier, number=f"G-{i}")
        _match(app, owner, supplier, other, InvoiceMatch.MATCHED)

    body = card(client, headers, supplier)
    assert body["billing"]["discrepancyRate"] == 10
    assert not any(n["code"] == "recurring_discrepancies" for n in body["notes"])


def test_disputes_are_counted(app, client, owner, supplier):
    headers = auth_header(app, owner)
    eid = make_invoice(app, owner, supplier)
    client.post(f"/api/payments/invoices/{eid}/dispute",
                json={"reason": "Goods never arrived."}, headers=headers)
    assert card(client, headers, supplier)["billing"]["disputes"] == 1


# ─── Prices ──────────────────────────────────────────────────────────────────
def _line(description, price):
    return [{"description": description, "quantity": 1,
             "unit_price": price, "amount": price}]


def test_a_price_rise_across_several_invoices_is_reported(
    app, client, owner, supplier
):
    headers = auth_header(app, owner)
    for i, (when, price) in enumerate((
        ("2026-08-01", "4200.00"),
        ("2026-09-01", "4200.00"),
        ("2026-10-01", "4650.00"),
    )):
        make_invoice(app, owner, supplier, number=f"P-{i}", total=price,
                     invoice_date=when, lines=_line("Steel rod 12mm", price))

    prices = card(client, headers, supplier)["prices"]
    row = row_for(prices, item="Steel rod 12mm")
    assert row["firstPrice"] == "4200.00"
    assert row["lastPrice"] == "4650.00"
    assert row["observations"] == 3
    # Rendered at the money places like every other decimal that crosses the
    # wire: one `as_json` convention, not one per kind of number.
    assert row["changePercent"] == "10.70"


def test_the_price_note_describes_rather_than_judges(
    app, client, owner, supplier
):
    """A unit price that doubled may be a currency move, a different grade of
    the same item, or a smaller order losing its discount."""
    headers = auth_header(app, owner)
    for i, (when, price) in enumerate((
        ("2026-08-01", "1000.00"),
        ("2026-09-01", "1000.00"),
        ("2026-10-01", "2000.00"),
    )):
        make_invoice(app, owner, supplier, number=f"J-{i}", total=price,
                     invoice_date=when, lines=_line("Cement bag", price))

    notes = card(client, headers, supplier)["notes"]
    note = next(n for n in notes if n["code"] == "price_movement")
    assert note["label"] == "unusual activity"
    for word in ("fraud", "overcharg", "cheat", "dishonest"):
        assert word not in note["message"].lower()


def test_two_sightings_are_not_a_trend(app, client, owner, supplier):
    headers = auth_header(app, owner)
    for i, (when, price) in enumerate((
        ("2026-09-01", "1000.00"),
        ("2026-10-01", "5000.00"),
    )):
        make_invoice(app, owner, supplier, number=f"T-{i}", total=price,
                     invoice_date=when, lines=_line("Rare item", price))
    assert card(client, headers, supplier)["prices"] == []


def test_a_stable_price_is_not_reported(app, client, owner, supplier):
    headers = auth_header(app, owner)
    for i, when in enumerate(("2026-08-01", "2026-09-01", "2026-10-01")):
        make_invoice(app, owner, supplier, number=f"S-{i}", total="1000.00",
                     invoice_date=when, lines=_line("Steady item", "1000.00"))
    assert card(client, headers, supplier)["prices"] == []


def test_descriptions_are_normalized_before_comparison(
    app, client, owner, supplier
):
    """"Steel Rod 12mm" and "steel rod 12MM" are the same item, and treating
    them as two would hide the trend in both."""
    headers = auth_header(app, owner)
    for i, (when, price, label) in enumerate((
        ("2026-08-01", "1000.00", "Steel Rod 12mm"),
        ("2026-09-01", "1000.00", "steel rod  12MM"),
        ("2026-10-01", "1400.00", "STEEL ROD 12mm"),
    )):
        make_invoice(app, owner, supplier, number=f"N-{i}", total=price,
                     invoice_date=when, lines=_line(label, price))

    prices = card(client, headers, supplier)["prices"]
    assert len(prices) == 1
    assert prices[0]["observations"] == 3
    assert prices[0]["changePercent"] == "40.00"


# ─── The league table ────────────────────────────────────────────────────────
def test_the_league_is_biggest_spend_first(app, client, owner):
    from extensions import db
    from models import Supplier
    from suppliers import match_key_for

    headers = auth_header(app, owner)
    ids = {}
    with app.app_context():
        for name in ("Big Vendor Ltd", "Small Vendor Ltd"):
            row = Supplier(
                organization_id=owner["organization_id"], name=name,
                match_key=match_key_for(name), currency="NGN",
            )
            db.session.add(row)
            db.session.flush()
            ids[name] = row.id
        db.session.commit()

    make_invoice(app, owner, ids["Small Vendor Ltd"], number="S1",
                 total="100000.00")
    make_invoice(app, owner, ids["Big Vendor Ltd"], number="B1",
                 total="900000.00")

    rows = league(client, headers)
    assert rows[0]["name"] == "Big Vendor Ltd"
    assert rows[0]["invoiced"] == "900000.00"


def test_the_league_leaves_out_price_history(app, client, owner, supplier):
    """It means reading every stored document, which is defensible for one
    supplier's page and not for a list of a hundred."""
    headers = auth_header(app, owner)
    make_invoice(app, owner, supplier, total="100000.00")
    row = league(client, headers)[0]
    assert "prices" not in row


def test_invoices_with_no_supplier_are_left_out_of_the_league(
    app, client, owner, supplier
):
    """A league of suppliers cannot have a row for "no supplier"."""
    headers = auth_header(app, owner)
    make_invoice(app, owner, supplier, number="HAS", total="100000.00")
    make_invoice(app, owner, None, number="NONE", total="500000.00")
    rows = league(client, headers)
    assert [row["name"] for row in rows] == ["Acme Supplies Ltd"]


def test_the_league_does_not_leak_between_organizations(
    app, client, owner, supplier
):
    headers = auth_header(app, owner)
    make_invoice(app, owner, supplier, total="100000.00")
    assert league(client, headers)

    other = make_user(app, email="other2@example.com", plan="pro")
    assert league(client, auth_header(app, other)) == []


def test_an_empty_scorecard_is_still_a_scorecard(app, client, owner, supplier):
    """A supplier created from one invoice that was then deleted should render
    a page, not a 500."""
    headers = auth_header(app, owner)
    body = card(client, headers, supplier)
    assert body["supplier"]["name"] == "Acme Supplies Ltd"
    assert body["volume"] == []
    assert body["notes"] == []
    assert body["payment"]["measured"] == 0


def test_a_scorecards_figures_are_decimal_exact(app, client, owner, supplier):
    """Three invoices of 0.01 average 0.01, not 0.009999999."""
    from decimal import Decimal as D

    headers = auth_header(app, owner)
    for i in range(3):
        make_invoice(app, owner, supplier, number=f"P-{i}", total="0.01")
    block = row_for(card(client, headers, supplier)["volume"], currency="NGN")
    assert D(block["invoiced"]) == D("0.03")
    assert D(block["average"]) == D("0.01")


# ─── Regression: a new invoice is "unpaid" from the moment it exists ─────────
def test_an_uploaded_invoice_has_a_payment_state_before_anyone_opens_the_ledger(
    app, client, owner, monkeypatch
):
    """Nothing in the pipeline used to set `payment_state`. It stayed NULL on
    every new invoice until somebody happened to open the payables ledger,
    which refreshes it - so every report that filters on it (this scorecard,
    the league table, the financial assistant) under-reported what was owed
    until then. This test drives a real upload and looks at the row, and does
    not touch the ledger."""
    import io as _io

    from invoice_schema import normalize
    from models import Extraction

    document = normalize({
        "vendor": {"name": "Pipeline Vendor Ltd", "tax_id": "NG-777",
                   "email": "ar@pipeline.example"},
        "invoice_number": "INV-PIPE-1",
        "invoice_date": "2026-11-01",
        "due_date": (date.today() + timedelta(days=20)).isoformat(),
        "currency": "NGN",
        "line_items": [{"description": "Widget", "quantity": 1,
                        "unit_price": "250000.00", "amount": "250000.00"}],
        "subtotal": "250000.00", "tax": 0, "total": "250000.00",
        "confidence": {},
    })
    monkeypatch.setattr(
        "openai_service.extract_document",
        lambda pages, doc_type="invoice": document,
    )
    headers = auth_header(app, owner)

    response = client.post(
        "/api/extract",
        data={"file": (_io.BytesIO(b"pipeline-bytes"), "inv.pdf")},
        headers=headers,
        content_type="multipart/form-data",
    )
    assert response.status_code == 200, response.get_json()

    with app.app_context():
        row = Extraction.query.filter_by(
            organization_id=owner["organization_id"]).one()
        assert row.payment_state == "unpaid"
        supplier_id = row.supplier_id
    assert supplier_id, "the pipeline should have attached a supplier"

    # And the scorecard sees what is owed, with the ledger never opened.
    body = card(client, headers, supplier_id)
    owed = row_for(body["position"], currency="NGN")
    assert owed["outstanding"] == "250000.00"
