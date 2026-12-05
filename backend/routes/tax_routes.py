"""Tax configuration, withholding at source, and remittance. (P2.9)

Three audiences, three gates:

* **Rules and settings** are `organization:settings` — the admin gate. A tax
  rate is a statement about what the law requires of this business, and
  someone who can record a payment should not be able to change what gets
  deducted from every future one. The same reasoning as matching tolerances.
* **Withholding on an invoice** is `payments:write`. Deducting tax at source
  is a decision about how much to pay a supplier, which is exactly the
  decision that permission exists for.
* **Reading** is `payments:read`, so an approver can see what a payment will
  actually be before authorizing it.

Nothing here is automatic. `GET /api/tax/invoices/<id>` proposes; the POST
records what a person chose. See tax.py for why.
"""
import logging
from datetime import date, datetime

from flask import Blueprint, g, jsonify, request

from auth import api_or_login_required
from extensions import db
from models import Extraction, Supplier, TaxRule, User
from money import as_json, money
from money import rate as parse_rate
from plans import PAYABLES, PAYABLES_FEATURE
from roles import ORG_SETTINGS, PAYMENTS_READ, PAYMENTS_WRITE
from tax import (
    ENTITY_TYPES,
    MAX_RATE,
    MAX_RULES_PER_ORG,
    SUGGESTED_NIGERIAN_VAT_RATE,
    TaxError,
    apply_withholding,
    clear_withholding,
    document_figures,
    outstanding_remittances,
    remit,
    remittance_due,
    settings_for,
    suggest,
    vat_check,
    withholding_summary,
)
from tenancy import (
    current_organization,
    require_capability,
    require_permission,
    scoped,
)

tax_bp = Blueprint("tax", __name__, url_prefix="/api/tax")
logger = logging.getLogger(__name__)


def _user_label(user_id, cache=None):
    if not user_id:
        return None
    if cache is not None and user_id in cache:
        return cache[user_id]
    user = User.query.filter_by(id=user_id).first()
    label = (user.name or user.email) if user else None
    if cache is not None:
        cache[user_id] = label
    return label


def _invoice(eid):
    return (
        scoped(Extraction)
        .filter(
            Extraction.id == eid,
            Extraction.deleted_at.is_(None),
            Extraction.doc_type == "invoice",
        )
        .first()
    )


def _parse_date(value):
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.fromisoformat(value.strip()[:10]).date()
    except ValueError:
        return None


def _error(exc: TaxError, status: int = 400):
    return jsonify({"error": exc.message, "code": exc.code}), status


# ─── Settings ────────────────────────────────────────────────────────────────
@tax_bp.get("/settings")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(PAYMENTS_READ)
def get_settings():
    """Readable by anyone who can see payments: what will be deducted from a
    payment is part of knowing what the payment is."""
    organization = current_organization()
    settings = settings_for(organization.id)
    db.session.commit()
    return jsonify({
        "settings": settings.public(),
        "updatedBy": _user_label(settings.updated_by_user_id),
        "entityTypes": list(ENTITY_TYPES),
        "maxRate": as_json(MAX_RATE),
        # Offered as a starting point, never applied. See TaxSettings.
        "suggestions": {"nigerianVatRate": as_json(SUGGESTED_NIGERIAN_VAT_RATE)},
    })


