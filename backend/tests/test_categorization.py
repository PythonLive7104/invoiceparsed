"""Automatic spend categorization (P1.9).

The category is not decoration, which is what most of these tests are really
about. An approval rule can route on it and a withholding rule can match on
it, so a mis-categorized invoice is an invoice sent to the wrong approver or
deducted at the wrong rate. That drives the precedence this file pins down:

  order > manual > rule > nothing

and the rule that `category_source` always says which of those happened, so
nobody has to guess whether a routing decision rested on a keyword.

The other theme is that a rule cannot be written that matches everything. A
rule with no conditions, or a one-character keyword, is refused — a rule that
categorizes every invoice while looking like it categorizes something is worse
than no rule at all.
"""
import pytest

from roles import ACCOUNTANT, VIEWER
from tests.conftest import auth_header, join_org, make_org, make_user, org_header


@pytest.fixture
def owner(app):
    return make_user(app, email="owner@example.com", plan="pro")


def make_supplier(app, owner, name="MTN Nigeria"):
    from extensions import db
    from models import Supplier
    from suppliers import match_key_for

    with app.app_context():
        row = Supplier(
            organization_id=owner["organization_id"], name=name,
            match_key=match_key_for(name), currency="NGN",
        )
        db.session.add(row)
        db.session.commit()
        return row.id


def make_invoice(app, owner, *, number="INV-001", supplier_id=None,
                 vendor="MTN Nigeria", description="Monthly data bundle",
                 total="100000.00"):
    from documents import apply_headline_fields
    from extensions import db
    from invoice_schema import normalize
    from models import Extraction

    document = normalize({
        "vendor": {"name": vendor},
        "invoice_number": number,
        "invoice_date": "2026-11-01",
        "currency": "NGN",
        "line_items": [{"description": description, "quantity": 1,
                        "unit_price": total, "amount": total}],
        "subtotal": total, "tax": 0, "total": total,
        "confidence": {},
    })
    with app.app_context():
        row = Extraction(
            organization_id=owner["organization_id"], user_id=owner["id"],
            doc_type="invoice", file_name=f"{number}.pdf",
            file_type="application/pdf", file_size=100,
            supplier_id=supplier_id, data="{}", status="completed",
        )
        apply_headline_fields(row, document)
        db.session.add(row)
        db.session.commit()
        return row.id


def add_rule(client, headers, **extra):
    body = {"category": "Telecoms", "keyword": "data bundle"}
    body.update(extra)
    return client.post("/api/categories/rules", json=body, headers=headers)


def categorize(app, eid):
    """Run the engine the way the extraction worker does."""
    import categorization
    from documents import load_document
    from extensions import db
    from models import Extraction

    with app.app_context():
        row = Extraction.query.get(eid)
        changed = categorization.apply_to(row, load_document(row))
        db.session.commit()
        return changed, row.category, row.category_source


def state(app, eid):
    from models import Extraction

    with app.app_context():
        row = Extraction.query.get(eid)
        return row.category, row.category_source


# ─── Rules ───────────────────────────────────────────────────────────────────
def test_a_keyword_rule_categorizes_a_matching_invoice(app, client, owner):
    headers = auth_header(app, owner)
    add_rule(client, headers)
    eid = make_invoice(app, owner)

    changed, category, source = categorize(app, eid)
    assert changed is True
    assert category == "Telecoms"
    assert source == "rule"


def test_a_keyword_matches_the_vendor_name_as_well_as_the_lines(
    app, client, owner
):
    headers = auth_header(app, owner)
    add_rule(client, headers, category="Telecoms", keyword="mtn")
    eid = make_invoice(app, owner, description="Service charge")
    assert categorize(app, eid)[1] == "Telecoms"


def test_a_keyword_is_matched_without_regard_to_case(app, client, owner):
    headers = auth_header(app, owner)
    add_rule(client, headers, category="Telecoms", keyword="DATA Bundle")
    eid = make_invoice(app, owner)
    assert categorize(app, eid)[1] == "Telecoms"


def test_a_supplier_rule_categorizes_everything_from_that_supplier(
    app, client, owner
):
    headers = auth_header(app, owner)
    supplier_id = make_supplier(app, owner, "Swift Haulage Ltd")
    add_rule(client, headers, category="Logistics", keyword=None,
             supplierId=supplier_id)
    eid = make_invoice(app, owner, supplier_id=supplier_id,
                       vendor="Swift Haulage Ltd", description="Anything")
    assert categorize(app, eid)[1] == "Logistics"


