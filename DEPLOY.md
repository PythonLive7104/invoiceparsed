# Deploying InvoiceParsed (Docker, single VPS)

This deploys two containers — the Flask API (gunicorn) and an nginx that serves
the React SPA and reverse-proxies `/api` to the API, plus Postgres (the app's
own database), Redis and a nightly database backup. Only OpenAI and Resend are
external — the database runs here, so there's nothing to provision.

Tested target: a 2 GB / 1 vCPU / 40 GB KVM VPS (e.g. InterServer $3/mo).

---

## 0. Provision the VPS

- **Use Ubuntu *Server* 24.04**, not Desktop — a desktop GUI wastes ~0.5–1 GB of
  your 2 GB on something a server never uses.
- Point your domain's DNS **A record** at the VPS IP (e.g. `invoiceparsed.com`).

## 1. First-time server setup

SSH in as root (or a sudo user), then:

```bash
# Update
apt update && apt -y upgrade

# 2 GB swap — safety net for image builds / memory spikes on a 2 GB box
fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
echo '/swapfile none swap sw 0 0' >> /etc/fstab

# Docker + compose plugin
curl -fsSL https://get.docker.com | sh

# Run docker without sudo (fixes "permission denied … docker.sock").
# Log out/in after this for the group to take effect.
usermod -aG docker $USER
```

## 2. Get the code and configure secrets

```bash
git clone <your-repo-url> invoiceparsed && cd invoiceparsed

# App secrets (OpenAI, JWT, Bachs, Resend)
cp backend/.env.example backend/.env
nano backend/.env

# Stack config (database password, TLS domain, frontend build args)
cp .env.example .env
nano .env                 # at minimum: set POSTGRES_PASSWORD
```

Set these for production in `backend/.env`:

| Key | Value |
|-----|-------|
| `JWT_SECRET` | a long random string — `python3 -c "import secrets;print(secrets.token_urlsafe(48))"` |
| *(database)* | nothing to set — Postgres runs as the `db` service and `docker-compose.yml` wires it up. Set `POSTGRES_PASSWORD` in the **root** `.env` (`cp .env.example .env`). See [DB.md](DB.md). |
| `OPENAI_API_KEY` | your OpenAI key |
| `RESEND_API_KEY`, `RESEND_FROM` | Resend key + verified sender |
| `APP_URL` | `https://invoiceparsed.com` (used in email links) |
| `FRONTEND_ORIGIN` | `https://invoiceparsed.com` (CORS allow-list) |
| `GOOGLE_CLIENT_ID` | your Google OAuth client id (optional) |
| `BACHS_*` | leave blank until you have a Bachs account; plan changes are then refused unless `BILLING_DEMO_MODE=true` |

> The frontend is built **same-origin** (`VITE_API_URL=""`), so the browser calls
> `/api` on your domain and nginx proxies it to the API — no separate API
> subdomain or CORS round-trips needed.

## 3. Build and run

```bash
docker compose up -d --build
```

That's it — the app is live on **port 80**. Check it:

```bash
docker compose ps
curl -s localhost/api/health        # {"status":"ok",...}
docker compose logs -f backend      # tail logs
```

Updating later:

```bash
git pull && docker compose up -d --build
```

## 4. HTTPS / SSL certificate

The base compose serves plain HTTP on :80. To get a real, auto-renewing SSL
certificate, use the included **Caddy** override — it obtains and renews a free
Let's Encrypt certificate automatically and proxies to the app over HTTPS.

**Prerequisites:** your domain's DNS **A record** (and `www`, if used) must point
at this server's IP, and ports **80 + 443** must be open. Let's Encrypt cannot
issue a certificate for a bare IP — you need the domain pointed first.

```bash
# Replace with your domain. Brings up backend + web + caddy (TLS).
SITE_DOMAIN=invoiceparsed.com \
  docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
```

Caddy fetches the certificate on first start (watch `docker compose logs caddy`).
Then `https://invoiceparsed.com` works, with HTTP auto-redirecting to HTTPS and
`www` redirecting to the apex. Certificates are stored in the `caddy_data`
volume and renew automatically — don't delete that volume.

> Tip: persist these in the root `.env` (Compose reads it automatically — start
> from `.env.example`), then just run `docker compose up -d --build`:
> ```
> COMPOSE_FILE=docker-compose.yml:docker-compose.prod.yml
> SITE_DOMAIN=invoiceparsed.com
> # Build-time frontend vars (Vite bakes them in; frontend/.env is NOT used by Docker):
> VITE_GOOGLE_CLIENT_ID=xxxxx.apps.googleusercontent.com   # required for the Google button to show
> VITE_SENTRY_DSN=                                          # optional (frontend error monitoring)
> ```
> ⚠️ After changing any `VITE_*` value you must **rebuild** (`--build`) — they're
> compiled into the static bundle, not read at runtime.

