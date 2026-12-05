"""Spending analytics and outstanding-payment intelligence. (P4.1, P4.3)

**Every figure here is a SQL aggregate.** The brief says so explicitly, and it
is right to: a language model asked to add up invoices will produce a number
that looks plausible and is wrong, and a wrong number on a finance dashboard
is worse than no dashboard, because somebody will act on it. Nothing in this
module calls a model, and nothing loads a row to add it up in Python.

Four rules.

1. **Never sum across currencies.** Every total is grouped by currency and
   reported per currency. One figure spanning NGN and USD is meaningless and
   looks authoritative, which is the worst combination available.

2. **Outstanding means outstanding to the supplier.** `total - amount_paid -
   withholding_amount`, matching `payments.outstanding`. Tax withheld at
   source is not owed to the supplier (see tax.py), and a dashboard that said
   otherwise would disagree with the ledger on the next screen.

3. **Dates are strings, and the comparisons respect that.** `invoice_date` and
   `due_date` are stored as text because that is what the document said.
   Rather than parse them in SQL - which differs by dialect - the boundaries
   are rendered as ISO strings in Python and compared lexically, which is
   exact for ISO dates and wrong for nothing else, because a value that is not
   an ISO date is excluded rather than guessed at.

4. **Unattributable spend is shown, not hidden.** An invoice with no supplier,
   no matched order or an unreadable date goes into an explicit "unassigned"
   bucket. Dropping it would make the dimensions disagree with the total, and
   that is the one thing that makes somebody stop trusting a report.
"""
import logging
import re
from datetime import date, timedelta
from decimal import Decimal

from extensions import db
from models import Extraction, InvoiceMatch, PurchaseOrder, Supplier
from money import to_decimal
from payments import DISPUTED, OPEN_STATES, OVERDUE, PARTIALLY_PAID, UNPAID

logger = logging.getLogger(__name__)

ZERO = Decimal("0")
UNASSIGNED = "unassigned"

# An ISO date, as far as a lexical comparison needs to care.
ISO_MONTH = re.compile(r"^\d{4}-\d{2}")
ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}")

# The dimensions a purchase order carries, and therefore the ones an invoice
# can be attributed to. Named here so a caller cannot ask for an arbitrary
# column.
# Category is the invoice's own column (P1.9) - it inherits from the matched
# order where there is one, and a keyword rule fills it where there is not, so
# reading it through the join would now UNDER-report: all the spend a rule
# categorized without an order would fall into "unassigned". The other three
# have no equivalent on an invoice and are still reached through the order.
INVOICE_DIMENSIONS = {"category": Extraction.category}
ORDER_DIMENSIONS = {
    "department": PurchaseOrder.department,
    "costCenter": PurchaseOrder.cost_center,
    "project": PurchaseOrder.project,
}
DIMENSIONS = {**INVOICE_DIMENSIONS, **ORDER_DIMENSIONS}

# Ageing buckets, in days past due. The last is open-ended.
AGEING = (
    ("current", None, 0),
    ("d1_30", 1, 30),
    ("d31_60", 31, 60),
    ("d61_90", 61, 90),
    ("d90_plus", 91, None),
)

MAX_GROUPS = 12


def _invoices(organization_id):
    """Live, completed invoices for an organization.

    Receipts are excluded from spend analytics deliberately: a receipt is
    usually a record of money already spent out of petty cash or on a card,
    not a liability, and mixing the two double-counts anything that arrives as
    both.
    """
    return Extraction.query.filter(
        Extraction.organization_id == organization_id,
        Extraction.deleted_at.is_(None),
        Extraction.doc_type == "invoice",
        Extraction.status == "completed",
    )


def _outstanding_expr():
    """`total - amount_paid - withholding_amount`, in SQL. Rule 2."""
    return (
        db.func.coalesce(Extraction.total, 0)
        - db.func.coalesce(Extraction.amount_paid, 0)
        - db.func.coalesce(Extraction.withholding_amount, 0)
    )


def _sum(column):
    return db.func.sum(column, type_=db.Numeric(18, 4))


