"""Per-organization validation rules. (P1.2)

`organization:settings` to change them, because what counts as an invalid
invoice decides what the whole organization has to stop and look at. Readable
by anybody who can read documents: somebody asking "why is this flagged?"
deserves to see the rule that flagged it.

Not behind the payables capability. Validation applies to every extraction on
every plan — making the free plan's definition of a valid invoice
unconfigurable would be gating the thing the product does rather than the
thing it sells.
"""
import logging

from flask import Blueprint, g, jsonify, request

import validation
from auth import api_or_login_required
from extensions import db
from money import to_decimal
from roles import DOCUMENTS_READ, ORG_SETTINGS
from tenancy import current_organization, require_permission

validation_bp = Blueprint("validation", __name__, url_prefix="/api/validation")
logger = logging.getLogger(__name__)

# Labels, so a client does not have to carry its own copy of the field names.
FIELD_LABELS = {
    "invoice_number": "Invoice number",
    "vendor_name": "Supplier name",
    "customer_name": "Customer name",
    "invoice_date": "Invoice date",
    "due_date": "Due date",
    "total": "Total amount",
    "currency": "Currency",
}


def _payload(settings) -> dict:
    body = settings.public(
        defaults=validation.DEFAULT_REQUIRED_FIELDS,
        options=validation.REQUIREABLE_FIELDS,
    )
    body["labels"] = {
        field: FIELD_LABELS.get(field, field)
        for field in validation.REQUIREABLE_FIELDS
    }
    body["defaultConfidenceThreshold"] = validation.LOW_CONFIDENCE
    return body


@validation_bp.get("/settings")
@api_or_login_required
@require_permission(DOCUMENTS_READ)
def get_settings():
    organization = current_organization()
    settings = validation.settings_for(organization.id)
    db.session.commit()
    return jsonify({"settings": _payload(settings)})


@validation_bp.put("/settings")
@api_or_login_required
@require_permission(ORG_SETTINGS)
def update_settings():
    """Change what makes an invoice invalid here.

    `requiredFields: null` restores the defaults; `[]` requires nothing,
    which is a different thing and is kept as such — an organization that
    deliberately requires nothing has made a choice, and replacing it with
    the defaults on the next read would undo that choice silently.
    """
    organization = current_organization()
    settings = validation.settings_for(organization.id)
    body = request.get_json(silent=True) or {}
    errors = {}

    if "requiredFields" in body:
        raw = body.get("requiredFields")
        if raw is None:
            settings.required_fields = None
        elif isinstance(raw, list | tuple | str):
            chosen = validation.parse_required(raw)
            settings.required_fields = ",".join(chosen)
        else:
            errors["requiredFields"] = "Send a list of field names, or null."

    if "lowConfidenceThreshold" in body:
        raw = body.get("lowConfidenceThreshold")
        if raw in (None, "", "null"):
            settings.low_confidence_threshold = None
        else:
            parsed = to_decimal(raw)
            if parsed is None or not (0 < float(parsed) < 1):
                # Zero would mean nothing is ever low-confidence and one would
                # mean everything is; both make the check pointless in a way
                # that looks like it is working.
                errors["lowConfidenceThreshold"] = (
                    "Enter a value between 0 and 1, such as 0.55."
                )
            else:
                settings.low_confidence_threshold = parsed

    if errors:
        db.session.rollback()
        return jsonify({"error": "Check the fields below.", "fields": errors}), 400

    settings.updated_by_user_id = g.user.id
    db.session.commit()
    return jsonify({"settings": _payload(settings)})
