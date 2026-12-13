"""Retention of uploaded originals.

Originals are the one thing that grows without bound: every upload leaves its
file on disk for ever. This removes them after a period the organization
chooses.

**Only the files go.** The extracted data, the correction trail, validation
results, matches, approvals and payments all stay. An organization retaining
financial records for audit is not asking for the *scan* to be kept, and an
organization worried about holding documents is not asking for its books to be
shredded; this changes only the second. Rows are never deleted here, so nothing
touches usage counting either.

**Default is to keep.** An organization with no setting, on a platform with no
`DEFAULT_RETENTION_DAYS`, loses nothing. Deleting somebody's documents is not
something to switch on by deploying a release.

**A floor.** Fewer than `MIN_DAYS` is refused. A fat-fingered "1" would erase
every original the next time somebody opened the history page, and that is not
reversible.

**What is never purged.** Anything still being worked on, because a retry needs
the bytes (`queued`/`processing`), and an invoice whose approval is still
pending, because the approver may be looking at the original.

Like `extraction_jobs.sweep_stuck`, it runs when somebody looks (this deployment
has no scheduler) and once at worker start. Bounded per call, and idempotent:
a purged row is stamped and never selected again.
"""
import logging
import shutil
import time
from datetime import datetime, timedelta

from config import Config
from documents import extraction_dir
from extensions import db
from models import Extraction, Organization

logger = logging.getLogger(__name__)

MIN_DAYS = 30
MAX_DAYS = 3650  # ten years
BATCH = 200

# Statuses that mean "finished". Anything else may still need its file.
_FINISHED = ("completed", "failed")

# Throttle for the on-read trigger: organization id -> monotonic time of last run.
_last_run: dict[str, float] = {}
THROTTLE_SECONDS = 3600


def effective_days(organization) -> int | None:
    """Retention in force for an organization, or None for keep-forever."""
    days = organization.document_retention_days
    if days is None:
        days = Config.DEFAULT_RETENTION_DAYS
    return days or None


def validate_days(value):
    """Parse a requested setting. Returns (days_or_None, error_or_None).

    None / "" / 0 mean "keep forever".
    """
    if value in (None, "", 0, "0"):
        return None, None
    try:
        days = int(value)
    except (TypeError, ValueError):
        return None, "Enter a whole number of days."
    if days < MIN_DAYS:
        return None, f"Retention can't be shorter than {MIN_DAYS} days."
    if days > MAX_DAYS:
        return None, f"Retention can't be longer than {MAX_DAYS} days."
    return days, None


def purge_organization(organization, *, now=None, limit: int = BATCH) -> int:
    """Remove expired originals for one organization. Caller commits.

    Returns how many documents had their files removed.
    """
    days = effective_days(organization)
    if days is None:
        return 0
    cutoff = (now or datetime.utcnow()) - timedelta(days=days)
    rows = (
        Extraction.query
        .filter(
            Extraction.organization_id == organization.id,
            Extraction.files_purged_at.is_(None),
            Extraction.status.in_(_FINISHED),
            Extraction.created_at < cutoff,
            db.or_(
                Extraction.approval_state.is_(None),
                Extraction.approval_state != "pending",
            ),
        )
        .order_by(Extraction.created_at.asc())
        .limit(limit)
        .all()
    )
    stamp = now or datetime.utcnow()
    for row in rows:
        shutil.rmtree(extraction_dir(row.id), ignore_errors=True)
        row.files_purged_at = stamp
    if rows:
        logger.info(
            "retention: removed originals for %d document(s), organization_id=%s, days=%s",
            len(rows), organization.id, days,
        )
    return len(rows)


def purge_if_due(organization) -> int:
    """On-read trigger, throttled to once an hour per organization per process."""
    if effective_days(organization) is None:
        return 0
    last = _last_run.get(organization.id)
    if last is not None and time.monotonic() - last < THROTTLE_SECONDS:
        return 0
    _last_run[organization.id] = time.monotonic()
    return purge_organization(organization)


def purge_all(*, now=None) -> int:
    """Every organization with a policy in force. Used at worker start."""
    query = Organization.query
    if not Config.DEFAULT_RETENTION_DAYS:
        query = query.filter(Organization.document_retention_days.isnot(None))
    total = 0
    for organization in query.all():
        total += purge_organization(organization, now=now)
    if total:
        db.session.commit()
    return total