@tax_bp.put("/settings")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(ORG_SETTINGS)
def update_settings():
    body = request.get_json(silent=True) or {}
    organization = current_organization()
    settings = settings_for(organization.id)
    errors = {}

    if "expectedVatRate" in body:
        raw = body.get("expectedVatRate")
        if raw in (None, "", "null"):
            # Explicitly clearable: an organization that stops expecting one
            # rate should be able to stop being told about every invoice.
            settings.expected_vat_rate = None
        else:
            parsed = parse_rate(raw)
            if parsed is None or parsed < 0 or parsed > 100:
                errors["expectedVatRate"] = "Enter a rate between 0 and 100."
            else:
                settings.expected_vat_rate = parsed

    if "remittanceDayOfMonth" in body:
        try:
            day = int(body.get("remittanceDayOfMonth"))
        except (TypeError, ValueError):
            day = 0
        if not 1 <= day <= 28:
            # Capped at 28 so the deadline exists in February. A regime with a
            # month-end deadline is better expressed as the 28th than as a
            # date that silently moves.
            errors["remittanceDayOfMonth"] = "Enter a day between 1 and 28."
        else:
            settings.remittance_day_of_month = day

    if "taxIdentificationNumber" in body:
        value = (body.get("taxIdentificationNumber") or "").strip() or None
        if value and len(value) > 60:
            errors["taxIdentificationNumber"] = "Keep this under 60 characters."
        else:
            settings.tax_identification_number = value

    for key, column in (
        ("vatRegistered", "vat_registered"),
        ("withholdingEnabled", "withholding_enabled"),
        ("withholdingOnGross", "withholding_on_gross"),
    ):
        if key in body:
            setattr(settings, column, bool(body.get(key)))

    if errors:
        db.session.rollback()
        return jsonify({"error": "Check the fields below.", "fields": errors}), 400

    settings.updated_by_user_id = g.user.id
    db.session.commit()
    return jsonify({"settings": settings.public()})


# ─── Rules ───────────────────────────────────────────────────────────────────
def _validate_rule(body: dict, organization_id: str) -> tuple[dict, dict]:
    fields, errors = {}, {}

    name = (body.get("name") or "").strip()
    if not name:
        errors["name"] = "Give the rule a name."
    elif len(name) > 120:
        errors["name"] = "Keep the name under 120 characters."
    fields["name"] = name

    rate = parse_rate(body.get("rate"))
    if rate is None:
        errors["rate"] = "Enter a rate."
    elif rate <= 0:
        errors["rate"] = "A rate must be more than zero."
    elif rate > MAX_RATE:
        errors["rate"] = (
            f"A rate above {MAX_RATE}% is almost certainly a typo. Enter the "
            "rate as a percentage, so 5 for 5%."
        )
    else:
        fields["rate"] = rate

    supplier_type = (body.get("supplierType") or "").strip().lower() or None
    if supplier_type and supplier_type not in ENTITY_TYPES:
        errors["supplierType"] = "Choose company or individual."
    fields["supplier_type"] = supplier_type

    supplier_id = (body.get("supplierId") or "").strip() or None
    if supplier_id:
        exists = Supplier.query.filter_by(
            id=supplier_id, organization_id=organization_id
        ).first()
        if exists is None:
            errors["supplierId"] = "That supplier was not found."
    fields["supplier_id"] = supplier_id

    category = (body.get("category") or "").strip() or None
    if category and len(category) > 120:
        errors["category"] = "Keep the category under 120 characters."
    fields["category"] = category

    if body.get("minimumAmount") not in (None, ""):
        minimum = money(body.get("minimumAmount"))
        if minimum is None or minimum < 0:
            errors["minimumAmount"] = "Enter an amount, or leave it empty."
        else:
            fields["minimum_amount"] = minimum
    else:
        fields["minimum_amount"] = None

    try:
        fields["priority"] = int(body.get("priority") or 0)
    except (TypeError, ValueError):
        errors["priority"] = "Enter a whole number."

    note = (body.get("note") or "").strip() or None
    if note and len(note) > 300:
        errors["note"] = "Keep the note under 300 characters."
    fields["note"] = note

    if "active" in body:
        fields["active"] = bool(body.get("active"))
    return fields, errors


@tax_bp.get("/rules")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(PAYMENTS_READ)
def list_rules():
    rows = (
        scoped(TaxRule)
        .order_by(TaxRule.active.desc(), TaxRule.priority.desc(),
                  TaxRule.created_at.asc())
        .all()
    )
    cache = {}
    return jsonify({
        "rules": [
            {**row.public(), "createdBy": _user_label(row.created_by_user_id, cache)}
            for row in rows
        ],
        "entityTypes": list(ENTITY_TYPES),
    })


@tax_bp.post("/rules")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(ORG_SETTINGS)
def create_rule():
    organization = current_organization()
    count = scoped(TaxRule).order_by(None).count()
    if count >= MAX_RULES_PER_ORG:
        return jsonify({
            "error": f"An organization can have {MAX_RULES_PER_ORG} tax rules.",
            "code": "TOO_MANY_RULES",
        }), 400

    fields, errors = _validate_rule(request.get_json(silent=True) or {},
                                    organization.id)
    if errors:
        return jsonify({"error": "Check the fields below.", "fields": errors}), 400

    rule = TaxRule(
        organization_id=organization.id,
        created_by_user_id=g.user.id,
        **fields,
    )
    db.session.add(rule)
    db.session.commit()
    return jsonify({"rule": rule.public()}), 201


