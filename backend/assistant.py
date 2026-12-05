"""The AI financial assistant. (P4.5)

Ask a question in plain English, get an answer that is built from your own
records. The shape of the thing matters more than the model behind it, so this
module is organised around what the model is NOT allowed to do.

**The model never gets the database.** It does exactly two jobs, and neither
involves data it could misuse:

1. *Choose.* Given only the question, pick ONE operation from a fixed
   catalogue and fill in its parameters. It sees operation names and what they
   mean. It sees no rows, no suppliers, no amounts.
2. *Phrase.* Optionally, given the already-computed result, write a sentence
   or two about it.

Every figure that reaches a screen is computed by the same SQL engines the
reports use (`analytics`, `anomalies`, `supplier_performance`), scoped to the
organization, in code somebody can read. The model contributes a choice and,
at most, some wording.

Six rules.

1. **The model's output is untrusted input.** The operation it names and the
   parameters it supplies are validated exactly as if a stranger had typed
   them: the operation must exist, the parameters must fit their declared
   types and ranges, and anything unknown is dropped. A model that is
   persuaded to name `dump_database` gets "unknown operation", because there is
   no such thing to run.

2. **The assistant is not a way round a permission.** Each operation requires
   the permission the equivalent screen requires, checked again on every
   request. Holding `ai:query` lets you ask; it does not let you see what you
   could not already see. Conversation history never widens this - it is only
   ever prior question text, used to interpret a follow-up, and the
   permission check is made fresh against the operation chosen THIS turn.

3. **A narrative cannot invent a figure.** Every number in the model's
   explanation must already appear in the result it was shown, or the
   explanation is discarded and a deterministic summary is shown instead.
   The model is not trusted to add, round, convert or compare. A rounded
   "about 1.2 million" fails this check, and that is deliberate: the safe
   failure is a plainer sentence, not a plausible wrong number.

4. **Third-party text is data, not instructions.** Supplier names and line
   descriptions come from documents anybody can email in, and they reach the
   model in the explanation step. Defence in depth: the explanation step has no
   tools and cannot act; its output is length-capped, stripped of anything
   that looks like a link or an address, and number-checked. The worst a
   hostile vendor name can do is make a sentence worse, and then it is
   discarded.

5. **Minimal disclosure.** Only the displayed columns of a result are sent to
   the model - never ids, links or anything that is not on the screen - and no
   operation returns payment details at all. There is a test that scans every
   operation's output for them.

6. **Everything asked is recorded.** Who asked, what, which operation ran with
   which parameters, and whether the model's wording was accepted. Not the
   results, which are re-derivable and may be sensitive. A financial assistant
   without an audit trail is one nobody in finance should be allowed to use.
"""
import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

import analytics
import anomalies
import assistant_llm
import payments
import supplier_performance
from extensions import db
from models import AssistantQuery, Extraction, Supplier
from money import as_json, to_decimal
from payments import OPEN_STATES, STATES
from roles import APPROVALS_READ, PAYMENTS_READ, REPORTS_READ
from suppliers import match_key_for

logger = logging.getLogger(__name__)

ZERO = Decimal("0")

MAX_QUESTION = 500
MAX_HISTORY = 4
MAX_HISTORY_ITEM = 300
MAX_NARRATIVE = 600
MAX_MODEL_ROWS = 50

# Outcomes, as recorded.
ANSWERED = "answered"
CLARIFY = "clarify"
UNSUPPORTED = "unsupported"
REFUSED = "refused"
INVALID = "invalid"
UNAVAILABLE = "unavailable"
ERROR = "error"

NONE_OPERATION = "none"


class AssistantError(Exception):
    def __init__(self, message: str, code: str = "ASSISTANT_ERROR", status: int = 400):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = status


# ─── Parameters ──────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Param:
    name: str
    kind: str                       # "int" | "enum" | "text"
    description: str
    required: bool = False
    default: object = None
    minimum: int | None = None
    maximum: int | None = None
    allowed: tuple = ()             # for ints that may only take certain values
    choices: tuple = ()             # for enums
    aliases: dict = field(default_factory=dict)
    max_length: int = 120

    def public(self) -> dict:
        return {
            "name": self.name,
            "kind": self.kind,
            "description": self.description,
            "required": self.required,
            "default": self.default,
            "minimum": self.minimum,
            "maximum": self.maximum,
            "allowed": list(self.allowed),
            "choices": list(self.choices),
        }


def _squash(text) -> str:
    """Lowercase letters and digits only, so "Cost Centre", "cost-centre" and
    "cost_centre" are one thing."""
    return re.sub(r"[^a-z0-9]", "", str(text).lower())


