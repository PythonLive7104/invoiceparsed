"""Per-organization validation rules (P1.2).

`validate_invoice` has always taken a `required_fields` argument; what was
missing was anywhere for an organization to say what theirs are. These tests
are mostly about one distinction that is easy to get wrong and expensive when
you do:

**NULL is not the same as empty.** NULL means "use the product defaults". An
empty list means "require nothing", which is a choice somebody made — and a
settings reader that collapsed the two would silently restore the defaults on
the next read and start flagging every invoice again.

The other theme is that configuring this changes what gets *reported* and
never what gets *written*. Validation does not mutate extracted figures, and a
test holds that line.
"""
import pytest

from roles import ACCOUNTANT, VIEWER
from tests.conftest import auth_header, join_org, make_org, make_user, org_header


@pytest.fixture
def owner(app):
    return make_user(app, email="owner@example.com", plan="free")


def settings_of(client, headers):
    return client.get("/api/validation/settings", headers=headers).get_json()[
        "settings"
    ]


def put(client, headers, **body):
    return client.put("/api/validation/settings", json=body, headers=headers)


def make_invoice(app, owner, document):
    """Store a document and return the row, without running extraction."""
    from documents import apply_headline_fields
    from extensions import db
    from invoice_schema import normalize
    from models import Extraction

    normalized = normalize(document)
    with app.app_context():
        row = Extraction(
            organization_id=owner["organization_id"], user_id=owner["id"],
            doc_type="invoice", file_name="x.pdf",
            file_type="application/pdf", file_size=10, data="{}",
            status="completed",
        )
        apply_headline_fields(row, normalized)
        db.session.add(row)
        db.session.commit()
        return row.id


def verdict_for(app, owner, document):
    import validation
    from invoice_schema import normalize

    with app.app_context():
        return validation.validate_for_organization(
            normalize(document), owner["organization_id"]
        )


# A supplier the matcher can identify, so the ONLY thing wrong with this
# document is the missing invoice number. Without the tax ID the validator
# also reports `supplier_unidentifiable`, and a test asserting "valid" would
# then be asserting something about the fixture rather than the setting.
MISSING_NUMBER = {
    "vendor": {"name": "Acme Supplies Ltd", "tax_id": "NG-12345678",
               "email": "accounts@acme.example"},
    "invoice_number": None,
    "invoice_date": "2026-11-01",
    "currency": "NGN",
    "line_items": [{"description": "Widget", "quantity": 1,
                    "unit_price": "100.00", "amount": "100.00"}],
    "subtotal": "100.00", "tax": 0, "total": "100.00",
    "confidence": {},
}


# ─── Defaults ────────────────────────────────────────────────────────────────
def test_the_defaults_apply_until_somebody_changes_them(app, client, owner):
    import validation

    body = settings_of(client, auth_header(app, owner))
    assert body["usingDefaults"] is True
    assert body["requiredFields"] == list(validation.DEFAULT_REQUIRED_FIELDS)


def test_the_payload_carries_the_options_and_their_labels(app, client, owner):
    """So a client never has to keep its own copy of the field names."""
    import validation

    body = settings_of(client, auth_header(app, owner))
    assert body["options"] == list(validation.REQUIREABLE_FIELDS)
    assert body["labels"]["vendor_name"] == "Supplier name"


def test_reading_the_settings_creates_the_row_once(app, client, owner):
    from models import ValidationSettings

    headers = auth_header(app, owner)
    settings_of(client, headers)
    settings_of(client, headers)
    with app.app_context():
        assert ValidationSettings.query.filter_by(
            organization_id=owner["organization_id"]
        ).count() == 1


# ─── The NULL / empty distinction ────────────────────────────────────────────
def test_requiring_nothing_is_a_choice_that_survives_a_reread(
    app, client, owner
):
    """The test this file exists for. An organization that deliberately
    requires nothing must not have the defaults restored on the next read."""
    headers = auth_header(app, owner)
    put(client, headers, requiredFields=[])

    body = settings_of(client, headers)
    assert body["requiredFields"] == []
    assert body["usingDefaults"] is False

    # And it actually takes effect: an invoice with no number is now valid.
    assert verdict_for(app, owner, MISSING_NUMBER)["status"] == "valid"


def test_sending_null_restores_the_defaults(app, client, owner):
    import validation

    headers = auth_header(app, owner)
    put(client, headers, requiredFields=[])
    assert settings_of(client, headers)["usingDefaults"] is False

    put(client, headers, requiredFields=None)
    body = settings_of(client, headers)
    assert body["usingDefaults"] is True
    assert body["requiredFields"] == list(validation.DEFAULT_REQUIRED_FIELDS)


# ─── Effect ──────────────────────────────────────────────────────────────────
def test_a_missing_required_field_makes_an_invoice_invalid(app, client, owner):
    assert verdict_for(app, owner, MISSING_NUMBER)["status"] == "invalid"


def test_dropping_a_field_from_the_list_stops_it_being_reported(
    app, client, owner
):
    headers = auth_header(app, owner)
    put(client, headers,
        requiredFields=["vendor_name", "invoice_date", "total", "currency"])

    verdict = verdict_for(app, owner, MISSING_NUMBER)
    assert verdict["status"] == "valid"
    assert not any(
        issue["code"] == "missing_invoice_number" for issue in verdict["issues"]
    )


