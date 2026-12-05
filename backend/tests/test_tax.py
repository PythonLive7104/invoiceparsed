"""Tax rules, VAT checking and withholding tax at source (P2.9).

The test that matters most is the one about settlement. Withholding tax is
deducted by the buyer, so an invoice with 5% withheld is fully settled once
95% has been paid — and before this feature existed the product would have
shown it as permanently part-paid and gone on chasing a balance the supplier
is never owed. Several tests below exist only to pin that down, including in
the SQL aggregate, which is a separate code path from the per-invoice one and
is where this kind of change usually gets half-made.

The second theme is that nothing is deducted without a person deciding. The
engine suggests; the endpoint records a choice. A test asserts that sending no
rate is refused rather than quietly taken as "use the suggestion", because a
client that forgot the field and somebody accepting a proposal look identical
over the wire and one of them is a wrong deduction.

Every fixture runs on the **Pro** plan: tax lives behind the payables
capability.
"""
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest

from roles import ACCOUNTANT, VIEWER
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
            tax_entity_type="company",
        )
        db.session.add(row)
        db.session.commit()
        return {"id": row.id, "name": row.name}


def make_invoice(app, owner, *, subtotal="1000.00", tax="75.00",
                 total="1075.00", number="INV-001", supplier_id=None,
                 currency="NGN", due_date=None):
    """An invoice with a VAT-exclusive subtotal, because that is the figure
    withholding is calculated on."""
    from documents import apply_headline_fields
    from extensions import db
    from invoice_schema import normalize
    from models import Extraction

    document = normalize({
        "vendor": {"name": "Acme Supplies Ltd"},
        "invoice_number": number,
        "invoice_date": "2026-11-01",
        "due_date": due_date,
        "currency": currency,
        "line_items": [{"description": "Consultancy", "quantity": 1,
                        "unit_price": subtotal, "amount": subtotal}],
        "subtotal": subtotal,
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


def enable_withholding(client, headers, **extra):
    body = {"withholdingEnabled": True}
    body.update(extra)
    return client.put("/api/tax/settings", json=body, headers=headers)


def add_rule(client, headers, **extra):
    body = {"name": "Consultancy", "rate": "10"}
    body.update(extra)
    return client.post("/api/tax/rules", json=body, headers=headers)


def tax_of(client, headers, eid):
    return client.get(f"/api/tax/invoices/{eid}", headers=headers).get_json()


# ─── The boundary ────────────────────────────────────────────────────────────
def test_the_tax_module_cannot_move_money_either(app):
    """Same guard as payments: this module records and reports, it does not
    pay anybody — including the revenue authority."""
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[1]
    for name in ("tax.py", "routes/tax_routes.py"):
        source = (root / name).read_text(encoding="utf-8").lower()
        for forbidden in ("requests.post", "httpx", "urlopen", "bachs",
                          "stripe", "paystack", "transfer_api"):
            assert forbidden not in source, (name, forbidden)


# ─── Settings ────────────────────────────────────────────────────────────────
def test_withholding_is_off_until_somebody_turns_it_on(app, client, owner):
    """Deducting tax from a supplier who should not have had it deducted is
    worse than not suggesting it, so this cannot default to on."""
    headers = auth_header(app, owner)
    body = client.get("/api/tax/settings", headers=headers).get_json()
    assert body["settings"]["withholdingEnabled"] is False
    assert body["settings"]["expectedVatRate"] is None


def test_the_settings_row_is_created_on_first_read(app, client, owner):
    headers = auth_header(app, owner)
    assert client.get("/api/tax/settings", headers=headers).status_code == 200
    with app.app_context():
        from models import TaxSettings

        assert TaxSettings.query.filter_by(
            organization_id=owner["organization_id"]
        ).count() == 1


def test_an_expected_vat_rate_can_be_set_and_cleared(app, client, owner):
    headers = auth_header(app, owner)
    body = client.put("/api/tax/settings", json={"expectedVatRate": "7.5"},
                      headers=headers).get_json()
    assert body["settings"]["expectedVatRate"] == "7.50"

    body = client.put("/api/tax/settings", json={"expectedVatRate": None},
                      headers=headers).get_json()
    assert body["settings"]["expectedVatRate"] is None


def test_the_remittance_day_is_capped_so_it_exists_in_february(
    app, client, owner
):
    headers = auth_header(app, owner)
    response = client.put("/api/tax/settings",
                          json={"remittanceDayOfMonth": 31}, headers=headers)
    assert response.status_code == 400
    assert "remittanceDayOfMonth" in response.get_json()["fields"]


def test_an_accountant_cannot_change_the_tax_rules(app, client, owner):
    """Someone who records payments should not be able to change what gets
    deducted from every future one."""
    org = make_org(app, owner, plan="pro")
    clerk = make_user(app, email="clerk@example.com")
    join_org(app, org, clerk, ACCOUNTANT)
    headers = org_header(app, clerk, org)

    assert client.get("/api/tax/settings", headers=headers).status_code == 200
    assert enable_withholding(client, headers).status_code == 403
    assert add_rule(client, headers).status_code == 403


def test_a_viewer_can_read_the_rates_but_change_nothing(app, client, owner):
    """Reading is `payments:read`, which a viewer holds. That is deliberate:
    what will be deducted from a payment is part of knowing what the payment
    is, and an approver who cannot see it is authorizing a figure they have
    not been shown."""
    org = make_org(app, owner, plan="pro")
    watcher = make_user(app, email="watcher@example.com")
    join_org(app, org, watcher, VIEWER)
    headers = org_header(app, watcher, org)

    assert client.get("/api/tax/settings", headers=headers).status_code == 200
    assert client.get("/api/tax/rules", headers=headers).status_code == 200
    assert enable_withholding(client, headers).status_code == 403
    assert add_rule(client, headers).status_code == 403


def test_the_free_plan_is_refused(app, client):
    """Tax sits behind the payables capability, like everything else in
    Phase 2."""
    free = make_user(app, email="free@example.com", plan="free")
    headers = auth_header(app, free)
    response = client.get("/api/tax/settings", headers=headers)
    assert response.status_code == 402
    assert "Accounts payable" in response.get_json()["error"]


# ─── Rules ───────────────────────────────────────────────────────────────────
def test_a_rate_above_fifty_percent_is_refused_as_a_typo(app, client, owner):
    headers = auth_header(app, owner)
    response = add_rule(client, headers, rate="1000")
    assert response.status_code == 400
    assert "typo" in response.get_json()["fields"]["rate"]


def test_a_rule_is_deactivated_rather_than_deleted(app, client, owner):
    """Invoices point at the rule they were withheld under, and an audit asks
    why."""
    headers = auth_header(app, owner)
    rule_id = add_rule(client, headers).get_json()["rule"]["id"]

    assert client.delete(f"/api/tax/rules/{rule_id}",
                         headers=headers).status_code == 200
    rules = client.get("/api/tax/rules", headers=headers).get_json()["rules"]
    assert [r["id"] for r in rules] == [rule_id]
    assert rules[0]["active"] is False


def test_the_highest_priority_matching_rule_wins_and_only_that_one(
    app, client, owner, supplier
):
    """Combining partial matches produces a deduction nobody can explain."""
    headers = auth_header(app, owner)
    enable_withholding(client, headers)
    add_rule(client, headers, name="Catch-all", rate="2", priority=0)
    add_rule(client, headers, name="Companies", rate="10",
             supplierType="company", priority=5)

    eid = make_invoice(app, owner, supplier_id=supplier["id"])
    suggestion = tax_of(client, headers, eid)["suggestion"]
    assert suggestion["applicable"] is True
    assert suggestion["rate"] == "10.00"
    assert suggestion["rule"]["name"] == "Companies"


def test_a_rule_for_individuals_does_not_match_a_company(
    app, client, owner, supplier
):
    headers = auth_header(app, owner)
    enable_withholding(client, headers)
    add_rule(client, headers, name="Individuals", rate="5",
             supplierType="individual")

    eid = make_invoice(app, owner, supplier_id=supplier["id"])
    suggestion = tax_of(client, headers, eid)["suggestion"]
    assert suggestion["applicable"] is False
    assert "No withholding rule" in suggestion["reason"]


def test_a_rule_a_supplier_type_cannot_answer_does_not_match(app, client, owner):
    """A condition that is set and unanswerable fails, rather than being
    waved through. The same stance approvals takes on an unreadable amount."""
    from extensions import db
    from models import Supplier
    from suppliers import match_key_for

    headers = auth_header(app, owner)
    enable_withholding(client, headers)
    add_rule(client, headers, name="Companies", rate="10",
             supplierType="company")

    with app.app_context():
        unknown = Supplier(
            organization_id=owner["organization_id"],
            name="Unknown Type Ltd",
            match_key=match_key_for("Unknown Type Ltd"),
        )
        db.session.add(unknown)
        db.session.commit()
        supplier_id = unknown.id

    eid = make_invoice(app, owner, supplier_id=supplier_id, number="INV-002")
    assert tax_of(client, headers, eid)["suggestion"]["applicable"] is False


def test_a_minimum_amount_stops_pennies_being_withheld_from_a_taxi_receipt(
    app, client, owner, supplier
):
    headers = auth_header(app, owner)
    enable_withholding(client, headers)
    add_rule(client, headers, rate="5", minimumAmount="50000.00")

    eid = make_invoice(app, owner, supplier_id=supplier["id"])
    assert tax_of(client, headers, eid)["suggestion"]["applicable"] is False


def test_an_exempt_supplier_is_never_suggested_a_deduction(
    app, client, owner, supplier
):
    headers = auth_header(app, owner)
    enable_withholding(client, headers)
    add_rule(client, headers, rate="10")
    client.patch(f"/api/suppliers/{supplier['id']}",
                 json={"withholdingExempt": True}, headers=headers)

    eid = make_invoice(app, owner, supplier_id=supplier["id"])
    suggestion = tax_of(client, headers, eid)["suggestion"]
    assert suggestion["applicable"] is False
    assert "exempt" in suggestion["reason"]


def test_nothing_is_suggested_while_withholding_is_switched_off(
    app, client, owner, supplier
):
    headers = auth_header(app, owner)
    add_rule(client, headers, rate="10")
    eid = make_invoice(app, owner, supplier_id=supplier["id"])
    suggestion = tax_of(client, headers, eid)["suggestion"]
    assert suggestion["applicable"] is False
    assert "switched off" in suggestion["reason"]


# ─── The arithmetic ──────────────────────────────────────────────────────────
def test_the_base_excludes_vat(app, client, owner, supplier):
    """Withholding applies to the value of the supply, not to the VAT on top
    of it. Withholding on the gross would deduct tax on tax."""
    headers = auth_header(app, owner)
    enable_withholding(client, headers)
    add_rule(client, headers, rate="10")

    eid = make_invoice(app, owner, supplier_id=supplier["id"],
                       subtotal="1000.00", tax="75.00", total="1075.00")
    suggestion = tax_of(client, headers, eid)["suggestion"]
    assert suggestion["base"] == "1000.00"
    assert suggestion["amount"] == "100.00"


def test_withholding_on_gross_is_configurable(app, client, owner, supplier):
    headers = auth_header(app, owner)
    enable_withholding(client, headers, withholdingOnGross=True)
    add_rule(client, headers, rate="10")

    eid = make_invoice(app, owner, supplier_id=supplier["id"],
                       subtotal="1000.00", tax="75.00", total="1075.00")
    suggestion = tax_of(client, headers, eid)["suggestion"]
    assert suggestion["base"] == "1075.00"
    assert suggestion["amount"] == "107.50"


def test_the_base_falls_back_to_total_less_tax_without_a_subtotal(app, owner):

    import tax
    from models import Extraction, TaxSettings

    with app.app_context():
        settings = TaxSettings(organization_id=owner["organization_id"])
        row = Extraction(
            organization_id=owner["organization_id"],
            user_id=owner["id"], doc_type="invoice", file_name="x.pdf",
            file_type="application/pdf", file_size=1, data="{}",
            total=Decimal("1075.00"),
        )
        figures = {"subtotal": None, "tax": Decimal("75.00")}
        assert tax.withholding_base(row, settings, figures) == Decimal("1000.00")

        # And to the total when there is nothing else to go on, because each
        # fallback is a weaker claim about the same number.
        assert tax.withholding_base(
            row, settings, {"subtotal": None, "tax": None}
        ) == Decimal("1075.00")


def test_the_amount_is_rounded_once_to_the_money_places(app):

    from tax import compute

    # 3.333...% of 1000 is 33.33 and a third.
    assert compute("1000.00", "3.3333") == Decimal("33.33")
    assert compute("0", "10") == Decimal("0.00")
    assert compute("1000", "0") == Decimal("0.00")


# ─── Applying ────────────────────────────────────────────────────────────────
def test_applying_a_rate_records_the_amount_and_the_net_payable(
    app, client, owner, supplier
):
    headers = auth_header(app, owner)
    enable_withholding(client, headers)
    eid = make_invoice(app, owner, supplier_id=supplier["id"])

    response = client.post(f"/api/tax/invoices/{eid}/withhold",
                           json={"rate": "10"}, headers=headers)
    assert response.status_code == 200
    body = response.get_json()
    assert body["withholding"]["applied"] is True
    assert body["withholding"]["amount"] == "100.00"
    # Rates serialize to the money places, like the matching tolerances
    # before them: `as_json` is one convention for every decimal that crosses
    # the wire as a string.
    assert body["withholding"]["rate"] == "10.00"
    # 1075.00 invoiced, 100.00 withheld: this is what the supplier receives.
    assert body["netPayable"] == "975.00"


def test_sending_neither_a_rate_nor_an_amount_is_refused(
    app, client, owner, supplier
):
    """A client that forgot the field and somebody accepting the proposal look
    identical over the wire, and one of them is a wrong deduction."""
    headers = auth_header(app, owner)
    enable_withholding(client, headers)
    eid = make_invoice(app, owner, supplier_id=supplier["id"])

    response = client.post(f"/api/tax/invoices/{eid}/withhold", json={},
                           headers=headers)
    assert response.status_code == 400
    assert response.get_json()["code"] == "RATE_REQUIRED"


def test_an_explicit_amount_can_be_recorded_instead_of_a_rate(
    app, client, owner, supplier
):
    """What you need when the deduction was agreed with the supplier or
    calculated outside the product."""
    headers = auth_header(app, owner)
    enable_withholding(client, headers)
    eid = make_invoice(app, owner, supplier_id=supplier["id"])

    body = client.post(f"/api/tax/invoices/{eid}/withhold",
                       json={"amount": "42.50"}, headers=headers).get_json()
    assert body["withholding"]["amount"] == "42.50"
    assert body["withholding"]["rate"] is None


def test_withholding_more_than_the_invoice_total_is_refused(
    app, client, owner, supplier
):
    headers = auth_header(app, owner)
    enable_withholding(client, headers)
    eid = make_invoice(app, owner, supplier_id=supplier["id"])

    response = client.post(f"/api/tax/invoices/{eid}/withhold",
                           json={"amount": "2000.00"}, headers=headers)
    assert response.status_code == 400
    assert response.get_json()["code"] == "EXCEEDS_TOTAL"


def test_a_deduction_on_an_already_paid_invoice_warns_rather_than_refuses(
    app, client, owner, supplier
):
    """Like an overpayment: it has already happened, and a ledger that refuses
    to record it is useless precisely for the transactions needing
    explanation."""
    headers = auth_header(app, owner)
    enable_withholding(client, headers)
    eid = make_invoice(app, owner, supplier_id=supplier["id"])
    client.post(f"/api/payments/invoices/{eid}",
                json={"amount": "1075.00"}, headers=headers)

    body = client.post(f"/api/tax/invoices/{eid}/withhold",
                       json={"rate": "10"}, headers=headers).get_json()
    assert body["withholding"]["amount"] == "100.00"
    assert body["warnings"]
    assert "over-settled" in body["warnings"][0]


def test_a_deduction_can_be_cleared_before_remittance(
    app, client, owner, supplier
):
    headers = auth_header(app, owner)
    enable_withholding(client, headers)
    eid = make_invoice(app, owner, supplier_id=supplier["id"])
    client.post(f"/api/tax/invoices/{eid}/withhold", json={"rate": "10"},
                headers=headers)

    body = client.delete(f"/api/tax/invoices/{eid}/withhold",
                         headers=headers).get_json()
    assert body["withholding"]["applied"] is False
    assert body["withholding"]["amount"] == "0.00"
    assert body["netPayable"] == "1075.00"


def test_a_remitted_deduction_cannot_be_changed(app, client, owner, supplier):
    """The money has gone to the revenue authority; the correction belongs in
    the next return."""
    headers = auth_header(app, owner)
    enable_withholding(client, headers)
    eid = make_invoice(app, owner, supplier_id=supplier["id"])
    client.post(f"/api/tax/invoices/{eid}/withhold", json={"rate": "10"},
                headers=headers)
    client.post(f"/api/tax/invoices/{eid}/remit",
                json={"reference": "FIRS-2026-11-0001"}, headers=headers)

    for response in (
        client.post(f"/api/tax/invoices/{eid}/withhold", json={"rate": "5"},
                    headers=headers),
        client.delete(f"/api/tax/invoices/{eid}/withhold", headers=headers),
    ):
        assert response.status_code == 400
        assert response.get_json()["code"] == "ALREADY_REMITTED"


def test_recording_a_deduction_needs_payment_authority(
    app, client, owner, supplier
):
    org = make_org(app, owner, plan="pro")
    watcher = make_user(app, email="watcher2@example.com")
    join_org(app, org, watcher, VIEWER)
    eid = make_invoice(app, owner, supplier_id=supplier["id"])
    response = client.post(f"/api/tax/invoices/{eid}/withhold",
                           json={"rate": "10"},
                           headers=org_header(app, watcher, org))
    assert response.status_code in (403, 404)


# ─── Settlement: the point of the whole feature ──────────────────────────────
def test_an_invoice_with_tax_withheld_settles_at_less_than_its_total(
    app, client, owner, supplier
):
    """The test this feature exists for. 1075.00 invoiced, 100.00 withheld:
    paying 975.00 settles it, and before P2.9 the product would have shown it
    as part-paid forever and chased a balance nobody is owed."""
    headers = auth_header(app, owner)
    enable_withholding(client, headers)
    eid = make_invoice(app, owner, supplier_id=supplier["id"])
    client.post(f"/api/tax/invoices/{eid}/withhold", json={"rate": "10"},
                headers=headers)

    body = client.post(f"/api/payments/invoices/{eid}",
                       json={"amount": "975.00"}, headers=headers).get_json()
    assert body["amountPaid"] == "975.00"
    assert body["withheldAmount"] == "100.00"
    assert body["outstanding"] == "0.00"
    assert body["state"] == "paid"


def test_the_outstanding_figure_drops_the_moment_tax_is_withheld(
    app, client, owner, supplier
):
    headers = auth_header(app, owner)
    enable_withholding(client, headers)
    eid = make_invoice(app, owner, supplier_id=supplier["id"])

    before = client.get(f"/api/payments/invoices/{eid}",
                        headers=headers).get_json()
    assert before["outstanding"] == "1075.00"

    client.post(f"/api/tax/invoices/{eid}/withhold", json={"rate": "10"},
                headers=headers)
    after = client.get(f"/api/payments/invoices/{eid}",
                       headers=headers).get_json()
    assert after["outstanding"] == "975.00"


def test_the_payables_summary_excludes_withheld_tax_from_what_is_owed(
    app, client, owner, supplier
):
    """A separate code path from the per-invoice figure — the summary adds up
    in SQL — and the one where this kind of change usually gets half-made."""
    headers = auth_header(app, owner)
    enable_withholding(client, headers)
    eid = make_invoice(app, owner, supplier_id=supplier["id"])
    client.post(f"/api/tax/invoices/{eid}/withhold", json={"rate": "10"},
                headers=headers)

    summary = client.get("/api/payments/summary", headers=headers).get_json()
    owed = {row["currency"]: row["amount"]
            for row in summary["outstandingByCurrency"]}
    assert owed["NGN"] == "975.00"


def test_the_payables_list_shows_the_withheld_amount(
    app, client, owner, supplier
):
    headers = auth_header(app, owner)
    enable_withholding(client, headers)
    eid = make_invoice(app, owner, supplier_id=supplier["id"])
    client.post(f"/api/tax/invoices/{eid}/withhold", json={"rate": "10"},
                headers=headers)

    row = client.get("/api/payments", headers=headers).get_json()["items"][0]
    assert row["withheldAmount"] == "100.00"
    assert row["outstanding"] == "975.00"


def test_an_overdue_invoice_settled_by_withholding_stops_being_overdue(
    app, client, owner, supplier
):
    headers = auth_header(app, owner)
    enable_withholding(client, headers)
    yesterday = (date.today() - timedelta(days=30)).isoformat()
    eid = make_invoice(app, owner, supplier_id=supplier["id"],
                       due_date=yesterday)
    client.post(f"/api/payments/invoices/{eid}", json={"amount": "975.00"},
                headers=headers)
    assert client.get(f"/api/payments/invoices/{eid}",
                      headers=headers).get_json()["state"] == "overdue"

    client.post(f"/api/tax/invoices/{eid}/withhold", json={"rate": "10"},
                headers=headers)
    assert client.get(f"/api/payments/invoices/{eid}",
                      headers=headers).get_json()["state"] == "paid"


def test_clearing_a_deduction_puts_the_balance_back(app, client, owner, supplier):
    headers = auth_header(app, owner)
    enable_withholding(client, headers)
    eid = make_invoice(app, owner, supplier_id=supplier["id"])
    client.post(f"/api/tax/invoices/{eid}/withhold", json={"rate": "10"},
                headers=headers)
    client.post(f"/api/payments/invoices/{eid}", json={"amount": "975.00"},
                headers=headers)
    client.delete(f"/api/tax/invoices/{eid}/withhold", headers=headers)

    body = client.get(f"/api/payments/invoices/{eid}",
                      headers=headers).get_json()
    assert body["outstanding"] == "100.00"
    assert body["state"] == "partially_paid"


# ─── Remittance ──────────────────────────────────────────────────────────────
def test_remitting_requires_a_reference(app, client, owner, supplier):
    """A remittance nobody can trace to a receipt is not evidence of
    anything, and evidence is the whole point of recording it."""
    headers = auth_header(app, owner)
    enable_withholding(client, headers)
    eid = make_invoice(app, owner, supplier_id=supplier["id"])
    client.post(f"/api/tax/invoices/{eid}/withhold", json={"rate": "10"},
                headers=headers)

    response = client.post(f"/api/tax/invoices/{eid}/remit", json={},
                           headers=headers)
    assert response.status_code == 400
    assert response.get_json()["code"] == "REFERENCE_REQUIRED"


def test_remitting_nothing_is_refused(app, client, owner, supplier):
    headers = auth_header(app, owner)
    eid = make_invoice(app, owner, supplier_id=supplier["id"])
    response = client.post(f"/api/tax/invoices/{eid}/remit",
                           json={"reference": "X"}, headers=headers)
    assert response.status_code == 400
    assert response.get_json()["code"] == "NOTHING_WITHHELD"


def test_remitting_does_not_change_what_the_supplier_is_owed(
    app, client, owner, supplier
):
    """Two obligations to two parties. Deducting settles the supplier;
    remitting settles the revenue authority, and conflating them is how a
    company discovers during an audit that it deducted tax it never paid
    over."""
    headers = auth_header(app, owner)
    enable_withholding(client, headers)
    eid = make_invoice(app, owner, supplier_id=supplier["id"])
    client.post(f"/api/tax/invoices/{eid}/withhold", json={"rate": "10"},
                headers=headers)

    before = client.get(f"/api/payments/invoices/{eid}",
                        headers=headers).get_json()
    client.post(f"/api/tax/invoices/{eid}/remit",
                json={"reference": "FIRS-0001"}, headers=headers)
    after = client.get(f"/api/payments/invoices/{eid}",
                       headers=headers).get_json()

    assert before["outstanding"] == after["outstanding"] == "975.00"
    assert after["withholdingRemitted"] is True


def test_the_remittance_list_shows_what_has_not_been_paid_over(
    app, client, owner, supplier
):
    headers = auth_header(app, owner)
    enable_withholding(client, headers)
    first = make_invoice(app, owner, supplier_id=supplier["id"], number="A-1")
    second = make_invoice(app, owner, supplier_id=supplier["id"], number="A-2")
    for eid in (first, second):
        client.post(f"/api/tax/invoices/{eid}/withhold", json={"rate": "10"},
                    headers=headers)
    client.post(f"/api/tax/invoices/{first}/remit",
                json={"reference": "FIRS-0001"}, headers=headers)

    body = client.get("/api/tax/remittances", headers=headers).get_json()
    assert [row["extractionId"] for row in body["items"]] == [second]
    ngn = next(r for r in body["summary"]["byCurrency"] if r["currency"] == "NGN")
    assert ngn["withheld"] == "200.00"
    assert ngn["toRemit"] == "100.00"
    assert ngn["remitted"] == "100.00"


def test_the_remittance_deadline_is_the_configured_day_of_the_next_month(app):
    from datetime import date

    from models import TaxSettings
    from tax import remittance_due

    settings = TaxSettings(remittance_day_of_month=21)
    assert remittance_due(date(2026, 11, 3), settings) == date(2026, 12, 21)
    # December rolls the year over.
    assert remittance_due(date(2026, 12, 30), settings) == date(2027, 1, 21)

    # A day beyond the length of the target month is clamped rather than
    # raising, so a 28th configured against a short February still resolves.
    february = TaxSettings(remittance_day_of_month=28)
    assert remittance_due(date(2027, 1, 15), february) == date(2027, 2, 28)


def test_an_overdue_remittance_is_flagged(app, client, owner, supplier):
    headers = auth_header(app, owner)
    enable_withholding(client, headers)
    eid = make_invoice(app, owner, supplier_id=supplier["id"])
    client.post(f"/api/tax/invoices/{eid}/withhold", json={"rate": "10"},
                headers=headers)

    with app.app_context():
        from extensions import db
        from models import Extraction

        row = Extraction.query.get(eid)
        row.withholding_applied_at = datetime.utcnow() - timedelta(days=120)
        db.session.commit()

    body = client.get("/api/tax/remittances", headers=headers).get_json()
    assert body["items"][0]["overdue"] is True


# ─── VAT ─────────────────────────────────────────────────────────────────────
def test_vat_is_checked_not_recalculated(app, client, owner, supplier):
    """The VAT on a purchase invoice is the supplier's assertion. We report a
    disagreement; we do not overwrite their figure."""
    headers = auth_header(app, owner)
    client.put("/api/tax/settings", json={"expectedVatRate": "7.5"},
               headers=headers)
    eid = make_invoice(app, owner, supplier_id=supplier["id"],
                       subtotal="1000.00", tax="200.00", total="1200.00")

    body = tax_of(client, headers, eid)
    assert body["vatCheck"]["code"] == "vat_rate_differs"
    assert body["vatCheck"]["expectedTax"] == "75.00"
    assert body["vatCheck"]["actualTax"] == "200.00"
    # The document is untouched.
    assert body["tax"] == "200.00"


def test_per_line_rounding_does_not_trip_the_vat_check(
    app, client, owner, supplier
):
    """A supplier computing VAT per line and rounding each one differs from
    the same rate on the total, and flagging that on every invoice teaches
    people to ignore the check that catches a real error."""
    headers = auth_header(app, owner)
    client.put("/api/tax/settings", json={"expectedVatRate": "7.5"},
               headers=headers)
    eid = make_invoice(app, owner, supplier_id=supplier["id"],
                       subtotal="1000.00", tax="75.04", total="1075.04")
    assert tax_of(client, headers, eid)["vatCheck"] is None


def test_no_expected_rate_means_no_vat_findings(app, client, owner, supplier):
    headers = auth_header(app, owner)
    eid = make_invoice(app, owner, supplier_id=supplier["id"],
                       subtotal="1000.00", tax="200.00", total="1200.00")
    assert tax_of(client, headers, eid)["vatCheck"] is None


# ─── Tenancy ─────────────────────────────────────────────────────────────────
def test_rules_do_not_leak_between_organizations(app, client, owner):
    headers = auth_header(app, owner)
    rule_id = add_rule(client, headers).get_json()["rule"]["id"]

    other = make_user(app, email="other@example.com", plan="pro")
    other_headers = auth_header(app, other)
    assert client.get("/api/tax/rules",
                      headers=other_headers).get_json()["rules"] == []
    assert client.patch(f"/api/tax/rules/{rule_id}",
                        json={"name": "Mine now", "rate": "1"},
                        headers=other_headers).status_code == 404


def test_another_organizations_invoice_is_not_found(app, client, owner, supplier):
    eid = make_invoice(app, owner, supplier_id=supplier["id"])
    other = make_user(app, email="other2@example.com", plan="pro")
    response = client.post(f"/api/tax/invoices/{eid}/withhold",
                           json={"rate": "10"},
                           headers=auth_header(app, other))
    assert response.status_code == 404


# ─── Supplier tax treatment ──────────────────────────────────────────────────
def test_a_suppliers_entity_type_can_be_set_and_is_validated(
    app, client, owner, supplier
):
    headers = auth_header(app, owner)
    body = client.patch(f"/api/suppliers/{supplier['id']}",
                        json={"taxEntityType": "individual"},
                        headers=headers).get_json()
    assert body["supplier"]["taxEntityType"] == "individual"

    response = client.patch(f"/api/suppliers/{supplier['id']}",
                            json={"taxEntityType": "partnership"},
                            headers=headers)
    assert response.status_code == 400
    assert "taxEntityType" in response.get_json()["fields"]


def test_exemption_is_a_boolean_that_can_be_turned_back_off(
    app, client, owner, supplier
):
    """`value or None` in the generic field loop would turn False into NULL,
    and the column does not allow it."""
    headers = auth_header(app, owner)
    client.patch(f"/api/suppliers/{supplier['id']}",
                 json={"withholdingExempt": True}, headers=headers)
    body = client.patch(f"/api/suppliers/{supplier['id']}",
                        json={"withholdingExempt": False},
                        headers=headers).get_json()
    assert body["supplier"]["withholdingExempt"] is False


# ─── Pure functions ──────────────────────────────────────────────────────────
def test_payment_state_counts_withheld_tax_without_touching_the_database(app):
    """`payment_state` is a pure function of the row, and withholding must not
    have changed that — a column, not a lookup."""

    from models import Extraction
    from payments import PAID, PARTIALLY_PAID, payment_state

    row = Extraction(
        total=Decimal("1000.00"),
        amount_paid=Decimal("950.00"),
        withholding_amount=Decimal("50.00"),
    )
    assert payment_state(row) == PAID

    row.withholding_amount = Decimal("0")
    assert payment_state(row) == PARTIALLY_PAID