def test_a_rule_with_a_supplier_does_not_match_another_supplier(
    app, client, owner
):
    headers = auth_header(app, owner)
    supplier_id = make_supplier(app, owner, "Swift Haulage Ltd")
    other = make_supplier(app, owner, "Other Vendor Ltd")
    add_rule(client, headers, category="Logistics", keyword=None,
             supplierId=supplier_id)
    eid = make_invoice(app, owner, supplier_id=other, vendor="Other Vendor Ltd")
    assert categorize(app, eid)[1] is None


def test_both_conditions_must_hold_when_both_are_set(app, client, owner):
    headers = auth_header(app, owner)
    supplier_id = make_supplier(app, owner, "Swift Haulage Ltd")
    add_rule(client, headers, category="Fuel", keyword="diesel",
             supplierId=supplier_id)

    right_supplier_wrong_words = make_invoice(
        app, owner, number="A", supplier_id=supplier_id,
        vendor="Swift Haulage Ltd", description="Office chairs",
    )
    assert categorize(app, right_supplier_wrong_words)[1] is None

    both = make_invoice(
        app, owner, number="B", supplier_id=supplier_id,
        vendor="Swift Haulage Ltd", description="Diesel 500 litres",
    )
    assert categorize(app, both)[1] == "Fuel"


def test_the_highest_priority_rule_wins_and_only_that_one(app, client, owner):
    """Combining matches would produce a category nobody can explain, and this
    one causes approval routing."""
    headers = auth_header(app, owner)
    add_rule(client, headers, category="General", keyword="bundle", priority=0)
    add_rule(client, headers, category="Telecoms", keyword="data bundle",
             priority=10)
    eid = make_invoice(app, owner)
    assert categorize(app, eid)[1] == "Telecoms"


def test_a_deactivated_rule_stops_matching(app, client, owner):
    headers = auth_header(app, owner)
    rule_id = add_rule(client, headers).get_json()["rule"]["id"]
    client.delete(f"/api/categories/rules/{rule_id}", headers=headers)
    eid = make_invoice(app, owner)
    assert categorize(app, eid)[1] is None


def test_a_deactivated_rule_is_kept_not_deleted(app, client, owner):
    """Invoices point at the rule that categorized them and somebody will ask
    why."""
    headers = auth_header(app, owner)
    rule_id = add_rule(client, headers).get_json()["rule"]["id"]
    client.delete(f"/api/categories/rules/{rule_id}", headers=headers)
    rules = client.get("/api/categories", headers=headers).get_json()["rules"]
    assert [r["id"] for r in rules] == [rule_id]
    assert rules[0]["active"] is False


def test_a_rule_records_how_often_it_fires(app, client, owner):
    """A rule that has never matched anything is usually a typo; one matching
    everything is usually too broad."""
    headers = auth_header(app, owner)
    add_rule(client, headers)
    for i in range(3):
        categorize(app, make_invoice(app, owner, number=f"M-{i}"))
    rules = client.get("/api/categories", headers=headers).get_json()["rules"]
    assert rules[0]["matchCount"] == 3


# ─── Rules that cannot be written ────────────────────────────────────────────
def test_a_rule_with_no_conditions_is_refused(app, client, owner):
    """It would categorize every invoice in the organization."""
    headers = auth_header(app, owner)
    response = client.post(
        "/api/categories/rules",
        json={"category": "Everything"},
        headers=headers,
    )
    assert response.status_code == 400
    assert "matches everything" in response.get_json()["fields"]["keyword"]


def test_a_one_character_keyword_is_refused(app, client, owner):
    """A rule that categorizes everything while looking like a rule that
    categorizes something."""
    headers = auth_header(app, owner)
    response = add_rule(client, headers, keyword="a")
    assert response.status_code == 400
    assert "two characters" in response.get_json()["fields"]["keyword"]


def test_a_rule_needs_a_category(app, client, owner):
    headers = auth_header(app, owner)
    response = add_rule(client, headers, category="")
    assert response.status_code == 400
    assert "category" in response.get_json()["fields"]


def test_a_rule_naming_an_unknown_supplier_is_refused(app, client, owner):
    headers = auth_header(app, owner)
    response = add_rule(client, headers, keyword=None, supplierId="nope")
    assert response.status_code == 400
    assert "supplierId" in response.get_json()["fields"]


