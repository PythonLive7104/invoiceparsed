"""Getting invoices into accounting software, by file. (P5.1)

A live API connection to an accounting system means holding credentials that
can write to a company's books, an integration that cannot be exercised here,
and a provider chosen on the roadmap's guess. This does the part that is the
same either way - **a sync boundary** - without any of those, and works with
whatever the customer's accountant actually uses:

    what do we send  ->  which records may go (and why the rest may not)
    how do we not send it twice  ->  an idempotency guarantee in the database
    did they get it  ->  reconciliation against the system's own report
    what if it failed  ->  void the batch and its records come back

The unit is a **batch**: a file that was produced, kept, and can be tracked.

Seven rules.

1. **Only books-ready invoices are exportable, and the rest say why.** An
   invoice waiting for approval, disagreeing with its purchase order, in
   dispute, or missing a number, date or total does not go into somebody's
   ledger - and "not exported" with no reason is indistinguishable from a bug.
   Every held-back invoice carries the sentence that explains it.

2. **Every bill balances.** Lines are forced to sum to the invoice's net total,
   with a visible adjustment line where the itemised lines do not, so a bill
   never reaches the books at a different total from the invoice it came from.

3. **Idempotency is a constraint, not a check.** See `AccountingExportItem`:
   a unique `live_key` means a record is in at most one standing export. A
   double-click or two racing requests cannot put one invoice in two files,
   because the second insert fails.

4. **Nothing is exported until the accounts are mapped.** A bill line needs an
   expense account, those names are different for every business, and a file
   whose accounts do not exist in the target system is a file the import will
   reject wholesale. No default is invented.

5. **No payment details, ever.** Supplier bank details are never in an export,
   whatever the format or the permission of the person asking.

6. **Spreadsheets are made safe to open.** Text in these files comes out of
   documents anybody can upload, so every cell goes through `export_safety`.

7. **The layouts for other products are as we understand them, and say so.**
   `generic` is ours and exact. The QuickBooks, Xero and Zoho layouts follow
   each product's bill-import template from our best knowledge of it and have
   NOT been verified against a current import screen; they are table-driven so
   a heading that turns out to be wrong is a one-line correction, and the
   screen tells the user to check them before the first import.
"""
import csv
import hashlib
import io
import json
import logging
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

import approvals
from documents import load_document
from export_safety import csv_row
from extensions import db
from models import (
    AccountingAccount,
    AccountingExport,
    AccountingExportItem,
    AccountingSettings,
    ApprovalRule,
    Extraction,
    InvoiceMatch,
    Supplier,
    SupplierPayment,
)
from money import to_decimal
from suppliers import match_key_for

logger = logging.getLogger(__name__)

ZERO = Decimal("0")
CENT = Decimal("0.01")

BILLS, PAYMENTS, VENDORS = "bills", "payments", "vendors"
KINDS = (BILLS, PAYMENTS, VENDORS)

# How many records one file may carry, and how many candidates are examined.
# Bounded because the eligibility check does real work per invoice, and a file
# of tens of thousands of bills is one nobody can eyeball before importing.
MAX_BATCH = 2000
SCAN_LIMIT = 3000
MAX_EXCLUDED_SHOWN = 200
# An adjustment line bigger than this share of the bill is worth a warning.
ADJUSTMENT_WARN = Decimal("0.005")


class AccountingError(Exception):
    def __init__(self, message: str, code: str = "ACCOUNTING_ERROR", status: int = 400):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = status


def q2(value) -> Decimal:
    return (to_decimal(value) or ZERO).quantize(CENT, rounding=ROUND_HALF_UP)


def money_text(value) -> str:
    return f"{q2(value):.2f}"


def qty_text(value) -> str:
    """2 not 2.0000, 2.5 not 2.5000."""
    number = to_decimal(value)
    if number is None:
        return "1"
    text = f"{number.normalize():f}"
    return text if text else "0"


def _iso(value) -> str | None:
    if not isinstance(value, str) or len(value) < 10:
        return None
    try:
        return datetime.fromisoformat(value.strip()[:10]).date().isoformat()
    except ValueError:
        return None


# ─── Settings ────────────────────────────────────────────────────────────────
def settings_for(organization_id: str) -> AccountingSettings:
    found = AccountingSettings.query.filter_by(organization_id=organization_id).first()
    if found is not None:
        return found
    created = AccountingSettings(organization_id=organization_id)
    db.session.add(created)
    db.session.flush()
    return created


def category_key(category) -> str:
    return " ".join(str(category or "").split()).lower()


def account_map(organization_id: str) -> dict:
    return {
        row.category_key: row.account
        for row in AccountingAccount.query.filter_by(
            organization_id=organization_id
        ).all()
    }


