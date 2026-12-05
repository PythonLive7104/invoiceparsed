"""Invoice approval (P2.5b).

P2.5 built the approval engine and wired it to purchase orders. The brief's
section 4 is titled "Invoice Approval and Payment Control", so approving the
thing you actually pay is the headline ask, and this is it.

The weight here is on the join between approval and the two modules either
side of it:

* **matching** — an invoice whose figures disagree with its order must not
  reach an approver's queue, because there is already exactly one way to
  accept that disagreement and adding a second would be one too many;
* **payment** — paying an unapproved invoice is warned about, never refused,
  because this product records what already happened at a bank and a ledger
  that refuses to agree with the bank statement is useless for the very
  transactions that most need explaining.

Every fixture runs on the **Pro** plan: payables is a Pro capability.
"""
from datetime import date

import pytest

from roles import ACCOUNTANT, ADMIN, APPROVER, FINANCE_MANAGER, PROCUREMENT
from tests.conftest import auth_header, join_org, make_org, make_user, org_header


# ─── Fixtures ────────────────────────────────────────────────────────────────
@pytest.fixture
def org(app):
    owner = make_user(app, email="owner@example.com", plan="pro")
    shared = make_org(app, owner, name="Acme", plan="pro")
    people = {"owner": owner}
    for key, email, role in (
        ("clerk", "clerk@example.com", ACCOUNTANT),
        ("manager", "manager@example.com", FINANCE_MANAGER),
        ("director", "director@example.com", ADMIN),
        ("approver", "approver@example.com", APPROVER),
        ("buyer", "buyer@example.com", PROCUREMENT),
    ):
        user = make_user(app, email=email, plan="pro")
        join_org(app, shared, user, role)
        people[key] = user
    return {"org": shared, "people": people}


def headers_for(app, org, who):
    user = org["people"][who]
    return {**auth_header(app, user), **org_header(app, user, org["org"])}


@pytest.fixture
def supplier(app, org):
    from extensions import db
    from models import Supplier
    from suppliers import match_key_for

    with app.app_context():
        row = Supplier(
            organization_id=org["org"]["id"], name="Acme Supplies Ltd",
            match_key=match_key_for("Acme Supplies Ltd"), currency="NGN",
        )
        db.session.add(row)
        db.session.commit()
        return {"id": row.id, "name": row.name}


INVOICE_LINE = {"description": "Hydraulic hose", "product_name": "HH-1003",
                "quantity": 10, "unit_price": 100, "discount": None,
                "tax_rate": 0, "amount": 1000}


def make_invoice(app, org, *, total="1000.00", supplier_id=None,
                 number="INV-001", name="inv.pdf", reference=None, lines=None):
    from documents import apply_headline_fields
    from extensions import db
    from invoice_schema import normalize
    from models import Extraction

    document = normalize({
        "vendor": {"name": "Acme Supplies Ltd"},
        "invoice_number": number, "invoice_date": "2026-11-01",
        "currency": "NGN", "purchase_order_reference": reference,
        "line_items": lines if lines is not None else [dict(INVOICE_LINE)],
        "subtotal": total, "tax": 0, "total": total, "confidence": {},
    })
    with app.app_context():
        row = Extraction(
            organization_id=org["org"]["id"],
            user_id=org["people"]["clerk"]["id"],
            doc_type="invoice", file_name=name,
            file_type="application/pdf", file_size=100,
            supplier_id=supplier_id, data="{}", status="completed",
        )
        apply_headline_fields(row, document)
        db.session.add(row)
        db.session.commit()
        return row.id


def make_rule(client, headers, **overrides):
    body = {
        "name": "Invoices need one approval",
        "subjectType": "invoice",
        "steps": [{"level": 1, "approverType": "role",
                   "approverRole": FINANCE_MANAGER}],
    }
    body.update(overrides)
    return client.post("/api/approvals/rules", json=body, headers=headers)


def state(client, headers, eid):
    return client.get(f"/api/approvals/invoices/{eid}", headers=headers).get_json()


def submit(client, headers, eid):
    return client.post(f"/api/approvals/invoices/{eid}/submit", headers=headers)


# ─── Routing ─────────────────────────────────────────────────────────────────
def test_an_invoice_with_no_rule_does_not_need_approval(
    app, client, org, supplier
):
    """Most documents a business processes need nobody's signature. A queue
    that fills with every scanned receipt is a queue people stop reading."""
    clerk = headers_for(app, org, "clerk")
    eid = make_invoice(app, org, supplier_id=supplier["id"])

    body = state(client, clerk, eid)
    assert body["requiresApproval"] is False
    assert body["state"] is None

    refused = submit(client, clerk, eid)
    assert refused.status_code == 409
    assert refused.get_json()["code"] == "NO_RULE"