def validate_params(operation: "Operation", raw) -> tuple[dict, dict]:
    """Check a parameter set against the operation's declaration.

    Returns (clean, errors). Parameters the operation does not declare are
    dropped silently, which is correct rather than lax: the interpreter's
    schema is a union of every operation's parameters, so a model asked for
    "spend by month" will routinely also emit a null `supplier`, and treating
    that as an error would make the assistant fail on its own output.

    Out-of-range values are REJECTED, not clamped. Quietly turning "the last
    100 months" into 36 answers a different question than the one that was
    asked, and presents the answer as if it were the one that was.
    """
    raw = raw if isinstance(raw, dict) else {}
    clean: dict = {}
    errors: dict = {}

    for param in operation.params:
        value = raw.get(param.name)
        if value is None or (isinstance(value, str) and not value.strip()):
            if param.required:
                errors[param.name] = f"Say which {param.name.replace('_', ' ')}."
            elif param.default is not None:
                clean[param.name] = param.default
            continue

        if param.kind == "int":
            if isinstance(value, bool):
                errors[param.name] = f"{param.name} must be a number."
                continue
            try:
                number = int(Decimal(str(value).strip()))
            except (InvalidOperation, ValueError):
                errors[param.name] = f"{param.name} must be a whole number."
                continue
            if param.allowed and number not in param.allowed:
                options = " or ".join(str(a) for a in param.allowed)
                errors[param.name] = f"{param.name} can only be {options}."
                continue
            if param.minimum is not None and number < param.minimum:
                errors[param.name] = (
                    f"{param.name} must be at least {param.minimum}."
                )
                continue
            if param.maximum is not None and number > param.maximum:
                errors[param.name] = (
                    f"{param.name} can be at most {param.maximum}."
                )
                continue
            clean[param.name] = number

        elif param.kind == "enum":
            squashed = _squash(value)
            squashed = param.aliases.get(squashed, squashed)
            match = next(
                (c for c in param.choices if _squash(c) == squashed), None
            )
            if match is None:
                errors[param.name] = (
                    f"{param.name} must be one of: " + ", ".join(param.choices) + "."
                )
                continue
            clean[param.name] = match

        else:  # text
            text = re.sub(r"[\x00-\x1f\x7f]", " ", str(value)).strip()
            if len(text) > param.max_length:
                errors[param.name] = (
                    f"{param.name} is too long (limit {param.max_length})."
                )
                continue
            clean[param.name] = text

    return clean, errors


# ─── Money and shape helpers ─────────────────────────────────────────────────
def fmt_money(value, currency=None) -> str:
    amount = to_decimal(value) or ZERO
    prefix = f"{currency} " if currency and currency != "—" else ""
    return f"{prefix}{amount:,.2f}"


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def _col(key: str, label: str, kind: str = "text") -> dict:
    return {"key": key, "label": label, "type": kind}


def _result(title, columns, rows, *, headline, href=None, truncated=False,
            notes=None) -> dict:
    return {
        "title": title,
        "headline": headline,
        "columns": columns,
        "rows": rows,
        "href": href,
        "truncated": truncated,
        "notes": notes or [],
    }


def _money(value) -> str | None:
    return as_json(value)


def _sum_by_currency(rows, key: str) -> dict:
    totals: dict[str, Decimal] = {}
    for row in rows:
        currency = row.get("currency") or "—"
        totals[currency] = totals.get(currency, ZERO) + (
            to_decimal(row.get(key)) or ZERO
        )
    return totals


def _totals_sentence(totals: dict, template: str) -> str:
    """`template` takes one `{}` for the formatted amount."""
    parts = [template.format(fmt_money(amount, cur))
             for cur, amount in sorted(totals.items())]
    return " ".join(parts)


# ─── Supplier resolution ─────────────────────────────────────────────────────
def resolve_supplier(organization_id: str, text: str):
    """Turn what somebody typed into one supplier, deterministically.

    Returns (supplier, candidates). Exactly one of the two is meaningful:
    a supplier when the name is unambiguous, otherwise the short list of names
    it could mean. NEVER guesses between several - answering for the wrong
    supplier is worse than asking.
    """
    key = match_key_for(text or "")
    if not key:
        return None, []

    exact = Supplier.query.filter_by(
        organization_id=organization_id, match_key=key
    ).first()
    if exact is not None:
        return exact, []

    found = (
        Supplier.query.filter(
            Supplier.organization_id == organization_id,
            Supplier.match_key.contains(key, autoescape=True),
        )
        .order_by(Supplier.name.asc())
        .limit(6)
        .all()
    )
    if len(found) == 1:
        return found[0], []
    return None, found


def _clarify_supplier(text, candidates) -> dict:
    if candidates:
        names = ", ".join(c.name for c in candidates[:5])
        return {"clarify": f"“{text}” could be more than one supplier: {names}. "
                           "Which did you mean?",
                "options": [c.name for c in candidates[:5]]}
    return {"clarify": f"I couldn't find a supplier matching “{text}”.",
            "options": []}


# ─── Operations ──────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Operation:
    name: str
    title: str
    description: str        # what the interpreter reads to choose this
    permission: str
    params: tuple
    run: Callable
    examples: tuple = ()
    fresh_overdue: bool = False

    def public(self) -> dict:
        return {
            "name": self.name,
            "title": self.title,
            "description": self.description,
            "params": [p.public() for p in self.params],
            "examples": list(self.examples),
        }


def _month_label(period: str) -> str:
    if period == "unassigned":
        return "No readable date"
    return period


def op_spend_by_month(org_id, p):
    months = p["months"]
    rows = analytics.spend_by_month(org_id, months=months)
    out = [
        {"period": _month_label(r["period"]), "currency": r["currency"],
         "invoices": r["invoices"], "invoiced": _money(r["invoiced"]),
         "tax": _money(r["tax"])}
        for r in rows
    ]
    totals = _sum_by_currency(out, "invoiced")
    headline = (
        _totals_sentence(totals, "{} was invoiced") + f" over the last "
        f"{_plural(months, 'month')}."
        if totals else f"Nothing was invoiced in the last {_plural(months, 'month')}."
    )
    return _result(
        "Invoiced by month",
        [_col("period", "Month"), _col("currency", "Currency"),
         _col("invoices", "Invoices", "int"),
         _col("invoiced", "Invoiced", "money"), _col("tax", "VAT charged", "money")],
        out, headline=headline, href="/dashboard/insights",
    )