def account_for(category, settings, mapping) -> str | None:
    """The account a line is booked against: the category's own, else the
    default, else nothing - and nothing means the export is refused."""
    return mapping.get(category_key(category)) or (settings.default_account or None)


def setup_problems(settings) -> list[str]:
    problems = []
    if not (settings.default_account or "").strip():
        problems.append(
            "Set a default expense account. Every bill line needs one, and the "
            "name has to match your chart of accounts exactly."
        )
    return problems


# ─── Formats ─────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Layout:
    key: str
    label: str
    kinds: tuple
    headers: dict = field(default_factory=dict)      # kind -> [heading, ...]
    bom: bool = False
    # Whether the column headings have been checked against a real import
    # screen. Only our own layout can honestly say yes.
    verified: bool = False
    note: str = ""

    def public(self) -> dict:
        return {
            "key": self.key,
            "label": self.label,
            "kinds": list(self.kinds),
            "verified": self.verified,
            "note": self.note,
        }


GENERIC_BILL = [
    "Bill No", "Vendor", "Bill Date", "Due Date", "Currency", "Terms",
    "Line", "Description", "Quantity", "Unit Amount", "Line Net", "Line VAT",
    "Account", "Tax Code", "Category",
    "Bill Net", "Bill VAT", "Bill Total", "Tax Withheld At Source",
    "Adjustment Line", "Memo", "InvoiceParsed ID",
]
QUICKBOOKS_BILL = [
    "*BillNo", "*Vendor", "*BillDate", "*DueDate", "Terms", "Location", "Memo",
    "*Account", "LineDescription", "*LineAmount", "LineTaxCode", "LineTaxAmount",
    "Currency",
]
XERO_BILL = [
    "*ContactName", "EmailAddress", "POAddressLine1", "POAddressLine2",
    "POAddressLine3", "POAddressLine4", "POCity", "PORegion", "POPostalCode",
    "POCountry", "*InvoiceNumber", "Reference", "*InvoiceDate", "*DueDate",
    "InventoryItemCode", "Description", "*Quantity", "*UnitAmount",
    "*AccountCode", "*TaxType", "TaxAmount", "TrackingName1", "TrackingOption1",
    "TrackingName2", "TrackingOption2", "Currency", "BrandingTheme",
]
ZOHO_BILL = [
    "Bill Date", "Due Date", "Bill#", "Vendor Name", "Currency Code",
    "Exchange Rate", "Account", "Description", "Quantity", "Rate", "Tax Name",
    "Tax Percentage", "Item Total", "Notes",
]
GENERIC_PAYMENT = [
    "Payment Date", "Vendor", "Bill No", "Currency", "Amount Paid", "Method",
    "Reference", "Notes", "Bill Total", "Tax Withheld On Bill",
    "InvoiceParsed Payment ID",
]
GENERIC_VENDOR = [
    "Name", "Contact", "Email", "Phone", "Address", "Country", "Tax ID",
    "Registration Number", "Currency", "Payment Terms", "Entity Type",
    "Exempt From Withholding",
]

_CHECK = (
    "Column headings follow this product's bill-import template as we "
    "understand it and have not been checked against a current import screen. "
    "Compare them before your first import."
)

LAYOUTS = {
    "generic": Layout(
        "generic", "Full detail (CSV)", KINDS,
        headers={BILLS: GENERIC_BILL, PAYMENTS: GENERIC_PAYMENT, VENDORS: GENERIC_VENDOR},
        bom=True, verified=True,
        note="Everything we hold, one row per bill line. Opens cleanly in Excel "
             "and is the right choice when your accountant keys it in.",
    ),
    "quickbooks": Layout(
        "quickbooks", "QuickBooks bills", (BILLS,),
        headers={BILLS: QUICKBOOKS_BILL}, note=_CHECK,
    ),
    "xero": Layout(
        "xero", "Xero bills", (BILLS,),
        headers={BILLS: XERO_BILL}, note=_CHECK,
    ),
    "zoho": Layout(
        "zoho", "Zoho Books bills", (BILLS,),
        headers={BILLS: ZOHO_BILL}, note=_CHECK,
    ),
}


def layout_for(fmt: str, kind: str) -> Layout:
    layout = LAYOUTS.get(fmt)
    if layout is None:
        raise AccountingError("Unknown format.", "UNKNOWN_FORMAT")
    if kind not in KINDS:
        raise AccountingError("Unknown kind of export.", "UNKNOWN_KIND")
    if kind not in layout.kinds:
        raise AccountingError(
            f"{layout.label} can't carry {kind}. Use the full-detail format "
            f"for that.",
            "UNSUPPORTED_COMBINATION",
        )
    return layout


