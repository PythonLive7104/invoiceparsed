"""Anomaly detection: what looks wrong, and the evidence for saying so. (P4.4)

**Rules, not a model.** Every finding here is a deterministic query somebody
can read, argue with and prove wrong. That is not a limitation to be lifted
later: the output of this module is an accusation about a person's work or a
supplier's honesty, and "the computer flagged it" is not something anybody can
respond to. A rule that fires can be shown its own arithmetic.

**Never the word "fraud".** The labels are fixed at the four the product brief
specifies - *unusual activity*, *requires investigation*, *potential
duplicate*, *financial discrepancy* - and a test asserts no rule's message
contains an accusation. This is the whole ethical weight of the feature. The
product sees that an invoice is three times the size of its predecessors; it
does not know that the buyer was bribed, and saying so would be defamatory
about a real supplier and a real employee on the strength of an outlier.

**Findings are computed, never stored.** The same discipline as
`po_matching`: an anomaly is a statement about the data as it is now, and a
stored one would go on asserting something that stopped being true. What *is*
stored is a **review** - somebody looked at this and said why it is fine -
because that is a human act, not a derived figure, and recomputing it would
lose it.

**Statistics only where there is history.** The amount rules refuse to fire
until a supplier has `MIN_HISTORY` invoices to be unusual against. Two
invoices do not have an average, and "this is unlike the one before it" is
noise that teaches people to close the page.
"""
import logging
from datetime import date, timedelta
from decimal import Decimal

from extensions import db
from models import (
    AnomalyReview,
    DuplicateMatch,
    Extraction,
    InvoiceMatch,
    Supplier,
    SupplierBankChange,
    TaxSettings,
)
from money import to_decimal
from payments import SETTLED_TOLERANCE

logger = logging.getLogger(__name__)

ZERO = Decimal("0")

# The four labels the brief specifies. Nothing else is permitted, and nothing
# here is ever called fraud.
UNUSUAL = "unusual activity"
INVESTIGATE = "requires investigation"
DUPLICATE = "potential duplicate"
DISCREPANCY = "financial discrepancy"
LABELS = (UNUSUAL, INVESTIGATE, DUPLICATE, DISCREPANCY)

# Ordering weight only. Not a confidence score: a rule either fired or it did
# not, and dressing a boolean up as 0.87 invents a precision nobody measured.
HIGH, MEDIUM, LOW = 3, 2, 1

# A supplier needs this many prior invoices before "unusual for this supplier"
# means anything.
MIN_HISTORY = 5
# And an outlier has to be this many times the supplier's own average.
OUTLIER_MULTIPLE = Decimal("3")
# Below this, a multiple is arithmetic rather than information: three times the
# average of a stack of taxi receipts is still a taxi receipt.
OUTLIER_FLOOR = Decimal("50000")

# How far a document's effective VAT rate may sit from the organization's
# expected rate before it is worth saying. Wide, because a supplier computing
# tax per line and rounding each one legitimately differs from the same rate
# applied to a total.
VAT_RATE_TOLERANCE = Decimal("1.0")

PER_RULE_LIMIT = 200
MAX_FINDINGS = 500


def _finding(
    *,
    code: str,
    label: str,
    severity: int,
    subject_id: str,
    subject_type: str = "extraction",
    title: str,
    message: str,
    evidence: dict | None = None,
) -> dict:
    return {
        "code": code,
        "label": label,
        "severity": severity,
        "subjectType": subject_type,
        "subjectId": subject_id,
        "title": title,
        "message": message,
        "evidence": evidence or {},
    }


def _invoices(organization_id):
    return Extraction.query.filter(
        Extraction.organization_id == organization_id,
        Extraction.deleted_at.is_(None),
        Extraction.doc_type == "invoice",
        Extraction.status == "completed",
    )


def _describe(row: Extraction) -> str:
    return row.invoice_number or row.file_name or row.id[:8]