def test_submitting_builds_the_chain_the_rule_specifies(
    app, client, org, supplier
):
    owner = headers_for(app, org, "owner")
    make_rule(client, owner)
    clerk = headers_for(app, org, "clerk")
    eid = make_invoice(app, org, supplier_id=supplier["id"])

    assert state(client, clerk, eid)["canSubmit"] is True
    response = submit(client, clerk, eid)
    assert response.status_code == 201
    req = response.get_json()["approvalRequest"]
    assert req["subjectType"] == "invoice"
    assert req["subjectId"] == eid
    assert {step["approverRole"] for step in req["steps"]} == {FINANCE_MANAGER}
    assert state(client, clerk, eid)["state"] == "pending"


def test_an_amount_threshold_applies_to_invoices_too(app, client, org, supplier):
    owner = headers_for(app, org, "owner")
    make_rule(client, owner, name="Big invoices", minAmount="5000")
    clerk = headers_for(app, org, "clerk")

    small = make_invoice(app, org, supplier_id=supplier["id"], name="s.pdf")
    assert state(client, clerk, small)["requiresApproval"] is False

    big = make_invoice(app, org, total="9000.00", number="INV-2", name="b.pdf",
                       supplier_id=supplier["id"])
    assert state(client, clerk, big)["requiresApproval"] is True


def test_a_purchase_order_rule_does_not_catch_invoices(
    app, client, org, supplier
):
    """subject_type is not decoration: a rule written for orders must not
    quietly start demanding signatures on invoices."""
    owner = headers_for(app, org, "owner")
    make_rule(client, owner, subjectType="purchase_order", name="Orders only")
    clerk = headers_for(app, org, "clerk")
    eid = make_invoice(app, org, supplier_id=supplier["id"])
    assert state(client, clerk, eid)["requiresApproval"] is False


def test_an_invoice_inherits_its_orders_department(app, client, org, supplier):
    """The department that committed the spend is the one that should
    authorize paying for it. An invoice is only the supplier's account of
    that commitment, and carries no department of its own."""
    owner = headers_for(app, org, "owner")
    buyer = headers_for(app, org, "buyer")
    po = client.post("/api/purchase-orders", json={
        "supplierId": supplier["id"], "department": "Operations",
        "lines": [{"description": "Hydraulic hose", "sku": "HH-1003",
                   "quantity": "10", "unitPrice": "100.00", "taxRate": "0"}],
    }, headers=buyer).get_json()["purchaseOrder"]
    client.post(f"/api/purchase-orders/{po['id']}/submit", headers=buyer)
    client.post(f"/api/purchase-orders/{po['id']}/approve", headers=owner)

    make_rule(client, owner, name="Ops invoices", department="Operations")

    clerk = headers_for(app, org, "clerk")
    eid = make_invoice(app, org, supplier_id=supplier["id"],
                       reference=po["poNumber"])
    client.post(f"/api/matching/invoices/{eid}/link",
                json={"purchaseOrderId": po["id"]}, headers=clerk)

    assert state(client, clerk, eid)["requiresApproval"] is True


# ─── Matching gates approval ─────────────────────────────────────────────────
def _blocked_invoice(app, client, org, supplier):
    """An invoice billing more than its order allows."""
    owner = headers_for(app, org, "owner")
    buyer = headers_for(app, org, "buyer")
    po = client.post("/api/purchase-orders", json={
        "supplierId": supplier["id"],
        "lines": [{"description": "Hydraulic hose", "sku": "HH-1003",
                   "quantity": "10", "unitPrice": "100.00", "taxRate": "0"}],
    }, headers=buyer).get_json()["purchaseOrder"]
    client.post(f"/api/purchase-orders/{po['id']}/submit", headers=buyer)
    client.post(f"/api/purchase-orders/{po['id']}/approve", headers=owner)

    eid = make_invoice(
        app, org, total="1500.00", supplier_id=supplier["id"],
        reference=po["poNumber"],
        lines=[{**INVOICE_LINE, "unit_price": 150, "amount": 1500}],
    )
    clerk = headers_for(app, org, "clerk")
    client.post(f"/api/matching/invoices/{eid}/link",
                json={"purchaseOrderId": po["id"]}, headers=clerk)
    return eid


