"""Tax: VAT checking, and withholding tax deducted at source. (P2.9)

Withholding tax is the one figure in this product that is *ours* rather than
the supplier's. Everything else here is read off a document somebody sent us.
Withholding is a deduction the buyer makes: the supplier is paid the invoice
total less the withheld amount, the difference is remitted to the revenue
authority, and the supplier is given a credit note to set against their own
tax bill. In Nigeria, which this product prioritises, that is routine on
almost every business-to-business invoice.

Five rules.

1. **Rules suggest; a person decides.** Nothing is ever withheld
   automatically. A wrong deduction underpays a supplier who then has to be
   paid again and argued with, and the rate depends on facts the invoice does
   not carry — what kind of supply it was, whether the supplier is a company
   or an individual, whether they hold an exemption. `suggest` proposes,
   `apply` records what somebody chose, and the two are separate calls on
   purpose.

2. **VAT is checked, never recalculated.** The VAT on a purchase invoice is
   the supplier's assertion and their liability. Recomputing it from a rate we
   hold would produce a figure that disagrees with the document for perfectly
   legitimate reasons — exempt lines, zero-rated goods, a supplier who is not
   registered — and then we would have to decide which to believe. So
   `vat_check` reports a disagreement and leaves the resolution to a person.

3. **The base excludes VAT.** Withholding applies to the value of the supply,
   not to the VAT on top of it, because that VAT is the revenue authority's
   money passing through the supplier. Withholding on the gross would deduct
   tax on tax. Configurable, because jurisdictions differ, but defaulted to
   the answer that is right where this matters most.

4. **Deducting settles the supplier; remitting settles us.** Two obligations
   to two parties, tracked in two places. Once the tax is withheld the
   supplier is owed nothing further, which is why `payments` counts it towards
   settlement — but the business now owes the revenue authority, and that debt
   is only discharged by `remit`. Treating them as one event is how a company
   discovers during an audit that it deducted tax it never paid over.

5. **One rule applies.** The highest-priority active rule whose every
   condition matches, and only that one. Combining partial matches produces a
   deduction nobody can explain, and an unexplainable deduction is one the
   supplier disputes.
"""
import logging
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal

import approvals
import payments
from documents import load_document
from extensions import db
from models import Extraction, Supplier, TaxRule, TaxSettings
from money import MONEY_PLACES, money, to_decimal
from money import rate as parse_rate
from timeutil import utcnow

logger = logging.getLogger(__name__)

ZERO = Decimal("0")
HUNDRED = Decimal("100")

COMPANY = "company"
INDIVIDUAL = "individual"
ENTITY_TYPES = (COMPANY, INDIVIDUAL)

MAX_RULES_PER_ORG = 60
# A rate above this is a typo, not a tax regime. Refusing it is kinder than
# withholding 500% of an invoice because somebody typed the amount into the
# rate field.
MAX_RATE = Decimal("50")

# Suggestions offered in the UI, not defaults applied anywhere. Nigeria's
# rates changed while this was being written, which is the whole argument for
# a table an administrator fills in rather than constants in the code.
SUGGESTED_NIGERIAN_VAT_RATE = Decimal("7.5")


class TaxError(Exception):
    def __init__(self, message: str, code: str = "INVALID_TAX"):
        super().__init__(message)
        self.message = message
        self.code = code


# ─── Settings ────────────────────────────────────────────────────────────────
def settings_for(organization_id: str) -> TaxSettings:
    """This organization's tax configuration, creating the defaults row on
    first use.

    Added to the session but not committed, like `po_matching.settings_for`:
    the caller decides when, so reading settings inside a larger operation
    cannot half-commit it.
    """
    found = TaxSettings.query.filter_by(organization_id=organization_id).first()
    if found is not None:
        return found
    created = TaxSettings(organization_id=organization_id)
    db.session.add(created)
    db.session.flush()
    return created


# ─── Rules ───────────────────────────────────────────────────────────────────
def active_rules(organization_id: str) -> list[TaxRule]:
    """Active withholding rules, highest priority first.

    Ordered by priority then creation, so the answer is deterministic when two
    rules share a priority — an organization that writes two rules at the same
    priority has made a mistake, and a stable wrong answer is at least one
    somebody can see and fix.
    """
    return (
        TaxRule.query.filter_by(organization_id=organization_id, active=True)
        .order_by(TaxRule.priority.desc(), TaxRule.created_at.asc())
        .all()
    )