# ─── Rules ───────────────────────────────────────────────────────────────────
def duplicates_found(organization_id: str) -> list[dict]:
    """Documents an earlier one already resembles.

    Reads P1.3's verdicts rather than re-deriving them, so the dashboard and
    the upload warning cannot disagree about what is a duplicate.
    """
    rows = (
        DuplicateMatch.query.filter(
            DuplicateMatch.organization_id == organization_id
        )
        .order_by(DuplicateMatch.score.desc())
        .limit(PER_RULE_LIMIT)
        .all()
    )
    out = []
    for row in rows:
        out.append(_finding(
            code="duplicate_document",
            label=DUPLICATE,
            severity=HIGH if row.score >= 0.99 else MEDIUM,
            subject_id=row.extraction_id,
            title="This may already be on the system",
            message=row.detail or (
                "An earlier document resembles this one closely enough to be "
                "the same invoice."
            ),
            evidence={
                "rule": row.reason,
                "score": row.score,
                "duplicateOfId": row.duplicate_of_id,
            },
        ))
    return out


def repeated_invoice_numbers(organization_id: str) -> list[dict]:
    """The same supplier billing the same invoice number twice.

    Separate from P1.3, which compares documents. This compares what the
    supplier called them - two different-looking PDFs both numbered INV-1042
    is either a resend or a mistake, and either way somebody should look
    before both are paid.
    """
    repeats = (
        db.session.query(
            Extraction.supplier_id,
            Extraction.invoice_number,
            db.func.count(Extraction.id).label("n"),
        )
        .filter(
            Extraction.organization_id == organization_id,
            Extraction.deleted_at.is_(None),
            Extraction.doc_type == "invoice",
            Extraction.status == "completed",
            Extraction.supplier_id.isnot(None),
            Extraction.invoice_number.isnot(None),
            Extraction.invoice_number != "",
        )
        .group_by(Extraction.supplier_id, Extraction.invoice_number)
        .having(db.func.count(Extraction.id) > 1)
        .limit(PER_RULE_LIMIT)
        .all()
    )
    if not repeats:
        return []

    out = []
    for supplier_id, number, count in repeats:
        rows = (
            _invoices(organization_id)
            .filter(
                Extraction.supplier_id == supplier_id,
                Extraction.invoice_number == number,
            )
            .order_by(Extraction.created_at.asc())
            .all()
        )
        # Reported against the later ones: the first use of a number is not
        # the suspicious one.
        for row in rows[1:]:
            out.append(_finding(
                code="repeated_invoice_number",
                label=DUPLICATE,
                severity=MEDIUM,
                subject_id=row.id,
                title=f"Invoice number {number} has been used {count} times",
                message=(
                    f"This supplier has billed {count} invoices numbered "
                    f"{number}. Check whether this is a resend of one you "
                    "have already recorded."
                ),
                evidence={
                    "invoiceNumber": number,
                    "occurrences": count,
                    "firstId": rows[0].id,
                },
            ))
    return out


def order_discrepancies(organization_id: str) -> list[dict]:
    """Invoices whose figures disagree with the order they bill.

    Reads P2.3's cached verdict rather than recomputing the comparison, which
    would be the same arithmetic twice and could disagree with the matching
    screen. An overridden discrepancy is excluded: somebody with approval
    authority accepted it in writing, which is the system working rather than
    an anomaly.
    """
    rows = (
        InvoiceMatch.query.filter(
            InvoiceMatch.organization_id == organization_id,
            InvoiceMatch.status != InvoiceMatch.REJECTED,
            InvoiceMatch.blocking_count > 0,
            InvoiceMatch.overridden_at.is_(None),
        )
        .order_by(InvoiceMatch.blocking_count.desc())
        .limit(PER_RULE_LIMIT)
        .all()
    )
    return [
        _finding(
            code="order_discrepancy",
            label=DISCREPANCY,
            severity=HIGH,
            subject_id=row.extraction_id,
            title="This invoice disagrees with its purchase order",
            message=(
                f"{row.blocking_count} figure"
                f"{'' if row.blocking_count == 1 else 's'} on this invoice do "
                "not match the order it bills, and nobody has accepted the "
                "difference. Open the matching screen for the detail."
            ),
            evidence={
                "purchaseOrderId": row.purchase_order_id,
                "blocking": row.blocking_count,
                "review": row.review_count,
                "outcome": row.outcome,
            },
        )
        for row in rows
    ]