# ─── Precedence ──────────────────────────────────────────────────────────────
def test_the_purchase_order_outranks_a_keyword_rule(app, client, owner):
    """Procurement decided what kind of spend it was committing to. The
    invoice is only the supplier's account of that commitment, so a keyword
    disagreeing with the order is the keyword being wrong."""
    from extensions import db
    from models import InvoiceMatch, PurchaseOrder

    headers = auth_header(app, owner)
    supplier_id = make_supplier(app, owner)
    add_rule(client, headers, category="Telecoms", keyword="data bundle")
    eid = make_invoice(app, owner, supplier_id=supplier_id)

    with app.app_context():
        po = PurchaseOrder(
            organization_id=owner["organization_id"],
            created_by_user_id=owner["id"], supplier_id=supplier_id,
            po_number="PO-1", currency="NGN", status="approved",
            category="IT Infrastructure",
        )
        db.session.add(po)
        db.session.flush()
        db.session.add(InvoiceMatch(
            organization_id=owner["organization_id"], extraction_id=eid,
            purchase_order_id=po.id, status=InvoiceMatch.CONFIRMED,
        ))
        db.session.commit()

    changed, category, source = categorize(app, eid)
    assert category == "IT Infrastructure"
    assert source == "order"


def test_a_rejected_match_carries_no_category(app, client, owner):
    """Somebody said that is not the order this invoice belongs to."""
    from extensions import db
    from models import InvoiceMatch, PurchaseOrder

    headers = auth_header(app, owner)
    supplier_id = make_supplier(app, owner)
    add_rule(client, headers, category="Telecoms", keyword="data bundle")
    eid = make_invoice(app, owner, supplier_id=supplier_id)

    with app.app_context():
        po = PurchaseOrder(
            organization_id=owner["organization_id"],
            created_by_user_id=owner["id"], supplier_id=supplier_id,
            po_number="PO-1", currency="NGN", status="approved",
            category="IT Infrastructure",
        )
        db.session.add(po)
        db.session.flush()
        db.session.add(InvoiceMatch(
            organization_id=owner["organization_id"], extraction_id=eid,
            purchase_order_id=po.id, status=InvoiceMatch.REJECTED,
        ))
        db.session.commit()

    assert categorize(app, eid)[1] == "Telecoms"


def test_a_manual_category_is_never_overwritten_by_a_rule(app, client, owner):
    headers = auth_header(app, owner)
    add_rule(client, headers)
    eid = make_invoice(app, owner)

    client.put(f"/api/categories/invoices/{eid}",
               json={"category": "Marketing"}, headers=headers)
    changed, category, source = categorize(app, eid)
    assert changed is False
    assert category == "Marketing"
    assert source == "manual"


def test_clearing_a_manual_category_lets_the_rules_try_again(
    app, client, owner
):
    """Otherwise clearing a field would permanently opt the invoice out of
    categorization, which is not what anybody means by clearing a field."""
    headers = auth_header(app, owner)
    add_rule(client, headers)
    eid = make_invoice(app, owner)

    client.put(f"/api/categories/invoices/{eid}",
               json={"category": "Marketing"}, headers=headers)
    client.put(f"/api/categories/invoices/{eid}",
               json={"category": ""}, headers=headers)
    assert state(app, eid) == (None, None)
    assert categorize(app, eid)[1] == "Telecoms"


def test_the_source_always_says_where_the_category_came_from(
    app, client, owner
):
    """So nobody has to guess whether a routing decision rested on a
    keyword."""
    headers = auth_header(app, owner)
    add_rule(client, headers)
    eid = make_invoice(app, owner)
    categorize(app, eid)

    body = client.get(f"/api/categories/invoices/{eid}",
                      headers=headers).get_json()
    assert body["category"] == "Telecoms"
    assert body["source"] == "rule"
    assert "data bundle" in body["suggestion"]["reason"]


def test_an_uncategorized_invoice_explains_itself(app, client, owner):
    """The question somebody actually has is why it has no category."""
    headers = auth_header(app, owner)
    eid = make_invoice(app, owner)
    body = client.get(f"/api/categories/invoices/{eid}",
                      headers=headers).get_json()
    assert body["category"] is None
    assert "No category rule" in body["suggestion"]["reason"]


# ─── Recategorizing ──────────────────────────────────────────────────────────
def test_existing_invoices_can_be_recategorized_once_rules_exist(
    app, client, owner
):
    """Rules get written after the invoices arrive: an organization sets up
    its mappings once it has seen what it actually buys."""
    headers = auth_header(app, owner)
    eids = [make_invoice(app, owner, number=f"R-{i}") for i in range(3)]
    assert all(state(app, eid) == (None, None) for eid in eids)

    add_rule(client, headers)
    body = client.post("/api/categories/recategorize", headers=headers).get_json()
    assert body["changed"] == 3
    assert all(state(app, eid)[0] == "Telecoms" for eid in eids)


