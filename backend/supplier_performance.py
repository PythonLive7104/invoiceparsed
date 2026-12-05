"""How a supplier has actually behaved. (P4.2)

What you buy, what you owe, whether they bill you correctly, and whether you
pay them on time — because that last one is a question about *us*, and a
supplier scorecard that only grades the supplier is a scorecard nobody should
trust. A supplier whose invoices are always late to be paid and whose prices
then creep up is describing a relationship, not a delinquency.

Four rules.

1. **Per currency, never summed across them.** As everywhere else: one total
   spanning NGN and USD is meaningless and looks authoritative.

2. **Say what was measured, and over what.** Every figure arrives with the
   number of invoices behind it. "Average invoice 2.4m" from three documents
   is a different claim from the same figure out of two hundred, and a
   scorecard that hides the sample size invites a decision the data cannot
   support.

3. **Price movements are reported, not judged.** A unit price that doubled may
   be a currency move, a different grade of the same item, or a smaller order
   losing a discount. The finding names the first price, the last price and
   how many times it was seen; it does not call the supplier anything.

4. **Our lateness is measured too.** Days-to-pay is computed against the due
   date and reported alongside the supplier's own figures, in the same
   scorecard, deliberately.
"""
import logging
from datetime import date, datetime
from decimal import Decimal

from extensions import db
from models import Extraction, InvoiceMatch, Supplier, SupplierPayment
from money import to_decimal
from payments import DISPUTED, OPEN_STATES, OVERDUE, PAID
from po_matching import normalize_item

logger = logging.getLogger(__name__)

ZERO = Decimal("0")

# Price history is read out of the stored documents, so it is capped. Two
# hundred invoices is more history than any price trend needs and keeps the
# page from reading a thousand payloads.
PRICE_SCAN_LIMIT = 200
# An item needs this many sightings before a change between the first and the
# last is a trend rather than two data points.
MIN_PRICE_OBSERVATIONS = 3
# And the change has to be this large to be worth a line on the page.
PRICE_MOVE_PERCENT = Decimal("10")
MAX_PRICE_ROWS = 15

LEAGUE_LIMIT = 100


def _invoices(organization_id, supplier_id=None):
    query = Extraction.query.filter(
        Extraction.organization_id == organization_id,
        Extraction.deleted_at.is_(None),
        Extraction.doc_type == "invoice",
        Extraction.status == "completed",
    )
    if supplier_id is not None:
        query = query.filter(Extraction.supplier_id == supplier_id)
    return query


def _outstanding_expr():
    return (
        db.func.coalesce(Extraction.total, 0)
        - db.func.coalesce(Extraction.amount_paid, 0)
        - db.func.coalesce(Extraction.withholding_amount, 0)
    )


def _parse_date(value):
    if not isinstance(value, str) or len(value) < 10:
        return None
    try:
        return datetime.fromisoformat(value[:10]).date()
    except ValueError:
        return None


# ─── Volume and position ─────────────────────────────────────────────────────
def volume(organization_id: str, supplier_id: str) -> list[dict]:
    """What has been invoiced, per currency, with the sample size."""
    rows = (
        db.session.query(
            Extraction.currency,
            db.func.count(Extraction.id),
            db.func.sum(Extraction.total, type_=db.Numeric(18, 4)),
            db.func.avg(Extraction.total),
            db.func.max(Extraction.total),
        )
        .filter(
            Extraction.organization_id == organization_id,
            Extraction.supplier_id == supplier_id,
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
            "invoices": count,
            "invoiced": to_decimal(total) or ZERO,
            "average": (to_decimal(average) or ZERO).quantize(Decimal("0.01")),
            "largest": to_decimal(largest) or ZERO,
        }
        for currency, count, total, average, largest in rows
    ]


def position(organization_id: str, supplier_id: str) -> list[dict]:
    """What is still owed to them, and how much of it is late."""
    expr = _outstanding_expr()
    rows = (
        db.session.query(
            Extraction.currency,
            db.func.sum(expr, type_=db.Numeric(18, 4)),
            db.func.sum(
                db.case((Extraction.payment_state == OVERDUE, expr), else_=0),
                type_=db.Numeric(18, 4),
            ),
            db.func.count(Extraction.id),
        )
        .filter(
            Extraction.organization_id == organization_id,
            Extraction.supplier_id == supplier_id,
            Extraction.deleted_at.is_(None),
            Extraction.doc_type == "invoice",
            Extraction.status == "completed",
            Extraction.payment_state.in_(OPEN_STATES),
            expr > 0,
        )
        .group_by(Extraction.currency)
        .all()
    )
    return [
        {
            "currency": currency or "—",
            "outstanding": max(to_decimal(owed) or ZERO, ZERO),
            "overdue": max(to_decimal(late) or ZERO, ZERO),
            "openInvoices": count,
        }
        for currency, owed, late, count in rows
    ]