def payment_detail_changes(organization_id: str) -> list[dict]:
    """Payment details that moved and nobody has acknowledged.

    P2.1b already emails about these. Here too, because an email that arrived
    while somebody was on leave is not a record anybody is looking at, and
    this is the page they will look at.
    """
    rows = (
        SupplierBankChange.query.filter(
            SupplierBankChange.organization_id == organization_id,
            SupplierBankChange.acknowledged_at.is_(None),
        )
        .order_by(SupplierBankChange.changed_at.desc())
        .limit(PER_RULE_LIMIT)
        .all()
    )
    if not rows:
        return []
    names = {
        s.id: s.name
        for s in Supplier.query.filter(
            Supplier.id.in_({row.supplier_id for row in rows})
        ).all()
    }
    out = []
    for row in rows:
        from_document = row.source == "document"
        name = names.get(row.supplier_id) or "A supplier"
        out.append(_finding(
            code="payment_details_changed",
            label=INVESTIGATE,
            # A document setting details nobody chose outranks a person
            # changing them, because at least the person decided something.
            severity=HIGH,
            subject_id=row.id,
            subject_type="bank_change",
            title=f"Payment details changed for {name}",
            message=(
                f"These details came off an uploaded document, so nobody "
                f"chose them. Confirm them before paying {name}."
                if from_document else
                f"{name}'s payment details were changed and nobody has "
                "acknowledged it. Confirm by a channel you chose, not one "
                "you were given."
            ),
            evidence={
                "supplierId": row.supplier_id,
                "field": row.field,
                "from": row.old_masked,
                "to": row.new_masked,
                "source": row.source,
            },
        ))
    return out


def unusual_amounts(organization_id: str) -> list[dict]:
    """Invoices far larger than the rest of that supplier's history.

    Deliberately crude and deliberately explainable: the average of the
    supplier's other invoices, and this one as a multiple of it. A median
    absolute deviation would be more defensible statistically and completely
    opaque to the person being asked to justify the invoice, who can argue
    with an average.

    Refuses to fire below `MIN_HISTORY` invoices or `OUTLIER_FLOOR` in value,
    because the alternative is flagging the first big invoice every new
    supplier sends and every third taxi receipt.
    """
    stats = (
        db.session.query(
            Extraction.supplier_id,
            Extraction.currency,
            db.func.count(Extraction.id),
            db.func.avg(Extraction.total),
        )
        .filter(
            Extraction.organization_id == organization_id,
            Extraction.deleted_at.is_(None),
            Extraction.doc_type == "invoice",
            Extraction.status == "completed",
            Extraction.supplier_id.isnot(None),
            Extraction.total.isnot(None),
            Extraction.total > 0,
        )
        .group_by(Extraction.supplier_id, Extraction.currency)
        .having(db.func.count(Extraction.id) >= MIN_HISTORY)
        .limit(PER_RULE_LIMIT)
        .all()
    )
    if not stats:
        return []

    names = {
        s.id: s.name
        for s in Supplier.query.filter(
            Supplier.id.in_({row[0] for row in stats})
        ).all()
    }

    out = []
    for supplier_id, currency, count, average in stats:
        mean = to_decimal(average)
        if mean is None or mean <= 0:
            continue
        threshold = mean * OUTLIER_MULTIPLE
        if threshold < OUTLIER_FLOOR:
            threshold = OUTLIER_FLOOR
        rows = (
            _invoices(organization_id)
            .filter(
                Extraction.supplier_id == supplier_id,
                Extraction.currency == currency,
                Extraction.total > threshold,
            )
            .order_by(Extraction.total.desc())
            .limit(10)
            .all()
        )
        for row in rows:
            total = to_decimal(row.total) or ZERO
            multiple = (total / mean).quantize(Decimal("0.1"))
            out.append(_finding(
                code="unusual_amount",
                label=UNUSUAL,
                severity=MEDIUM,
                subject_id=row.id,
                title=(
                    f"{multiple}x the usual invoice from "
                    f"{names.get(supplier_id) or 'this supplier'}"
                ),
                message=(
                    f"This invoice is {total} {currency or ''}. The other "
                    f"{count - 1} invoices from this supplier average "
                    f"{mean.quantize(Decimal('0.01'))}. That may be perfectly "
                    "ordinary - a one-off order, an annual renewal - but it is "
                    "worth knowing before it is paid."
                ).strip(),
                evidence={
                    "supplierId": supplier_id,
                    "amount": total,
                    "average": mean.quantize(Decimal("0.01")),
                    "multiple": multiple,
                    "sampleSize": count,
                    "currency": currency,
                },
            ))
    return out