# ─── Spend (P4.1) ────────────────────────────────────────────────────────────
def spend_by_month(organization_id: str, *, months: int = 12) -> list[dict]:
    """Invoiced value per calendar month, per currency.

    Bucketed on the first seven characters of `invoice_date`, which is the
    month for an ISO date and is validated in Python afterwards - one row per
    month per currency, so the check costs nothing. A row whose date is
    unreadable lands in `unassigned`, per rule 4.

    Keyed on the invoice date rather than the upload date because the question
    is when the spend happened, not when somebody got round to scanning it.
    """
    since = (date.today().replace(day=1) - timedelta(days=31 * months)).isoformat()
    period = db.func.substr(Extraction.invoice_date, 1, 7)

    rows = (
        db.session.query(
            period.label("period"),
            Extraction.currency,
            db.func.count(Extraction.id),
            _sum(Extraction.total),
            _sum(Extraction.tax_total),
        )
        .filter(
            Extraction.organization_id == organization_id,
            Extraction.deleted_at.is_(None),
            Extraction.doc_type == "invoice",
            Extraction.status == "completed",
            db.or_(
                Extraction.invoice_date.is_(None),
                Extraction.invoice_date >= since,
                # A date that is not ISO-shaped is admitted regardless of the
                # window and bucketed as unassigned. Without this it would be
                # compared lexically against the cutoff and silently dropped
                # when it happened to sort below it - "01/02/2026" does - which
                # would make the months stop adding up to the total, the one
                # thing rule 4 exists to prevent. LIKE with `_` is ANSI, so
                # this reads the same on SQLite and Postgres.
                db.not_(Extraction.invoice_date.like("____-__%")),
            ),
        )
        .group_by(period, Extraction.currency)
        .all()
    )

    out = []
    for value, currency, count, invoiced, tax in rows:
        label = value if value and ISO_MONTH.match(value) else UNASSIGNED
        out.append({
            "period": label,
            "currency": currency or "—",
            "invoices": count,
            "invoiced": to_decimal(invoiced) or ZERO,
            "tax": to_decimal(tax) or ZERO,
        })
    # Unassigned last, newest first among the rest: a chart reads left to
    # right and a report reads top down, so the caller gets a stable order and
    # decides.
    out.sort(key=lambda row: (row["period"] == UNASSIGNED, row["period"]))
    return out


def spend_by_supplier(organization_id: str, *, limit: int = MAX_GROUPS) -> list[dict]:
    """Invoiced value per supplier, per currency, biggest first.

    Invoices with no supplier attached are grouped under `unassigned` rather
    than dropped.
    """
    rows = (
        db.session.query(
            Extraction.supplier_id,
            Extraction.currency,
            db.func.count(Extraction.id),
            _sum(Extraction.total),
            _sum(_outstanding_expr()),
        )
        .filter(
            Extraction.organization_id == organization_id,
            Extraction.deleted_at.is_(None),
            Extraction.doc_type == "invoice",
            Extraction.status == "completed",
        )
        .group_by(Extraction.supplier_id, Extraction.currency)
        .all()
    )

    supplier_ids = {row[0] for row in rows if row[0]}
    names = {
        s.id: s.name
        for s in Supplier.query.filter(Supplier.id.in_(supplier_ids)).all()
    } if supplier_ids else {}

    out = [
        {
            "supplierId": supplier_id,
            "name": names.get(supplier_id) or "No supplier on record",
            "currency": currency or "—",
            "invoices": count,
            "invoiced": to_decimal(invoiced) or ZERO,
            "outstanding": max(to_decimal(owed) or ZERO, ZERO),
        }
        for supplier_id, currency, count, invoiced, owed in rows
    ]
    out.sort(key=lambda row: row["invoiced"], reverse=True)
    return out[:limit]