# ─── Bills ───────────────────────────────────────────────────────────────────
@dataclass
class BillLine:
    description: str
    quantity: Decimal
    unit_amount: Decimal
    net: Decimal
    vat: Decimal
    account: str
    tax_code: str
    adjustment: bool = False


@dataclass
class Bill:
    record: Extraction
    vendor: str
    number: str
    bill_date: str
    due_date: str
    currency: str
    terms: str
    memo: str
    category: str | None
    net: Decimal
    vat: Decimal
    total: Decimal
    withheld: Decimal
    lines: list = field(default_factory=list)
    supplier: Supplier | None = None
    notes: list = field(default_factory=list)

    @property
    def adjustment(self) -> Decimal:
        return sum((line.net for line in self.lines if line.adjustment), ZERO)


def _allocate(total: Decimal, weights: list[Decimal]) -> list[Decimal]:
    """Split `total` across `weights` in cents, exactly.

    Proportional, with the rounding remainder pushed onto the last line so the
    pieces always add back up to the whole. Rounding each share independently
    and hoping is how a bill ends up one cent out and fails an import.
    """
    if not weights:
        return []
    weight_sum = sum(weights, ZERO)
    if weight_sum == 0:
        shares = [ZERO] * len(weights)
        shares[0] = total
        return shares
    shares = [q2(total * w / weight_sum) for w in weights]
    shares[-1] = q2(total - sum(shares[:-1], ZERO))
    return shares


def build_bill(record, supplier, settings, mapping, document) -> tuple[Bill | None, list[str]]:
    """Turn one invoice into a bill, or say why it cannot be."""
    reasons: list[str] = []

    number = (record.invoice_number or "").strip()
    if not number:
        reasons.append("It has no invoice number.")
    bill_date = _iso(record.invoice_date)
    if not bill_date:
        reasons.append("Its invoice date is missing or can't be read.")
    vendor = (supplier.name if supplier else record.vendor_name or "").strip()
    if not vendor:
        reasons.append("It has no supplier.")
    total = to_decimal(record.total)
    if total is None or total <= 0:
        reasons.append("Its total is missing or not above zero.")
    currency = (record.currency or "").strip().upper()
    if not currency:
        reasons.append("It has no currency.")
    if reasons:
        return None, reasons

    tax_total = to_decimal(record.tax_total)
    if tax_total is None and isinstance(document, dict):
        tax_total = to_decimal(document.get("tax"))
    vat = q2(tax_total or ZERO)
    if vat < 0 or vat >= q2(total):
        # Tax at or above the whole bill, or negative, is a misread rather than
        # a tax position; booking it would book nonsense.
        return None, ["Its VAT figure doesn't fit its total."]
    net = q2(total) - vat

    category = record.category
    account = account_for(category, settings, mapping)
    if not account:
        return None, ["No account is set for it (and there is no default)."]

    due = _iso(record.due_date)
    notes: list[str] = []
    if not due:
        due = bill_date
        notes.append("Due date isn't stated on the invoice; the invoice date was used.")

    raw_lines = []
    if isinstance(document, dict):
        for item in (document.get("line_items") or [])[:200]:
            if not isinstance(item, dict):
                continue
            amount = to_decimal(item.get("amount"))
            if amount is None:
                continue
            raw_lines.append((
                " ".join(str(item.get("description") or "").split())[:200] or "Item",
                to_decimal(item.get("quantity")),
                to_decimal(item.get("unit_price")),
                amount,
            ))

    if not raw_lines:
        raw_lines = [(f"Invoice {number}", Decimal("1"), net, net)]

    itemised_net = sum((q2(a) for _, _, _, a in raw_lines), ZERO)
    vat_shares = _allocate(vat, [abs(q2(a)) for _, _, _, a in raw_lines])

    vat_code, zero_code = settings.vat_code, settings.zero_code
    lines: list[BillLine] = []
    for (description, qty, unit, amount), line_vat in zip(raw_lines, vat_shares, strict=True):
        amount = q2(amount)
        quantity = qty if (qty is not None and qty > 0) else Decimal("1")
        # Keep the document's own quantity and price only when they agree with
        # its line amount; otherwise one unit at the line amount, which is
        # always internally consistent.
        if unit is not None and q2(quantity * unit) == amount:
            unit_amount = q2(unit)
        else:
            quantity, unit_amount = Decimal("1"), amount
        lines.append(BillLine(
            description, quantity, unit_amount, amount, line_vat, account,
            vat_code if line_vat > 0 else zero_code,
        ))

    difference = net - itemised_net
    if abs(difference) >= CENT:
        # The itemised lines do not add up to the invoice's net total
        # (discounts, shipping, rounding, or a tax-inclusive line column). A
        # bill must equal the invoice, so the gap is made explicit as a line
        # rather than hidden or left to make the import fail.
        lines.append(BillLine(
            "Adjustment (discounts, shipping or other charges not itemised)",
            Decimal("1"), difference, difference, ZERO, account, zero_code,
            adjustment=True,
        ))
        if abs(difference) > q2(total) * ADJUSTMENT_WARN:
            notes.append(
                f"The itemised lines differ from the invoice by "
                f"{money_text(difference)}; an adjustment line was added."
            )

    withheld = q2(record.withholding_amount or ZERO)
    memo = "Exported from InvoiceParsed"
    if withheld > 0:
        memo += f". {money_text(withheld)} tax withheld at source on payment"

    return Bill(
        record=record, vendor=vendor, number=number, bill_date=bill_date,
        due_date=due, currency=currency,
        terms=(supplier.payment_terms if supplier and supplier.payment_terms else "") or "",
        memo=memo, category=category, net=net, vat=vat, total=q2(total),
        withheld=withheld, lines=lines, supplier=supplier, notes=notes,
    ), []