def future_dated(organization_id: str, *, today=None) -> list[dict]:
    """Invoices dated after today.

    A string comparison against an ISO date, which is exact for ISO values and
    matches nothing else - so a document whose date could not be read is not
    accused of being post-dated.
    """
    today = today or date.today()
    rows = (
        _invoices(organization_id)
        .filter(
            Extraction.invoice_date.isnot(None),
            Extraction.invoice_date > today.isoformat(),
            Extraction.invoice_date.like("____-__-__%"),
        )
        .order_by(Extraction.invoice_date.desc())
        .limit(PER_RULE_LIMIT)
        .all()
    )
    return [
        _finding(
            code="future_dated",
            label=INVESTIGATE,
            severity=LOW,
            subject_id=row.id,
            title="Dated in the future",
            message=(
                f"This invoice is dated {row.invoice_date}, which has not "
                "happened yet. Usually a typo in the year; occasionally a "
                "document that should not have been issued."
            ),
            evidence={"invoiceDate": row.invoice_date},
        )
        for row in rows
    ]


def paid_without_authorization(organization_id: str) -> list[dict]:
    """Money recorded against an invoice that was not approved.

    Only *pending* and *rejected* are reported. An invoice nobody submitted is
    the normal case - most spend needs no signature - and flagging it would
    bury the two that matter under every receipt in the system.
    """
    rows = (
        _invoices(organization_id)
        .filter(
            Extraction.amount_paid > 0,
            Extraction.approval_state.in_(("pending", "rejected")),
        )
        .order_by(Extraction.amount_paid.desc())
        .limit(PER_RULE_LIMIT)
        .all()
    )
    out = []
    for row in rows:
        rejected = row.approval_state == "rejected"
        out.append(_finding(
            code="paid_without_authorization",
            label=INVESTIGATE,
            severity=HIGH if rejected else MEDIUM,
            subject_id=row.id,
            title=(
                "Paid after being rejected" if rejected
                else "Paid while still awaiting approval"
            ),
            message=(
                f"{row.amount_paid} has been recorded as paid against "
                f"{_describe(row)}, which "
                + ("an approver rejected." if rejected
                   else "is still waiting for approval.")
                + " The payment may be entirely correct - the record is what "
                "needs fixing - but somebody should say which."
            ),
            evidence={
                "amountPaid": to_decimal(row.amount_paid),
                "approvalState": row.approval_state,
            },
        ))
    return out


def overpaid(organization_id: str) -> list[dict]:
    """Invoices settled for more than they asked for."""
    settled = (
        db.func.coalesce(Extraction.amount_paid, 0)
        + db.func.coalesce(Extraction.withholding_amount, 0)
    )
    rows = (
        _invoices(organization_id)
        .filter(
            Extraction.total.isnot(None),
            Extraction.total > 0,
            settled > Extraction.total + SETTLED_TOLERANCE,
        )
        .order_by(Extraction.total.desc())
        .limit(PER_RULE_LIMIT)
        .all()
    )
    out = []
    for row in rows:
        total = to_decimal(row.total) or ZERO
        paid = to_decimal(row.amount_paid) or ZERO
        withheld = to_decimal(row.withholding_amount) or ZERO
        out.append(_finding(
            code="overpaid",
            label=DISCREPANCY,
            severity=HIGH,
            subject_id=row.id,
            title="Settled for more than it was invoiced",
            message=(
                f"{paid} paid"
                + (f" plus {withheld} withheld at source" if withheld > 0 else "")
                + f" against an invoice of {total}. Either a payment was "
                "recorded twice, or the supplier is holding a credit."
            ),
            evidence={
                "total": total,
                "amountPaid": paid,
                "withheld": withheld,
                "excess": paid + withheld - total,
            },
        ))
    return out