def rule_matches(rule: TaxRule, facts: dict) -> bool:
    """Does `facts` satisfy every condition on `rule`?

    A condition left NULL applies regardless. A condition that is set and
    disagrees — or that the facts cannot answer — fails, which is the same
    stance `approvals.rule_matches` takes on an unreadable amount: a rule
    cannot be satisfied by an absence.
    """
    if rule.supplier_id and rule.supplier_id != facts.get("supplierId"):
        return False
    for condition, value in (
        (rule.category, facts.get("category")),
        (rule.supplier_type, facts.get("supplierType")),
    ):
        if condition and (value or "").strip().lower() != condition.strip().lower():
            return False
    floor = to_decimal(rule.minimum_amount)
    if floor is not None:
        amount = to_decimal(facts.get("amount"))
        if amount is None or amount < floor:
            return False
    return True


def find_rule(organization_id: str, facts: dict) -> TaxRule | None:
    """The one rule that applies, or None."""
    for rule in active_rules(organization_id):
        if rule_matches(rule, facts):
            return rule
    return None


# ─── The arithmetic ──────────────────────────────────────────────────────────
def document_figures(extraction: Extraction) -> dict:
    """The subtotal and VAT this invoice printed, read from its payload.

    Only the headline `total` is a column on `extractions`; the subtotal and
    the tax live in the stored document. Read here rather than threaded
    through every caller, and tolerant of an unreadable payload — a document
    that will not parse should not stop somebody recording a deduction they
    have already made.
    """
    figures = {
        "subtotal": to_decimal(extraction.subtotal),
        "tax": to_decimal(extraction.tax_total),
        "taxPercentage": None,
    }
    # The columns are the fast path and cover everything written since P4.1.
    # Rows stored before that have them backfilled by the migration, so the
    # payload read below is for the case where neither figure is on the
    # document at all - and for the tax percentage, which has no column
    # because nothing aggregates it.
    if figures["subtotal"] is not None and figures["tax"] is not None:
        return figures
    try:
        data = load_document(extraction)
    except Exception:  # pragma: no cover - defensive; load_document catches
        return figures
    if not isinstance(data, dict):
        return figures
    if figures["subtotal"] is None:
        figures["subtotal"] = to_decimal(data.get("subtotal"))
    if figures["tax"] is None:
        figures["tax"] = to_decimal(data.get("tax"))
    figures["taxPercentage"] = to_decimal(data.get("tax_percentage"))
    return figures


def withholding_base(
    extraction: Extraction, settings: TaxSettings, figures: dict | None = None
) -> Decimal:
    """The amount the rate applies to.

    VAT-exclusive unless the organization has said otherwise. Prefers the
    subtotal the supplier printed; falls back to total less tax, and finally
    to the total — in that order, because each step is a weaker claim about
    the same number and the strongest available one should win.
    """
    total = to_decimal(extraction.total) or ZERO
    if settings.withholding_on_gross:
        return total

    figures = figures if figures is not None else document_figures(extraction)
    subtotal = figures.get("subtotal")
    if subtotal is not None and subtotal > 0:
        return subtotal

    tax = figures.get("tax")
    if tax is not None and ZERO < tax < total:
        return total - tax
    return total


def compute(base, rate) -> Decimal:
    """`base` x `rate`%, rounded to the money places.

    Rounded once, here, rather than carried at full precision into a
    comparison: the figure that matters is the one that will be deducted from
    a payment and written on a remittance, and that figure has two decimal
    places.
    """
    base_amount = to_decimal(base) or ZERO
    percent = to_decimal(rate) or ZERO
    if base_amount <= 0 or percent <= 0:
        return Decimal("0.00")
    return (base_amount * percent / HUNDRED).quantize(
        MONEY_PLACES, rounding=ROUND_HALF_UP
    )


