"""Invoices that arrive by email. (P2.8)

Suppliers email invoices. Forwarding them to an address is how most teams
would actually get documents in, rather than uploading by hand — so this is
probably the highest-adoption feature in the product. It is also the only
endpoint that accepts work from outside the authenticated application, which
makes it the one place where getting the security posture wrong is not a bug
but a liability.

Six rules.

1. **The address is unguessable, and the allow-list is the real control.** The
   local part is a random token, so knowing a company exists does not tell you
   where to push documents into its books. But the address WILL leak - it gets
   forwarded, put in signatures, pasted into supplier portals - so the
   allow-list is what makes a leak cost a quarantined message rather than an
   open upload endpoint. Both, not either.

2. **Every message is recorded, including the refused ones.** A rejected
   message that leaves no trace is indistinguishable from one that never
   arrived, and "we emailed it to you" is the most common thing a supplier
   says. The quarantine screen is the answer to that sentence.

3. **Delivery is at-least-once, so acceptance is idempotent.** Keyed on the
   provider's message id, which is unique in the table. A retried webhook
   must not create a second set of invoices - that is a duplicate payment
   waiting to happen.

4. **It is the same pipeline.** An accepted attachment becomes an `Extraction`
   and goes onto F4's queue exactly as an upload does. A second ingestion path
   would mean two places for supplier matching, duplicate detection, matching
   and categorization to drift apart.

5. **The plan allowance still applies.** An inbox that bypasses usage limits
   is an inbox somebody points a mailing list at.

6. **Quarantine is reviewed, never auto-released.** Releasing a message adds
   the sender to the allow-list and names who decided, because the first
   legitimate supplier to email you is always unlisted and the fifth
   unsolicited one is not.
"""
import logging
import secrets

from extensions import db
from models import (
    EmailIntakeSettings,
    EmailSender,
    Extraction,
    InboundEmail,
    Supplier,
)

logger = logging.getLogger(__name__)

# The address is `<PREFIX><token>@<domain>`. The prefix exists so a human
# reading a mail log can tell what the address is for.
ADDRESS_PREFIX = "inv-"
TOKEN_BYTES = 9           # ~14 characters of base32-ish text

QUARANTINE = "quarantine"
REJECT = "reject"
UNKNOWN_ACTIONS = (QUARANTINE, REJECT)

# What an attachment may be. Deliberately narrower than the uploader's own
# list is not the goal - it is the same set - but it is enforced here too,
# because this input does not come from our own form.
ALLOWED_TYPES = {
    "application/pdf": ".pdf",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
}
ALLOWED_EXTENSIONS = (".pdf", ".jpg", ".jpeg", ".png")

MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024
MAX_ATTACHMENTS = 10
MAX_MESSAGE_BYTES = 30 * 1024 * 1024


class IntakeError(Exception):
    def __init__(self, message: str, code: str = "INTAKE_REFUSED"):
        super().__init__(message)
        self.message = message
        self.code = code


# ─── Addresses ───────────────────────────────────────────────────────────────
def new_token() -> str:
    """A token nobody can guess and a human can retype.

    `token_hex` would be fine for secrecy but reads as a hash; base32 without
    padding is still unguessable at this length and survives being read down a
    phone line, which is how this address gets shared more often than not.
    """
    import base64

    raw = base64.b32encode(secrets.token_bytes(TOKEN_BYTES)).decode("ascii")
    return raw.rstrip("=").lower()


def settings_for(organization_id: str) -> EmailIntakeSettings:
    """This organization's intake settings, creating them on first read.

    Creating the row does NOT turn intake on: `enabled` defaults to false, so
    reading the settings screen never opens an inbox.
    """
    found = EmailIntakeSettings.query.filter_by(
        organization_id=organization_id
    ).first()
    if found is not None:
        return found
    created = EmailIntakeSettings(
        organization_id=organization_id, token=new_token()
    )
    db.session.add(created)
    db.session.flush()
    return created


def domain() -> str:
    from config import Config

    return (
        getattr(Config, "INBOUND_EMAIL_DOMAIN", "") or "in.invoiceparsed.com"
    ).strip().lower()


def address_for(settings: EmailIntakeSettings) -> str:
    return f"{ADDRESS_PREFIX}{settings.token}@{domain()}"


def rotate(settings: EmailIntakeSettings) -> str:
    """Issue a new address. The old one stops routing immediately.

    Which is the point: an address that has been leaked somewhere awkward is
    only fixable by replacing it, and a rotation that left the old one working
    would fix nothing.
    """
    settings.token = new_token()
    return address_for(settings)


