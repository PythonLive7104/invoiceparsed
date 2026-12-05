"""Spend categories and the rules that assign them. (P1.9)

Writing rules is `organization:settings` — the admin gate — for the same
reason matching tolerances and tax rates are: a category drives approval
routing and withholding, so somebody who can process invoices should not be
able to change where every future invoice gets routed.

Setting one invoice's category by hand is `documents:write`, because that is
editing the document's own fields, which is what that permission is for.

Reading is `suppliers:read`, held by every role above nothing: a category is
not sensitive and a person reviewing an invoice should be able to see what
kind of spend the system thinks it is.
"""
import logging

from flask import Blueprint, g, jsonify, request

import categorization
from auth import api_or_login_required
from extensions import db
from models import CategoryRule, Extraction, Supplier
from plans import PAYABLES, PAYABLES_FEATURE
from roles import DOCUMENTS_WRITE, ORG_SETTINGS, SUPPLIERS_READ
from tenancy import (
    current_organization,
    require_capability,
    require_permission,
    scoped,
)

category_bp = Blueprint("categories", __name__, url_prefix="/api/categories")
logger = logging.getLogger(__name__)


def _validate(body: dict, organization_id: str) -> tuple[dict, dict]:
    fields, errors = {}, {}

    category = (body.get("category") or "").strip()
    if not category:
        errors["category"] = "Give the category a name."
    elif len(category) > 120:
        errors["category"] = "Keep the category under 120 characters."
    fields["category"] = category

    keyword = (body.get("keyword") or "").strip() or None
    if keyword and len(keyword) > 120:
        errors["keyword"] = "Keep the keyword under 120 characters."
    elif keyword and len(keyword) < 2:
        # A one-character keyword matches most documents, which is a rule that
        # categorizes everything while looking like a rule that categorizes
        # something.
        errors["keyword"] = "Use at least two characters."
    fields["keyword"] = keyword

    supplier_id = (body.get("supplierId") or "").strip() or None
    if supplier_id:
        found = Supplier.query.filter_by(
            id=supplier_id, organization_id=organization_id
        ).first()
        if found is None:
            errors["supplierId"] = "That supplier was not found."
    fields["supplier_id"] = supplier_id

    if not keyword and not supplier_id:
        # Refused here rather than in the engine so the message can name the
        # fields. A rule with no conditions would categorize every invoice in
        # the organization.
        errors["keyword"] = (
            "A rule needs a keyword, a supplier, or both — otherwise it "
            "matches everything."
        )

    try:
        fields["priority"] = int(body.get("priority") or 0)
    except (TypeError, ValueError):
        errors["priority"] = "Enter a whole number."

    if "active" in body:
        fields["active"] = bool(body.get("active"))
    return fields, errors


@category_bp.get("")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(SUPPLIERS_READ)
def index():
    """The rules, the categories in use, and how much spend has one."""
    organization = current_organization()
    rows = (
        scoped(CategoryRule)
        .order_by(CategoryRule.active.desc(), CategoryRule.priority.desc(),
                  CategoryRule.created_at.asc())
        .all()
    )
    return jsonify({
        "rules": [row.public() for row in rows],
        "categories": categorization.known_categories(organization.id),
        "coverage": categorization.coverage(organization.id),
    })


@category_bp.post("/rules")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(ORG_SETTINGS)
def create_rule():
    organization = current_organization()
    if scoped(CategoryRule).order_by(None).count() >= categorization.MAX_RULES_PER_ORG:
        return jsonify({
            "error": (
                f"An organization can have "
                f"{categorization.MAX_RULES_PER_ORG} category rules."
            ),
            "code": "TOO_MANY_RULES",
        }), 400

    fields, errors = _validate(request.get_json(silent=True) or {},
                               organization.id)
    if errors:
        return jsonify({"error": "Check the fields below.", "fields": errors}), 400

    rule = CategoryRule(
        organization_id=organization.id,
        created_by_user_id=g.user.id,
        **fields,
    )
    db.session.add(rule)
    db.session.commit()
    return jsonify({"rule": rule.public()}), 201


@category_bp.patch("/rules/<rule_id>")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(ORG_SETTINGS)
def update_rule(rule_id):
    organization = current_organization()
    rule = scoped(CategoryRule).filter(CategoryRule.id == rule_id).first()
    if rule is None:
        return jsonify({"error": "Rule not found."}), 404

    fields, errors = _validate(request.get_json(silent=True) or {},
                               organization.id)
    if errors:
        return jsonify({"error": "Check the fields below.", "fields": errors}), 400
    for key, value in fields.items():
        setattr(rule, key, value)
    db.session.commit()
    return jsonify({"rule": rule.public()})


@category_bp.delete("/rules/<rule_id>")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(ORG_SETTINGS)
def deactivate_rule(rule_id):
    """Deactivated, not deleted: invoices point at the rule that categorized
    them and somebody will ask why."""
    rule = scoped(CategoryRule).filter(CategoryRule.id == rule_id).first()
    if rule is None:
        return jsonify({"error": "Rule not found."}), 404
    rule.active = False
    db.session.commit()
    return jsonify({"rule": rule.public()})


@category_bp.post("/recategorize")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(ORG_SETTINGS)
def recategorize():
    """Re-run the rules over existing invoices.

    Needed because rules get written after the invoices arrive: an
    organization sets up its mappings once it has seen what it actually buys,
    and without this they would only ever apply to future uploads. Categories
    somebody set by hand are left alone.
    """
    organization = current_organization()
    changed = categorization.recategorize(organization.id)
    db.session.commit()
    return jsonify({
        "changed": changed,
        "coverage": categorization.coverage(organization.id),
    })


@category_bp.get("/invoices/<eid>")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(SUPPLIERS_READ)
def invoice_category(eid):
    """This invoice's category, where it came from, and what the rules would
    say if nobody had intervened."""
    from documents import load_document

    record = (
        scoped(Extraction)
        .filter(Extraction.id == eid, Extraction.deleted_at.is_(None))
        .first()
    )
    if record is None:
        return jsonify({"error": "Document not found."}), 404

    verdict = categorization.suggest(record, load_document(record))
    return jsonify({
        "extractionId": record.id,
        "category": record.category,
        "source": record.category_source,
        "suggestion": {
            "category": verdict["category"],
            "source": verdict["source"],
            "reason": verdict["reason"],
            "ruleId": verdict["rule"].id if verdict["rule"] else None,
        },
        "categories": categorization.known_categories(record.organization_id),
    })


@category_bp.put("/invoices/<eid>")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(DOCUMENTS_WRITE)
def set_invoice_category(eid):
    """Set or clear this invoice's category by hand.

    A manual category is never overwritten by a later re-categorization, and
    clearing one resets the source so the rules are allowed another go -
    otherwise clearing a field would permanently opt the invoice out of
    categorization, which is not what anybody means by clearing a field.
    """
    record = (
        scoped(Extraction)
        .filter(Extraction.id == eid, Extraction.deleted_at.is_(None))
        .first()
    )
    if record is None:
        return jsonify({"error": "Document not found."}), 404

    body = request.get_json(silent=True) or {}
    try:
        categorization.set_manually(record, body.get("category"))
    except categorization.CategoryError as exc:
        db.session.rollback()
        return jsonify({"error": exc.message, "code": exc.code}), 400

    db.session.commit()
    return jsonify({
        "extractionId": record.id,
        "category": record.category,
        "source": record.category_source,
    })