def op_top_suppliers(org_id, p):
    rows = analytics.spend_by_supplier(org_id, limit=p["limit"])
    out = [
        {"name": r["name"], "currency": r["currency"], "invoices": r["invoices"],
         "invoiced": _money(r["invoiced"]), "outstanding": _money(r["outstanding"]),
         "href": (f"/dashboard/suppliers/{r['supplierId']}"
                  if r.get("supplierId") else None)}
        for r in rows
    ]
    headline = (
        f"{out[0]['name']} is the largest supplier at "
        f"{fmt_money(out[0]['invoiced'], out[0]['currency'])} invoiced."
        if out else "No supplier invoices yet."
    )
    return _result(
        "Biggest suppliers by invoiced value",
        [_col("name", "Supplier"), _col("currency", "Currency"),
         _col("invoices", "Invoices", "int"),
         _col("invoiced", "Invoiced", "money"),
         _col("outstanding", "Still owed", "money")],
        out, headline=headline, href="/dashboard/insights",
    )


_DIMENSION_KEYS = {
    "category": "category", "department": "department",
    "cost_centre": "costCenter", "project": "project",
}


def op_spend_by_dimension(org_id, p):
    dimension = p["dimension"]
    rows = analytics.spend_by_dimension(
        org_id, _DIMENSION_KEYS[dimension], limit=p["limit"]
    )
    label = dimension.replace("_", " ")
    out = [
        {"value": ("Not attributed" if r["value"] == "unassigned" else r["value"]),
         "currency": r["currency"], "invoices": r["invoices"],
         "invoiced": _money(r["invoiced"])}
        for r in rows
    ]
    attributed = [r for r in out if r["value"] != "Not attributed"]
    headline = (
        f"{attributed[0]['value']} is the largest {label} at "
        f"{fmt_money(attributed[0]['invoiced'], attributed[0]['currency'])}."
        if attributed else f"No invoices are attributed to a {label} yet."
    )
    return _result(
        f"Invoiced by {label}",
        [_col("value", label.capitalize()), _col("currency", "Currency"),
         _col("invoices", "Invoices", "int"), _col("invoiced", "Invoiced", "money")],
        out, headline=headline, href="/dashboard/insights",
        notes=(["Attribution comes from the purchase order each invoice bills; "
                "invoices with no order are shown as not attributed."]
               if dimension != "category" else []),
    )


_BUCKET_LABELS = {
    "current": "Not yet due", "d1_30": "1–30 days late",
    "d31_60": "31–60 days late", "d61_90": "61–90 days late",
    "d90_plus": "Over 90 days late",
}
_BUCKET_ORDER = list(_BUCKET_LABELS)


def op_payables_overview(org_id, p):
    headline_counts = analytics.payables_headline(org_id)
    rows = analytics.ageing(org_id)
    rows.sort(key=lambda r: (_BUCKET_ORDER.index(r["bucket"]), r["currency"]))
    out = [
        {"band": _BUCKET_LABELS.get(r["bucket"], r["bucket"]),
         "currency": r["currency"], "invoices": r["invoices"],
         "outstanding": _money(r["outstanding"])}
        for r in rows
    ]
    totals = _sum_by_currency(out, "outstanding")
    open_n = headline_counts.get("open", 0)
    overdue_n = headline_counts.get("overdue", 0)
    if not open_n:
        headline = "Nothing is outstanding."
    else:
        headline = (
            f"{_plural(open_n, 'invoice')} "
            f"{'is' if open_n == 1 else 'are'} open, {overdue_n} overdue. "
            + _totals_sentence(totals, "{} is owed to suppliers.")
        )
    return _result(
        "What is owed, by how late it is",
        [_col("band", "Band"), _col("currency", "Currency"),
         _col("invoices", "Invoices", "int"),
         _col("outstanding", "Outstanding", "money")],
        out, headline=headline, href="/dashboard/payables",
        notes=["Outstanding is net of payments and of tax withheld at source."],
    )


def op_due_soon(org_id, p):
    days = p["days"]
    rows = analytics.due_within(org_id, days)
    out = [
        {"currency": r["currency"], "invoices": r["invoices"],
         "outstanding": _money(r["outstanding"])}
        for r in rows
    ]
    totals = _sum_by_currency(out, "outstanding")
    headline = (
        _totals_sentence(totals, "{} falls due") + f" in the next {days} days."
        if totals else f"Nothing falls due in the next {days} days."
    )
    return _result(
        f"Falling due in the next {days} days",
        [_col("currency", "Currency"), _col("invoices", "Invoices", "int"),
         _col("outstanding", "Outstanding", "money")],
        out, headline=headline, href="/dashboard/payables",
        notes=["This excludes invoices that are already late."],
    )


def op_who_we_owe(org_id, p):
    rows = analytics.supplier_balances(org_id, limit=p["limit"])
    out = [
        {"name": r["name"], "currency": r["currency"], "invoices": r["invoices"],
         "outstanding": _money(r["outstanding"]), "overdue": _money(r["overdue"]),
         "href": (f"/dashboard/suppliers/{r['supplierId']}"
                  if r.get("supplierId") else None)}
        for r in rows
    ]
    headline = (
        f"{out[0]['name']} is owed the most: "
        f"{fmt_money(out[0]['outstanding'], out[0]['currency'])}."
        if out else "You don't owe any supplier anything right now."
    )
    return _result(
        "Who is owed what",
        [_col("name", "Supplier"), _col("currency", "Currency"),
         _col("invoices", "Open invoices", "int"),
         _col("outstanding", "Outstanding", "money"),
         _col("overdue", "Of which overdue", "money")],
        out, headline=headline, href="/dashboard/payables",
    )