def test_adding_a_field_starts_reporting_it(app, client, owner):
    """`due_date` is not required by default; an organization on strict
    payment terms may want it."""
    headers = auth_header(app, owner)
    import validation

    put(client, headers,
        requiredFields=[*validation.DEFAULT_REQUIRED_FIELDS, "due_date"])

    document = {**MISSING_NUMBER, "invoice_number": "INV-1", "due_date": None}
    verdict = verdict_for(app, owner, document)
    assert verdict["status"] == "invalid"
    assert any(
        issue["code"] == "missing_due_date" for issue in verdict["issues"]
    )


def test_an_unknown_field_name_is_dropped_rather_than_rejected(
    app, client, owner
):
    """A client sending a field this version does not know about should not
    make the settings screen unusable."""
    headers = auth_header(app, owner)
    response = put(client, headers,
                   requiredFields=["total", "not_a_real_field"])
    assert response.status_code == 200
    assert response.get_json()["settings"]["requiredFields"] == ["total"]


def test_the_stored_order_is_stable_whatever_order_they_arrive_in(
    app, client, owner
):
    headers = auth_header(app, owner)
    first = put(client, headers,
                requiredFields=["currency", "total"]).get_json()
    second = put(client, headers,
                 requiredFields=["total", "currency"]).get_json()
    assert first["settings"]["requiredFields"] == (
        second["settings"]["requiredFields"]
    )


# ─── The confidence threshold ────────────────────────────────────────────────
def test_the_confidence_threshold_can_be_tightened(app, client, owner):
    """A business receiving clean digital PDFs can afford to be strict; one
    photographing carbon copies cannot."""
    headers = auth_header(app, owner)
    document = {
        **MISSING_NUMBER,
        "invoice_number": "INV-1",
        "confidence": {"total": 0.7},
    }
    # 0.7 is above the 0.55 default, so nothing is reported.
    assert verdict_for(app, owner, document)["status"] == "valid"

    put(client, headers, lowConfidenceThreshold="0.8")
    verdict = verdict_for(app, owner, document)
    assert verdict["status"] != "valid"


def test_a_threshold_outside_zero_to_one_is_refused(app, client, owner):
    """Zero would mean nothing is ever low-confidence and one would mean
    everything is; both make the check pointless while looking like it
    works."""
    headers = auth_header(app, owner)
    for value in ("0", "1", "1.5", "-0.2"):
        response = put(client, headers, lowConfidenceThreshold=value)
        assert response.status_code == 400, value
        assert "lowConfidenceThreshold" in response.get_json()["fields"]


def test_clearing_the_threshold_returns_to_the_default(app, client, owner):
    import validation

    headers = auth_header(app, owner)
    put(client, headers, lowConfidenceThreshold="0.8")
    put(client, headers, lowConfidenceThreshold=None)
    assert settings_of(client, headers)["lowConfidenceThreshold"] is None
    with app.app_context():
        assert validation.threshold_for(
            owner["organization_id"]
        ) == validation.LOW_CONFIDENCE


# ─── The line validation must not cross ──────────────────────────────────────
def test_validation_never_changes_the_extracted_figures(app, client, owner):
    """Stated in the brief and worth a test: these settings decide what gets
    reported, not what gets written."""
    import validation
    from invoice_schema import normalize

    document = normalize({**MISSING_NUMBER, "invoice_number": "INV-1"})
    before = dict(document)
    with app.app_context():
        validation.validate_for_organization(
            document, owner["organization_id"]
        )
    assert document == before


# ─── Reach ───────────────────────────────────────────────────────────────────
def test_the_configured_rules_reach_the_api_payload(app, client, owner):
    """The verdict is recomputed on read, so changing the rules changes what
    an already-stored document reports without re-extracting it."""
    headers = auth_header(app, owner)
    eid = make_invoice(app, owner, MISSING_NUMBER)

    before = client.get(f"/api/extractions/{eid}", headers=headers).get_json()
    assert before["validation"]["status"] == "invalid"

    put(client, headers, requiredFields=[])
    after = client.get(f"/api/extractions/{eid}", headers=headers).get_json()
    assert after["validation"]["status"] == "valid"


# ─── Permissions and tenancy ─────────────────────────────────────────────────
def test_an_accountant_can_read_but_not_change_the_rules(app, client, owner):
    """Somebody asking "why is this flagged?" deserves to see the rule that
    flagged it; deciding what the whole organization must stop and look at is
    an administrator's call."""
    org = make_org(app, owner, plan="pro")
    clerk = make_user(app, email="clerk@example.com")
    join_org(app, org, clerk, ACCOUNTANT)
    headers = org_header(app, clerk, org)

    assert client.get("/api/validation/settings",
                      headers=headers).status_code == 200
    assert put(client, headers, requiredFields=[]).status_code == 403


def test_a_viewer_can_read_them(app, client, owner):
    org = make_org(app, owner, plan="pro")
    watcher = make_user(app, email="watcher@example.com")
    join_org(app, org, watcher, VIEWER)
    assert client.get(
        "/api/validation/settings", headers=org_header(app, watcher, org)
    ).status_code == 200


def test_the_free_plan_can_configure_validation(app, client, owner):
    """Not behind the payables capability: validation applies to every
    extraction on every plan, and making the free plan's definition of a
    valid invoice unconfigurable would gate the thing the product does rather
    than the thing it sells."""
    headers = auth_header(app, owner)
    assert owner["plan"] == "free"
    assert client.get("/api/validation/settings",
                      headers=headers).status_code == 200
    assert put(client, headers, requiredFields=["total"]).status_code == 200


def test_settings_do_not_leak_between_organizations(app, client, owner):
    headers = auth_header(app, owner)
    put(client, headers, requiredFields=[])

    other = make_user(app, email="other@example.com", plan="free")
    body = settings_of(client, auth_header(app, other))
    assert body["usingDefaults"] is True