**Alternative (no server TLS): Cloudflare.** Put the domain behind Cloudflare and
set SSL mode to Full — TLS terminates at Cloudflare with zero server changes.
Keep the base compose (port 80) for the origin.

## 5. Google OAuth (if enabled)

Because the app is now same-origin, update your Google Cloud OAuth client:

- **Authorized JavaScript origins:** `https://invoiceparsed.com`
- **Authorized redirect URIs:** `https://invoiceparsed.com/api/auth/google/callback`

(Plus `http://localhost:5173` / `http://localhost:5000/...` for local dev.)

## 6b. Error monitoring (Sentry) — optional

Create a project at sentry.io (one "Python/Flask" + one "React"), then:

- `backend/.env`: set `SENTRY_DSN=` to the backend DSN.
- Root compose `.env`: set `VITE_SENTRY_DSN=` to the frontend DSN, then rebuild
  (`docker compose up -d --build`).

Both stay disabled when their DSN is blank, so dev/tests never report.

## 6. Bachs payments (when ready)

Add to `backend/.env` and `docker compose up -d --build`:

```env
BACHS_SECRET_KEY=sk_live_...           # sk_sandbox_... while testing
BACHS_API_BASE=https://api.bachs.io    # https://sandbox-api.bachs.io while testing
BACHS_WEBHOOK_SECRET=whsec_...
BACHS_PRODUCT_STARTER=prod_...
BACHS_PRODUCT_PRO=prod_...
BACHS_PRODUCT_BUSINESS=prod_...
```

Bachs has no "plan" objects, so each paid tier needs a **recurring product**
created once in the Bachs dashboard with a monthly `billing_cycle`. Paste the
`prod_...` ids above. Subscriptions currently bill USD cards only.

In the Bachs Developer Portal → Webhooks, add the endpoint:

`https://invoiceparsed.com/api/billing/webhook`

That is the apex domain, not an `api.` subdomain — nginx proxies `/api/` on the
same host that serves the app. Then copy that endpoint's **signing secret** into
`BACHS_WEBHOOK_SECRET`; reveal it first, because copying the masked value makes
every delivery fail signature verification. It is per-endpoint and is NOT the
API key, so sandbox and live need separate secrets.

A key only works against its own environment: an `sk_sandbox_` key with the live
API base returns 401. `APP_URL` must be a public https URL, because Bachs
refuses a `success_url` on localhost even in sandbox.

## 7. The extraction worker

Extraction runs in a separate `worker` container, not in the API. `docker
compose up -d --build` starts it alongside everything else; there is nothing
extra to configure.

Check it came up:

```bash
docker compose ps worker
docker compose logs -f worker
```

A healthy worker logs `worker starting on queues: documents, bulk`. If it logs
`JOB_QUEUE_URL is not set` the queue is off and the API falls back to
extracting inline — the product still works, it is just back to holding a
request thread for the duration.

**Two queues.** `documents` is drained before `bulk`, so a single invoice
uploaded behind a sixty-page statement is still answered in seconds.
Statements and multi-page uploads go to `bulk`. On a bigger box you can run a
second worker pinned to one queue:

```bash
docker compose run -d --name worker-bulk worker python worker.py bulk
```

**The uploads volume is shared on purpose.** The queue carries an extraction
id, not the document, and the worker reads the pages off the same disk the API
wrote them to. Remove that mount and every job fails with "the uploaded file
could not be read back from storage".

**Redis is now durable.** It used to be ephemeral because it only held
rate-limit counters. It now also holds the job queue, so the compose file
enables append-only persistence with a `redisdata` volume. Anything that still
slips through leaves a row in `processing`, which the sweeper fails on the
next history read or worker restart rather than leaving it claiming to be busy
for ever.

**A stuck upload** is a row showing "processing" long after it should have
finished. Check `docker compose logs worker` first; the sweeper will fail it
automatically once no live job could still exist, and the customer sees a
message telling them to upload it again rather than a silent dead end.

---

## 8. Upgrading to this release (migrations)

Ten migrations ship together on top of the background-queue one
(`c387cbbcd244`), from `2c03d209719a` (invoice approval state) through
`a4d17c92e0b8` (accounting export batches). `docker compose exec backend flask
db current` should report `a4d17c92e0b8 (head)` afterwards. The container entrypoint runs
them before the server starts and **refuses to serve if they fail**, so there
is nothing to run by hand.

Two things to know first:

- **The first boot is slower than usual.** `9d6f2ab7c418` backfills
  `subtotal` and `tax_total` onto every existing invoice and receipt by reading
  each stored document, in batches. On a database with tens of thousands of
  documents allow a few extra minutes. It is resumable, skips anything it
  cannot read (those rows keep NULL, which is what NULL means), and is safe to
  retry.
- **Take a backup first** (`./backups` has the nightly dump, or run the dump
  command in [DB.md](DB.md)). Every migration has a tested downgrade, but a
  backup is the only thing that undoes the backfill's data.

Existing invoices have no `payment_state` until the payables ledger, a
supplier scorecard or the assistant is first opened, which refreshes them. New
invoices get one the moment they are extracted.

## 9. Invoice inbox by email (optional)

Off unless **both** are set in `backend/.env`; with no secret the webhook
returns 404 on purpose, and the inbox screen tells the user their address will
not receive anything yet.

| Key | Value |
|-----|-------|
| `INBOUND_EMAIL_DOMAIN` | a **subdomain** you control, e.g. `in.invoiceparsed.com` — a subdomain so its MX records cannot interfere with the mail that delivers your own |
| `INBOUND_EMAIL_SECRET` | a long random string; the provider signs every delivery with it |

Then point that subdomain's MX records at your inbound mail provider and have
it `POST` each message to `https://<your domain>/api/inbound/email` with the
header `X-Signature: <hex HMAC-SHA256 of the raw request body, keyed with
INBOUND_EMAIL_SECRET>`.

> **Not yet verified against a real provider.** The body the endpoint expects
> is `{messageId, to, from, subject, attachments: [{filename, contentType,
> content}]}` with `content` base64, either at the top level or under `data`.
> That is this application's contract, covered by tests that sign and send it
> exactly that way. A provider's native webhook format may differ (some deliver
> attachments by reference rather than inline), in which case a small
> translation step is needed in front of it. Send a real test message and
> check `/dashboard/inbox` before telling any supplier about the address.

## 10. Exporting to accounting software

Needs no configuration of its own. An administrator chooses the default expense
account (and any per-category accounts) on the **Export to accounting** screen
before the first bills export; until then the screen explains what is missing
and refuses, rather than producing a file the import would reject.

> **Not yet checked against real import screens.** The full-detail layout is
> ours and exact. The QuickBooks, Xero and Zoho column headings follow each
> product's bill-import template as we understand it and have not been compared
> with a current one; the screen tells users to check them before their first
> import. If a heading is wrong it is a one-line change in the `*_BILL` lists in
> `backend/accounting_export.py`. Import one real file into a test company in
> each product you intend to promise before you tell customers it works.

## 11. The financial assistant (optional)

Works with no extra configuration: the suggested questions run directly and
need no model. Typed questions use the existing `OPENAI_API_KEY`.

| Key | Default | Meaning |
|-----|---------|---------|
| `MODEL_ASSISTANT` | `OPENAI_MODEL` | model used to pick a report and word the result; it never reads documents, so it does not need the vision model the extractors use |
| `RATELIMIT_ASSISTANT` | `12 per minute` | per-client limit on typed questions |
| `ASSISTANT_DAILY_LIMIT` | `200` | typed questions per **organization** per day. Each costs two model calls; the suggested questions are free and not counted |

Every question is recorded in `assistant_queries` (who, what, which report ran
with which parameters) and is readable at `/api/assistant/log` by roles with
audit access. Results are deliberately not stored.

---

## Notes / sizing

- **Memory budget:** Postgres (~150 MB) + nginx (~30 MB) + Redis (~5–10 MB) +
  gunicorn (2–3 gthread workers, ~400–700 MB) fits under 2 GB. Scale workers with
  `WEB_CONCURRENCY` in `backend/.env`; Postgres is tuned for a 2 GB box
  (`shared_buffers=128MB`) in `docker-compose.yml`.
- **Persistence:** the database is in the `pgdata` volume and uploaded originals
  in `uploads`. Both survive `docker compose down`; `down -v` deletes them.
  Nightly database dumps land in `./backups` — copy them off-box (see
  [DB.md](DB.md)).
- **Rate limiting** uses a bundled **Redis** container, so limits are shared and
  exact across all gunicorn workers (`RATELIMIT_STORAGE_URI=redis://redis:6379/0`,
  set in compose). Redis is configured ephemeral (no disk persistence) since it
  only holds rate-limit counters; it idles at ~5–10 MB.
- **Building on a 2 GB box:** the Vite build is memory-light, and the swap from
  step 1 covers any spike. Alternatively build images elsewhere and push to a
  registry.