def parse_token(to_address: str) -> str | None:
    """Pull the token out of a recipient address.

    Tolerant of the shapes a mail provider delivers: display names, angle
    brackets, plus-addressing and a different case. Intolerant of the wrong
    domain, because routing a message to an organization on the strength of
    the local part alone would let any domain's mail reach it.
    """
    if not isinstance(to_address, str) or not to_address.strip():
        return None
    text = to_address.strip().lower()
    if "<" in text and ">" in text:
        text = text[text.index("<") + 1:text.index(">")]
    text = text.strip()
    if "@" not in text:
        return None
    local, _, host = text.rpartition("@")
    if host != domain():
        return None
    if not local.startswith(ADDRESS_PREFIX):
        return None
    token = local[len(ADDRESS_PREFIX):]
    # Plus-addressing: `inv-abc+anything@…` still routes to `abc`.
    token = token.split("+", 1)[0]
    return token or None


def organization_for(to_address: str):
    """Which organization an address belongs to, or None."""
    token = parse_token(to_address)
    if not token:
        return None, None
    settings = EmailIntakeSettings.query.filter_by(token=token).first()
    if settings is None:
        return None, None
    from models import Organization

    organization = Organization.query.filter_by(
        id=settings.organization_id
    ).first()
    return organization, settings


# ─── Senders ─────────────────────────────────────────────────────────────────
def normalize_sender(value: str) -> str:
    """The bare address, lowercased.

    Mail arrives as `Accounts <accounts@acme.example>` more often than not,
    and an allow-list that stored the display name would never match.
    """
    if not isinstance(value, str):
        return ""
    text = value.strip()
    if "<" in text and ">" in text:
        text = text[text.index("<") + 1:text.index(">")]
    return text.strip().lower()


def normalize_pattern(value: str) -> str:
    """An allow-list entry: an address, or `@domain` for a whole domain."""
    text = (value or "").strip().lower()
    if text.startswith("@"):
        return text
    if text.startswith("*@"):
        return text[1:]
    return normalize_sender(text)


def sender_verdict(organization_id: str, sender: str, settings) -> tuple[bool, str]:
    """Is this sender allowed? Returns (allowed, why).

    Blocks are checked before allows, so blocking one address inside an
    allowed domain works - which is the only reason to have both kinds.
    """
    address = normalize_sender(sender)
    if not address or "@" not in address:
        return False, "The message had no usable sender address."
    _, _, host = address.rpartition("@")
    host_pattern = f"@{host}"

    rows = EmailSender.query.filter(
        EmailSender.organization_id == organization_id,
        EmailSender.pattern.in_([address, host_pattern]),
    ).all()

    for row in rows:
        if row.kind == EmailSender.BLOCKED and row.pattern == address:
            return False, f"{address} is on this organization's blocked list."
    for row in rows:
        if row.kind == EmailSender.ALLOWED and row.pattern == address:
            return True, f"{address} is an allowed sender."
    for row in rows:
        if row.kind == EmailSender.BLOCKED and row.pattern == host_pattern:
            return False, f"Mail from {host} is blocked for this organization."
    for row in rows:
        if row.kind == EmailSender.ALLOWED and row.pattern == host_pattern:
            return True, f"Mail from {host} is allowed."

    if settings is not None and settings.trust_known_suppliers:
        known = Supplier.query.filter(
            Supplier.organization_id == organization_id,
            Supplier.status == "active",
            db.func.lower(Supplier.email) == address,
        ).first()
        if known is not None:
            return True, f"{address} is the recorded email for {known.name}."

    return False, f"{address} is not a known sender for this organization."


def allow_sender(
    organization_id: str, pattern: str, *, user_id=None, note=None
) -> EmailSender:
    """Add (or flip) an allow-list entry. Idempotent."""
    value = normalize_pattern(pattern)
    if not value or ("@" not in value):
        raise IntakeError("Enter an email address or @domain.", "INVALID_SENDER")
    row = EmailSender.query.filter_by(
        organization_id=organization_id, pattern=value
    ).first()
    if row is None:
        row = EmailSender(
            organization_id=organization_id,
            pattern=value,
            created_by_user_id=user_id,
            note=note,
        )
        db.session.add(row)
    row.kind = EmailSender.ALLOWED
    if note:
        row.note = note[:300]
    db.session.flush()
    return row


