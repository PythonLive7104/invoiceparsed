"""What kind of spend an invoice is. (P1.9)

The brief asks for invoices to be categorized automatically. This does it with
a per-organization table of keyword and supplier mappings rather than a model,
for a reason that is specific rather than general: **the category is not
decoration.** An approval rule can route on it (P2.5), a withholding rule can
match on it (P2.9), and the spend reports group by it (P4.1). A
mis-categorized invoice is therefore not a cosmetic problem - it is an invoice
sent to the wrong approver, or tax deducted at the wrong rate, because
something guessed.

So: rules, readable and correctable, and an explicit record of where each
category came from.

Four rules.

1. **The order outranks everything.** Where an invoice is matched to a
   purchase order that carries a category, that category wins. Procurement
   decided what kind of spend it was committing to; the invoice is only the
   supplier's account of that commitment, and a keyword disagreeing with the
   order is the keyword being wrong.

2. **A person outranks a rule.** A category somebody set by hand is never
   overwritten by a later re-categorization.

3. **One rule applies** - the highest-priority active one whose every
   condition matches. Combining matches would produce a category nobody can
   explain, and this one causes routing.

4. **Where the category came from is recorded.** `category_source` is
   `order`, `manual` or `rule`. A category a keyword guessed and a category a
   person chose must never look the same to somebody deciding whether to
   trust the routing it caused.

**On not using a model here.** A suggestion pass over what the rules miss is a
reasonable future addition, but it has to arrive as a suggestion a person
confirms, never applied silently - because of rule 1's reasoning in reverse: an
uncategorized invoice is visibly uncategorized, while a confidently wrong
category is invisible until it has routed an approval to the wrong desk.
"""
import logging

from extensions import db
from models import CategoryRule, Extraction, InvoiceMatch, PurchaseOrder

logger = logging.getLogger(__name__)

FROM_ORDER = "order"
FROM_MANUAL = "manual"
FROM_RULE = "rule"
SOURCES = (FROM_ORDER, FROM_MANUAL, FROM_RULE)

MAX_RULES_PER_ORG = 200
# How much of the document's text a keyword is matched against. Enough for the
# vendor name and a realistic set of line items; capped so a 400-line invoice
# cannot turn categorization into a scan of a megabyte of text.
MAX_TEXT = 4000


class CategoryError(Exception):
    def __init__(self, message: str, code: str = "INVALID_CATEGORY"):
        super().__init__(message)
        self.message = message
        self.code = code


def active_rules(organization_id: str) -> list[CategoryRule]:
    """Active rules, highest priority first, then oldest.

    Deterministic when two rules share a priority: an organization with two
    rules at the same priority has made a mistake, and a stable wrong answer
    is one somebody can see and fix.
    """
    return (
        CategoryRule.query.filter_by(
            organization_id=organization_id, active=True
        )
        .order_by(CategoryRule.priority.desc(), CategoryRule.created_at.asc())
        .all()
    )


def document_text(record: Extraction, document: dict | None) -> str:
    """The text a keyword is matched against: vendor name and descriptions.

    Not the whole payload. Matching against every field would mean a keyword
    like "lagos" in an address silently categorizing spend, and an address is
    not what something was bought for.
    """
    parts = [record.vendor_name or ""]
    if isinstance(document, dict):
        vendor = document.get("vendor")
        if isinstance(vendor, dict):
            parts.append(vendor.get("name") or "")
        for line in (document.get("line_items") or [])[:200]:
            if isinstance(line, dict):
                parts.append(str(line.get("description") or ""))
    return " ".join(parts).lower()[:MAX_TEXT]


def rule_matches(rule: CategoryRule, *, supplier_id, text: str) -> bool:
    """Does this rule apply? Every condition it sets has to hold."""
    if rule.supplier_id and rule.supplier_id != supplier_id:
        return False
    if rule.keyword:
        needle = rule.keyword.strip().lower()
        if not needle or needle not in text:
            return False
    # A rule with no conditions at all would categorize everything. The route
    # refuses to create one; this is the belt to that braces.
    return bool(rule.supplier_id or rule.keyword)


def category_from_order(record: Extraction) -> str | None:
    """The category on the purchase order this invoice bills, if any.

    A rejected match carries nothing: somebody said that is not the order this
    invoice belongs to.
    """
    match = InvoiceMatch.query.filter_by(extraction_id=record.id).first()
    if match is None or match.status == InvoiceMatch.REJECTED:
        return None
    po = PurchaseOrder.query.filter_by(
        id=match.purchase_order_id, organization_id=record.organization_id
    ).first()
    return (po.category or None) if po is not None else None