def suspicious_tax(organization_id: str) -> list[dict]:
    """Invoices whose VAT does not match the rate the organization expects.

    Silent unless an expected rate is configured, because without one there is
    nothing to disagree with. Reports; never recalculates the supplier's
    figure - that is their assertion and their liability.
    """
    settings = TaxSettings.query.filter_by(
        organization_id=organization_id
    ).first()
    expected = to_decimal(settings.expected_vat_rate) if settings else None
    if expected is None or expected <= 0:
        return []

    rows = (
        _invoices(organization_id)
        .filter(
            Extraction.subtotal.isnot(None),
            Extraction.subtotal > 0,
            Extraction.tax_total.isnot(None),
        )
        .order_by(Extraction.created_at.desc())
        .limit(PER_RULE_LIMIT)
        .all()
    )
    out = []
    for row in rows:
        base = to_decimal(row.subtotal) or ZERO
        tax = to_decimal(row.tax_total) or ZERO
        if base <= 0:
            continue
        actual = (tax / base * Decimal("100")).quantize(Decimal("0.01"))
        if abs(actual - expected) <= VAT_RATE_TOLERANCE:
            continue
        out.append(_finding(
            code="unexpected_tax_rate",
            label=DISCREPANCY,
            severity=LOW,
            subject_id=row.id,
            title=f"VAT charged at {actual}%, not {expected}%",
            message=(
                f"This invoice charges {tax} tax on {base}, which is "
                f"{actual}%. This organization expects {expected}%. Exempt "
                "or zero-rated lines explain most of these; a supplier who is "
                "not registered explains the rest."
            ),
            evidence={
                "expectedRate": expected,
                "actualRate": actual,
                "tax": tax,
                "subtotal": base,
            },
        ))
    return out


def unremitted_tax(organization_id: str, *, today=None) -> list[dict]:
    """Tax withheld from suppliers and not paid over by its deadline.

    The one finding here that is a liability rather than a question: the money
    has already been kept out of somebody's payment.
    """
    settings = TaxSettings.query.filter_by(
        organization_id=organization_id
    ).first()
    if settings is None:
        return []

    from tax import remittance_due

    today = today or date.today()
    rows = (
        _invoices(organization_id)
        .filter(
            Extraction.withholding_amount > 0,
            Extraction.withholding_remitted_at.is_(None),
        )
        .order_by(Extraction.withholding_applied_at.asc())
        .limit(PER_RULE_LIMIT)
        .all()
    )
    out = []
    for row in rows:
        applied = (
            row.withholding_applied_at.date()
            if row.withholding_applied_at else today
        )
        due = remittance_due(applied, settings)
        if due >= today:
            continue
        out.append(_finding(
            code="unremitted_tax",
            label=INVESTIGATE,
            severity=HIGH,
            subject_id=row.id,
            title="Withheld tax is past its remittance date",
            message=(
                f"{row.withholding_amount} was withheld from "
                f"{_describe(row)} and was due to be remitted by "
                f"{due.isoformat()}. It has not been recorded as remitted."
            ),
            evidence={
                "amount": to_decimal(row.withholding_amount),
                "withheldOn": applied.isoformat(),
                "dueOn": due.isoformat(),
                "daysLate": (today - due).days,
            },
        ))
    return out