def _rate_text(line: BillLine) -> str:
    if line.net == 0 or line.vat == 0:
        return "0"
    return f"{(line.vat / line.net * 100).quantize(CENT, rounding=ROUND_HALF_UP):f}"


def bill_rows(layout_key: str, bill: Bill):
    """Yield one output row per bill line, in the layout's column order."""
    for index, line in enumerate(bill.lines, start=1):
        if layout_key == "generic":
            yield [
                bill.number, bill.vendor, bill.bill_date, bill.due_date,
                bill.currency, bill.terms, index, line.description,
                qty_text(line.quantity), money_text(line.unit_amount),
                money_text(line.net), money_text(line.vat), line.account,
                line.tax_code, bill.category or "", money_text(bill.net),
                money_text(bill.vat), money_text(bill.total),
                money_text(bill.withheld) if bill.withheld > 0 else "",
                "yes" if line.adjustment else "", bill.memo, bill.record.id,
            ]
        elif layout_key == "quickbooks":
            yield [
                bill.number, bill.vendor, bill.bill_date, bill.due_date,
                bill.terms, "", bill.memo, line.account, line.description,
                money_text(line.net), line.tax_code, money_text(line.vat),
                bill.currency,
            ]
        elif layout_key == "xero":
            supplier = bill.supplier
            yield [
                bill.vendor,
                (supplier.email if supplier and supplier.email else ""),
                "", "", "", "", "", "", "",
                (supplier.country if supplier and supplier.country else ""),
                bill.number, "", bill.bill_date, bill.due_date, "",
                line.description, qty_text(line.quantity),
                money_text(line.unit_amount), line.account, line.tax_code,
                money_text(line.vat), "", "", "", "", bill.currency, "",
            ]
        elif layout_key == "zoho":
            yield [
                bill.bill_date, bill.due_date, bill.number, bill.vendor,
                bill.currency, "1", line.account, line.description,
                qty_text(line.quantity), money_text(line.unit_amount),
                line.tax_code, _rate_text(line), money_text(line.net),
                bill.memo,
            ]


# ─── Eligibility ─────────────────────────────────────────────────────────────
@dataclass
class Candidate:
    record: Extraction
    bill: Bill | None
    reasons: list = field(default_factory=list)
    code: str | None = None     # a machine-readable reason, for the UI


def _live_record_ids(organization_id: str, record_type: str) -> dict:
    rows = (
        db.session.query(AccountingExportItem.record_id, AccountingExport.created_at)
        .join(AccountingExport, AccountingExport.id == AccountingExportItem.export_id)
        .filter(
            AccountingExportItem.organization_id == organization_id,
            AccountingExportItem.record_type == record_type,
            AccountingExportItem.live_key.isnot(None),
        )
        .all()
    )
    return dict(rows)


def _live_bill_keys(organization_id: str) -> set:
    """(vendor key, bill number) for every bill already standing in an export."""
    rows = (
        db.session.query(AccountingExportItem.counterparty, AccountingExportItem.ref)
        .filter(
            AccountingExportItem.organization_id == organization_id,
            AccountingExportItem.record_type == "invoice",
            AccountingExportItem.live_key.isnot(None),
        )
        .all()
    )
    return {(match_key_for(c or ""), (r or "").strip().lower()) for c, r in rows}


