"""Alerts when a supplier's payment details change. (P2.1b)

Invoice-redirection fraud works like this: someone gets a supplier's details
changed to an account they control, waits for the next payment run, and is
gone. It does not need a breach — an email from a convincing address asking
accounts to "update our bank details" is the whole attack, and it works
because nobody is told the details changed.

Half the defence already exists: `suppliers._fill_blanks` refuses to take bank
details off a scanned document, so a PDF can never rewrite where money goes.
This is the other half — when a *person* changes them, say so, to the people
who would notice if it were wrong.

Four rules.

1. **The record keeps masked values, never the details themselves.** An audit
   table holding every account number a supplier has ever had would be a
   second copy of the most valuable data in the product, in a table nobody
   put a permission on. Last four digits is enough for a human to say "that
   is not the account we have always paid" and useless to anybody else.

2. **A change is recorded even when the notification fails.** Email is the
   least reliable part of this and the record is the part that matters: if
   Resend is down, the change still has to be visible on the supplier's page
   tomorrow. `notified_at` stays NULL, the row is still there, and
   `notify_pending` picks it up the next time anything touches the
   organization - so a provider outage delays the alert rather than losing it.

3. **Alerts are acknowledged, never dismissed.** Somebody says "yes, we knew
   about this" and their name goes on it. A dismiss button with no name
   attached is how a control becomes a habit.

4. **Nobody is told what they already know.** The person who made the change
   is not emailed about it. Self-notification is noise, and noise is what
   makes people filter the alert that matters.

5. **Details a document set are alerted on too, and marked as such.** A
   scanned invoice can never CHANGE payment details - `suppliers._fill_blanks`
   refuses - but it can fill them in the first time, when the supplier record
   has none. That is the case where nobody chose the account money will go to,
   which makes it the alert that matters most, and it is attributed to the
   document rather than to a person because no person decided it.
"""
import logging
from datetime import datetime

from extensions import db
from models import OrganizationMembership, Supplier, SupplierBankChange, User
from roles import SUPPLIER_BANK_READ, role_allows

logger = logging.getLogger(__name__)

# The fields worth alerting on, and how each is masked. `bank_name` and
# `bank_account_name` are shown in full: a bank's name is not a secret, and the
# account NAME changing is the single most telling signal there is - "Acme
# Supplies Ltd" becoming "A Supplies Ltd" is the attack, and masking it would
# hide exactly the thing somebody needs to see.
WATCHED = {
    "bank_name": ("Bank name", "full"),
    "bank_account_name": ("Account name", "full"),
    "bank_account_number": ("Account number", "tail"),
    "bank_iban": ("IBAN", "tail"),
    "bank_swift": ("SWIFT / BIC", "full"),
    "bank_sort_code": ("Sort code", "tail"),
}

TAIL = 4


def mask(value, style: str = "tail") -> str | None:
    """Render a value for the record. None stays None - "it was not set" and
    "it was set to something hidden" are different facts."""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if style == "full":
        return text[:60]
    if len(text) <= TAIL:
        # Too short to mask meaningfully. Masking it to nothing would make the
        # record useless, and a 3-character account number is not a secret
        # worth protecting at the cost of an unreadable audit trail.
        return "•" * len(text)
    return "•••• " + text[-TAIL:]


def snapshot(supplier: Supplier) -> dict:
    """The watched fields as they stand, to compare against afterwards."""
    return {column: getattr(supplier, column, None) for column in WATCHED}


def changes_between(before: dict, after: dict) -> list[dict]:
    """Which watched fields actually changed.

    Compares stripped values, so re-saving a form with a trailing space is not
    a bank-detail change. A control that fires on nothing teaches people to
    ignore it.
    """
    out = []
    for column, (label, style) in WATCHED.items():
        old = (before.get(column) or "").strip() or None
        new = (after.get(column) or "").strip() or None
        if old == new:
            continue
        out.append({
            "field": column,
            "label": label,
            "oldMasked": mask(old, style),
            "newMasked": mask(new, style),
        })
    return out


def record(
    supplier: Supplier,
    before: dict,
    *,
    user_id: str | None,
    source: str = "user",
) -> list[SupplierBankChange]:
    """Write a row per changed field. Added to the session, not committed:
    the caller owns the transaction that also wrote the change itself, and
    recording the alert outside it could leave one without the other."""
    found = changes_between(before, snapshot(supplier))
    rows = []
    for change in found:
        row = SupplierBankChange(
            organization_id=supplier.organization_id,
            supplier_id=supplier.id,
            changed_by_user_id=user_id,
            field=change["field"],
            old_masked=change["oldMasked"],
            new_masked=change["newMasked"],
            source=source,
        )
        db.session.add(row)
        rows.append(row)
    return rows