def facts_for(extraction: Extraction) -> dict:
    """What a tax rule can match this invoice on.

    Shares `approvals.invoice_facts` — the category of spend is inherited from
    the matched purchase order for the same reason there, and a second copy of
    that inheritance rule would drift from the first. Adds the supplier's
    entity type, which only tax cares about.
    """
    facts = dict(approvals.invoice_facts(extraction))
    facts["supplierType"] = None
    facts["supplierExempt"] = False
    if extraction.supplier_id:
        supplier = Supplier.query.filter_by(
            id=extraction.supplier_id,
            organization_id=extraction.organization_id,
        ).first()
        if supplier is not None:
            facts["supplierType"] = supplier.tax_entity_type
            facts["supplierExempt"] = bool(supplier.withholding_exempt)
            facts["supplierName"] = supplier.name
    return facts


def suggest(extraction: Extraction) -> dict:
    """What, if anything, should be withheld from this invoice.

    Always returns a verdict rather than None, because "nothing, and here is
    why" is the answer somebody is looking for when they expected a deduction
    and did not get one. `amount` is zero whenever `applicable` is false.
    """
    settings = settings_for(extraction.organization_id)
    result = {
        "applicable": False,
        "reason": None,
        "rule": None,
        "rate": None,
        "base": Decimal("0.00"),
        "amount": Decimal("0.00"),
        "onGross": bool(settings.withholding_on_gross),
    }

    if not settings.withholding_enabled:
        result["reason"] = "Withholding tax is switched off for this organization."
        return result
    if extraction.doc_type != "invoice":
        result["reason"] = "Tax is withheld from invoices."
        return result

    facts = facts_for(extraction)
    if facts.get("supplierExempt"):
        name = facts.get("supplierName") or "This supplier"
        result["reason"] = f"{name} is recorded as exempt from withholding."
        return result

    rule = find_rule(extraction.organization_id, facts)
    if rule is None:
        result["reason"] = "No withholding rule covers this invoice."
        return result

    base = withholding_base(extraction, settings)
    amount = compute(base, rule.rate)
    if amount <= 0:
        result["reason"] = (
            "The rule applies, but there is nothing to withhold from this "
            "invoice's value."
        )
        result["rule"] = rule
        result["rate"] = to_decimal(rule.rate)
        return result

    result.update({
        "applicable": True,
        "rule": rule,
        "rate": to_decimal(rule.rate),
        "base": base,
        "amount": amount,
    })
    return result


# ─── Applying ────────────────────────────────────────────────────────────────
def check_can_withhold(extraction: Extraction) -> None:
    """Raise unless tax may be withheld from this invoice at all."""
    if extraction.deleted_at is not None:
        raise TaxError("That invoice has been deleted.", "INVOICE_DELETED")
    if extraction.doc_type != "invoice":
        raise TaxError("Tax is withheld from invoices.", "NOT_AN_INVOICE")
    if extraction.withholding_remitted_at is not None:
        # The money has gone to the revenue authority. Changing the figure now
        # would make the remittance record disagree with the invoice it was
        # calculated from, and the correction belongs in the next return.
        raise TaxError(
            "This withholding has already been remitted. Record the "
            "correction against the next remittance rather than changing "
            "this one.",
            "ALREADY_REMITTED",
        )