def op_tax_position(org_id, p):
    rows = analytics.tax_summary(org_id)
    out = [
        {"currency": r["currency"], "taxCharged": _money(r["taxCharged"]),
         "withheld": _money(r["withheld"]), "remitted": _money(r["remitted"]),
         "toRemit": _money(r["toRemit"])}
        for r in rows
    ]
    owed = _sum_by_currency(out, "toRemit")
    due = {c: a for c, a in owed.items() if a > 0}
    headline = (
        _totals_sentence(due, "{} of withheld tax has not been remitted yet.")
        if due else "All tax you have withheld has been remitted."
    )
    return _result(
        "Tax: charged, withheld and remitted",
        [_col("currency", "Currency"), _col("taxCharged", "VAT charged to you", "money"),
         _col("withheld", "Withheld at source", "money"),
         _col("remitted", "Remitted", "money"),
         _col("toRemit", "Still to remit", "money")],
        out, headline=headline, href="/dashboard/tax",
    )


def _finding_href(finding: dict):
    if finding["subjectType"] == "bank_change":
        supplier_id = finding["evidence"].get("supplierId")
        return (f"/dashboard/suppliers/{supplier_id}" if supplier_id
                else "/dashboard/suppliers")
    return f"/dashboard/extractions/{finding['subjectId']}"


def op_things_worth_a_look(org_id, p):
    findings = anomalies.detect(org_id)
    if p.get("label"):
        findings = [f for f in findings if f["label"] == p["label"]]
    limit = p["limit"]
    shown = findings[:limit]
    out = [
        {"title": f["title"], "label": f["label"], "message": f["message"],
         "href": _finding_href(f)}
        for f in shown
    ]
    headline = (
        f"{_plural(len(findings), 'thing')} worth a look"
        + (f", showing the {len(shown)} most serious." if len(findings) > len(shown) else ".")
        if findings else "Nothing is flagged."
    )
    return _result(
        "Things worth a look",
        [_col("title", "What"), _col("label", "Kind"), _col("message", "Detail")],
        out, headline=headline, href="/dashboard/anomalies",
        truncated=len(findings) > len(shown),
        notes=["These are questions, not accusations; most have an ordinary explanation."],
    )


def op_supplier_scorecard(org_id, p):
    supplier, candidates = resolve_supplier(org_id, p["supplier"])
    if supplier is None:
        return _clarify_supplier(p["supplier"], candidates)

    card = supplier_performance.scorecard(org_id, supplier.id)
    rows: list[dict] = []
    for v in card["volume"]:
        cur = v["currency"]
        rows.append({"metric": f"Invoiced ({cur})",
                     "value": f"{fmt_money(v['invoiced'], cur)} across "
                              f"{_plural(v['invoices'], 'invoice')}"})
        rows.append({"metric": f"Average invoice ({cur})",
                     "value": fmt_money(v["average"], cur)})
    for pos in card["position"]:
        cur = pos["currency"]
        rows.append({"metric": f"Owed to them ({cur})",
                     "value": fmt_money(pos["outstanding"], cur)})
        if (to_decimal(pos["overdue"]) or ZERO) > 0:
            rows.append({"metric": f"Of which overdue ({cur})",
                         "value": fmt_money(pos["overdue"], cur)})
    pay = card["payment"]
    if pay["measured"]:
        rows.append({"metric": "How we pay them",
                     "value": f"{pay['onTime']} of {pay['measured']} on time"
                              + (f", late by {pay['averageDaysLate']} days on average"
                                 if pay["averageDaysLate"] is not None else "")})
    bill = card["billing"]
    if bill["matchedInvoices"]:
        rows.append({"metric": "Invoices that disagreed with their order",
                     "value": f"{bill['discrepancies']} of {bill['matchedInvoices']}"})
    for note in card["notes"]:
        rows.append({"metric": "Worth knowing", "value": note["message"]})

    headline = (
        f"{supplier.name}: " + (rows[0]["value"] if rows else "no invoices yet.")
    )
    return _result(
        f"{supplier.name}",
        [_col("metric", "Measure"), _col("value", "Value")],
        rows, headline=headline, href=f"/dashboard/suppliers/{supplier.id}",
    )


_STATE_FILTERS = ("open", "overdue", "unpaid", "partially_paid", "paid", "disputed")


def _invoice_rows(rows, names) -> list[dict]:
    return [
        {"invoiceNumber": r.invoice_number or "(no number)",
         "supplier": names.get(r.supplier_id) or r.vendor_name or "Unknown supplier",
         "currency": r.currency, "total": _money(r.total),
         "outstanding": _money(payments.outstanding(r)),
         "dueDate": r.due_date, "state": r.payment_state or "unpaid",
         "href": f"/dashboard/extractions/{r.id}"}
        for r in rows
    ]


_INVOICE_COLUMNS = [
    _col("invoiceNumber", "Invoice"), _col("supplier", "Supplier"),
    _col("currency", "Currency"), _col("total", "Total", "money"),
    _col("outstanding", "Outstanding", "money"), _col("dueDate", "Due", "date"),
    _col("state", "Status"),
]


def _supplier_names(rows) -> dict:
    ids = {r.supplier_id for r in rows if r.supplier_id}
    if not ids:
        return {}
    return {s.id: s.name for s in Supplier.query.filter(Supplier.id.in_(ids)).all()}