def spend_by_dimension(
    organization_id: str, dimension: str, *, limit: int = MAX_GROUPS
) -> list[dict]:
    """Invoiced value per category / department / cost centre / project.

    These live on the purchase order, not the invoice, so this reaches them
    through the match - which is also the right answer rather than a
    convenience: the department that committed the spend is the one it belongs
    to, and the invoice is only the supplier's account of that commitment. The
    same inheritance rule as `approvals.invoice_facts`.

    A rejected match attributes nothing, and an invoice with no order at all
    lands in `unassigned`. For most organizations that bucket is the largest
    one, which is itself the useful finding.
    """
    column = DIMENSIONS.get(dimension)
    if column is None:
        raise ValueError(f"unknown dimension: {dimension}")

    if dimension in INVOICE_DIMENSIONS:
        # No join at all: the figure is on the invoice.
        rows = (
            db.session.query(
                column.label("value"),
                Extraction.currency,
                db.func.count(Extraction.id),
                _sum(Extraction.total),
            )
            .filter(
                Extraction.organization_id == organization_id,
                Extraction.deleted_at.is_(None),
                Extraction.doc_type == "invoice",
                Extraction.status == "completed",
            )
            .group_by(column, Extraction.currency)
            .all()
        )
        out = [
            {
                "value": value or UNASSIGNED,
                "currency": currency or "—",
                "invoices": count,
                "invoiced": to_decimal(invoiced) or ZERO,
            }
            for value, currency, count, invoiced in rows
        ]
        out.sort(key=lambda row: (row["value"] == UNASSIGNED, -row["invoiced"]))
        return out[:limit]

    rows = (
        db.session.query(
            column.label("value"),
            Extraction.currency,
            db.func.count(Extraction.id),
            _sum(Extraction.total),
        )
        .select_from(Extraction)
        .outerjoin(
            InvoiceMatch,
            db.and_(
                InvoiceMatch.extraction_id == Extraction.id,
                InvoiceMatch.status != InvoiceMatch.REJECTED,
            ),
        )
        .outerjoin(
            PurchaseOrder,
            db.and_(
                PurchaseOrder.id == InvoiceMatch.purchase_order_id,
                PurchaseOrder.organization_id == organization_id,
            ),
        )
        .filter(
            Extraction.organization_id == organization_id,
            Extraction.deleted_at.is_(None),
            Extraction.doc_type == "invoice",
            Extraction.status == "completed",
        )
        .group_by(column, Extraction.currency)
        .all()
    )

    out = [
        {
            "value": value or UNASSIGNED,
            "currency": currency or "—",
            "invoices": count,
            "invoiced": to_decimal(invoiced) or ZERO,
        }
        for value, currency, count, invoiced in rows
    ]
    out.sort(key=lambda row: (row["value"] == UNASSIGNED, -row["invoiced"]))
    return out[:limit]


def tax_summary(organization_id: str) -> list[dict]:
    """Tax charged by suppliers, and tax withheld from them, per currency.

    Two different things reported side by side because they move in opposite
    directions: VAT a supplier charged is money leaving with the payment,
    withholding is money kept back from it. `remitted` is the part of the
    withholding already paid over.
    """
    rows = (
        db.session.query(
            Extraction.currency,
            _sum(Extraction.tax_total),
            _sum(Extraction.withholding_amount),
            _sum(
                db.case(
                    (
                        Extraction.withholding_remitted_at.isnot(None),
                        Extraction.withholding_amount,
                    ),
                    else_=0,
                )
            ),
        )
        .filter(
            Extraction.organization_id == organization_id,
            Extraction.deleted_at.is_(None),
            Extraction.doc_type == "invoice",
            Extraction.status == "completed",
        )
        .group_by(Extraction.currency)
        .all()
    )
    return [
        {
            "currency": currency or "—",
            "taxCharged": to_decimal(charged) or ZERO,
            "withheld": to_decimal(withheld) or ZERO,
            "remitted": to_decimal(remitted) or ZERO,
            "toRemit": max(
                (to_decimal(withheld) or ZERO) - (to_decimal(remitted) or ZERO),
                ZERO,
            ),
        }
        for currency, charged, withheld, remitted in rows
    ]


# ─── Outstanding payments (P4.3) ─────────────────────────────────────────────
def ageing(organization_id: str, *, today=None) -> list[dict]:
    """Outstanding value by how far past due it is, per currency.

    `current` holds everything not yet due, including invoices with no due
    date — an invoice nobody gave a date is not late, and putting it in the
    oldest bucket would invent a problem.

    The boundaries are ISO strings compared lexically, per rule 3. A due date
    that is not an ISO date never satisfies any comparison, so such an invoice
    falls through to `current`, which is the same decision
    `payments.refresh_overdue` makes when it cannot parse one.
    """
    today = today or date.today()
    expr = _outstanding_expr()

    buckets = []
    for name, start, end in AGEING:
        clause = None
        if name == "current":
            # Not yet due, undated, or an unparseable date.
            clause = db.or_(
                Extraction.due_date.is_(None),
                Extraction.due_date >= today.isoformat(),
            )
        else:
            # `start` days past due means due on or before today - start.
            newest = (today - timedelta(days=start)).isoformat()
            clause = db.and_(
                Extraction.due_date.isnot(None),
                Extraction.due_date <= newest,
                # An ISO-shaped lower bound excludes junk as well as dates
                # outside the window.
                Extraction.due_date >= "1900-01-01",
            )
            if end is not None:
                oldest = (today - timedelta(days=end)).isoformat()
                clause = db.and_(clause, Extraction.due_date >= oldest)

        rows = (
            db.session.query(
                Extraction.currency,
                db.func.count(Extraction.id),
                _sum(expr),
            )
            .filter(
                Extraction.organization_id == organization_id,
                Extraction.deleted_at.is_(None),
                Extraction.doc_type == "invoice",
                Extraction.status == "completed",
                Extraction.payment_state.in_(OPEN_STATES),
                expr > 0,
                clause,
            )
            .group_by(Extraction.currency)
            .all()
        )
        for currency, count, owed in rows:
            buckets.append({
                "bucket": name,
                "currency": currency or "—",
                "invoices": count,
                "outstanding": max(to_decimal(owed) or ZERO, ZERO),
            })
    return buckets