def test_an_invoice_that_fails_matching_cannot_be_submitted(
    app, client, org, supplier
):
    """Sending it would ask an approver to authorize a payment the system has
    already said must not be made."""
    owner = headers_for(app, org, "owner")
    make_rule(client, owner)
    eid = _blocked_invoice(app, client, org, supplier)
    clerk = headers_for(app, org, "clerk")

    body = state(client, clerk, eid)
    assert body["canSubmit"] is False
    assert body["blockers"]

    refused = submit(client, clerk, eid)
    assert refused.status_code == 409
    assert refused.get_json()["code"] == "BLOCKED_BY_MATCHING"
    assert refused.get_json()["blockers"]


def test_accepting_the_discrepancy_unblocks_submission(
    app, client, org, supplier
):
    """One mechanism for waving a finding through, not two. The matching
    override is itself gated on approvals:act."""
    owner = headers_for(app, org, "owner")
    make_rule(client, owner)
    eid = _blocked_invoice(app, client, org, supplier)
    clerk = headers_for(app, org, "clerk")
    assert submit(client, clerk, eid).status_code == 409

    accepted = client.post(f"/api/matching/invoices/{eid}/override",
                           json={"note": "Price rise agreed by phone."},
                           headers=owner)
    assert accepted.status_code == 200

    assert state(client, clerk, eid)["canSubmit"] is True
    assert submit(client, clerk, eid).status_code == 201


def test_an_invoice_with_no_purchase_order_is_not_blocked_by_matching(
    app, client, org, supplier
):
    """Plenty of legitimate spend has no order. Matching says so at review
    level, and that must not become an approval blocker."""
    owner = headers_for(app, org, "owner")
    make_rule(client, owner)
    clerk = headers_for(app, org, "clerk")
    eid = make_invoice(app, org, supplier_id=supplier["id"])

    assert state(client, clerk, eid)["blockers"] == []
    assert submit(client, clerk, eid).status_code == 201


# ─── Deciding ────────────────────────────────────────────────────────────────
def test_approving_marks_the_invoice_approved(app, client, org, supplier):
    owner = headers_for(app, org, "owner")
    make_rule(client, owner)
    clerk = headers_for(app, org, "clerk")
    eid = make_invoice(app, org, supplier_id=supplier["id"])
    req = submit(client, clerk, eid).get_json()["approvalRequest"]

    done = client.post(f"/api/approvals/requests/{req['id']}/approve",
                       headers=headers_for(app, org, "manager"))
    assert done.status_code == 200
    assert done.get_json()["approvalRequest"]["status"] == "approved"
    assert state(client, clerk, eid)["state"] == "approved"


def test_rejecting_marks_the_invoice_rejected(app, client, org, supplier):
    owner = headers_for(app, org, "owner")
    make_rule(client, owner)
    clerk = headers_for(app, org, "clerk")
    eid = make_invoice(app, org, supplier_id=supplier["id"])
    req = submit(client, clerk, eid).get_json()["approvalRequest"]

    client.post(f"/api/approvals/requests/{req['id']}/reject",
                json={"reason": "Duplicate of INV-0990."},
                headers=headers_for(app, org, "manager"))
    assert state(client, clerk, eid)["state"] == "rejected"


def test_a_two_level_invoice_chain_needs_both(app, client, org, supplier):
    owner = headers_for(app, org, "owner")
    make_rule(client, owner, name="Two levels", steps=[
        {"level": 1, "approverType": "role", "approverRole": FINANCE_MANAGER},
        {"level": 2, "approverType": "role", "approverRole": ADMIN},
    ])
    clerk = headers_for(app, org, "clerk")
    eid = make_invoice(app, org, supplier_id=supplier["id"])
    req = submit(client, clerk, eid).get_json()["approvalRequest"]

    client.post(f"/api/approvals/requests/{req['id']}/approve",
                headers=headers_for(app, org, "manager"))
    assert state(client, clerk, eid)["state"] == "pending"

    client.post(f"/api/approvals/requests/{req['id']}/approve",
                headers=headers_for(app, org, "director"))
    assert state(client, clerk, eid)["state"] == "approved"


def test_you_cannot_approve_an_invoice_you_submitted(app, client, org, supplier):
    owner = headers_for(app, org, "owner")
    make_rule(client, owner)
    manager = headers_for(app, org, "manager")
    eid = make_invoice(app, org, supplier_id=supplier["id"])
    req = submit(client, manager, eid).get_json()["approvalRequest"]

    refused = client.post(f"/api/approvals/requests/{req['id']}/approve",
                          headers=manager)
    assert refused.status_code == 409
    assert refused.get_json()["code"] == "SELF_APPROVAL"