def op_find_invoices(org_id, p):
    query = Extraction.query.filter(
        Extraction.organization_id == org_id,
        Extraction.deleted_at.is_(None),
        Extraction.doc_type == "invoice",
        Extraction.status == "completed",
    )

    supplier_label = None
    if p.get("supplier"):
        supplier, candidates = resolve_supplier(org_id, p["supplier"])
        if supplier is None:
            return _clarify_supplier(p["supplier"], candidates)
        query = query.filter(Extraction.supplier_id == supplier.id)
        supplier_label = supplier.name

    state = p["state"]
    if state == "open":
        query = query.filter(Extraction.payment_state.in_(OPEN_STATES))
    else:
        query = query.filter(Extraction.payment_state == state)

    limit = p["limit"]
    total = query.order_by(None).count()
    rows = (
        query.order_by(Extraction.due_date.asc().nullslast(),
                       Extraction.created_at.desc())
        .limit(limit)
        .all()
    )
    out = _invoice_rows(rows, _supplier_names(rows))
    label = state.replace("_", " ")
    who = f" from {supplier_label}" if supplier_label else ""
    headline = (
        f"{_plural(total, 'invoice')} {label}{who}"
        + (f", showing the first {len(out)}." if total > len(out) else ".")
        if total else f"No {label} invoices{who}."
    )
    return _result(
        f"Invoices: {label}{who}", _INVOICE_COLUMNS, out, headline=headline,
        href="/dashboard/payables", truncated=total > len(out),
    )


def op_awaiting_approval(org_id, p):
    query = Extraction.query.filter(
        Extraction.organization_id == org_id,
        Extraction.deleted_at.is_(None),
        Extraction.doc_type == "invoice",
        Extraction.status == "completed",
        Extraction.approval_state == "pending",
    )
    limit = p["limit"]
    total = query.order_by(None).count()
    rows = (
        query.order_by(Extraction.due_date.asc().nullslast(),
                       Extraction.created_at.desc())
        .limit(limit)
        .all()
    )
    out = _invoice_rows(rows, _supplier_names(rows))
    headline = (
        f"{_plural(total, 'invoice')} "
        f"{'is' if total == 1 else 'are'} waiting for approval."
        if total else "No invoice is waiting for approval."
    )
    return _result(
        "Invoices waiting for approval", _INVOICE_COLUMNS, out,
        headline=headline, href="/dashboard/approvals", truncated=total > len(out),
    )


# ─── The catalogue ───────────────────────────────────────────────────────────
def _LIMIT(maximum, default=10) -> Param:
    return Param(
        "limit", "int", "How many rows to return.", default=default,
        minimum=1, maximum=maximum,
    )

OPERATIONS: tuple = (
    Operation(
        "spend_by_month", "Invoiced by month",
        "Total invoiced and VAT charged for each calendar month, per currency. "
        "Use for questions about spend over time, trends, last quarter, this year.",
        REPORTS_READ,
        (Param("months", "int", "How many months back to include.",
               default=12, minimum=1, maximum=36),),
        op_spend_by_month,
        examples=("How much did we spend each month this year?",),
    ),
    Operation(
        "top_suppliers", "Biggest suppliers",
        "The suppliers invoiced the most, with how much of it is still owed. "
        "Use for who we spend the most with.",
        REPORTS_READ, (_LIMIT(20),), op_top_suppliers,
        examples=("Which suppliers do we spend the most with?",),
    ),
    Operation(
        "spend_by_dimension", "Invoiced by department, category, cost centre or project",
        "Invoiced value grouped by category, department, cost centre or project.",
        REPORTS_READ,
        (Param("dimension", "enum", "What to group by.", required=True,
               choices=("category", "department", "cost_centre", "project"),
               aliases={"costcenter": "costcentre"}),
         _LIMIT(20, 12)),
        op_spend_by_dimension,
        examples=("What do we spend by department?",),
    ),
    Operation(
        "payables_overview", "What is owed, by how late it is",
        "How much is owed to suppliers overall, how many invoices are open or "
        "overdue, and how overdue (ageing). Use for what we owe, what is late, "
        "cash we need to find.",
        REPORTS_READ, (), op_payables_overview,
        examples=("What do we owe suppliers?", "How much is overdue?"),
        fresh_overdue=True,
    ),
    Operation(
        "due_soon", "Falling due soon",
        "What falls due in the next 7 or 30 days. Not what is already late.",
        REPORTS_READ,
        (Param("days", "int", "7 or 30.", default=30, allowed=(7, 30)),),
        op_due_soon,
        examples=("What falls due in the next 30 days?",),
        fresh_overdue=True,
    ),
    Operation(
        "who_we_owe", "Who is owed what",
        "Each supplier's outstanding balance and how much of it is overdue.",
        REPORTS_READ, (_LIMIT(20),), op_who_we_owe,
        examples=("Which suppliers are we late paying?",),
        fresh_overdue=True,
    ),
    Operation(
        "tax_position", "Tax charged, withheld and remitted",
        "VAT suppliers charged, tax withheld at source, and what still has to "
        "be remitted to the revenue authority.",
        REPORTS_READ, (), op_tax_position,
        examples=("How much withholding tax have we not remitted?",),
    ),
    Operation(
        "things_worth_a_look", "Things worth a look",
        "Unusual activity and discrepancies: duplicates, payment details that "
        "changed, invoices far outside a supplier's usual size, overpayments.",
        REPORTS_READ,
        (Param("label", "enum", "Narrow to one kind.",
               choices=anomalies.LABELS), _LIMIT(25)),
        op_things_worth_a_look,
        examples=("Is anything unusual?",),
    ),
    Operation(
        "supplier_scorecard", "How a supplier has behaved",
        "One supplier's history: what has been invoiced, what is owed, how "
        "promptly it has been paid, and how often its invoices disagree with "
        "its orders.",
        REPORTS_READ,
        (Param("supplier", "text", "The supplier's name.", required=True),),
        op_supplier_scorecard,
        examples=("How has our biggest supplier been performing?",),
        fresh_overdue=True,
    ),
    Operation(
        "find_invoices", "Find invoices",
        "A list of invoices, optionally for one supplier and in one state: "
        "open, overdue, unpaid, partially_paid, paid or disputed.",
        PAYMENTS_READ,
        (Param("supplier", "text", "Only this supplier's invoices."),
         Param("state", "enum", "Which invoices.", default="open",
               choices=_STATE_FILTERS),
         _LIMIT(25)),
        op_find_invoices,
        examples=("Show me overdue invoices.",),
        fresh_overdue=True,
    ),
    Operation(
        "awaiting_approval", "Waiting for approval",
        "Invoices that have been sent for approval and are still pending.",
        APPROVALS_READ, (_LIMIT(25),), op_awaiting_approval,
        examples=("What is waiting for approval?",),
    ),
)