def evaluate_bills(organization_id: str, *, limit: int = SCAN_LIMIT) -> dict:
    """Which invoices may go into a bills file, and why the others may not.

    Returns {"eligible": [...], "held": [...], "already": n, "setup": [...],
    "scanned": n}. `held` carries the reason; `already` is a count only,
    because an invoice that is already in a file is not a problem to be shown
    as one.
    """
    settings = settings_for(organization_id)
    mapping = account_map(organization_id)
    live = _live_record_ids(organization_id, "invoice")
    live_numbers = _live_bill_keys(organization_id)

    rows = (
        Extraction.query.filter(
            Extraction.organization_id == organization_id,
            Extraction.deleted_at.is_(None),
            Extraction.doc_type == "invoice",
            Extraction.status == "completed",
        )
        .order_by(Extraction.invoice_date.asc(), Extraction.created_at.asc())
        .limit(limit)
        .all()
    )

    supplier_ids = {r.supplier_id for r in rows if r.supplier_id}
    suppliers = {
        s.id: s
        for s in Supplier.query.filter(Supplier.id.in_(supplier_ids)).all()
    } if supplier_ids else {}

    blocked = {
        m.extraction_id
        for m in InvoiceMatch.query.filter(
            InvoiceMatch.organization_id == organization_id,
            InvoiceMatch.status != InvoiceMatch.REJECTED,
            InvoiceMatch.blocking_count > 0,
            InvoiceMatch.overridden_at.is_(None),
        ).all()
    }

    eligible: list[Candidate] = []
    held: list[Candidate] = []
    already = 0
    seen_numbers: set = set(live_numbers)

    for record in rows:
        if record.id in live:
            already += 1
            continue

        hold = _hold_reason(record, blocked)
        if hold is not None:
            held.append(Candidate(record, None, [hold[1]], hold[0]))
            continue

        document = None
        try:
            document = load_document(record)
        except Exception:   # an unreadable payload is reported, not fatal
            logger.exception("accounting export: unreadable document %s", record.id)
        supplier = suppliers.get(record.supplier_id)

        bill, reasons = build_bill(record, supplier, settings, mapping, document)
        if bill is not None:
            key = (match_key_for(bill.vendor), bill.number.lower())
            if key in seen_numbers:
                held.append(Candidate(
                    record, None,
                    [f"Another bill numbered {bill.number} from {bill.vendor} "
                     "is already in an export or earlier in this one."],
                    "duplicate_number",
                ))
                continue
            seen_numbers.add(key)
            eligible.append(Candidate(record, bill))
        else:
            held.append(Candidate(record, None, reasons, "incomplete"))

    return {
        "eligible": eligible,
        "held": held,
        "already": already,
        "setup": setup_problems(settings),
        "scanned": len(rows),
    }


def _hold_reason(record, blocked_ids: set):
    """(code, sentence) if this invoice must not reach the books yet."""
    if record.disputed_at is not None:
        return "disputed", "It is in dispute."
    if record.id in blocked_ids:
        return "mismatch", ("It disagrees with its purchase order and nobody "
                            "has accepted the difference.")
    if record.validation_status == "invalid":
        return "invalid", "It failed validation and needs review first."

    if record.approval_state != "approved":
        try:
            rule = approvals.find_rule(
                record.organization_id, ApprovalRule.INVOICE,
                approvals.invoice_facts(record),
            )
        except Exception:
            logger.exception("accounting export: approval lookup failed for %s", record.id)
            rule = None
        if rule is not None:
            if record.approval_state == "rejected":
                return "rejected", "It was rejected in approval."
            return "needs_approval", "It needs approval before it is booked."
    return None


# ─── Payments and vendors ────────────────────────────────────────────────────
def evaluate_payments(organization_id: str, *, limit: int = SCAN_LIMIT) -> dict:
    live = _live_record_ids(organization_id, "payment")
    rows = (
        db.session.query(SupplierPayment, Extraction)
        .join(Extraction, Extraction.id == SupplierPayment.extraction_id)
        .filter(
            SupplierPayment.organization_id == organization_id,
            SupplierPayment.voided_at.is_(None),
            Extraction.deleted_at.is_(None),
        )
        .order_by(SupplierPayment.paid_on.asc(), SupplierPayment.created_at.asc())
        .limit(limit)
        .all()
    )
    eligible, already = [], 0
    for payment, invoice in rows:
        if payment.id in live:
            already += 1
            continue
        eligible.append((payment, invoice))
    return {"eligible": eligible, "held": [], "already": already,
            "setup": [], "scanned": len(rows)}


def evaluate_vendors(organization_id: str, *, limit: int = SCAN_LIMIT) -> dict:
    live = _live_record_ids(organization_id, "supplier")
    rows = (
        Supplier.query.filter(
            Supplier.organization_id == organization_id,
            Supplier.status == "active",
        )
        .order_by(Supplier.name.asc())
        .limit(limit)
        .all()
    )
    eligible, already = [], 0
    for supplier in rows:
        if supplier.id in live:
            already += 1
            continue
        eligible.append(supplier)
    return {"eligible": eligible, "held": [], "already": already,
            "setup": [], "scanned": len(rows)}