def cadence(organization_id: str, supplier_id: str, *, today=None) -> dict:
    """How often they invoice, derived from the dates on the documents.

    Only ISO-shaped dates count. A supplier whose dates cannot be read has no
    cadence rather than a guessed one.
    """
    today = today or date.today()
    rows = (
        _invoices(organization_id, supplier_id)
        .filter(
            Extraction.invoice_date.isnot(None),
            Extraction.invoice_date.like("____-__-__%"),
        )
        .with_entities(Extraction.invoice_date)
        .all()
    )
    dates = sorted(d for (d,) in rows if _parse_date(d) is not None)
    if not dates:
        return {
            "firstInvoice": None, "lastInvoice": None,
            "datedInvoices": 0, "activeMonths": 0, "invoicesPerMonth": None,
        }

    first = _parse_date(dates[0])
    last = _parse_date(dates[-1])
    months = max(
        1,
        (last.year - first.year) * 12 + (last.month - first.month) + 1,
    )
    per_month = (Decimal(len(dates)) / Decimal(months)).quantize(Decimal("0.1"))
    return {
        "firstInvoice": first.isoformat(),
        "lastInvoice": last.isoformat(),
        "datedInvoices": len(dates),
        "activeMonths": months,
        "invoicesPerMonth": per_month,
    }


def payment_record(organization_id: str, supplier_id: str) -> dict:
    """How WE have paid them: on time, late, and by how much.

    Measured from the due date on the invoice to the date of the payment that
    settled it, which is the only honest reading - the day the money left is
    the day they were paid, whatever our ledger says about when it was
    recorded.

    A deliberate asymmetry in the scorecard: this is the one block that grades
    the buyer rather than the supplier, and leaving it out would make the page
    a weapon rather than a record.
    """
    rows = (
        db.session.query(Extraction.id, Extraction.due_date)
        .filter(
            Extraction.organization_id == organization_id,
            Extraction.supplier_id == supplier_id,
            Extraction.deleted_at.is_(None),
            Extraction.doc_type == "invoice",
            Extraction.status == "completed",
            Extraction.payment_state == PAID,
            Extraction.due_date.isnot(None),
            Extraction.due_date.like("____-__-__%"),
        )
        .limit(PRICE_SCAN_LIMIT)
        .all()
    )
    settled = dict(rows)
    if not settled:
        return {
            "settledInvoices": 0, "measured": 0, "onTime": 0, "late": 0,
            "averageDaysLate": None, "worstDaysLate": None,
        }

    payments = (
        db.session.query(
            SupplierPayment.extraction_id,
            db.func.max(SupplierPayment.paid_on),
        )
        .filter(
            SupplierPayment.organization_id == organization_id,
            SupplierPayment.extraction_id.in_(settled.keys()),
            SupplierPayment.voided_at.is_(None),
            SupplierPayment.paid_on.isnot(None),
        )
        .group_by(SupplierPayment.extraction_id)
        .all()
    )

    on_time = late = 0
    lateness: list[int] = []
    for eid, paid_on in payments:
        due = _parse_date(settled.get(eid))
        when = _parse_date(paid_on)
        if due is None or when is None:
            continue
        days = (when - due).days
        if days > 0:
            late += 1
            lateness.append(days)
        else:
            on_time += 1

    measured = on_time + late
    return {
        "settledInvoices": len(settled),
        "measured": measured,
        "onTime": on_time,
        "late": late,
        "averageDaysLate": (
            round(sum(lateness) / len(lateness)) if lateness else None
        ),
        "worstDaysLate": max(lateness) if lateness else None,
    }