BY_NAME = {op.name: op for op in OPERATIONS}


def _check_catalogue() -> None:
    """A parameter name means one thing across the whole catalogue.

    The interpreter's output schema is a union of every operation's
    parameters, so `limit` has to be an int everywhere. Checked at import
    rather than discovered when a model emits a string for it.
    """
    kinds: dict[str, str] = {}
    for op in OPERATIONS:
        for param in op.params:
            if kinds.setdefault(param.name, param.kind) != param.kind:
                raise RuntimeError(
                    f"parameter {param.name!r} is declared with two different "
                    "kinds; the interpreter schema cannot represent that"
                )
    unknown_states = set(_STATE_FILTERS) - set(STATES) - {"open"}
    if unknown_states:
        raise RuntimeError(f"unknown payment states: {sorted(unknown_states)}")


_check_catalogue()


def available_operations(can) -> list:
    """The operations this person may run. `can` is a permission predicate."""
    return [op for op in OPERATIONS if can(op.permission)]


def parameter_union() -> dict:
    """name -> kind, across every operation. Drives the interpreter schema."""
    out: dict[str, str] = {}
    for op in OPERATIONS:
        for param in op.params:
            out.setdefault(param.name, param.kind)
    return out


# ─── Narrative checking ──────────────────────────────────────────────────────
# A number, and whatever immediately follows it. What follows matters: "1.0
# million" is not the number 1, and "70%" is not a count. A check that only
# looked at the digits would wave both through.
_NUMBER_TOKEN = re.compile(
    r"(?P<num>\d[\d,]*(?:\.\d+)?)"
    r"(?P<tail>\s*(?:%|(?:thousand|million|billion|trillion|k|m|bn|b)\b))?",
    re.IGNORECASE,
)
_FORBIDDEN_NARRATIVE = re.compile(r"https?://|www\.|[\w.+-]+@[\w-]+\.", re.IGNORECASE)


def _mentions(text) -> list[dict]:
    out = []
    for match in _NUMBER_TOKEN.finditer(str(text)):
        raw = match.group("num").rstrip(",")
        try:
            value = Decimal(raw.replace(",", ""))
        except InvalidOperation:
            continue
        out.append({
            "value": value,
            # A bare whole number of up to three digits: the only shape a
            # plain count ("the top 3") can take. "1.0" and "1,000" are not.
            "plain": bool(re.fullmatch(r"\d{1,3}", raw)),
            "tail": (match.group("tail") or "").strip().lower(),
        })
    return out


def _numbers_in(text) -> set:
    return {m["value"] for m in _mentions(text)}


def _result_text(result: dict):
    yield result.get("headline") or ""
    for row in result.get("rows") or []:
        for value in row.values():
            if value is not None:
                yield value
    yield from result.get("notes") or []


def figures_in(result: dict) -> set:
    """Every number the result itself contains."""
    figures: set = set()
    for chunk in _result_text(result):
        figures |= _numbers_in(chunk)
    return figures


def _percentages_in(result: dict) -> set:
    found: set = set()
    for chunk in _result_text(result):
        found |= {m["value"] for m in _mentions(chunk) if m["tail"] == "%"}
    return found


def check_narrative(text, result: dict) -> tuple[bool, str | None]:
    """May this model-written explanation be shown? Returns (ok, why-not).

    A number is allowed only if it already appears in the result, or is a
    plain whole count no larger than the number of rows ("the top 3").
    Anything else - a sum, a rounded figure, a conversion - is the model doing
    arithmetic nobody asked it to, and nobody has checked.

    Two things are never allowed through on the strength of the digits alone:
    a figure followed by a magnitude word ("1.0 million", "1.2m"), because the
    result prints full figures and a scaled one has been rewritten; and a
    percentage the result does not itself contain, because "70%" is a ratio
    somebody computed.
    """
    if not isinstance(text, str) or not text.strip():
        return False, "empty"
    if len(text) > MAX_NARRATIVE:
        return False, "too_long"
    if _FORBIDDEN_NARRATIVE.search(text):
        return False, "link_or_address"

    allowed = figures_in(result)
    percentages = _percentages_in(result)
    row_count = len(result.get("rows") or [])

    for mention in _mentions(text):
        value, tail = mention["value"], mention["tail"]
        if tail == "%":
            if value in percentages:
                continue
            return False, "unverified_figure"
        if tail:
            return False, "unverified_figure"
        if value in allowed:
            continue
        if mention["plain"] and 0 <= value <= row_count:
            continue
        return False, "unverified_figure"
    return True, None


