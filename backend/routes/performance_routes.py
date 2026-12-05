"""Supplier performance. (P4.2)

Its own blueprint rather than more endpoints on `/api/suppliers`, because the
question is different: that blueprint maintains supplier records, this one
reports on them, and the two have different permissions. Reading a scorecard
is `reports:read`; editing a supplier is `suppliers:write`.

The league table comes out of columns and is cheap. One supplier's scorecard
additionally reads their stored documents to work out what they charged per
item over time, which is why that only ever happens for one supplier at a
time and never for the list.
"""
import logging
from decimal import Decimal

from flask import Blueprint, jsonify, request

import supplier_performance
from auth import api_or_login_required
from extensions import db
from money import as_json
from payments import refresh_overdue
from plans import PAYABLES, PAYABLES_FEATURE
from roles import REPORTS_READ
from tenancy import current_organization, require_capability, require_permission

performance_bp = Blueprint(
    "performance", __name__, url_prefix="/api/performance"
)
logger = logging.getLogger(__name__)


def _strings(value):
    """Decimals cross the wire as exact strings, recursively.

    A scorecard is nested - lists of rows inside blocks - and hand-listing the
    monetary keys of each block is how one of them ends up as a float.
    """
    if isinstance(value, Decimal):
        return as_json(value)
    if isinstance(value, dict):
        return {k: _strings(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_strings(v) for v in value]
    return value


@performance_bp.get("/suppliers")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(REPORTS_READ)
def league():
    """Every supplier, biggest spend first."""
    organization = current_organization()
    # Overdue moves with the calendar and invoices that predate the pipeline
    # step have no state yet; the payables ledger refreshes both on read and
    # so must anything that reports on them.
    if refresh_overdue(organization.id):
        db.session.commit()
    limit = request.args.get("limit", type=int) or supplier_performance.LEAGUE_LIMIT
    limit = max(1, min(supplier_performance.LEAGUE_LIMIT, limit))
    return jsonify({
        "suppliers": _strings(
            supplier_performance.league(organization.id, limit=limit)
        ),
        "computedIn": "sql",
    })


@performance_bp.get("/suppliers/<sid>")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(REPORTS_READ)
def scorecard(sid):
    """One supplier: volume, what is owed, cadence, how we have paid them,
    whether their invoices agree with our orders, and what their prices have
    done."""
    organization = current_organization()
    if refresh_overdue(organization.id):
        db.session.commit()
    card = supplier_performance.scorecard(organization.id, sid)
    if card is None:
        return jsonify({"error": "Supplier not found."}), 404
    return jsonify({"scorecard": _strings(card), "computedIn": "sql"})