def stale_unpaid(organization_id: str, *, today=None, days: int = 90) -> list[dict]:
    """Invoices long past due with nothing recorded against them.

    Not a payment problem so much as a records problem: an invoice ninety days
    overdue with no payment and no dispute is usually one that was paid and
    never recorded, and an unexplained gap between the ledger and the bank is
    where everything else here hides.
    """
    today = today or date.today()
    cutoff = (today - timedelta(days=days)).isoformat()
    rows = (
        _invoices(organization_id)
        .filter(
            Extraction.due_date.isnot(None),
            Extraction.due_date < cutoff,
            Extraction.due_date.like("____-__-__%"),
            Extraction.amount_paid <= 0,
            Extraction.disputed_at.is_(None),
            Extraction.total.isnot(None),
            Extraction.total > 0,
        )
        .order_by(Extraction.due_date.asc())
        .limit(PER_RULE_LIMIT)
        .all()
    )
    return [
        _finding(
            code="stale_unpaid",
            label=UNUSUAL,
            severity=LOW,
            subject_id=row.id,
            title=f"Overdue since {row.due_date} with nothing recorded",
            message=(
                "No payment and no dispute has been recorded against this "
                "invoice. Either it is genuinely unpaid and the supplier is "
                "being patient, or it was paid and never recorded."
            ),
            evidence={"dueDate": row.due_date, "total": to_decimal(row.total)},
        )
        for row in rows
    ]


RULES = (
    duplicates_found,
    repeated_invoice_numbers,
    order_discrepancies,
    payment_detail_changes,
    unusual_amounts,
    future_dated,
    paid_without_authorization,
    overpaid,
    suspicious_tax,
    unremitted_tax,
    stale_unpaid,
)


# ─── Assembly ────────────────────────────────────────────────────────────────
def reviewed_keys(organization_id: str) -> set[tuple[str, str]]:
    """(code, subjectId) pairs somebody has already explained."""
    return {
        (row.code, row.subject_id)
        for row in AnomalyReview.query.filter_by(
            organization_id=organization_id
        ).all()
    }


def detect(organization_id: str, *, today=None, include_reviewed=False) -> list[dict]:
    """Run every rule and return the findings, most serious first.

    A rule that raises is logged and skipped rather than failing the page: one
    broken query should cost its own finding, not the ten that work. The
    screen is a safety net, and a safety net that disappears when one strand
    breaks is worse than one with a hole in it.
    """
    out: list[dict] = []
    for rule in RULES:
        try:
            try:
                found = rule(organization_id, today=today)
            except TypeError:
                found = rule(organization_id)
        except Exception:
            logger.exception("anomaly rule %s failed", getattr(rule, "__name__", rule))
            continue
        out.extend(found)

    if not include_reviewed:
        skip = reviewed_keys(organization_id)
        out = [f for f in out if (f["code"], f["subjectId"]) not in skip]

    out.sort(key=lambda f: (-f["severity"], f["code"], f["subjectId"]))
    return out[:MAX_FINDINGS]


def summarize(findings: list[dict]) -> dict:
    """Counts by label, for the top of the screen."""
    counts = {label: 0 for label in LABELS}
    for finding in findings:
        if finding["label"] in counts:
            counts[finding["label"]] += 1
    counts["total"] = len(findings)
    return counts


def review(
    organization_id: str,
    *,
    code: str,
    subject_id: str,
    user_id: str,
    note: str,
) -> AnomalyReview:
    """Record that somebody looked at a finding and why it is acceptable.

    A note is required. "Reviewed by someone, no reason given" is the same
    information as nobody having looked, and this is the one piece of state
    the module keeps - it should be worth keeping.
    """
    existing = AnomalyReview.query.filter_by(
        organization_id=organization_id, code=code, subject_id=subject_id
    ).first()
    if existing is not None:
        return existing
    row = AnomalyReview(
        organization_id=organization_id,
        code=code,
        subject_id=subject_id,
        reviewed_by_user_id=user_id,
        note=note.strip()[:500],
    )
    db.session.add(row)
    db.session.flush()
    return row


def unreview(organization_id: str, *, code: str, subject_id: str) -> bool:
    """Put a finding back on the list. Returns whether anything changed."""
    row = AnomalyReview.query.filter_by(
        organization_id=organization_id, code=code, subject_id=subject_id
    ).first()
    if row is None:
        return False
    db.session.delete(row)
    return True