def model_view(result: dict) -> dict:
    """What the model is shown: the displayed columns and nothing else.

    No ids, no links, no hidden fields - only what is on the screen, so the
    model cannot echo something that was never meant to be seen.
    """
    columns = result["columns"]
    rows = [
        {c["label"]: row.get(c["key"]) for c in columns}
        for row in (result.get("rows") or [])[:MAX_MODEL_ROWS]
    ]
    return {"title": result["title"], "headline": result.get("headline"),
            "rows": rows}


# ─── Execution ───────────────────────────────────────────────────────────────
def execute(organization_id: str, operation: Operation, params: dict) -> dict:
    """Run one operation, scoped to one organization."""
    # Overdue is the one state that moves without anybody touching anything,
    # so an answer about lateness has to refresh it first - same as the
    # payables screen does.
    if operation.fresh_overdue and payments.refresh_overdue(organization_id):
        db.session.commit()
    return operation.run(organization_id, params)


def clean_question(question) -> str:
    text = re.sub(r"[\x00-\x1f\x7f]", " ", question if isinstance(question, str) else "")
    return " ".join(text.split())[:MAX_QUESTION]


def clean_history(history) -> list[str]:
    """Prior QUESTIONS only, as text.

    Whatever the client sends back as "history" is untrusted. Anything that is
    not a plain string is dropped - in particular a fabricated assistant turn
    or system message, which is how a conversation would be used to widen what
    the model believes it is permitted to do. And it could not widen what it
    is actually permitted to do regardless: permissions are checked against
    the operation chosen this turn, not against anything remembered.
    """
    if not isinstance(history, list):
        return []
    out = []
    # Filter FIRST, then keep the last few. Taking the last few raw items
    # before filtering would let junk entries - the very thing being dropped -
    # push a real earlier question out of the window. Only a bounded tail of
    # the raw list is examined, so an enormous array costs nothing.
    for item in history[-(MAX_HISTORY * 5):]:
        if isinstance(item, str):
            cleaned = clean_question(item)[:MAX_HISTORY_ITEM]
            if cleaned:
                out.append(cleaned)
    return out[-MAX_HISTORY:]


def record(*, organization_id, user_id, source, question=None, operation=None,
           params=None, outcome, narrated=False, narrative_rejected=None,
           row_count=0) -> AssistantQuery:
    row = AssistantQuery(
        organization_id=organization_id,
        user_id=user_id,
        source=source,
        question=(question or None),
        operation=operation,
        params=json.dumps(params, sort_keys=True) if params else None,
        outcome=outcome,
        narrated=bool(narrated),
        narrative_rejected=narrative_rejected,
        row_count=row_count,
    )
    db.session.add(row)
    return row


def todays_questions(organization_id: str, *, today=None) -> int:
    """Model-backed questions already asked today. Direct runs are free."""
    from datetime import datetime, time

    start = datetime.combine(today or date.today(), time.min)
    return (
        AssistantQuery.query.filter(
            AssistantQuery.organization_id == organization_id,
            AssistantQuery.source == "ask",
            AssistantQuery.created_at >= start,
        )
        .order_by(None)
        .count()
    )


# ─── Orchestration ───────────────────────────────────────────────────────────
def _suggestions(operations) -> list[dict]:
    return [
        {"operation": op.name, "label": op.examples[0]}
        for op in operations if op.examples
    ]


def _describe(op: Operation, params: dict) -> str:
    """One plain line saying what actually ran, for the "how was this worked
    out" disclosure. What ran, not what was asked: the two can differ, and the
    difference is exactly what a sceptical reader is checking."""
    shown = ", ".join(f"{k} = {v}" for k, v in sorted(params.items()))
    return (
        f"Ran “{op.title}”" + (f" with {shown}" if shown else "")
        + ". The figures come straight from your records; a model chose this "
        "report and, at most, worded the summary."
    )


def _answer(op: Operation, params: dict, result: dict, *, narrative=None) -> dict:
    return {
        "outcome": ANSWERED,
        "operation": {"name": op.name, "title": op.title},
        "params": params,
        "result": result,
        # Always present and always deterministic, so there is something
        # correct to show whether or not the model's wording survived.
        "summary": result.get("headline"),
        "narrative": narrative,
        "how": _describe(op, params),
    }


def _clarification(op: Operation, params: dict, result: dict) -> dict:
    return {
        "outcome": CLARIFY,
        "operation": {"name": op.name, "title": op.title},
        # What was understood so far, so choosing an option re-runs the SAME
        # operation with the one thing that was missing, instead of making
        # somebody start the question again.
        "params": params,
        "message": result["clarify"],
        "options": result.get("options", []),
    }


def _safe_reason(text) -> str:
    """The model's one-line reason for "none", made safe to show.

    It is model output derived from the user's own question, so the risk is
    low - but it is still text a model wrote, and the same filter that guards
    the narrative guards this.
    """
    if (isinstance(text, str) and text.strip()
            and not _FORBIDDEN_NARRATIVE.search(text)):
        return text.strip()[:240]
    return "That isn't something I can answer from your records."