def apply_withholding(
    extraction: Extraction,
    *,
    user_id: str | None,
    rate=None,
    amount=None,
    rule: TaxRule | None = None,
) -> dict:
    """Record that tax is being withheld from this invoice.

    Either a rate (and the amount is computed) or an explicit amount, because
    both happen: a rate is the normal case, and an amount typed in is what you
    need when the deduction was agreed with the supplier or calculated outside
    the product. Giving neither is an error rather than a no-op.

    Returns warnings rather than refusing: like an overpayment, a deduction
    that leaves the invoice looking overpaid is a thing somebody has already
    done, and a ledger that refuses to record it is useless precisely for the
    transactions that need explaining.
    """
    check_can_withhold(extraction)
    settings = settings_for(extraction.organization_id)

    parsed_rate = parse_rate(rate) if rate is not None else None
    parsed_amount = money(amount) if amount is not None else None

    if parsed_rate is None and parsed_amount is None:
        raise TaxError("Give a rate or an amount to withhold.", "RATE_REQUIRED")
    if parsed_rate is not None and parsed_rate <= 0:
        raise TaxError("A withholding rate must be more than zero.", "INVALID_RATE")
    if parsed_rate is not None and parsed_rate > MAX_RATE:
        raise TaxError(
            f"A withholding rate above {MAX_RATE}% is almost certainly a "
            "typo. Enter the rate as a percentage, so 5 for 5%.",
            "INVALID_RATE",
        )

    base = withholding_base(extraction, settings)
    if parsed_amount is None:
        parsed_amount = compute(base, parsed_rate)
    if parsed_amount <= 0:
        raise TaxError(
            "A withheld amount must be more than zero. To remove a "
            "deduction, clear it instead.",
            "INVALID_AMOUNT",
        )

    total = to_decimal(extraction.total) or ZERO
    if total > 0 and parsed_amount > total:
        raise TaxError(
            "You cannot withhold more than the invoice total.",
            "EXCEEDS_TOTAL",
        )

    extraction.withholding_amount = parsed_amount
    extraction.withholding_rate = parsed_rate
    extraction.withholding_rule_id = rule.id if rule is not None else None
    extraction.withholding_applied_at = utcnow()
    extraction.withholding_applied_by_user_id = user_id
    payments.recompute_payment_state(extraction)

    warnings = []
    paid = to_decimal(extraction.amount_paid) or ZERO
    if total > 0 and paid + parsed_amount > total:
        over = paid + parsed_amount - total
        warnings.append(
            f"This invoice has {paid} recorded as paid, so withholding "
            f"{parsed_amount} leaves it over-settled by {over}. Check whether "
            "the supplier was paid the gross amount by mistake."
        )
    if (
        parsed_rate is not None
        and base > 0
        and parsed_amount != compute(base, parsed_rate)
    ):
        warnings.append(
            "The amount withheld does not match the rate applied to this "
            "invoice's value."
        )
    return {"amount": parsed_amount, "base": base, "warnings": warnings}


def clear_withholding(extraction: Extraction) -> None:
    """Remove a deduction recorded in error.

    Allowed only before remittance, for the reason in `check_can_withhold`.
    """
    check_can_withhold(extraction)
    extraction.withholding_amount = ZERO
    extraction.withholding_rate = None
    extraction.withholding_rule_id = None
    extraction.withholding_applied_at = None
    extraction.withholding_applied_by_user_id = None
    payments.recompute_payment_state(extraction)


def remit(
    extraction: Extraction,
    *,
    user_id: str | None,
    reference: str,
    remitted_on=None,
) -> None:
    """Record that the withheld tax has been paid over to the authority."""
    withheld = to_decimal(extraction.withholding_amount) or ZERO
    if withheld <= 0:
        raise TaxError(
            "Nothing has been withheld from this invoice.", "NOTHING_WITHHELD"
        )
    if extraction.withholding_remitted_at is not None:
        raise TaxError(
            "This withholding has already been remitted.", "ALREADY_REMITTED"
        )
    if not (reference or "").strip():
        # A remittance nobody can trace to a receipt is not evidence of
        # anything, and evidence is the entire point of recording it.
        raise TaxError(
            "Enter the remittance reference or receipt number.",
            "REFERENCE_REQUIRED",
        )
    when = remitted_on or date.today()
    if isinstance(when, date) and when > date.today():
        raise TaxError(
            "A remittance cannot be dated in the future.", "FUTURE_DATE"
        )
    extraction.withholding_remitted_at = (
        datetime(when.year, when.month, when.day)
        if isinstance(when, date) and not isinstance(when, datetime)
        else when
    )
    extraction.withholding_remittance_reference = reference.strip()[:200]
    extraction.withholding_remitted_by_user_id = user_id


