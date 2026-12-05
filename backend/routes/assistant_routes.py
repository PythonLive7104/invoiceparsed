"""The financial assistant API. (P4.5)

Three ways in, in increasing cost:

* `GET  /operations` - what this person may ask, from the catalogue. Free.
* `POST /run`        - run one catalogue operation directly. No model, free,
                       and the reason the assistant is useful with no API key.
* `POST /ask`        - free text. Two model calls, so it is rate limited and
                       counted against a per-organization daily cap.

Gated on the payables capability (the data it answers from lives there) AND on
`ai:query`. Holding `ai:query` lets a person ask; it does not let them see
anything their role could not already see - each operation additionally needs
the permission of the screen that shows the same figures, checked on every
request.

`/log` is the audit trail: who asked what, which operation ran, and whether the
model's wording was accepted. Behind `audit:read`.
"""
import logging

from flask import Blueprint, current_app, g, jsonify, request

import assistant
import assistant_llm
from auth import api_or_login_required
from extensions import limiter
from models import AssistantQuery, User
from plans import PAYABLES, PAYABLES_FEATURE
from roles import AI_ASSISTANT, AUDIT_READ
from tenancy import (
    current_organization,
    has_permission,
    require_capability,
    require_permission,
    scoped,
)

assistant_bp = Blueprint("assistant", __name__, url_prefix="/api/assistant")
logger = logging.getLogger(__name__)

MAX_LOG_PAGE = 100


def _error(exc: assistant.AssistantError):
    return jsonify({"error": exc.message, "code": exc.code}), exc.status


@assistant_bp.get("/operations")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(AI_ASSISTANT)
def operations():
    """What this person can ask, and whether free text is switched on."""
    organization = current_organization()
    offered = assistant.available_operations(has_permission)
    return jsonify({
        "operations": [op.public() for op in offered],
        "suggestions": [
            {"operation": op.name, "label": op.examples[0]}
            for op in offered if op.examples
        ],
        # So the screen can say plainly that free text is off, rather than
        # showing a box that fails.
        "freeText": assistant_llm.available(),
        "askedToday": assistant.todays_questions(organization.id),
        "dailyLimit": current_app.config["ASSISTANT_DAILY_LIMIT"],
    })


@assistant_bp.post("/run")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(AI_ASSISTANT)
def run():
    body = request.get_json(silent=True) or {}
    organization = current_organization()
    try:
        payload = assistant.run_direct(
            organization_id=organization.id,
            user_id=g.user.id,
            operation_name=(body.get("operation") or "").strip(),
            params=body.get("params"),
            can=has_permission,
        )
    except assistant.AssistantError as exc:
        return _error(exc)
    return jsonify(payload)


@assistant_bp.post("/ask")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(AI_ASSISTANT)
@limiter.limit(lambda: current_app.config["RATELIMIT_ASSISTANT"])
def ask():
    organization = current_organization()
    body = request.get_json(silent=True) or {}

    limit = current_app.config["ASSISTANT_DAILY_LIMIT"]
    if assistant.todays_questions(organization.id) >= limit:
        # Counted per organization because one organization with many users is
        # the cost risk a per-IP limit does not see. Direct runs are not
        # counted: they cost nothing, so the suggested questions keep working
        # after the cap is hit.
        return jsonify({
            "error": (
                f"Your organization has reached today's limit of {limit} "
                "typed questions. The suggested questions still work, and the "
                "limit resets tomorrow."
            ),
            "code": "DAILY_LIMIT",
        }), 429

    try:
        payload, status = assistant.ask(
            organization_id=organization.id,
            user_id=g.user.id,
            question=body.get("question"),
            history=body.get("history"),
            can=has_permission,
        )
    except assistant.AssistantError as exc:
        return _error(exc)
    return jsonify(payload), status


@assistant_bp.get("/log")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(AUDIT_READ)
def log():
    """Who asked what. Newest first."""
    page = max(1, request.args.get("page", type=int) or 1)
    size = min(MAX_LOG_PAGE, max(1, request.args.get("perPage", type=int) or 50))

    query = scoped(AssistantQuery)
    outcome = (request.args.get("outcome") or "").strip().lower()
    if outcome:
        query = query.filter(AssistantQuery.outcome == outcome)

    total = query.order_by(None).count()
    rows = (
        query.order_by(AssistantQuery.created_at.desc())
        .offset((page - 1) * size)
        .limit(size)
        .all()
    )
    users = {}
    ids = {r.user_id for r in rows if r.user_id}
    if ids:
        users = {
            u.id: (u.name or u.email)
            for u in User.query.filter(User.id.in_(ids)).all()
        }
    return jsonify({
        "queries": [r.public(user=users.get(r.user_id)) for r in rows],
        "page": page,
        "perPage": size,
        "total": total,
        "pages": max(1, (total + size - 1) // size),
    })