def billing_accuracy(organization_id: str, supplier_id: str) -> dict:
    """Whether their invoices agree with the orders they bill.

    Counts P2.3's verdicts rather than recomputing the comparison. An
    overridden discrepancy is still counted as a discrepancy here, unlike on
    the anomaly screen: somebody accepting a difference in writing settles
    whether to pay it, not whether the invoice was right.
    """
    rows = (
        db.session.query(
            InvoiceMatch.outcome,
            db.func.count(InvoiceMatch.id),
        )
        .select_from(InvoiceMatch)
        .join(Extraction, Extraction.id == InvoiceMatch.extraction_id)
        .filter(
            InvoiceMatch.organization_id == organization_id,
            InvoiceMatch.status != InvoiceMatch.REJECTED,
            Extraction.supplier_id == supplier_id,
            Extraction.deleted_at.is_(None),
        )
        .group_by(InvoiceMatch.outcome)
        .all()
    )
    counts = dict(rows)
    matched = counts.get(InvoiceMatch.MATCHED, 0)
    discrepancies = counts.get(InvoiceMatch.DISCREPANCY, 0)
    failed = counts.get(InvoiceMatch.FAILED, 0)
    total = matched + discrepancies + failed

    disputes = (
        _invoices(organization_id, supplier_id)
        .filter(Extraction.disputed_at.isnot(None))
        .order_by(None)
        .count()
    )

    return {
        "matchedInvoices": total,
        "clean": matched,
        "discrepancies": discrepancies,
        "unmatchable": failed,
        "discrepancyRate": (
            round(discrepancies * 100 / total) if total else None
        ),
        "disputes": disputes,
    }


# ─── Prices ──────────────────────────────────────────────────────────────────
def price_history(organization_id: str, supplier_id: str) -> list[dict]:
    """What they charged per item, first seen against last seen.

    Read out of the stored documents rather than from a column, because line
    items have never been one - so this is capped and only ever runs for a
    single supplier's own page, never for a list.

    Reports; does not judge. A unit price that doubled may be a currency move,
    a different grade of the same item, or a smaller order losing its
    discount. The row names the two prices and how many times the item was
    seen, and leaves the conclusion to somebody who knows which.
    """
    from documents import load_document

    rows = (
        _invoices(organization_id, supplier_id)
        .filter(
            Extraction.invoice_date.isnot(None),
            Extraction.invoice_date.like("____-__-__%"),
        )
        .order_by(Extraction.invoice_date.asc())
        .limit(PRICE_SCAN_LIMIT)
        .all()
    )

    # description key -> {label, currency, observations: [(date, price)]}
    seen: dict[str, dict] = {}
    for row in rows:
        try:
            document = load_document(row)
        except Exception:
            continue
        if not isinstance(document, dict):
            continue
        for line in document.get("line_items") or []:
            if not isinstance(line, dict):
                continue
            label = (line.get("description") or "").strip()
            key = normalize_item(label)
            price = to_decimal(line.get("unit_price"))
            if not key or price is None or price <= 0:
                continue
            bucket = seen.setdefault(key, {
                "label": label[:120],
                "currency": row.currency,
                "observations": [],
            })
            bucket["observations"].append((row.invoice_date, price))

    out = []
    for bucket in seen.values():
        points = bucket["observations"]
        if len(points) < MIN_PRICE_OBSERVATIONS:
            continue
        first_price = points[0][1]
        last_price = points[-1][1]
        if first_price <= 0:
            continue
        change = ((last_price - first_price) / first_price * 100).quantize(
            Decimal("0.1")
        )
        if abs(change) < PRICE_MOVE_PERCENT:
            continue
        prices = [p for _, p in points]
        out.append({
            "item": bucket["label"],
            "currency": bucket["currency"] or "—",
            "observations": len(points),
            "firstSeen": points[0][0],
            "lastSeen": points[-1][0],
            "firstPrice": first_price,
            "lastPrice": last_price,
            "lowest": min(prices),
            "highest": max(prices),
            "changePercent": change,
        })
    out.sort(key=lambda row: abs(row["changePercent"]), reverse=True)
    return out[:MAX_PRICE_ROWS]