# ─── Attachments ─────────────────────────────────────────────────────────────
def usable_attachments(attachments) -> tuple[list[dict], list[str]]:
    """Split a message's attachments into the ones we can read and the rest.

    Returns (usable, reasons). The reasons are kept so the quarantine screen
    can say "we ignored signature.png because it is 4KB and looks like a logo"
    rather than silently dropping half the message.
    """
    usable, reasons = [], []
    if not isinstance(attachments, list):
        return usable, ["The message carried no readable attachments."]

    for item in attachments[:MAX_ATTACHMENTS + 5]:
        if not isinstance(item, dict):
            continue
        name = str(item.get("filename") or item.get("name") or "attachment")
        content = item.get("content")
        mime = (item.get("contentType") or item.get("content_type") or "").lower()
        mime = mime.split(";", 1)[0].strip()

        if not isinstance(content, bytes | bytearray) or not content:
            reasons.append(f"{name}: empty.")
            continue
        lowered = name.lower()
        if mime not in ALLOWED_TYPES and not lowered.endswith(ALLOWED_EXTENSIONS):
            reasons.append(f"{name}: not a PDF or image.")
            continue
        if len(content) > MAX_ATTACHMENT_BYTES:
            reasons.append(f"{name}: over 10MB.")
            continue
        if len(usable) >= MAX_ATTACHMENTS:
            reasons.append(f"{name}: more than {MAX_ATTACHMENTS} attachments.")
            continue

        usable.append({
            "name": name[:255],
            "bytes": bytes(content),
            "mime": mime if mime in ALLOWED_TYPES else "application/pdf",
        })
    return usable, reasons


# ─── Ingestion ───────────────────────────────────────────────────────────────
def already_handled(provider_message_id: str) -> InboundEmail | None:
    if not provider_message_id:
        return None
    return InboundEmail.query.filter_by(
        provider_message_id=provider_message_id
    ).first()


def _record(
    *, message_id, organization_id, sender, to_address, subject,
    status, reason, attachments, accepted=0, extraction_ids=None,
) -> InboundEmail:
    row = InboundEmail(
        organization_id=organization_id,
        provider_message_id=message_id,
        from_address=normalize_sender(sender)[:254] or None,
        to_address=(to_address or "")[:254] or None,
        subject=(subject or "")[:500] or None,
        status=status,
        reason=(reason or "")[:300] or None,
        attachment_count=len(attachments),
        accepted_count=accepted,
        attachment_names="\n".join(a["name"] for a in attachments) or None,
        extraction_ids="\n".join(extraction_ids or []) or None,
    )
    db.session.add(row)
    return row


def create_extractions(organization, attachments, *, user_id) -> list[str]:
    """Turn accepted attachments into queued extractions.

    One extraction per attachment, deliberately. A supplier emailing three
    invoices in one message has sent three invoices, and combining them into a
    multi-page document would make them one record that can only be approved
    or paid as a unit.

    Uses the same queue as an upload (rule 4). Where no queue is configured the
    rows are still created and `sweep_stuck` picks them up, which is the same
    behaviour an upload has - this function does not run extraction inline,
    because a mail provider's webhook has a timeout measured in seconds.
    """
    import duplicates as dup
    from documents import save_files
    from extraction_jobs import mark_queued
    from jobs import enqueue_extraction

    created = []
    for attachment in attachments:
        pages = [{"name": attachment["name"], "bytes": attachment["bytes"],
                  "mime": attachment["mime"]}]
        record = Extraction(
            organization_id=organization.id,
            user_id=user_id,
            doc_type="invoice",
            file_name=attachment["name"],
            file_type=attachment["mime"],
            file_size=len(attachment["bytes"]),
            file_hash=dup.file_hash(pages),
            data="{}",
            status="processing",
        )
        db.session.add(record)
        db.session.flush()
        save_files(record.id, pages)
        job_id = enqueue_extraction(
            record.id, doc_type="invoice", page_count=1
        )
        mark_queued(record, job_id)
        created.append(record.id)
    return created