@tax_bp.patch("/rules/<rule_id>")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(ORG_SETTINGS)
def update_rule(rule_id):
    organization = current_organization()
    rule = scoped(TaxRule).filter(TaxRule.id == rule_id).first()
    if rule is None:
        return jsonify({"error": "Rule not found."}), 404

    fields, errors = _validate_rule(request.get_json(silent=True) or {},
                                    organization.id)
    if errors:
        return jsonify({"error": "Check the fields below.", "fields": errors}), 400
    for key, value in fields.items():
        setattr(rule, key, value)
    db.session.commit()
    return jsonify({"rule": rule.public()})


@tax_bp.delete("/rules/<rule_id>")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(ORG_SETTINGS)
def deactivate_rule(rule_id):
    """Deactivated, not deleted: invoices point at the rule they were
    withheld under, and an audit asks why."""
    rule = scoped(TaxRule).filter(TaxRule.id == rule_id).first()
    if rule is None:
        return jsonify({"error": "Rule not found."}), 404
    rule.active = False
    db.session.commit()
    return jsonify({"rule": rule.public()})


# ─── One invoice ─────────────────────────────────────────────────────────────
def _invoice_tax_payload(record: Extraction) -> dict:
    settings = settings_for(record.organization_id)
    proposal = suggest(record)
    figures = document_figures(record)
    vat = vat_check(record, settings)
    cache = {}

    applied = (record.withholding_amount or 0) > 0
    due = None
    if applied and record.withholding_applied_at is not None:
        due = remittance_due(record.withholding_applied_at.date(), settings).isoformat()

    return {
        "extractionId": record.id,
        "currency": record.currency,
        "total": as_json(record.total),
        "subtotal": as_json(figures.get("subtotal")),
        "tax": as_json(figures.get("tax")),
        "withholdingEnabled": bool(settings.withholding_enabled),
        "withholding": {
            "applied": applied,
            "amount": as_json(record.withholding_amount),
            "rate": as_json(record.withholding_rate),
            "ruleId": record.withholding_rule_id,
            "appliedAt": (
                record.withholding_applied_at.isoformat() + "Z"
                if record.withholding_applied_at else None
            ),
            "appliedBy": _user_label(record.withholding_applied_by_user_id, cache),
            "remitted": record.withholding_remitted_at is not None,
            "remittedAt": (
                record.withholding_remitted_at.isoformat() + "Z"
                if record.withholding_remitted_at else None
            ),
            "remittanceReference": record.withholding_remittance_reference,
            "remittedBy": _user_label(record.withholding_remitted_by_user_id, cache),
            "remittanceDue": due,
        },
        # What the supplier will actually receive. Stated outright because it
        # is the figure somebody is about to type into their bank, and making
        # them subtract two numbers is how the wrong amount gets sent.
        "netPayable": as_json(
            (record.total or 0) - (record.withholding_amount or 0)
        ),
        "suggestion": {
            "applicable": proposal["applicable"],
            "reason": proposal["reason"],
            "rate": as_json(proposal["rate"]),
            "base": as_json(proposal["base"]),
            "amount": as_json(proposal["amount"]),
            "onGross": proposal["onGross"],
            "rule": proposal["rule"].public() if proposal["rule"] else None,
        },
        "vatCheck": {
            "code": vat["code"],
            "message": vat["message"],
            "expectedRate": as_json(vat["expectedRate"]),
            "actualRate": as_json(vat["actualRate"]),
            "expectedTax": as_json(vat["expectedTax"]),
            "actualTax": as_json(vat["actualTax"]),
            "difference": as_json(vat["difference"]),
        } if vat else None,
    }


@tax_bp.get("/invoices/<eid>")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(PAYMENTS_READ)
def invoice_tax(eid):
    record = _invoice(eid)
    if record is None:
        return jsonify({"error": "Invoice not found."}), 404
    payload = _invoice_tax_payload(record)
    db.session.commit()   # settings_for may have created the defaults row
    return jsonify(payload)