def test_recategorizing_leaves_manual_categories_alone(app, client, owner):
    headers = auth_header(app, owner)
    eid = make_invoice(app, owner)
    client.put(f"/api/categories/invoices/{eid}",
               json={"category": "Marketing"}, headers=headers)
    add_rule(client, headers)
    client.post("/api/categories/recategorize", headers=headers)
    assert state(app, eid) == ("Marketing", "manual")


def test_coverage_reports_how_much_spend_has_a_category(app, client, owner):
    """The number that says whether this feature is working at all."""
    headers = auth_header(app, owner)
    add_rule(client, headers)
    categorize(app, make_invoice(app, owner, number="C-1"))
    make_invoice(app, owner, number="C-2", vendor="Unknown Ltd",
                 description="Something else")

    coverage = client.get("/api/categories", headers=headers).get_json()["coverage"]
    assert coverage["total"] == 2
    assert coverage["uncategorized"] == 1
    assert coverage["bySource"]["rule"] == 1
    assert coverage["coveragePercent"] == 50


def test_the_known_categories_include_hand_typed_ones(app, client, owner):
    """A category somebody typed by hand is as real as one a rule produced."""
    headers = auth_header(app, owner)
    add_rule(client, headers, category="Telecoms")
    eid = make_invoice(app, owner)
    client.put(f"/api/categories/invoices/{eid}",
               json={"category": "Staff welfare"}, headers=headers)

    categories = client.get("/api/categories", headers=headers).get_json()["categories"]
    assert "Telecoms" in categories
    assert "Staff welfare" in categories


# ─── Reporting ───────────────────────────────────────────────────────────────
def test_spend_by_category_reads_the_invoices_own_column(app, client, owner):
    """It used to read the purchase order through the match, which would now
    under-report: all the spend a keyword rule categorized without an order
    would fall into "unassigned"."""
    headers = auth_header(app, owner)
    add_rule(client, headers)
    categorize(app, make_invoice(app, owner, number="S-1", total="400000.00"))
    make_invoice(app, owner, number="S-2", vendor="Unknown Ltd",
                 description="Something else", total="100000.00")

    rows = client.get("/api/analytics/spend",
                      headers=headers).get_json()["byDimension"]["category"]
    telecoms = next(r for r in rows if r["value"] == "Telecoms")
    assert telecoms["invoiced"] == "400000.00"
    unassigned = next(r for r in rows if r["value"] == "unassigned")
    assert unassigned["invoiced"] == "100000.00"


# ─── Permissions and tenancy ─────────────────────────────────────────────────
def test_an_accountant_cannot_write_category_rules(app, client, owner):
    """A category drives approval routing, so somebody who processes invoices
    should not be able to change where every future invoice is routed."""
    org = make_org(app, owner, plan="pro")
    clerk = make_user(app, email="clerk@example.com")
    join_org(app, org, clerk, ACCOUNTANT)
    headers = org_header(app, clerk, org)

    assert client.get("/api/categories", headers=headers).status_code == 200
    assert add_rule(client, headers).status_code == 403
    assert client.post("/api/categories/recategorize",
                       headers=headers).status_code == 403


def test_a_viewer_cannot_set_an_invoices_category(app, client, owner):
    org = make_org(app, owner, plan="pro")
    watcher = make_user(app, email="watcher@example.com")
    join_org(app, org, watcher, VIEWER)
    eid = make_invoice(app, owner)
    response = client.put(f"/api/categories/invoices/{eid}",
                          json={"category": "Marketing"},
                          headers=org_header(app, watcher, org))
    assert response.status_code in (403, 404)


def test_the_free_plan_is_refused(app, client):
    free = make_user(app, email="free@example.com", plan="free")
    assert client.get(
        "/api/categories", headers=auth_header(app, free)
    ).status_code == 402


def test_rules_do_not_leak_between_organizations(app, client, owner):
    headers = auth_header(app, owner)
    rule_id = add_rule(client, headers).get_json()["rule"]["id"]

    other = make_user(app, email="other@example.com", plan="pro")
    other_headers = auth_header(app, other)
    assert client.get("/api/categories",
                      headers=other_headers).get_json()["rules"] == []
    assert client.patch(f"/api/categories/rules/{rule_id}",
                        json={"category": "Mine", "keyword": "xx"},
                        headers=other_headers).status_code == 404


def test_another_organizations_rule_never_categorizes_our_invoice(
    app, client, owner
):
    other = make_user(app, email="other2@example.com", plan="pro")
    add_rule(client, auth_header(app, other))
    eid = make_invoice(app, owner)
    assert categorize(app, eid)[1] is None
