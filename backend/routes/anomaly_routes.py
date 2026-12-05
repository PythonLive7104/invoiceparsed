"""Anomaly detection: what looks wrong, and why. (P4.4)

Gated on `reports:read`, which every role holds — including viewer. That is
deliberate: this screen is a safety net, and the person who happens to notice
that an invoice is three times the size of its predecessors should not need a
permission to say so. Nothing here exposes a figure the reports do not.

Recording a review needs `payments:write`, because a review is a decision that
a flagged payment is fine, and that is the same authority as recording the
payment.

Findings are computed on every request. There is no cached anomaly table and
no background job: an anomaly is a statement about the data as it is now, and
a stale one is worse than none because somebody acts on it.
"""
import logging

from flask import Blueprint, g, jsonify, request

import anomalies
from auth import api_or_login_required
from extensions import db
from models import AnomalyReview, Extraction, Supplier, User
from money import as_json
from plans import PAYABLES, PAYABLES_FEATURE
from roles import PAYMENTS_WRITE, REPORTS_READ
from tenancy import (
    current_organization,
    require_capability,
    require_permission,
    scoped,
)

anomaly_bp = Blueprint("anomalies", __name__, url_prefix="/api/anomalies")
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


def _jsonable(value):
    """Decimals cross the wire as exact strings, like everywhere else."""
    from decimal import Decimal

    if isinstance(value, Decimal):
        return as_json(value)
    return value


def _serialize(finding: dict, *, context: dict) -> dict:
    return {
        **finding,
        "evidence": {k: _jsonable(v) for k, v in finding["evidence"].items()},
        # The thing the finding is about, named, so the screen does not have
        # to fetch each subject separately to render a row.
        "subject": context.get(finding["subjectId"]),
    }


def _context_for(findings: list[dict], organization_id: str) -> dict:
    """Labels for the documents the findings point at.

    One query for all of them rather than one per finding: a page of fifty
    anomalies should not be fifty round trips.
    """
    ids = {
        f["subjectId"] for f in findings if f["subjectType"] == "extraction"
    }
    out: dict[str, dict] = {}
    if ids:
        rows = Extraction.query.filter(
            Extraction.id.in_(ids),
            Extraction.organization_id == organization_id,
        ).all()
        names = {}
        supplier_ids = {r.supplier_id for r in rows if r.supplier_id}
        if supplier_ids:
            names = {
                s.id: s.name
                for s in Supplier.query.filter(
                    Supplier.id.in_(supplier_ids)
                ).all()
            }
        for row in rows:
            out[row.id] = {
                "type": "extraction",
                "id": row.id,
                "invoiceNumber": row.invoice_number,
                "vendorName": names.get(row.supplier_id) or row.vendor_name,
                "currency": row.currency,
                "total": as_json(row.total),
                "invoiceDate": row.invoice_date,
                "href": f"/dashboard/extractions/{row.id}",
            }

    # A bank-detail finding points at its supplier, which the finding's own
    # evidence already names - no extra query needed.
    for finding in findings:
        if finding["subjectType"] != "bank_change":
            continue
        supplier_id = finding["evidence"].get("supplierId")
        out[finding["subjectId"]] = {
            "type": "bank_change",
            "id": finding["subjectId"],
            "href": (
                f"/dashboard/suppliers/{supplier_id}" if supplier_id
                else "/dashboard/suppliers"
            ),
        }
    return out


@anomaly_bp.get("")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(REPORTS_READ)
def list_anomalies():
    """Everything the rules flagged, most serious first.

    `label` narrows to one of the four labels; `includeReviewed=1` brings back
    the ones somebody has explained, which is how you audit the explanations
    rather than just the findings.
    """
    organization = current_organization()
    include_reviewed = request.args.get("includeReviewed") in ("1", "true", "yes")
    findings = anomalies.detect(
        organization.id, include_reviewed=include_reviewed
    )

    label = (request.args.get("label") or "").strip()
    if label:
        findings = [f for f in findings if f["label"] == label]

    code = (request.args.get("code") or "").strip()
    if code:
        findings = [f for f in findings if f["code"] == code]

    context = _context_for(findings, organization.id)

    reviews = {}
    if include_reviewed:
        cache = {}
        reviews = {
            (row.code, row.subject_id): row.public(
                reviewed_by=_user_label(row.reviewed_by_user_id, cache)
            )
            for row in AnomalyReview.query.filter_by(
                organization_id=organization.id
            ).all()
        }

    items = []
    for finding in findings:
        item = _serialize(finding, context=context)
        review = reviews.get((finding["code"], finding["subjectId"]))
        if review is not None:
            item["review"] = review
        items.append(item)

    return jsonify({
        "anomalies": items,
        "summary": anomalies.summarize(findings),
        "labels": list(anomalies.LABELS),
        # Stated in the payload because whoever maintains a client that
        # renders accusations about people's work should know how they were
        # arrived at.
        "method": "deterministic_rules",
    })


@anomaly_bp.get("/invoices/<eid>")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(REPORTS_READ)
def invoice_anomalies(eid):
    """The findings for one invoice, for the panel on its own page."""
    record = (
        scoped(Extraction)
        .filter(Extraction.id == eid, Extraction.deleted_at.is_(None))
        .first()
    )
    if record is None:
        return jsonify({"error": "Document not found."}), 404

    organization = current_organization()
    findings = [
        f for f in anomalies.detect(organization.id)
        if f["subjectId"] == eid
    ]
    context = _context_for(findings, organization.id)
    return jsonify({
        "anomalies": [_serialize(f, context=context) for f in findings],
        "method": "deterministic_rules",
    })


@anomaly_bp.post("/review")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(PAYMENTS_WRITE)
def review_anomaly():
    """Record that a finding has been looked at, and why it is acceptable.

    A note is required rather than optional. A review with no reason carries
    the same information as nobody having looked, and this is the only thing
    the feature stores - it should be worth storing.
    """
    body = request.get_json(silent=True) or {}
    code = (body.get("code") or "").strip()
    subject_id = (body.get("subjectId") or "").strip()
    note = (body.get("note") or "").strip()

    if not code or not subject_id:
        return jsonify({
            "error": "Say which finding is being reviewed.",
            "code": "SUBJECT_REQUIRED",
        }), 400
    if not note:
        return jsonify({
            "error": "Say why this is acceptable.",
            "code": "NOTE_REQUIRED",
        }), 400

    organization = current_organization()
    row = anomalies.review(
        organization.id,
        code=code,
        subject_id=subject_id,
        user_id=g.user.id,
        note=note,
    )
    db.session.commit()
    return jsonify({
        "review": row.public(reviewed_by=_user_label(row.reviewed_by_user_id))
    })


@anomaly_bp.delete("/review")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(PAYMENTS_WRITE)
def unreview_anomaly():
    """Put a finding back on the list.

    Because a review can be wrong, and a control nobody can reopen is one
    people route around.
    """
    body = request.get_json(silent=True) or {}
    code = (body.get("code") or "").strip()
    subject_id = (body.get("subjectId") or "").strip()
    if not code or not subject_id:
        return jsonify({
            "error": "Say which finding is being reopened.",
            "code": "SUBJECT_REQUIRED",
        }), 400

    organization = current_organization()
    changed = anomalies.unreview(
        organization.id, code=code, subject_id=subject_id
    )
    db.session.commit()
    return jsonify({"reopened": changed})