def test_an_invoice_appears_in_the_approvers_queue(app, client, org, supplier):
    owner = headers_for(app, org, "owner")
    make_rule(client, owner)
    clerk = headers_for(app, org, "clerk")
    eid = make_invoice(app, org, supplier_id=supplier["id"], number="INV-777")
    submit(client, clerk, eid)

    mine = client.get("/api/approvals/requests?mine=1",
                      headers=headers_for(app, org, "manager")).get_json()
    assert mine["total"] == 1
    row = mine["requests"][0]
    assert row["subjectType"] == "invoice"
    assert row["subject"]["kind"] == "invoice"
    assert row["subject"]["reference"] == "INV-777"


# ─── Submitting is bookkeeping, deciding is authority ────────────────────────
def test_an_accountant_can_submit_but_not_decide(app, client, org, supplier):
    owner = headers_for(app, org, "owner")
    make_rule(client, owner)
    clerk = headers_for(app, org, "clerk")
    eid = make_invoice(app, org, supplier_id=supplier["id"])

    req = submit(client, clerk, eid)
    assert req.status_code == 201
    refused = client.post(
        f"/api/approvals/requests/{req.get_json()['approvalRequest']['id']}/approve",
        headers=clerk,
    )
    assert refused.status_code == 403


def test_submitting_twice_is_refused(app, client, org, supplier):
    owner = headers_for(app, org, "owner")
    make_rule(client, owner)
    clerk = headers_for(app, org, "clerk")
    eid = make_invoice(app, org, supplier_id=supplier["id"])
    assert submit(client, clerk, eid).status_code == 201

    again = submit(client, clerk, eid)
    assert again.status_code == 409
    assert again.get_json()["code"] == "ALREADY_SUBMITTED"


def test_an_approved_invoice_cannot_be_resubmitted(app, client, org, supplier):
    owner = headers_for(app, org, "owner")
    make_rule(client, owner)
    clerk = headers_for(app, org, "clerk")
    eid = make_invoice(app, org, supplier_id=supplier["id"])
    req = submit(client, clerk, eid).get_json()["approvalRequest"]
    client.post(f"/api/approvals/requests/{req['id']}/approve",
                headers=headers_for(app, org, "manager"))

    again = submit(client, clerk, eid)
    assert again.status_code == 409
    assert again.get_json()["code"] == "ALREADY_APPROVED"


def test_a_rejected_invoice_can_be_corrected_and_resubmitted(
    app, client, org, supplier
):
    """A rejection is "fix this", not "never again"."""
    owner = headers_for(app, org, "owner")
    make_rule(client, owner)
    clerk = headers_for(app, org, "clerk")
    eid = make_invoice(app, org, supplier_id=supplier["id"])
    req = submit(client, clerk, eid).get_json()["approvalRequest"]
    client.post(f"/api/approvals/requests/{req['id']}/reject",
                json={"reason": "Wrong cost centre."},
                headers=headers_for(app, org, "manager"))
    assert state(client, clerk, eid)["state"] == "rejected"

    assert submit(client, clerk, eid).status_code == 201
    assert state(client, clerk, eid)["state"] == "pending"


def test_an_invoice_can_be_withdrawn_from_approval(app, client, org, supplier):
    owner = headers_for(app, org, "owner")
    make_rule(client, owner)
    clerk = headers_for(app, org, "clerk")
    eid = make_invoice(app, org, supplier_id=supplier["id"])
    submit(client, clerk, eid)

    pulled = client.post(f"/api/approvals/invoices/{eid}/withdraw",
                         json={"reason": "Credit note received."},
                         headers=clerk)
    assert pulled.status_code == 200
    assert pulled.get_json()["approvalRequest"]["status"] == "cancelled"
    assert state(client, clerk, eid)["state"] == "cancelled"
    # And it can go round again.
    assert submit(client, clerk, eid).status_code == 201


def test_withdrawing_something_not_submitted_is_refused(
    app, client, org, supplier
):
    clerk = headers_for(app, org, "clerk")
    eid = make_invoice(app, org, supplier_id=supplier["id"])
    response = client.post(f"/api/approvals/invoices/{eid}/withdraw",
                           headers=clerk)
    assert response.status_code == 409
    assert response.get_json()["code"] == "NOT_SUBMITTED"


# ─── Payment control ─────────────────────────────────────────────────────────
def _pay(client, headers, eid, amount="1000.00"):
    return client.post(f"/api/payments/invoices/{eid}",
                       json={"amount": amount,
                             "paidOn": date.today().isoformat()},
                       headers=headers)