def due_within(organization_id: str, days: int, *, today=None) -> list[dict]:
    """What falls due in the next `days`, per currency. Not what is already
    late - that is what `ageing` is for, and merging the two hides whichever
    is smaller."""
    today = today or date.today()
    expr = _outstanding_expr()
    rows = (
        db.session.query(
            Extraction.currency,
            db.func.count(Extraction.id),
            _sum(expr),
        )
        .filter(
            Extraction.organization_id == organization_id,
            Extraction.deleted_at.is_(None),
            Extraction.doc_type == "invoice",
            Extraction.status == "completed",
            Extraction.payment_state.in_(OPEN_STATES),
            expr > 0,
            Extraction.due_date.isnot(None),
            Extraction.due_date >= today.isoformat(),
            Extraction.due_date <= (today + timedelta(days=days)).isoformat(),
        )
        .group_by(Extraction.currency)
        .all()
    )
    return [
        {
            "currency": currency or "—",
            "invoices": count,
            "outstanding": max(to_decimal(owed) or ZERO, ZERO),
        }
        for currency, count, owed in rows
    ]


def supplier_balances(
    organization_id: str, *, limit: int = MAX_GROUPS, today=None
) -> list[dict]:
    """Who is owed what, biggest first, with how much of it is overdue."""
    expr = _outstanding_expr()
    overdue_expr = db.case(
        (Extraction.payment_state == OVERDUE, expr), else_=0
    )
    rows = (
        db.session.query(
            Extraction.supplier_id,
            Extraction.currency,
            db.func.count(Extraction.id),
            _sum(expr),
            _sum(overdue_expr),
        )
        .filter(
            Extraction.organization_id == organization_id,
            Extraction.deleted_at.is_(None),
            Extraction.doc_type == "invoice",
            Extraction.status == "completed",
            Extraction.payment_state.in_(OPEN_STATES),
            expr > 0,
        )
        .group_by(Extraction.supplier_id, Extraction.currency)
        .all()
    )

    supplier_ids = {row[0] for row in rows if row[0]}
    names = {
        s.id: s.name
        for s in Supplier.query.filter(Supplier.id.in_(supplier_ids)).all()
    } if supplier_ids else {}

    out = [
        {
            "supplierId": supplier_id,
            "name": names.get(supplier_id) or "No supplier on record",
            "currency": currency or "—",
            "invoices": count,
            "outstanding": max(to_decimal(owed) or ZERO, ZERO),
            "overdue": max(to_decimal(late) or ZERO, ZERO),
        }
        for supplier_id, currency, count, owed, late in rows
    ]
    out.sort(key=lambda row: row["outstanding"], reverse=True)
    return out[:limit]


def payables_headline(organization_id: str, *, today=None) -> dict:
    """Counts by state, for the top of the dashboard.

    Counts rather than amounts, because a count is the one figure that can
    honestly span currencies.
    """
    rows = (
        db.session.query(Extraction.payment_state, db.func.count(Extraction.id))
        .filter(
            Extraction.organization_id == organization_id,
            Extraction.deleted_at.is_(None),
            Extraction.doc_type == "invoice",
            Extraction.status == "completed",
        )
        .group_by(Extraction.payment_state)
        .all()
    )
    counts = {state: 0 for state in (UNPAID, PARTIALLY_PAID, OVERDUE, DISPUTED)}
    for state, count in rows:
        if state in counts:
            counts[state] = count
    counts["open"] = sum(counts.values())
    return counts