def evaluate(organization_id: str, kind: str) -> dict:
    if kind == BILLS:
        return evaluate_bills(organization_id)
    if kind == PAYMENTS:
        return evaluate_payments(organization_id)
    if kind == VENDORS:
        return evaluate_vendors(organization_id)
    raise AccountingError("Unknown kind of export.", "UNKNOWN_KIND")


def preview(organization_id: str, kind: str) -> dict:
    """A summary of what an export would contain, without making one."""
    result = evaluate(organization_id, kind)
    eligible = result["eligible"]

    totals: dict[str, Decimal] = defaultdict(lambda: ZERO)
    adjustments = 0
    sample = []
    for item in eligible[:MAX_BATCH]:
        if kind == BILLS:
            bill = item.bill
            totals[bill.currency] += bill.total
            if bill.adjustment != 0:
                adjustments += 1
            sample.append({
                "id": item.record.id, "ref": bill.number, "counterparty": bill.vendor,
                "amount": money_text(bill.total), "currency": bill.currency,
                "date": bill.bill_date, "notes": bill.notes,
            })
        elif kind == PAYMENTS:
            payment, invoice = item
            totals[payment.currency or invoice.currency or "—"] += (
                to_decimal(payment.amount) or ZERO
            )
            sample.append({
                "id": payment.id, "ref": payment.reference or invoice.invoice_number,
                "counterparty": invoice.vendor_name, "amount": money_text(payment.amount),
                "currency": payment.currency or invoice.currency,
                "date": payment.paid_on, "notes": [],
            })
        else:
            sample.append({
                "id": item.id, "ref": item.name, "counterparty": item.name,
                "amount": None, "currency": item.currency, "date": None, "notes": [],
            })

    held = [
        {"id": c.record.id, "ref": c.record.invoice_number or c.record.file_name,
         "counterparty": c.record.vendor_name, "code": c.code,
         "reasons": c.reasons}
        for c in result["held"][:MAX_EXCLUDED_SHOWN]
    ]
    return {
        "kind": kind,
        "ready": not result["setup"],
        "setup": result["setup"],
        "count": min(len(eligible), MAX_BATCH),
        "moreAfterLimit": max(0, len(eligible) - MAX_BATCH),
        "totals": {c: money_text(a) for c, a in sorted(totals.items())},
        "adjustments": adjustments,
        "records": sample,
        "held": held,
        "heldCount": len(result["held"]),
        "alreadyExported": result["already"],
        "scanned": result["scanned"],
    }


# ─── Rendering ───────────────────────────────────────────────────────────────
def _write(headers, rows) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(headers)
    for row in rows:
        writer.writerow(csv_row(row))
    return out.getvalue()


def _payment_rows(items):
    for payment, invoice in items:
        yield [
            _iso(payment.paid_on) or (payment.paid_on or ""),
            invoice.vendor_name or "", invoice.invoice_number or "",
            payment.currency or invoice.currency or "",
            money_text(payment.amount), payment.method or "",
            payment.reference or "", payment.notes or "",
            money_text(invoice.total),
            money_text(invoice.withholding_amount)
            if (to_decimal(invoice.withholding_amount) or ZERO) > 0 else "",
            payment.id,
        ]


def _vendor_rows(suppliers):
    # Deliberately no bank columns, whatever the permission of the person
    # asking. Payment details are the highest-value data in the product and a
    # CSV on a laptop is the least controlled place for them.
    for s in suppliers:
        yield [
            s.name, s.contact_name or "", s.email or "", s.phone or "",
            s.address or "", s.country or "", s.tax_id or "",
            s.registration_number or "", s.currency or "", s.payment_terms or "",
            s.tax_entity_type or "", "yes" if s.withholding_exempt else "",
        ]


def render(layout: Layout, kind: str, eligible) -> str:
    headers = layout.headers[kind]
    if kind == BILLS:
        rows = (r for c in eligible for r in bill_rows(layout.key, c.bill))
    elif kind == PAYMENTS:
        rows = _payment_rows(eligible)
    else:
        rows = _vendor_rows(eligible)
    return _write(headers, rows)


def filename_for(kind: str, fmt: str, now=None) -> str:
    stamp = (now or datetime.utcnow()).strftime("%Y%m%d-%H%M")
    return f"invoiceparsed-{kind}-{fmt}-{stamp}.csv"


def encoded(export: AccountingExport) -> bytes:
    """The bytes to download: what was exported, byte for byte."""
    layout = LAYOUTS.get(export.format)
    text = export.content
    return (("﻿" if layout and layout.bom else "") + text).encode("utf-8")


def _entry_id(kind: str, entry) -> str:
    """The id a client uses to pick this entry: the invoice, payment or
    supplier it stands for."""
    if kind == BILLS:
        return entry.record.id
    if kind == PAYMENTS:
        return entry[0].id
    return entry.id


