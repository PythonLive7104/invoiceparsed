"""Reporting: where the money went, and what is still owed. (P4.1, P4.3)

Gated on `reports:read`, which every role above viewer holds — including
viewer, deliberately: somebody given read-only access to a finance system is
usually given it in order to read the reports.

Two endpoints rather than one per chart. A dashboard that fires nine requests
to draw one screen is nine chances to show a half-loaded page, and these
aggregates are cheap enough to compute together. `/spend` answers "where did
it go", `/payables` answers "what do we still owe" — which are two different
screens and two different audiences.

Amounts cross the wire as exact decimal strings, like everywhere else: a JSON
number is read back as a double by every JavaScript client, which would undo
the precision the whole money pipeline exists to preserve.
"""
import logging

from flask import Blueprint, jsonify, request

import analytics
from auth import api_or_login_required
from extensions import db
from money import as_json
from payments import refresh_overdue
from plans import PAYABLES, PAYABLES_FEATURE
from roles import REPORTS_READ
from tenancy import current_organization, require_capability, require_permission

analytics_bp = Blueprint("analytics", __name__, url_prefix="/api/analytics")
logger = logging.getLogger(__name__)

MAX_MONTHS = 36
DUE_WINDOWS = (7, 30)


def _money_rows(rows: list[dict], *keys: str) -> list[dict]:
    """Render the named keys of each row as decimal strings."""
    return [
        {key: (as_json(value) if key in keys else value) for key, value in row.items()}
        for row in rows
    ]


@analytics_bp.get("/spend")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(REPORTS_READ)
def spend():
    """Invoiced value by month, supplier and dimension, plus tax.

    Every figure is a SQL aggregate. Nothing here asks a model to add up
    invoices, and nothing loads a row to total it in Python.
    """
    organization = current_organization()
    months = request.args.get("months", type=int) or 12
    months = max(1, min(MAX_MONTHS, months))

    dimensions = {
        name: _money_rows(
            analytics.spend_by_dimension(organization.id, name), "invoiced"
        )
        for name in analytics.DIMENSIONS
    }

    return jsonify({
        "months": months,
        "byMonth": _money_rows(
            analytics.spend_by_month(organization.id, months=months),
            "invoiced", "tax",
        ),
        "bySupplier": _money_rows(
            analytics.spend_by_supplier(organization.id),
            "invoiced", "outstanding",
        ),
        "byDimension": dimensions,
        "tax": _money_rows(
            analytics.tax_summary(organization.id),
            "taxCharged", "withheld", "remitted", "toRemit",
        ),
        # Said in the payload as well as in the docs, because a client that
        # renders this is rendering money and whoever maintains it should know
        # where the numbers come from.
        "computedIn": "sql",
    })


@analytics_bp.get("/payables")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(REPORTS_READ)
def payables():
    """Ageing, what falls due soon, and who is owed what.

    `refresh_overdue` runs first for the same reason it does on the payables
    ledger: overdue is the one state that changes without anybody touching
    anything, and an ageing report computed from stale states is a report of
    what was true last week.
    """
    organization = current_organization()
    if refresh_overdue(organization.id):
        db.session.commit()

    return jsonify({
        "headline": analytics.payables_headline(organization.id),
        "ageing": _money_rows(analytics.ageing(organization.id), "outstanding"),
        "dueWithin": {
            str(days): _money_rows(
                analytics.due_within(organization.id, days), "outstanding"
            )
            for days in DUE_WINDOWS
        },
        "bySupplier": _money_rows(
            analytics.supplier_balances(organization.id),
            "outstanding", "overdue",
        ),
        "buckets": [name for name, _, _ in analytics.AGEING],
        "computedIn": "sql",
    })