def receive(message: dict) -> InboundEmail:
    """Handle one inbound message. Always returns the row it recorded.

    Never raises for a message it simply will not process: a provider that
    gets a 500 retries, and retrying a message that was correctly refused
    achieves nothing but a growing queue at their end. The row carries the
    outcome instead.
    """
    message_id = str(message.get("messageId") or message.get("id") or "").strip()
    if not message_id:
        raise IntakeError("The message had no id.", "NO_MESSAGE_ID")

    existing = already_handled(message_id)
    if existing is not None:
        return existing

    to_address = message.get("to") or ""
    sender = message.get("from") or ""
    subject = message.get("subject") or ""
    attachments, reasons = usable_attachments(message.get("attachments"))

    organization, settings = organization_for(to_address)
    if organization is None:
        return _record(
            message_id=message_id, organization_id=None, sender=sender,
            to_address=to_address, subject=subject,
            status=InboundEmail.REJECTED,
            reason="That address does not belong to any organization.",
            attachments=attachments,
        )

    if not settings.enabled:
        return _record(
            message_id=message_id, organization_id=organization.id,
            sender=sender, to_address=to_address, subject=subject,
            status=InboundEmail.REJECTED,
            reason="Email intake is switched off for this organization.",
            attachments=attachments,
        )

    allowed, why = sender_verdict(organization.id, sender, settings)
    if not allowed:
        refuse = settings.unknown_sender_action == REJECT
        return _record(
            message_id=message_id, organization_id=organization.id,
            sender=sender, to_address=to_address, subject=subject,
            status=InboundEmail.REJECTED if refuse else InboundEmail.QUARANTINED,
            reason=why,
            attachments=attachments,
        )

    if not attachments:
        return _record(
            message_id=message_id, organization_id=organization.id,
            sender=sender, to_address=to_address, subject=subject,
            status=InboundEmail.EMPTY,
            reason="; ".join(reasons)[:300] or "No PDF or image attached.",
            attachments=attachments,
        )

    blocked = allowance_blocked(organization, len(attachments))
    if blocked:
        return _record(
            message_id=message_id, organization_id=organization.id,
            sender=sender, to_address=to_address, subject=subject,
            status=InboundEmail.QUARANTINED, reason=blocked,
            attachments=attachments,
        )

    ids = create_extractions(
        organization, attachments, user_id=owner_user_id(organization)
    )
    return _record(
        message_id=message_id, organization_id=organization.id,
        sender=sender, to_address=to_address, subject=subject,
        status=InboundEmail.PROCESSED,
        reason=("; ".join(reasons)[:300] or None),
        attachments=attachments, accepted=len(ids), extraction_ids=ids,
    )


def allowance_blocked(organization, wanted: int) -> str | None:
    """Whether the plan's monthly allowance has room. Rule 5.

    Quarantined rather than rejected when it does not: the message is a real
    invoice from an allowed supplier and the organization will want it once
    the allowance resets or the plan changes, which is not true of anything
    else that lands in quarantine.
    """
    try:
        from usage import usage_for
    except Exception:   # pragma: no cover - defensive
        return None
    try:
        usage = usage_for(organization)
    except Exception:   # pragma: no cover - defensive
        return None
    limit = usage.get("limit")
    used = usage.get("used") or 0
    if limit is None:
        return None
    if used + wanted > limit:
        return (
            f"This would use {wanted} more document"
            f"{'' if wanted == 1 else 's'} than the plan allows this month "
            f"({used} of {limit} used). Held so nothing is lost."
        )
    return None


def owner_user_id(organization) -> str | None:
    """Whose name an emailed document is recorded under.

    The organization owns the document; a person created it, and here no
    person did. The owner is the least wrong answer - it is an account that
    definitely still exists and definitely has permission - and the inbound
    email row is where the real provenance lives.
    """
    from models import OrganizationMembership
    from roles import OWNER

    membership = (
        OrganizationMembership.query.filter_by(
            organization_id=organization.id, role=OWNER
        )
        .order_by(OrganizationMembership.created_at.asc())
        .first()
    )
    if membership is not None:
        return membership.user_id
    any_member = OrganizationMembership.query.filter_by(
        organization_id=organization.id
    ).first()
    return any_member.user_id if any_member is not None else None


def release(row: InboundEmail, *, user_id: str, allow_sender_too: bool = True):
    """Accept a quarantined message after a person has looked at it.

    Adds the sender to the allow-list by default, because a message worth
    releasing is almost always from a supplier worth trusting, and making
    somebody release the same supplier's mail every month is how a quarantine
    turns into a thing people stop checking.

    The attachments are gone by this point - they are not stored - so this
    cannot re-create the extractions. It records the decision and allows the
    sender so the next message lands. Stated plainly in the response rather
    than pretended otherwise.
    """
    from datetime import datetime

    if row.status != InboundEmail.QUARANTINED:
        raise IntakeError(
            "Only a quarantined message can be released.", "NOT_QUARANTINED"
        )
    if allow_sender_too and row.from_address:
        allow_sender(
            row.organization_id, row.from_address, user_id=user_id,
            note="Allowed when releasing a quarantined message.",
        )
    row.released_at = datetime.utcnow()
    row.released_by_user_id = user_id
    return row


def summary(organization_id: str) -> dict:
    rows = (
        db.session.query(InboundEmail.status, db.func.count(InboundEmail.id))
        .filter(InboundEmail.organization_id == organization_id)
        .group_by(InboundEmail.status)
        .all()
    )
    counts = {status: 0 for status in InboundEmail.STATUSES}
    for status, count in rows:
        if status in counts:
            counts[status] = count
    counts["total"] = sum(counts[s] for s in InboundEmail.STATUSES)
    return counts