# ─── VAT ─────────────────────────────────────────────────────────────────────
def vat_check(extraction: Extraction, settings: TaxSettings | None = None):
    """Does the VAT on this invoice agree with what the organization expects?

    Returns None when there is nothing to say — no expected rate configured,
    no readable figures, or a match. Reports rather than corrects, per rule 2.

    The tolerance is deliberately generous (one currency unit, or 0.5 of a
    percentage point) because a supplier computing VAT per line and rounding
    each one will differ from the same rate applied to the invoice total, and
    flagging that difference on every invoice would teach people to ignore
    the check that catches a real error.
    """
    settings = settings or settings_for(extraction.organization_id)
    expected_rate = to_decimal(settings.expected_vat_rate)
    if expected_rate is None or expected_rate <= 0:
        return None

    figures = document_figures(extraction)
    total = to_decimal(extraction.total)
    tax = figures.get("tax")
    if total is None or total <= 0 or tax is None:
        return None

    subtotal = figures.get("subtotal")
    base = subtotal if subtotal is not None and subtotal > 0 else total - tax
    if base is None or base <= 0:
        return None

    expected = compute(base, expected_rate)
    difference = tax - expected
    if abs(difference) <= Decimal("1.00"):
        return None

    actual_rate = (tax / base * HUNDRED).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    if abs(actual_rate - expected_rate) <= Decimal("0.5"):
        return None

    return {
        "code": "vat_rate_differs",
        "expectedRate": expected_rate,
        "actualRate": actual_rate,
        "expectedTax": expected,
        "actualTax": tax,
        "difference": difference,
        "message": (
            f"VAT on this invoice is {actual_rate}% ({tax}), and this "
            f"organization expects {expected_rate}% ({expected})."
        ),
    }


# ─── Aggregates ──────────────────────────────────────────────────────────────
def remittance_due(withheld_on: date, settings: TaxSettings) -> date:
    """When tax withheld on `withheld_on` must be remitted.

    The configured day of the *following* month, which is how Nigeria's
    deadline works and how most such deadlines work. Clamped to the length of
    that month, so a 31st configured against February does not raise.
    """
    day = int(settings.remittance_day_of_month or 21)
    year = withheld_on.year + (1 if withheld_on.month == 12 else 0)
    month = 1 if withheld_on.month == 12 else withheld_on.month + 1
    # Last day of the target month, without importing a calendar module for
    # one line: step back from the first of the month after it.
    following_year = year + (1 if month == 12 else 0)
    following_month = 1 if month == 12 else month + 1
    last_day = (date(following_year, following_month, 1) - date.resolution).day
    return date(year, month, min(day, last_day))


def withholding_summary(organization_id: str, *, today=None) -> dict:
    """Withheld, remitted and still to remit — per currency.

    Per currency for the same reason as `payments.payables_summary`: a single
    total spanning NGN and USD is a meaningless number that looks
    authoritative.
    """
    rows = (
        db.session.query(
            Extraction.currency,
            Extraction.withholding_remitted_at.is_(None),
            db.func.count(Extraction.id),
            db.func.sum(
                Extraction.withholding_amount, type_=db.Numeric(18, 4)
            ),
        )
        .filter(
            Extraction.organization_id == organization_id,
            Extraction.deleted_at.is_(None),
            Extraction.doc_type == "invoice",
            Extraction.withholding_amount > 0,
        )
        .group_by(Extraction.currency, Extraction.withholding_remitted_at.is_(None))
        .all()
    )

    by_currency: dict[str, dict] = {}
    for currency, outstanding, count, amount in rows:
        key = currency or "—"
        bucket = by_currency.setdefault(
            key,
            {
                "currency": key,
                "withheld": ZERO,
                "toRemit": ZERO,
                "remitted": ZERO,
                "invoices": 0,
            },
        )
        total = to_decimal(amount) or ZERO
        bucket["withheld"] += total
        bucket["invoices"] += count
        bucket["toRemit" if outstanding else "remitted"] += total

    return {"byCurrency": [by_currency[k] for k in sorted(by_currency)]}


def outstanding_remittances(organization_id: str, *, limit: int = 200) -> list:
    """Invoices with tax withheld that has not been paid over yet."""
    return (
        Extraction.query.filter(
            Extraction.organization_id == organization_id,
            Extraction.deleted_at.is_(None),
            Extraction.doc_type == "invoice",
            Extraction.withholding_amount > 0,
            Extraction.withholding_remitted_at.is_(None),
        )
        .order_by(Extraction.withholding_applied_at.asc())
        .limit(limit)
        .all()
    )