# ─── Creating a batch ────────────────────────────────────────────────────────
def create_export(organization_id, user_id, *, kind, fmt, ids=None) -> dict:
    """Produce a file, record it, and take the records out of circulation.

    Everything happens in one transaction. If another request got there first
    the unique `live_key` rejects ours and nothing is written - which is the
    behaviour wanted, and why there is no separate "has this been exported?"
    check to race.
    """
    from sqlalchemy.exc import IntegrityError

    layout = layout_for(fmt, kind)
    result = evaluate(organization_id, kind)

    if result["setup"]:
        raise AccountingError(" ".join(result["setup"]), "SETUP_REQUIRED")

    eligible = result["eligible"]
    skipped = []
    if ids is not None:
        wanted = {str(i) for i in ids}
        by_id = {_entry_id(kind, c): c for c in eligible}
        skipped = sorted(wanted - set(by_id))
        eligible = [by_id[i] for i in by_id if i in wanted]
    eligible = eligible[:MAX_BATCH]

    if not eligible:
        raise AccountingError(
            "There is nothing to export. Everything that can go has already "
            "been exported, or is being held back.",
            "NOTHING_TO_EXPORT",
        )

    content = render(layout, kind, eligible)
    totals: dict[str, Decimal] = defaultdict(lambda: ZERO)
    items = []

    for entry in eligible:
        if kind == BILLS:
            bill = entry.bill
            totals[bill.currency] += bill.total
            items.append(("invoice", bill.record.id, bill.number, bill.vendor,
                          bill.total, bill.currency))
        elif kind == PAYMENTS:
            payment, invoice = entry
            currency = payment.currency or invoice.currency
            totals[currency or "—"] += to_decimal(payment.amount) or ZERO
            items.append(("payment", payment.id,
                          payment.reference or invoice.invoice_number,
                          invoice.vendor_name, to_decimal(payment.amount), currency))
        else:
            items.append(("supplier", entry.id, entry.name, entry.name, None,
                          entry.currency))

    sha = hashlib.sha256(
        (("﻿" if layout.bom else "") + content).encode("utf-8")
    ).hexdigest()

    export = AccountingExport(
        organization_id=organization_id, kind=kind, format=fmt,
        status=AccountingExport.EXPORTED, record_count=len(items),
        totals=json.dumps({c: money_text(a) for c, a in sorted(totals.items())}),
        filename=filename_for(kind, fmt), file_sha256=sha, content=content,
        created_by_user_id=user_id,
    )
    db.session.add(export)
    db.session.flush()

    for record_type, record_id, ref, counterparty, amount, currency in items:
        db.session.add(AccountingExportItem(
            export_id=export.id, organization_id=organization_id,
            record_type=record_type, record_id=record_id,
            ref=(ref or "")[:200], counterparty=(counterparty or "")[:200],
            amount=amount, currency=currency,
            status=AccountingExportItem.EXPORTED,
            live_key=f"{record_type}:{record_id}",
        ))
    try:
        db.session.flush()
    except IntegrityError as exc:
        db.session.rollback()
        raise AccountingError(
            "Some of those were exported a moment ago by somebody else. "
            "Refresh and try again.",
            "ALREADY_EXPORTED", 409,
        ) from exc

    return {"export": export, "skipped": skipped,
            "moreAfterLimit": max(0, len(result["eligible"]) - MAX_BATCH)}


# ─── The life of a batch ─────────────────────────────────────────────────────
def confirm(export: AccountingExport, user_id) -> None:
    if export.status == AccountingExport.VOIDED:
        raise AccountingError("A voided export can't be confirmed.", "VOIDED")
    if export.status == AccountingExport.CONFIRMED:
        return
    export.status = AccountingExport.CONFIRMED
    export.confirmed_at = datetime.utcnow()
    export.confirmed_by_user_id = user_id
    for item in AccountingExportItem.query.filter_by(
        export_id=export.id, status=AccountingExportItem.EXPORTED
    ).all():
        item.status = AccountingExportItem.CONFIRMED


def void(export: AccountingExport, user_id, reason: str) -> int:
    """Take a batch back, handing its records to the next export.

    Requires a reason: voiding says "the books and this file disagree", and
    that is worth one sentence from whoever knows why.
    """
    if export.status == AccountingExport.VOIDED:
        raise AccountingError("That export is already voided.", "ALREADY_VOIDED")
    reason = (reason or "").strip()
    if not reason:
        raise AccountingError("Say why it is being voided.", "REASON_REQUIRED")

    export.status = AccountingExport.VOIDED
    export.voided_at = datetime.utcnow()
    export.voided_by_user_id = user_id
    export.void_reason = reason[:300]

    released = 0
    for item in AccountingExportItem.query.filter_by(export_id=export.id).all():
        if item.live_key is not None:
            item.live_key = None
            released += 1
    return released


