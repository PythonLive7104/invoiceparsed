"""Invoices arriving by email. (P2.8)

**The webhook is the only endpoint in the product that accepts work from
outside the authenticated application**, which shapes everything here:

* It is **off unless a signing secret is configured.** An unauthenticated
  route that creates documents should not be switched on because somebody
  forgot to set a variable, so the absence of configuration disables it rather
  than opening it.
* The signature is checked with a **constant-time compare** before the body is
  looked at.
* A refused message returns **200 with a recorded outcome**, not an error.
  Webhook delivery is at-least-once and providers retry on 5xx; retrying a
  message that was correctly refused achieves nothing but a growing queue at
  their end. The `InboundEmail` row carries the verdict.

Everything else is ordinary authenticated API. Settings and the allow-list are
`organization:settings` — an intake address is an ingress into the
organization's books, and who may send to it is not a decision for whoever
happens to process invoices. Reading the log is `documents:read`.
"""
import hashlib
import hmac
import logging

from flask import Blueprint, g, jsonify, request

import email_intake
from auth import api_or_login_required
from config import Config
from extensions import db
from models import (
    EmailSender,
    Extraction,
    InboundEmail,
    User,
)
from money import as_json
from plans import PAYABLES, PAYABLES_FEATURE
from roles import DOCUMENTS_READ, ORG_SETTINGS
from tenancy import (
    current_organization,
    require_capability,
    require_permission,
    scoped,
)

inbound_bp = Blueprint("inbound", __name__, url_prefix="/api/inbound")
logger = logging.getLogger(__name__)

MAX_PAGE_SIZE = 100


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


def _signature_ok(raw: bytes, provided: str) -> bool:
    """Constant-time HMAC check over the raw body.

    Over the RAW bytes, not the parsed JSON: re-serializing a payload to
    verify it compares a signature against something the sender never signed,
    and the difference is a space after a colon.
    """
    secret = (Config.INBOUND_EMAIL_SECRET or "").strip()
    if not secret:
        return False
    expected = hmac.new(
        secret.encode("utf-8"), raw, hashlib.sha256
    ).hexdigest()
    candidate = (provided or "").strip()
    if candidate.startswith("sha256="):
        candidate = candidate[len("sha256="):]
    return hmac.compare_digest(expected, candidate)


def _decode_attachments(items):
    """Turn the provider's base64 attachment payloads into bytes.

    Tolerant of the two shapes providers use - a bare base64 string, or a
    `{data, encoding}` object - and silent about anything else, which
    `usable_attachments` then reports as unreadable rather than crashing on.
    """
    import base64

    out = []
    if not isinstance(items, list):
        return out
    for item in items[:64]:
        if not isinstance(item, dict):
            continue
        content = item.get("content")
        if isinstance(content, dict):
            content = content.get("data")
        if isinstance(content, str):
            try:
                content = base64.b64decode(content, validate=False)
            except Exception:
                content = None
        out.append({**item, "content": content})
    return out


# ─── The webhook ─────────────────────────────────────────────────────────────
@inbound_bp.post("/email")
def receive_email():
    """Accept one inbound message from the mail provider.

    No authentication decorator: there is no user. The signature is the
    authentication, and an unconfigured secret means the endpoint is closed.
    """
    if not (Config.INBOUND_EMAIL_SECRET or "").strip():
        # 404 rather than 503: an endpoint that is not configured is an
        # endpoint that does not exist, and saying "not configured" tells an
        # unauthenticated caller something about the deployment.
        return jsonify({"error": "Not found."}), 404

    raw = request.get_data() or b""
    signature = (
        request.headers.get("X-Signature")
        or request.headers.get("X-Webhook-Signature")
        or request.headers.get("Svix-Signature")
        or ""
    )
    if not _signature_ok(raw, signature):
        logger.warning("inbound email rejected: bad signature")
        return jsonify({"error": "Bad signature."}), 401

    body = request.get_json(silent=True) or {}
    # Providers nest the message under `data` as often as not.
    message = body.get("data") if isinstance(body.get("data"), dict) else body
    message = dict(message)
    message["attachments"] = _decode_attachments(message.get("attachments"))

    try:
        row = email_intake.receive(message)
    except email_intake.IntakeError as exc:
        # A message with no id cannot be made idempotent, so it is refused
        # outright - with a 400, because a retry of the same malformed
        # delivery will fail the same way and the provider should stop.
        logger.warning("inbound email refused: %s", exc.code)
        return jsonify({"error": exc.message, "code": exc.code}), 400
    except Exception:
        # A genuine fault IS worth a 5xx, so the provider retries a message we
        # failed to handle rather than one we declined.
        logger.exception("inbound email handling failed")
        db.session.rollback()
        return jsonify({"error": "Could not handle that message."}), 500

    db.session.commit()
    return jsonify({
        "status": row.status,
        "accepted": int(row.accepted_count or 0),
        "reason": row.reason,
    })