@tax_bp.post("/invoices/<eid>/withhold")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(PAYMENTS_WRITE)
def withhold(eid):
    """Record a deduction. Either `rate` or `amount`; `rate` is the usual one.

    Passing neither is refused rather than taken as "use the suggestion",
    because a client that forgot to send the field and a person who meant to
    accept the proposal look identical, and one of them is a wrong deduction.
    """
    record = _invoice(eid)
    if record is None:
        return jsonify({"error": "Invoice not found."}), 404

    body = request.get_json(silent=True) or {}
    rule = None
    rule_id = (body.get("ruleId") or "").strip() or None
    if rule_id:
        rule = scoped(TaxRule).filter(TaxRule.id == rule_id).first()
        if rule is None:
            return jsonify({"error": "That tax rule was not found."}), 404

    try:
        result = apply_withholding(
            record,
            user_id=g.user.id,
            rate=body.get("rate"),
            amount=body.get("amount"),
            rule=rule,
        )
    except TaxError as exc:
        db.session.rollback()
        return _error(exc)

    db.session.commit()
    payload = _invoice_tax_payload(record)
    payload["warnings"] = result["warnings"]
    return jsonify(payload)


@tax_bp.delete("/invoices/<eid>/withhold")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(PAYMENTS_WRITE)
def unwithhold(eid):
    record = _invoice(eid)
    if record is None:
        return jsonify({"error": "Invoice not found."}), 404
    try:
        clear_withholding(record)
    except TaxError as exc:
        db.session.rollback()
        return _error(exc)
    db.session.commit()
    return jsonify(_invoice_tax_payload(record))


@tax_bp.post("/invoices/<eid>/remit")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(PAYMENTS_WRITE)
def remit_withholding(eid):
    record = _invoice(eid)
    if record is None:
        return jsonify({"error": "Invoice not found."}), 404

    body = request.get_json(silent=True) or {}
    remitted_on = _parse_date(body.get("remittedOn")) or date.today()
    try:
        remit(
            record,
            user_id=g.user.id,
            reference=body.get("reference") or "",
            remitted_on=remitted_on,
        )
    except TaxError as exc:
        db.session.rollback()
        return _error(exc)
    db.session.commit()
    return jsonify(_invoice_tax_payload(record))


# ─── Remittance ──────────────────────────────────────────────────────────────
@tax_bp.get("/remittances")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(PAYMENTS_READ)
def remittances():
    """Tax already deducted from suppliers but not yet paid over.

    The one report in this module that matters on a deadline: every row here
    is money the business has kept out of a supplier's payment and now owes
    to the revenue authority.
    """
    organization = current_organization()
    settings = settings_for(organization.id)
    rows = outstanding_remittances(organization.id)
    today = date.today()

    supplier_ids = {row.supplier_id for row in rows if row.supplier_id}
    names = {
        s.id: s.name
        for s in Supplier.query.filter(Supplier.id.in_(supplier_ids)).all()
    } if supplier_ids else {}

    items = []
    for row in rows:
        withheld_on = (
            row.withholding_applied_at.date()
            if row.withholding_applied_at else today
        )
        due = remittance_due(withheld_on, settings)
        items.append({
            "extractionId": row.id,
            "invoiceNumber": row.invoice_number,
            "vendorName": row.vendor_name,
            "supplierName": names.get(row.supplier_id),
            "currency": row.currency,
            "total": as_json(row.total),
            "amount": as_json(row.withholding_amount),
            "rate": as_json(row.withholding_rate),
            "withheldOn": withheld_on.isoformat(),
            "dueOn": due.isoformat(),
            "overdue": due < today,
        })

    summary = withholding_summary(organization.id)
    db.session.commit()
    return jsonify({
        "items": items,
        "summary": {
            "byCurrency": [
                {
                    "currency": bucket["currency"],
                    "withheld": as_json(bucket["withheld"]),
                    "toRemit": as_json(bucket["toRemit"]),
                    "remitted": as_json(bucket["remitted"]),
                    "invoices": bucket["invoices"],
                }
                for bucket in summary["byCurrency"]
            ],
        },
        "remittanceDayOfMonth": int(settings.remittance_day_of_month or 21),
    })