# ─── Reconciliation ──────────────────────────────────────────────────────────
_NUMBER_HEADINGS = (
    "billno", "billnumber", "bill#", "billno.", "invoicenumber", "invoiceno",
    "invoice#", "number", "reference", "ref", "docnumber", "num", "no", "bill",
)
_VENDOR_HEADINGS = ("vendor", "vendorname", "supplier", "suppliername",
                    "contact", "contactname", "name", "payee")


def _squash(text) -> str:
    return re.sub(r"[^a-z0-9#.]", "", str(text or "").lower().lstrip("*"))


def _norm_number(text) -> str:
    return re.sub(r"\s+", "", str(text or "")).lower()


def parse_report(text: str) -> list[tuple[str, str]]:
    """Pull (bill number, vendor) pairs out of an accounting system's report.

    Tolerant of heading names and column order - every system calls it
    something different - and strict about what it cannot find: a report with
    no recognisable bill-number column raises, rather than reconciling against
    nothing and reporting that every bill is missing.
    """
    try:
        sample = text[:4096]
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(io.StringIO(text), dialect)
    rows = [r for r in reader if any((c or "").strip() for c in r)]
    if len(rows) < 2:
        raise AccountingError("That file has no rows to compare.", "EMPTY_REPORT")

    headings = [_squash(h) for h in rows[0]]
    number_col = next(
        (headings.index(h) for h in _NUMBER_HEADINGS if h in headings), None
    )
    if number_col is None:
        raise AccountingError(
            "Couldn't find a bill number column. Use a report that lists bills "
            "with their numbers (a column headed Bill No, Bill Number, "
            "Invoice Number or Reference).",
            "NO_NUMBER_COLUMN",
        )
    vendor_col = next(
        (headings.index(h) for h in _VENDOR_HEADINGS if h in headings), None
    )

    out = []
    for row in rows[1:]:
        if number_col >= len(row):
            continue
        number = _norm_number(row[number_col])
        if not number:
            continue
        vendor = row[vendor_col] if vendor_col is not None and vendor_col < len(row) else ""
        out.append((number, match_key_for(vendor or "")))
    return out


def reconcile(export: AccountingExport, report_text: str) -> dict:
    """Compare what was exported with what the accounting system reports.

    Bills only: they are the thing with a stable, human-visible number to
    compare. An item found is marked confirmed; one NOT found is marked
    missing and released for the next export (its `live_key` is cleared) -
    which is the failure queue: the rows an import silently dropped come back
    as exportable instead of being lost.
    """
    if export.kind != BILLS:
        raise AccountingError(
            "Only a bills export can be reconciled against a report.",
            "NOT_BILLS",
        )
    if export.status == AccountingExport.VOIDED:
        raise AccountingError("A voided export can't be reconciled.", "VOIDED")

    pairs = parse_report(report_text)
    by_number: dict[str, set] = defaultdict(set)
    for number, vendor_key in pairs:
        by_number[number].add(vendor_key)

    items = AccountingExportItem.query.filter_by(
        export_id=export.id, record_type="invoice"
    ).all()

    found = missing = 0
    missing_refs = []
    exported_numbers = set()
    for item in items:
        number = _norm_number(item.ref)
        exported_numbers.add(number)
        vendors = by_number.get(number)
        present = vendors is not None and (
            # With a vendor column, the vendor has to agree too: two suppliers
            # can legitimately both send "INV-001".
            not (vendors - {""}) or match_key_for(item.counterparty or "") in vendors
        )
        if present:
            found += 1
            if item.status == AccountingExportItem.EXPORTED:
                item.status = AccountingExportItem.CONFIRMED
        else:
            missing += 1
            item.status = AccountingExportItem.MISSING
            item.live_key = None
            missing_refs.append(item.ref)

    unexpected = len([n for n in by_number if n not in exported_numbers])
    summary = {
        "found": found, "missing": missing, "unexpected": unexpected,
        "missingRefs": missing_refs[:100],
        "reportRows": len(pairs),
    }
    export.reconciled_at = datetime.utcnow()
    export.reconcile_summary = json.dumps(summary)
    if missing == 0 and export.status == AccountingExport.EXPORTED:
        export.status = AccountingExport.CONFIRMED
        export.confirmed_at = datetime.utcnow()
    return summary


def live_status(organization_id: str) -> dict:
    """How much is outstanding, for the top of the screen."""
    rows = (
        db.session.query(AccountingExport.status, db.func.count(AccountingExport.id))
        .filter(AccountingExport.organization_id == organization_id)
        .group_by(AccountingExport.status)
        .all()
    )
    counts = {s: 0 for s in AccountingExport.STATUSES}
    for status, count in rows:
        if status in counts:
            counts[status] = count
    return counts