# ─── Settings ────────────────────────────────────────────────────────────────
@inbound_bp.get("/settings")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(DOCUMENTS_READ)
def get_settings():
    organization = current_organization()
    settings = email_intake.settings_for(organization.id)
    db.session.commit()
    return jsonify({
        "settings": settings.public(address=email_intake.address_for(settings)),
        "configured": bool((Config.INBOUND_EMAIL_SECRET or "").strip()),
        "summary": email_intake.summary(organization.id),
        "limits": {
            "maxAttachments": email_intake.MAX_ATTACHMENTS,
            "maxAttachmentBytes": email_intake.MAX_ATTACHMENT_BYTES,
            "types": sorted(set(email_intake.ALLOWED_TYPES.values())),
        },
    })


@inbound_bp.put("/settings")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(ORG_SETTINGS)
def update_settings():
    organization = current_organization()
    settings = email_intake.settings_for(organization.id)
    body = request.get_json(silent=True) or {}

    if "enabled" in body:
        settings.enabled = bool(body.get("enabled"))
    if "trustKnownSuppliers" in body:
        settings.trust_known_suppliers = bool(body.get("trustKnownSuppliers"))
    if "unknownSenderAction" in body:
        action = (body.get("unknownSenderAction") or "").strip().lower()
        if action not in email_intake.UNKNOWN_ACTIONS:
            return jsonify({
                "error": "Choose quarantine or reject.",
                "fields": {"unknownSenderAction": "Unknown option."},
            }), 400
        settings.unknown_sender_action = action

    settings.updated_by_user_id = g.user.id
    db.session.commit()
    return jsonify({
        "settings": settings.public(address=email_intake.address_for(settings))
    })


@inbound_bp.post("/settings/rotate")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(ORG_SETTINGS)
def rotate_address():
    """Issue a new address. The old one stops routing immediately, which is
    the point of rotating it."""
    organization = current_organization()
    settings = email_intake.settings_for(organization.id)
    address = email_intake.rotate(settings)
    settings.updated_by_user_id = g.user.id
    db.session.commit()
    return jsonify({"settings": settings.public(address=address)})


# ─── Senders ─────────────────────────────────────────────────────────────────
@inbound_bp.get("/senders")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(DOCUMENTS_READ)
def list_senders():
    rows = (
        scoped(EmailSender)
        .order_by(EmailSender.kind.asc(), EmailSender.pattern.asc())
        .all()
    )
    cache = {}
    return jsonify({
        "senders": [
            row.public(added_by=_user_label(row.created_by_user_id, cache))
            for row in rows
        ]
    })


@inbound_bp.post("/senders")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(ORG_SETTINGS)
def add_sender():
    organization = current_organization()
    body = request.get_json(silent=True) or {}
    kind = (body.get("kind") or EmailSender.ALLOWED).strip().lower()
    if kind not in (EmailSender.ALLOWED, EmailSender.BLOCKED):
        return jsonify({"error": "Choose allowed or blocked."}), 400

    try:
        row = email_intake.allow_sender(
            organization.id, body.get("pattern") or "",
            user_id=g.user.id, note=body.get("note"),
        )
    except email_intake.IntakeError as exc:
        db.session.rollback()
        return jsonify({"error": exc.message, "code": exc.code}), 400

    # `allow_sender` is the shared path, so flip it afterwards for a block.
    row.kind = kind
    db.session.commit()
    return jsonify({"sender": row.public(added_by=_user_label(g.user.id))}), 201