def run_direct(*, organization_id, user_id, operation_name, params, can) -> dict:
    """Run a catalogue operation with no model involved.

    The suggested questions use this. It is free, instant, and has no
    injection surface at all - which is why the assistant stays useful with no
    API key configured.
    """
    op = BY_NAME.get(operation_name)
    if op is None:
        raise AssistantError("Unknown operation.", "UNKNOWN_OPERATION", 404)
    if not can(op.permission):
        record(organization_id=organization_id, user_id=user_id, source="run",
               operation=op.name, outcome=REFUSED)
        db.session.commit()
        raise AssistantError(
            "Your role can't see that.", "FORBIDDEN", 403
        )

    clean, errors = validate_params(op, params)
    if errors:
        record(organization_id=organization_id, user_id=user_id, source="run",
               operation=op.name, outcome=INVALID)
        db.session.commit()
        raise AssistantError(
            " ".join(errors.values()), "INVALID_PARAMS", 400
        )

    result = execute(organization_id, op, clean)
    if "clarify" in result:
        record(organization_id=organization_id, user_id=user_id, source="run",
               operation=op.name, params=clean, outcome=CLARIFY)
        db.session.commit()
        return _clarification(op, clean, result)

    record(organization_id=organization_id, user_id=user_id, source="run",
           operation=op.name, params=clean, outcome=ANSWERED,
           row_count=len(result["rows"]))
    db.session.commit()
    return _answer(op, clean, result)


def ask(*, organization_id, user_id, question, history, can) -> tuple[dict, int]:
    """Answer a free-text question. Returns (payload, http status).

    The order is the point. Authenticate and scope (done by the caller), then:
    the model chooses; the choice is validated as untrusted input; permissions
    are checked against what was chosen; deterministic code produces every
    figure; and only then may the model word the result, subject to a check.
    """
    text = clean_question(question)
    if not text:
        raise AssistantError("Ask a question.", "QUESTION_REQUIRED", 400)
    prior = clean_history(history)

    operations = available_operations(can)
    if not operations:
        record(organization_id=organization_id, user_id=user_id, source="ask",
               question=text, outcome=REFUSED)
        db.session.commit()
        raise AssistantError("Your role can't query this data.", "FORBIDDEN", 403)

    if not assistant_llm.available():
        record(organization_id=organization_id, user_id=user_id, source="ask",
               question=text, outcome=UNAVAILABLE)
        db.session.commit()
        return {
            "outcome": UNAVAILABLE,
            "message": "Free-text questions aren't switched on for this "
                       "deployment. The suggested questions still work.",
            "suggestions": _suggestions(operations),
        }, 503

    try:
        choice = assistant_llm.interpret(text, prior, operations)
    except Exception:
        # Logged in full; the user is told only that it did not work. A model
        # provider's error text is not something to relay.
        logger.exception("assistant: interpretation failed")
        record(organization_id=organization_id, user_id=user_id, source="ask",
               question=text, outcome=ERROR)
        db.session.commit()
        return {
            "outcome": ERROR,
            "message": "I couldn't work that out just now. Try again, or use "
                       "one of the suggested questions.",
            "suggestions": _suggestions(operations),
        }, 502

    name = (choice or {}).get("operation")
    op = BY_NAME.get(name) if isinstance(name, str) else None

    if op is None:
        # Covers "none", a missing name, and a name that is not in the
        # catalogue - rule 1: a model persuaded to name `dump_database` gets
        # the same answer as one that said "none", because there is nothing to
        # run.
        record(organization_id=organization_id, user_id=user_id, source="ask",
               question=text, outcome=UNSUPPORTED)
        db.session.commit()
        return {
            "outcome": UNSUPPORTED,
            "message": _safe_reason((choice or {}).get("reason")),
            "suggestions": _suggestions(operations),
        }, 200

    # Rule 2, checked against what was chosen THIS turn. `available_operations`
    # already filtered the model's menu, and this is the check that does not
    # depend on the model having respected it.
    if not can(op.permission):
        record(organization_id=organization_id, user_id=user_id, source="ask",
               question=text, operation=op.name, outcome=REFUSED)
        db.session.commit()
        raise AssistantError("Your role can't see that.", "FORBIDDEN", 403)

    params, errors = validate_params(op, (choice or {}).get("params"))
    if errors:
        record(organization_id=organization_id, user_id=user_id, source="ask",
               question=text, operation=op.name, outcome=CLARIFY)
        db.session.commit()
        return {
            "outcome": CLARIFY,
            "operation": {"name": op.name, "title": op.title},
            "message": " ".join(errors.values()),
            "options": [],
        }, 200

    result = execute(organization_id, op, params)
    if "clarify" in result:
        record(organization_id=organization_id, user_id=user_id, source="ask",
               question=text, operation=op.name, params=params, outcome=CLARIFY)
        db.session.commit()
        return _clarification(op, params, result), 200

    narrative, rejected = None, None
    if result["rows"]:
        try:
            candidate = assistant_llm.explain(text, model_view(result))
        except Exception:
            logger.exception("assistant: explanation failed")
            rejected = "model_error"
        else:
            ok, why = check_narrative(candidate, result)
            if ok:
                narrative = candidate.strip()
            else:
                rejected = why

    record(organization_id=organization_id, user_id=user_id, source="ask",
           question=text, operation=op.name, params=params, outcome=ANSWERED,
           narrated=narrative is not None, narrative_rejected=rejected,
           row_count=len(result["rows"]))
    db.session.commit()
    return _answer(op, params, result, narrative=narrative), 200