def recipients(organization_id: str, *, exclude_user_id: str | None = None) -> list[User]:
    """Who hears about it: everyone whose role can see payment details.

    Derived from the permission rather than from a list of role names, so a
    change to who may see bank details changes who is told they moved. The
    person who made the change is left out, per rule 4.
    """
    memberships = OrganizationMembership.query.filter_by(
        organization_id=organization_id
    ).all()
    user_ids = [
        m.user_id
        for m in memberships
        if role_allows(m.role, SUPPLIER_BANK_READ) and m.user_id != exclude_user_id
    ]
    if not user_ids:
        return []
    return User.query.filter(User.id.in_(user_ids)).all()


USER = "user"
DOCUMENT = "document"


def notify(
    supplier: Supplier,
    rows: list[SupplierBankChange],
    *,
    actor: User | None,
    organization_name: str | None = None,
) -> int:
    """Email the people who would notice if this were wrong.

    Returns how many were sent. Failures are logged and swallowed: a change
    that is recorded but not emailed is a smaller problem than a 500 on the
    request that recorded it, which would leave the user retrying and the
    details half-changed. The row keeps `notified_at` NULL and
    `notify_pending` tries again later.
    """
    if not rows:
        return 0

    import emails

    from_document = any(row.source == DOCUMENT for row in rows)
    actor_label = (
        "An uploaded document" if from_document
        else (actor.name or actor.email) if actor
        else "Somebody"
    )
    changes = [
        (WATCHED[row.field][0], row.old_masked, row.new_masked)
        for row in rows
        if row.field in WATCHED
    ]

    sent = 0
    for user in recipients(
        supplier.organization_id,
        exclude_user_id=actor.id if actor and not from_document else None,
    ):
        try:
            if emails.send_bank_details_changed(
                user.email,
                supplier_name=supplier.name,
                actor_label=actor_label,
                changes=changes,
                organization_name=organization_name,
                from_document=from_document,
            ):
                sent += 1
        except Exception:   # pragma: no cover - the network, not our logic
            logger.exception("bank-change alert failed for %s", user.id)
    return sent


def notify_pending(
    organization_id: str, *, organization_name: str | None = None, limit: int = 50
) -> int:
    """Send any alerts that have not gone out yet, and mark them.

    One path for both callers - the supplier route and the extraction worker -
    rather than each composing its own email. Called AFTER the transaction
    that wrote the rows has committed, deliberately: a slow or failing send
    must not be able to undo a change the user already made.

    Grouped by supplier and by who made the change, because those two facts
    are what the message says. Marks `notified_at` only when something was
    actually sent, so a failure is retried rather than silently counted as
    delivered.
    """
    rows = (
        SupplierBankChange.query.filter(
            SupplierBankChange.organization_id == organization_id,
            SupplierBankChange.notified_at.is_(None),
        )
        .order_by(SupplierBankChange.changed_at.asc())
        .limit(limit)
        .all()
    )
    if not rows:
        return 0

    groups: dict[tuple, list] = {}
    for row in rows:
        groups.setdefault((row.supplier_id, row.changed_by_user_id), []).append(row)

    total = 0
    for (supplier_id, user_id), group in groups.items():
        supplier = Supplier.query.filter_by(
            id=supplier_id, organization_id=organization_id
        ).first()
        if supplier is None:
            continue
        actor = User.query.filter_by(id=user_id).first() if user_id else None
        sent = notify(
            supplier, group, actor=actor, organization_name=organization_name
        )
        if sent:
            now = datetime.utcnow()
            for row in group:
                row.notified_at = now
                row.notified_count = sent
            total += sent
    if total:
        db.session.commit()
    return total


def pending(organization_id: str, *, limit: int = 100) -> list[SupplierBankChange]:
    """Changes nobody has acknowledged yet, newest first."""
    return (
        SupplierBankChange.query.filter(
            SupplierBankChange.organization_id == organization_id,
            SupplierBankChange.acknowledged_at.is_(None),
        )
        .order_by(SupplierBankChange.changed_at.desc())
        .limit(limit)
        .all()
    )


def history(supplier_id: str, organization_id: str, *, limit: int = 50) -> list:
    return (
        SupplierBankChange.query.filter(
            SupplierBankChange.supplier_id == supplier_id,
            SupplierBankChange.organization_id == organization_id,
        )
        .order_by(SupplierBankChange.changed_at.desc())
        .limit(limit)
        .all()
    )