@inbound_bp.delete("/senders/<sender_id>")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(ORG_SETTINGS)
def remove_sender(sender_id):
    row = scoped(EmailSender).filter(EmailSender.id == sender_id).first()
    if row is None:
        return jsonify({"error": "Sender not found."}), 404
    db.session.delete(row)
    db.session.commit()
    return jsonify({"removed": True})


# ─── The log and the quarantine ──────────────────────────────────────────────
@inbound_bp.get("/messages")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(DOCUMENTS_READ)
def list_messages():
    """Every message that arrived, refused ones included.

    Defaults to quarantined, because that is the work: a log that opens on
    everything processed is a log that hides the three messages nobody has
    looked at.
    """
    page = max(1, request.args.get("page", type=int) or 1)
    size = min(MAX_PAGE_SIZE, max(1, request.args.get("perPage", type=int) or 25))

    query = scoped(InboundEmail)
    status = (request.args.get("status") or "quarantined").strip().lower()
    if status != "all":
        if status not in InboundEmail.STATUSES:
            return jsonify({"error": "Unknown status."}), 400
        query = query.filter(InboundEmail.status == status)

    total = query.order_by(None).count()
    rows = (
        query.order_by(InboundEmail.received_at.desc())
        .offset((page - 1) * size)
        .limit(size)
        .all()
    )
    cache = {}
    return jsonify({
        "messages": [
            row.public(released_by=_user_label(row.released_by_user_id, cache))
            for row in rows
        ],
        "page": page,
        "perPage": size,
        "total": total,
        "pages": max(1, (total + size - 1) // size),
        "statuses": list(InboundEmail.STATUSES),
    })


@inbound_bp.post("/messages/<message_id>/release")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(ORG_SETTINGS)
def release_message(message_id):
    """Accept a quarantined sender after a person has looked at the message.

    Honest about what this does and does not do: attachments are never stored,
    so this cannot resurrect the documents from a held message. It records the
    decision and allows the sender, so the next message lands - and the
    response says exactly that rather than implying the invoices appeared.
    """
    row = scoped(InboundEmail).filter(InboundEmail.id == message_id).first()
    if row is None:
        return jsonify({"error": "Message not found."}), 404
    try:
        email_intake.release(row, user_id=g.user.id)
    except email_intake.IntakeError as exc:
        db.session.rollback()
        return jsonify({"error": exc.message, "code": exc.code}), 400
    db.session.commit()
    return jsonify({
        "message": row.public(released_by=_user_label(row.released_by_user_id)),
        "note": (
            "The sender is now allowed, so their next message will be "
            "processed. This message's attachments were not kept, so ask the "
            "supplier to resend it."
        ),
    })


@inbound_bp.get("/messages/<message_id>")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(DOCUMENTS_READ)
def get_message(message_id):
    row = scoped(InboundEmail).filter(InboundEmail.id == message_id).first()
    if row is None:
        return jsonify({"error": "Message not found."}), 404

    # The documents this message produced, by id. Recorded when the
    # message was accepted rather than reconstructed from filenames and a
    # timestamp window - that version looked cheap and was wrong, because
    # the extractions are created microseconds BEFORE the row that
    # describes them, so a `created_at >= received_at` filter excluded
    # every single one of them.
    ids = [i for i in (row.extraction_ids or "").split("\n") if i]
    extractions = []
    if ids:
        found = scoped(Extraction).filter(Extraction.id.in_(ids)).all()
        by_id = {e.id: e for e in found}
        extractions = [
            {
                "id": e.id,
                "fileName": e.file_name,
                "status": e.status,
                "total": as_json(e.total),
                "currency": e.currency,
            }
            for e in (by_id[i] for i in ids if i in by_id)
        ]

    return jsonify({
        "message": row.public(
            released_by=_user_label(row.released_by_user_id),
            extractions=extractions,
        )
    })
