"""Exporting to accounting software. (P5.1)

Permissions are split by what each action can do to somebody's books:

* **Producing a file** is `documents:export` - accountants and above. It
  changes nothing outside this product.
* **Choosing which accounts spend is booked against** is
  `organization:settings`, like the other organization-wide configuration. It
  decides where every future bill lands.
* **Voiding a batch** is `documents:delete`, finance-manager level. It is the
  one action here that can cause a double posting: it hands the batch's
  invoices back to be exported again, and if the first file WAS imported the
  second import creates duplicates. That is deletion-grade authority.

Everything is behind the payables capability, like the data it exports.
"""
import logging

from flask import Blueprint, Response, g, jsonify, request

import accounting_export as engine
import categorization
from auth import api_or_login_required
from extensions import db
from models import (
    AccountingAccount,
    AccountingExport,
    AccountingExportItem,
    User,
)
from plans import PAYABLES, PAYABLES_FEATURE
from roles import DOCUMENTS_DELETE, DOCUMENTS_EXPORT, ORG_SETTINGS
from tenancy import (
    current_organization,
    require_capability,
    require_permission,
    scoped,
)

accounting_bp = Blueprint("accounting", __name__, url_prefix="/api/accounting")
logger = logging.getLogger(__name__)

MAX_PAGE = 100
MAX_REPORT_BYTES = 2 * 1024 * 1024
MAX_ACCOUNTS = 300
MAX_ITEMS_SHOWN = 500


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


def _error(exc: engine.AccountingError):
    return jsonify({"error": exc.message, "code": exc.code}), exc.status


def _present(export, cache):
    return export.public(
        created_by=_user_label(export.created_by_user_id, cache),
        confirmed_by=_user_label(export.confirmed_by_user_id, cache),
        voided_by=_user_label(export.voided_by_user_id, cache),
    )


def _get_export(export_id):
    return scoped(AccountingExport).filter(AccountingExport.id == export_id).first()


# ─── Settings ────────────────────────────────────────────────────────────────
@accounting_bp.get("/settings")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(DOCUMENTS_EXPORT)
def get_settings():
    organization = current_organization()
    settings = engine.settings_for(organization.id)
    accounts = (
        AccountingAccount.query.filter_by(organization_id=organization.id)
        .order_by(AccountingAccount.category_key.asc())
        .all()
    )
    db.session.commit()
    return jsonify({
        "settings": settings.public(),
        "accounts": [a.public() for a in accounts],
        "categories": categorization.known_categories(organization.id),
        "formats": [layout.public() for layout in engine.LAYOUTS.values()],
        "counts": engine.live_status(organization.id),
        "setup": engine.setup_problems(settings),
    })


@accounting_bp.put("/settings")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(ORG_SETTINGS)
def update_settings():
    organization = current_organization()
    settings = engine.settings_for(organization.id)
    body = request.get_json(silent=True) or {}
    errors = {}

    for key, column, limit in (
        ("defaultAccount", "default_account", 120),
        ("vatCode", "vat_code", 60),
        ("zeroCode", "zero_code", 60),
    ):
        if key not in body:
            continue
        value = " ".join(str(body.get(key) or "").split())
        if len(value) > limit:
            errors[key] = f"Keep this under {limit} characters."
        elif key != "defaultAccount" and not value:
            errors[key] = "A tax code name is needed."
        else:
            # An empty default account clears it, which turns exporting bills
            # off again - deliberately possible, since "I got that wrong" is a
            # normal thing to want to undo.
            setattr(settings, column, value or None)

    if "accounts" in body:
        raw = body.get("accounts")
        if not isinstance(raw, list) or len(raw) > MAX_ACCOUNTS:
            errors["accounts"] = f"Send a list of at most {MAX_ACCOUNTS} mappings."
        else:
            cleaned, seen = [], set()
            for entry in raw:
                if not isinstance(entry, dict):
                    continue
                category = " ".join(str(entry.get("category") or "").split())
                account = " ".join(str(entry.get("account") or "").split())
                key = engine.category_key(category)
                if not category or not account:
                    continue
                if len(category) > 120 or len(account) > 120:
                    errors["accounts"] = "Keep each name under 120 characters."
                    break
                if key in seen:
                    errors["accounts"] = f"“{category}” is listed twice."
                    break
                seen.add(key)
                cleaned.append((category, key, account))
            if "accounts" not in errors:
                # Replaced as a set: the screen edits the whole table, and
                # patching rows one at a time is how two browser tabs leave a
                # mapping neither of them shows.
                AccountingAccount.query.filter_by(
                    organization_id=organization.id
                ).delete()
                for category, key, account in cleaned:
                    db.session.add(AccountingAccount(
                        organization_id=organization.id, category=category,
                        category_key=key, account=account,
                    ))

    if errors:
        db.session.rollback()
        return jsonify({"error": "Check the fields below.", "fields": errors}), 400

    settings.updated_by_user_id = g.user.id
    db.session.commit()
    return get_settings()


# ─── Preview and export ──────────────────────────────────────────────────────
@accounting_bp.get("/preview")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(DOCUMENTS_EXPORT)
def preview():
    organization = current_organization()
    kind = (request.args.get("kind") or engine.BILLS).strip().lower()
    try:
        payload = engine.preview(organization.id, kind)
    except engine.AccountingError as exc:
        return _error(exc)
    db.session.commit()    # settings_for may have created the defaults row
    return jsonify(payload)