def suggest(record: Extraction, document: dict | None = None) -> dict:
    """What category this invoice should have, and why.

    Returns the verdict rather than just the answer, so a screen can explain
    why an invoice is uncategorized - which is the question somebody actually
    has.
    """
    from_order = category_from_order(record)
    if from_order:
        return {
            "category": from_order,
            "source": FROM_ORDER,
            "rule": None,
            "reason": "Taken from the purchase order this invoice bills.",
        }

    text = document_text(record, document)
    for rule in active_rules(record.organization_id):
        if rule_matches(rule, supplier_id=record.supplier_id, text=text):
            return {
                "category": rule.category,
                "source": FROM_RULE,
                "rule": rule,
                "reason": (
                    f"Matched the rule \"{rule.category}\""
                    + (f" on \"{rule.keyword}\"." if rule.keyword
                       else " for this supplier.")
                ),
            }

    return {
        "category": None,
        "source": None,
        "rule": None,
        "reason": "No category rule covers this invoice.",
    }


def apply_to(record: Extraction, document: dict | None = None) -> bool:
    """Set the category on an invoice. Returns whether anything changed.

    Refuses to overwrite a manual category, per rule 2. Safe to call again on
    the same record - which matters, because it runs on every extraction and
    an invoice can be re-matched to an order later.
    """
    if record.doc_type != "invoice":
        return False
    if record.category_source == FROM_MANUAL:
        return False

    verdict = suggest(record, document)
    if verdict["category"] == record.category:
        return False

    record.category = verdict["category"]
    record.category_source = verdict["source"]
    rule = verdict["rule"]
    record.category_rule_id = rule.id if rule is not None else None
    if rule is not None:
        # Counted so an administrator can see which rules do nothing - usually
        # a typo - and which match everything, usually too broad.
        rule.match_count = (rule.match_count or 0) + 1
    return True


def set_manually(record: Extraction, category: str | None) -> None:
    """Record a category a person chose, or clear one.

    Clearing resets the source too, so the next extraction or re-match is
    allowed to have another go - otherwise clearing a category by hand would
    permanently opt the invoice out of categorization, which is not what
    anybody means by clearing a field.
    """
    if record.doc_type != "invoice":
        raise CategoryError(
            "Categories are set on invoices.", "NOT_AN_INVOICE"
        )
    value = (category or "").strip()
    if value and len(value) > 120:
        raise CategoryError("Keep the category under 120 characters.")
    if not value:
        record.category = None
        record.category_source = None
        record.category_rule_id = None
        return
    record.category = value
    record.category_source = FROM_MANUAL
    record.category_rule_id = None


def known_categories(organization_id: str, *, limit: int = 100) -> list[str]:
    """Categories this organization already uses, for a picker.

    Drawn from the rules AND from what is on the invoices and orders, because
    a category somebody typed by hand is as real as one a rule produced.
    """
    found: set[str] = set()
    for (value,) in (
        db.session.query(CategoryRule.category)
        .filter(CategoryRule.organization_id == organization_id)
        .distinct()
        .limit(limit)
        .all()
    ):
        if value:
            found.add(value)
    for (value,) in (
        db.session.query(Extraction.category)
        .filter(
            Extraction.organization_id == organization_id,
            Extraction.category.isnot(None),
        )
        .distinct()
        .limit(limit)
        .all()
    ):
        if value:
            found.add(value)
    for (value,) in (
        db.session.query(PurchaseOrder.category)
        .filter(
            PurchaseOrder.organization_id == organization_id,
            PurchaseOrder.category.isnot(None),
        )
        .distinct()
        .limit(limit)
        .all()
    ):
        if value:
            found.add(value)
    return sorted(found)


def coverage(organization_id: str) -> dict:
    """How much spend has a category at all, by where it came from.

    The number that says whether this feature is working. An organization
    whose invoices are 90% uncategorized has rules that do not fit what it
    buys, and no report grouped by category will tell it anything.
    """
    rows = (
        db.session.query(
            Extraction.category_source,
            db.func.count(Extraction.id),
        )
        .filter(
            Extraction.organization_id == organization_id,
            Extraction.deleted_at.is_(None),
            Extraction.doc_type == "invoice",
            Extraction.status == "completed",
        )
        .group_by(Extraction.category_source)
        .all()
    )
    counts = {source: 0 for source in SOURCES}
    uncategorized = 0
    for source, count in rows:
        if source in counts:
            counts[source] += count
        else:
            uncategorized += count
    total = sum(counts.values()) + uncategorized
    return {
        "bySource": counts,
        "uncategorized": uncategorized,
        "total": total,
        "coveragePercent": (
            round(sum(counts.values()) * 100 / total) if total else None
        ),
    }


def recategorize(organization_id: str, *, limit: int = 1000) -> int:
    """Re-run the rules over existing invoices. Returns how many changed.

    Needed because rules are written after the invoices arrive: an
    organization sets up its mappings once it has seen what it buys, and
    without this they would only apply to future uploads. Manual categories
    are left alone, per rule 2.
    """
    rows = (
        Extraction.query.filter(
            Extraction.organization_id == organization_id,
            Extraction.deleted_at.is_(None),
            Extraction.doc_type == "invoice",
            Extraction.status == "completed",
            db.or_(
                Extraction.category_source.is_(None),
                Extraction.category_source != FROM_MANUAL,
            ),
        )
        .limit(limit)
        .all()
    )
    from documents import load_document

    changed = 0
    for row in rows:
        try:
            document = load_document(row)
        except Exception:
            document = None
        if apply_to(row, document):
            changed += 1
    return changed