def test_paying_an_unapproved_invoice_is_warned_about_not_refused(
    app, client, org, supplier
):
    """Refusing to write down a payment that has left the bank account would
    make the ledger disagree with the statement — worse than an unapproved
    payment that is visible."""
    owner = headers_for(app, org, "owner")
    make_rule(client, owner)
    clerk = headers_for(app, org, "clerk")
    eid = make_invoice(app, org, supplier_id=supplier["id"])

    response = _pay(client, clerk, eid)
    assert response.status_code == 201
    body = response.get_json()
    assert body["amountPaid"] == "1000.00"
    assert "without authorization" in body["warning"]


def test_paying_an_invoice_still_in_approval_says_so(app, client, org, supplier):
    owner = headers_for(app, org, "owner")
    make_rule(client, owner)
    clerk = headers_for(app, org, "clerk")
    eid = make_invoice(app, org, supplier_id=supplier["id"])
    submit(client, clerk, eid)

    body = _pay(client, clerk, eid).get_json()
    assert "awaiting approval" in body["warning"]


def test_paying_a_rejected_invoice_is_flagged_loudly(app, client, org, supplier):
    owner = headers_for(app, org, "owner")
    make_rule(client, owner)
    clerk = headers_for(app, org, "clerk")
    eid = make_invoice(app, org, supplier_id=supplier["id"])
    req = submit(client, clerk, eid).get_json()["approvalRequest"]
    client.post(f"/api/approvals/requests/{req['id']}/reject",
                json={"reason": "Not ours."},
                headers=headers_for(app, org, "manager"))

    body = _pay(client, clerk, eid).get_json()
    assert "REJECTED" in body["warning"]


def test_paying_an_approved_invoice_is_not_warned_about(
    app, client, org, supplier
):
    owner = headers_for(app, org, "owner")
    make_rule(client, owner)
    clerk = headers_for(app, org, "clerk")
    eid = make_invoice(app, org, supplier_id=supplier["id"])
    req = submit(client, clerk, eid).get_json()["approvalRequest"]
    client.post(f"/api/approvals/requests/{req['id']}/approve",
                headers=headers_for(app, org, "manager"))

    body = _pay(client, clerk, eid).get_json()
    assert "warning" not in body


def test_an_invoice_needing_no_approval_is_not_warned_about(
    app, client, org, supplier
):
    """No rule covers it, so there was never anything to authorize. Warning
    here would train people to ignore the warning that matters."""
    clerk = headers_for(app, org, "clerk")
    eid = make_invoice(app, org, supplier_id=supplier["id"])
    body = _pay(client, clerk, eid).get_json()
    assert "warning" not in body


def test_an_overpayment_and_an_unapproved_payment_are_both_reported(
    app, client, org, supplier
):
    owner = headers_for(app, org, "owner")
    make_rule(client, owner)
    clerk = headers_for(app, org, "clerk")
    eid = make_invoice(app, org, supplier_id=supplier["id"])

    body = _pay(client, clerk, eid, amount="1500.00").get_json()
    assert len(body["warnings"]) == 2
    assert any("above the invoice" in w for w in body["warnings"])
    assert any("without authorization" in w for w in body["warnings"])


def test_the_payables_list_shows_the_approval_state(app, client, org, supplier):
    owner = headers_for(app, org, "owner")
    make_rule(client, owner)
    clerk = headers_for(app, org, "clerk")
    eid = make_invoice(app, org, supplier_id=supplier["id"])
    submit(client, clerk, eid)

    rows = client.get("/api/payments", headers=clerk).get_json()["items"]
    row = next(r for r in rows if r["extractionId"] == eid)
    assert row["approvalState"] == "pending"


# ─── Tenancy and the paywall ─────────────────────────────────────────────────
def test_invoice_approval_never_crosses_an_organization(app, client, org,
                                                        supplier):
    owner = headers_for(app, org, "owner")
    make_rule(client, owner)
    clerk = headers_for(app, org, "clerk")
    eid = make_invoice(app, org, supplier_id=supplier["id"])
    submit(client, clerk, eid)

    stranger = make_user(app, email="stranger@example.com", plan="pro")
    headers = auth_header(app, stranger)
    assert client.get(f"/api/approvals/invoices/{eid}",
                      headers=headers).status_code == 404
    assert client.post(f"/api/approvals/invoices/{eid}/submit",
                       headers=headers).status_code == 404


def test_invoice_approval_is_behind_the_payables_paywall(app, client):
    free = make_user(app, email="free@example.com", plan="free")
    response = client.get("/api/approvals/invoices/anything",
                          headers=auth_header(app, free))
    assert response.status_code == 402
    assert response.get_json()["capability"] == "payables"