@accounting_bp.post("/exports")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(DOCUMENTS_EXPORT)
def create_export():
    organization = current_organization()
    body = request.get_json(silent=True) or {}
    ids = body.get("ids")
    if ids is not None and not isinstance(ids, list):
        return jsonify({"error": "ids must be a list.", "code": "INVALID_IDS"}), 400

    try:
        result = engine.create_export(
            organization.id, g.user.id,
            kind=(body.get("kind") or engine.BILLS).strip().lower(),
            fmt=(body.get("format") or "generic").strip().lower(),
            ids=ids,
        )
        db.session.commit()
    except engine.AccountingError as exc:
        db.session.rollback()
        return _error(exc)

    return jsonify({
        "export": _present(result["export"], {}),
        "skipped": result["skipped"],
        "moreAfterLimit": result["moreAfterLimit"],
    }), 201


# ─── Batches ─────────────────────────────────────────────────────────────────
@accounting_bp.get("/exports")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(DOCUMENTS_EXPORT)
def list_exports():
    page = max(1, request.args.get("page", type=int) or 1)
    size = min(MAX_PAGE, max(1, request.args.get("perPage", type=int) or 25))

    query = scoped(AccountingExport)
    status = (request.args.get("status") or "").strip().lower()
    if status in AccountingExport.STATUSES:
        query = query.filter(AccountingExport.status == status)

    total = query.order_by(None).count()
    rows = (
        query.order_by(AccountingExport.created_at.desc())
        .offset((page - 1) * size)
        .limit(size)
        .all()
    )
    cache = {}
    return jsonify({
        "exports": [_present(row, cache) for row in rows],
        "page": page, "perPage": size, "total": total,
        "pages": max(1, (total + size - 1) // size),
    })


@accounting_bp.get("/exports/<export_id>")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(DOCUMENTS_EXPORT)
def get_export(export_id):
    export = _get_export(export_id)
    if export is None:
        return jsonify({"error": "Export not found."}), 404
    items = (
        AccountingExportItem.query.filter_by(export_id=export.id)
        .order_by(AccountingExportItem.ref.asc())
        .limit(MAX_ITEMS_SHOWN)
        .all()
    )
    return jsonify({
        "export": _present(export, {}),
        "items": [item.public() for item in items],
        "itemsShown": len(items),
    })


@accounting_bp.get("/exports/<export_id>/download")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(DOCUMENTS_EXPORT)
def download(export_id):
    """The file as it was exported, byte for byte - not regenerated.

    Regenerating would produce whatever the data says now, which may differ
    from what was imported, and then "the file we sent" would stop being a
    thing anybody could point at.
    """
    export = _get_export(export_id)
    if export is None:
        return jsonify({"error": "Export not found."}), 404
    return Response(
        engine.encoded(export),
        mimetype="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{export.filename}"',
            "X-Content-SHA256": export.file_sha256,
            # A file full of supplier names should not be cached by a proxy.
            "Cache-Control": "no-store",
        },
    )


@accounting_bp.post("/exports/<export_id>/confirm")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(DOCUMENTS_EXPORT)
def confirm(export_id):
    """Say "I imported this". An attestation by a person, not something the
    system can see - which is why reconciliation exists as well."""
    export = _get_export(export_id)
    if export is None:
        return jsonify({"error": "Export not found."}), 404
    try:
        engine.confirm(export, g.user.id)
    except engine.AccountingError as exc:
        db.session.rollback()
        return _error(exc)
    db.session.commit()
    return jsonify({"export": _present(export, {})})


@accounting_bp.post("/exports/<export_id>/void")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(DOCUMENTS_DELETE)
def void(export_id):
    export = _get_export(export_id)
    if export is None:
        return jsonify({"error": "Export not found."}), 404
    body = request.get_json(silent=True) or {}
    try:
        released = engine.void(export, g.user.id, body.get("reason") or "")
    except engine.AccountingError as exc:
        db.session.rollback()
        return _error(exc)
    db.session.commit()
    return jsonify({"export": _present(export, {}), "released": released})


@accounting_bp.post("/exports/<export_id>/reconcile")
@api_or_login_required
@require_capability(PAYABLES, PAYABLES_FEATURE)
@require_permission(DOCUMENTS_EXPORT)
def reconcile(export_id):
    """Compare a report from the accounting system with what was exported.

    Accepts the report as JSON text (`{"csv": "..."}`) or as an uploaded file.
    Size-capped: it is parsed in memory, and a report of a quarter's bills is
    kilobytes, not megabytes.
    """
    export = _get_export(export_id)
    if export is None:
        return jsonify({"error": "Export not found."}), 404

    text = None
    if request.files.get("file"):
        raw = request.files["file"].read(MAX_REPORT_BYTES + 1)
        if len(raw) > MAX_REPORT_BYTES:
            return jsonify({"error": "That report is too large.", "code": "TOO_LARGE"}), 413
        text = raw.decode("utf-8-sig", errors="replace")
    else:
        body = request.get_json(silent=True) or {}
        value = body.get("csv")
        if isinstance(value, str):
            if len(value.encode("utf-8")) > MAX_REPORT_BYTES:
                return jsonify({"error": "That report is too large.", "code": "TOO_LARGE"}), 413
            text = value.lstrip("﻿")

    if not text or not text.strip():
        return jsonify({
            "error": "Attach the report your accounting software gave you.",
            "code": "REPORT_REQUIRED",
        }), 400

    try:
        summary = engine.reconcile(export, text)
    except engine.AccountingError as exc:
        db.session.rollback()
        return _error(exc)
    db.session.commit()
    return jsonify({"export": _present(export, {}), "summary": summary})