# ─── Assembly ────────────────────────────────────────────────────────────────
def notes_for(scorecard: dict) -> list[dict]:
    """Plain observations about the scorecard, in the vocabulary P4.4 uses.

    Observations, not accusations: each one says what was measured and over
    how many invoices, and none of them concludes anything about anybody.
    """
    out = []
    accuracy = scorecard["billing"]
    if accuracy["matchedInvoices"] >= 5 and (accuracy["discrepancyRate"] or 0) >= 30:
        out.append({
            "code": "recurring_discrepancies",
            "label": "financial discrepancy",
            "message": (
                f"{accuracy['discrepancies']} of {accuracy['matchedInvoices']} "
                "invoices matched to an order disagreed with it. Worth asking "
                "whether the agreed prices are still what both sides think "
                "they are."
            ),
        })

    for row in scorecard["prices"]:
        if row["changePercent"] >= PRICE_MOVE_PERCENT:
            out.append({
                "code": "price_movement",
                "label": "unusual activity",
                "message": (
                    f"\"{row['item']}\" went from {row['firstPrice']} to "
                    f"{row['lastPrice']} {row['currency']} across "
                    f"{row['observations']} invoices "
                    f"({row['firstSeen']} to {row['lastSeen']}), "
                    f"{row['changePercent']}%."
                ),
            })

    payment = scorecard["payment"]
    if payment["measured"] >= 5 and payment["late"] * 2 > payment["measured"]:
        out.append({
            "code": "we_pay_late",
            "label": "unusual activity",
            "message": (
                f"We paid {payment['late']} of {payment['measured']} settled "
                f"invoices after their due date, on average "
                f"{payment['averageDaysLate']} days late. This one is about "
                "us, not them."
            ),
        })
    return out


def scorecard(organization_id: str, supplier_id: str, *, today=None) -> dict | None:
    supplier = Supplier.query.filter_by(
        id=supplier_id, organization_id=organization_id
    ).first()
    if supplier is None:
        return None

    card = {
        "supplier": {
            "id": supplier.id,
            "name": supplier.name,
            "status": supplier.status,
            "currency": supplier.currency,
            "paymentTerms": supplier.payment_terms,
        },
        "volume": volume(organization_id, supplier_id),
        "position": position(organization_id, supplier_id),
        "cadence": cadence(organization_id, supplier_id, today=today),
        "payment": payment_record(organization_id, supplier_id),
        "billing": billing_accuracy(organization_id, supplier_id),
        "prices": price_history(organization_id, supplier_id),
    }
    card["notes"] = notes_for(card)
    return card


def league(organization_id: str, *, limit: int = LEAGUE_LIMIT) -> list[dict]:
    """Every supplier, with the figures that come out of columns.

    Price history is deliberately absent: it means reading every stored
    document, which is defensible for one supplier's own page and not for a
    list of a hundred.
    """
    rows = (
        db.session.query(
            Extraction.supplier_id,
            Extraction.currency,
            db.func.count(Extraction.id),
            db.func.sum(Extraction.total, type_=db.Numeric(18, 4)),
            db.func.avg(Extraction.total),
            db.func.sum(_outstanding_expr(), type_=db.Numeric(18, 4)),
            db.func.sum(
                db.case((Extraction.payment_state == OVERDUE, 1), else_=0)
            ),
            db.func.sum(
                db.case((Extraction.payment_state == DISPUTED, 1), else_=0)
            ),
            db.func.max(Extraction.invoice_date),
        )
        .filter(
            Extraction.organization_id == organization_id,
            Extraction.supplier_id.isnot(None),
            Extraction.deleted_at.is_(None),
            Extraction.doc_type == "invoice",
            Extraction.status == "completed",
        )
        .group_by(Extraction.supplier_id, Extraction.currency)
        .limit(limit)
        .all()
    )
    if not rows:
        return []

    names = {
        s.id: s.name
        for s in Supplier.query.filter(
            Supplier.id.in_({row[0] for row in rows})
        ).all()
    }

    out = [
        {
            "supplierId": supplier_id,
            "name": names.get(supplier_id) or "Unknown supplier",
            "currency": currency or "—",
            "invoices": count,
            "invoiced": to_decimal(total) or ZERO,
            "average": (to_decimal(average) or ZERO).quantize(Decimal("0.01")),
            "outstanding": max(to_decimal(owed) or ZERO, ZERO),
            "overdueInvoices": int(overdue or 0),
            "disputes": int(disputed or 0),
            "lastInvoice": last_date,
        }
        for (supplier_id, currency, count, total, average, owed, overdue,
             disputed, last_date) in rows
    ]
    out.sort(key=lambda row: row["invoiced"], reverse=True)
    return out
