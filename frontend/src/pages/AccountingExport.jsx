import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertTriangle,
  Check,
  Download,
  FileSpreadsheet,
  Loader2,
  Plus,
  Trash2,
  Undo2,
  Upload,
} from "lucide-react";
import { api, apiError, downloadFile } from "@/lib/api";
import { Button } from "@/components/ui/Button";
import { useAuth } from "@/lib/auth.jsx";
import { PERMISSIONS } from "@/lib/permissions";
import { cn, formatDate, formatMoney } from "@/lib/utils";
import {
  PAYABLES,
  PAYABLES_COPY,
  UpgradePanel,
} from "@/components/dashboard/UpgradePanel";

/**
 * Getting invoices into your accounting software, by file.
 *
 * Four things this screen has to make unmistakable, because getting any of
 * them wrong costs somebody real money:
 *
 *  1. NOTHING IS SENT ANYWHERE. This produces a file you import yourself, and
 *     says so. Nothing connects to your accounting software.
 *  2. A held-back invoice always says WHY. "Not exported" with no reason looks
 *     like a bug; "needs approval" looks like the system working.
 *  3. The QuickBooks, Xero and Zoho layouts are unverified. The screen tells
 *     you to check the headings against your import screen before the first
 *     import, because we have not.
 *  4. Voiding a batch hands its invoices back to be exported again. If the
 *     file was already imported, doing that and re-importing posts every bill
 *     twice, so the button says so at the point of use.
 *
 * A record can only be in one standing file, enforced by the database. A
 * double-click here is harmless.
 */

const KINDS = [
  ["bills", "Bills"],
  ["payments", "Payments"],
  ["vendors", "Suppliers"],
];

const STATUS = {
  exported: { label: "Waiting for import", tone: "border-amber-500/30 bg-amber-500/10 text-amber-200" },
  confirmed: { label: "Imported", tone: "border-emerald-500/25 bg-emerald-500/10 text-emerald-200" },
  voided: { label: "Voided", tone: "border-white/10 bg-white/[0.04] text-slate-400" },
};

const HELD_STYLE = {
  needs_approval: "text-amber-200",
  rejected: "text-rose-200",
  mismatch: "text-rose-200",
  disputed: "text-rose-200",
};

const INPUT =
  "mt-1 w-full rounded-lg border border-white/10 bg-ink-950/60 px-3 py-2 text-sm text-white placeholder:text-slate-600 focus:border-brand-400/50 focus:outline-none";

function Card({ title, hint, children, right }) {
  return (
    <section className="glass rounded-2xl p-5 sm:p-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-white">{title}</h2>
          {hint && <p className="mt-1 max-w-2xl text-xs leading-relaxed text-slate-400">{hint}</p>}
        </div>
        {right}
      </div>
      <div className="mt-4">{children}</div>
    </section>
  );
}

function Totals({ totals }) {
  const entries = Object.entries(totals ?? {});
  if (!entries.length) return null;
  return (
    <span className="tabular-nums">
      {entries.map(([currency, amount], i) => (
        <span key={currency}>
          {i > 0 && " · "}
          {formatMoney(amount, currency)}
        </span>
      ))}
    </span>
  );
}

/* ─── Accounts and tax codes ─────────────────────────────────────────────── */
function AccountSetup({ data, canConfigure, onSaved, defaultOpen }) {
  const [open, setOpen] = useState(defaultOpen);
  const [account, setAccount] = useState(data.settings.defaultAccount ?? "");
  const [vat, setVat] = useState(data.settings.vatCode ?? "VAT");
  const [zero, setZero] = useState(data.settings.zeroCode ?? "No VAT");
  const [map, setMap] = useState(data.accounts ?? []);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  async function save() {
    setBusy(true);
    setError(null);
    try {
      await api.put("/api/accounting/settings", {
        defaultAccount: account,
        vatCode: vat,
        zeroCode: zero,
        accounts: map.filter((m) => m.category.trim() && m.account.trim()),
      });
      onSaved();
    } catch (err) {
      const fields = err?.response?.data?.fields;
      setError(fields ? Object.values(fields).join(" ") : apiError(err, "That didn't save."));
    } finally {
      setBusy(false);
    }
  }

  const unused = (data.categories ?? []).filter(
    (c) => !map.some((m) => m.category.trim().toLowerCase() === c.toLowerCase()),
  );

  return (
    <Card
      title="Accounts and tax codes"
      hint="Every bill line needs an expense account, and the names have to match your chart of accounts exactly — the import rejects anything it does not recognise."
      right={
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          className="rounded-md border border-white/10 px-2.5 py-1 text-xs text-slate-300 hover:bg-white/5"
        >
          {open ? "Hide" : data.setup?.length ? "Set up" : "Edit"}
        </button>
      }
    >
      {data.setup?.length > 0 && (
        <p className="flex items-start gap-2 rounded-lg border border-amber-500/25 bg-amber-500/[0.08] px-3 py-2 text-xs text-amber-100">
          <AlertTriangle size={14} className="mt-0.5 shrink-0" />
          {data.setup.join(" ")}
        </p>
      )}

      {open && (
        <div className="mt-4 space-y-4">
          <div className="grid gap-4 sm:grid-cols-3">
            <label className="block sm:col-span-1">
              <span className="text-xs font-medium text-slate-400">Default expense account</span>
              <input
                className={INPUT}
                value={account}
                disabled={!canConfigure}
                placeholder="e.g. 6000 Purchases"
                onChange={(e) => setAccount(e.target.value)}
              />
            </label>
            <label className="block">
              <span className="text-xs font-medium text-slate-400">Tax code when there is VAT</span>
              <input className={INPUT} value={vat} disabled={!canConfigure}
                onChange={(e) => setVat(e.target.value)} />
            </label>
            <label className="block">
              <span className="text-xs font-medium text-slate-400">Tax code when there is none</span>
              <input className={INPUT} value={zero} disabled={!canConfigure}
                onChange={(e) => setZero(e.target.value)} />
            </label>
          </div>

          <div>
            <div className="text-xs font-medium text-slate-400">
              Book a category to its own account
            </div>
            <p className="mt-0.5 text-[11px] text-slate-500">
              Anything without a mapping uses the default above.
            </p>
            <ul className="mt-2 space-y-2">
              {map.map((row, i) => (
                <li key={i} className="flex flex-wrap gap-2">
                  <input
                    className={cn(INPUT, "mt-0 w-44")}
                    list="accounting-categories"
                    value={row.category}
                    disabled={!canConfigure}
                    placeholder="Category"
                    onChange={(e) =>
                      setMap((m) => m.map((r, j) => (j === i ? { ...r, category: e.target.value } : r)))
                    }
                  />
                  <input
                    className={cn(INPUT, "mt-0 min-w-[200px] flex-1")}
                    value={row.account}
                    disabled={!canConfigure}
                    placeholder="Account"
                    onChange={(e) =>
                      setMap((m) => m.map((r, j) => (j === i ? { ...r, account: e.target.value } : r)))
                    }
                  />
                  {canConfigure && (
                    <button
                      type="button"
                      aria-label="Remove mapping"
                      onClick={() => setMap((m) => m.filter((_, j) => j !== i))}
                      className="grid h-9 w-9 place-items-center rounded-lg text-slate-500 hover:bg-white/5 hover:text-rose-300"
                    >
                      <Trash2 size={14} />
                    </button>
                  )}
                </li>
              ))}
            </ul>
            <datalist id="accounting-categories">
              {unused.map((c) => <option key={c} value={c} />)}
            </datalist>
            {canConfigure && (
              <button
                type="button"
                onClick={() => setMap((m) => [...m, { category: "", account: "" }])}
                className="mt-2 inline-flex items-center gap-1.5 text-xs text-brand-200 hover:text-white"
              >
                <Plus size={13} /> Add a category
              </button>
            )}
          </div>

          {error && <p className="text-xs text-rose-300">{error}</p>}
          {canConfigure ? (
            <Button size="sm" onClick={save} disabled={busy}>
              {busy ? <Loader2 size={14} className="animate-spin" /> : <Check size={14} />}
              Save
            </Button>
          ) : (
            <p className="text-xs text-slate-500">
              Only an administrator can change these, because they decide where
              every future bill is booked.
            </p>
          )}
        </div>
      )}
    </Card>
  );
}

/* ─── One batch ──────────────────────────────────────────────────────────── */
function Batch({ batch, canVoid, onChanged }) {
  const fileRef = useRef(null);
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);
  const [summary, setSummary] = useState(batch.reconciliation);
  const status = STATUS[batch.status] ?? STATUS.exported;

  async function act(key, request) {
    setBusy(key);
    setError(null);
    try {
      const { data } = await request();
      if (data?.summary) setSummary(data.summary);
      onChanged();
    } catch (err) {
      setError(apiError(err, "That didn't work."));
    } finally {
      setBusy(null);
    }
  }

  function voidIt() {
    const reason = window.prompt(
      "Why are you voiding this export?\n\nIts invoices will be available to export again. If this file WAS imported, importing the new one will post those bills twice.",
    );
    if (!reason || !reason.trim()) return;
    act("void", () => api.post(`/api/accounting/exports/${batch.id}/void`, { reason }));
  }

  async function reconcile(event) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    const text = await file.text();
    act("reconcile", () =>
      api.post(`/api/accounting/exports/${batch.id}/reconcile`, { csv: text }),
    );
  }

  const live = batch.status !== "voided";
  return (
    <li className="rounded-xl border border-white/[0.07] bg-white/[0.02] p-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-sm font-medium capitalize text-white">
              {batch.recordCount} {batch.kind === "vendors" ? "suppliers" : batch.kind}
            </span>
            <span className="text-xs text-slate-500">{batch.format}</span>
            <span className={cn("rounded-full border px-2 py-0.5 text-[10px] font-medium", status.tone)}>
              {status.label}
            </span>
          </div>
          <p className="mt-1 text-xs text-slate-400">
            {formatDate(batch.createdAt)}
            {batch.createdBy && ` · ${batch.createdBy}`}
            {Object.keys(batch.totals ?? {}).length > 0 && (
              <> · <Totals totals={batch.totals} /></>
            )}
          </p>
          {batch.status === "voided" && (
            <p className="mt-1 text-xs text-slate-500">
              Voided{batch.voidedBy ? ` by ${batch.voidedBy}` : ""}: {batch.voidReason}
            </p>
          )}
          {batch.confirmedAt && batch.status === "confirmed" && (
            <p className="mt-1 text-xs text-emerald-200/80">
              Confirmed{batch.confirmedBy ? ` by ${batch.confirmedBy}` : ""} on {formatDate(batch.confirmedAt)}
            </p>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => downloadFile(`/api/accounting/exports/${batch.id}/download`, batch.filename)}
            className="inline-flex items-center gap-1.5 rounded-md border border-white/15 px-2.5 py-1.5 text-xs text-slate-200 hover:bg-white/5"
          >
            <Download size={13} /> Download again
          </button>
          {live && batch.status === "exported" && (
            <button
              type="button"
              disabled={busy === "confirm"}
              onClick={() => act("confirm", () => api.post(`/api/accounting/exports/${batch.id}/confirm`))}
              className="inline-flex items-center gap-1.5 rounded-md border border-brand-400/40 bg-brand-500/15 px-2.5 py-1.5 text-xs font-medium text-brand-100 hover:bg-brand-500/25 disabled:opacity-50"
              title="Say that you imported this file"
            >
              {busy === "confirm" ? <Loader2 size={13} className="animate-spin" /> : <Check size={13} />}
              I imported it
            </button>
          )}
          {live && batch.kind === "bills" && (
            <>
              <input ref={fileRef} type="file" accept=".csv,text/csv" className="hidden" onChange={reconcile} />
              <button
                type="button"
                disabled={busy === "reconcile"}
                onClick={() => fileRef.current?.click()}
                className="inline-flex items-center gap-1.5 rounded-md border border-white/15 px-2.5 py-1.5 text-xs text-slate-200 hover:bg-white/5 disabled:opacity-50"
                title="Upload a bills report from your accounting software to check nothing was dropped"
              >
                {busy === "reconcile" ? <Loader2 size={13} className="animate-spin" /> : <Upload size={13} />}
                Check against a report
              </button>
            </>
          )}
          {live && canVoid && (
            <button
              type="button"
              disabled={busy === "void"}
              onClick={voidIt}
              className="inline-flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs text-slate-500 hover:bg-white/5 hover:text-rose-300 disabled:opacity-50"
              title="Hand these invoices back to be exported again"
            >
              <Undo2 size={13} /> Void
            </button>
          )}
        </div>
      </div>

      {summary && (
        <div className="mt-3 rounded-lg border border-white/[0.07] bg-ink-950/40 px-3 py-2 text-xs">
          <span className="text-emerald-200">{summary.found} found</span>
          {" · "}
          <span className={summary.missing ? "text-rose-200" : "text-slate-400"}>
            {summary.missing} missing
          </span>
          {summary.unexpected > 0 && (
            <span className="text-slate-500"> · {summary.unexpected} in the report that weren&apos;t in this file</span>
          )}
          {summary.missing > 0 && (
            <p className="mt-1.5 leading-relaxed text-slate-400">
              Not found in your accounting software:{" "}
              <span className="font-mono">{summary.missingRefs.join(", ")}</span>.
              They&apos;ve been released, so they&apos;ll appear in the next export.
            </p>
          )}
        </div>
      )}
      {error && <p className="mt-2 text-xs text-rose-300">{error}</p>}
    </li>
  );
}

/* ─── The page ───────────────────────────────────────────────────────────── */
export default function AccountingExport() {
  const { can, has } = useAuth();
  const locked = !has(PAYABLES);
  const canExport = can(PERMISSIONS.documentsExport);
  const canConfigure = can(PERMISSIONS.organizationSettings);
  const canVoid = can(PERMISSIONS.documentsDelete);

  const [settings, setSettings] = useState(null);
  const [kind, setKind] = useState("bills");
  const [format, setFormat] = useState("generic");
  const [preview, setPreview] = useState(null);
  const [excluded, setExcluded] = useState(() => new Set());
  const [showHeld, setShowHeld] = useState(false);
  const [batches, setBatches] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);

  const loadSettings = useCallback(() => {
    if (locked || !canExport) return undefined;
    let active = true;
    api
      .get("/api/accounting/settings")
      .then(({ data }) => active && setSettings(data))
      .catch(() => active && setSettings(false));
    return () => {
      active = false;
    };
  }, [locked, canExport]);

  const loadPreview = useCallback(() => {
    if (locked || !canExport) return undefined;
    let active = true;
    setPreview(null);
    api
      .get(`/api/accounting/preview?kind=${kind}`)
      .then(({ data }) => {
        if (!active) return;
        setPreview(data);
        setExcluded(new Set());
      })
      .catch(() => active && setPreview(false));
    return () => {
      active = false;
    };
  }, [kind, locked, canExport]);

  const loadBatches = useCallback(() => {
    if (locked || !canExport) return undefined;
    let active = true;
    api
      .get("/api/accounting/exports?perPage=25")
      .then(({ data }) => active && setBatches(data.exports))
      .catch(() => active && setBatches([]));
    return () => {
      active = false;
    };
  }, [locked, canExport]);

  useEffect(loadSettings, [loadSettings]);
  useEffect(loadPreview, [loadPreview]);
  useEffect(loadBatches, [loadBatches]);

  // Payments and suppliers only exist in the full-detail layout; switching to
  // one must not leave a layout selected that cannot carry it.
  useEffect(() => {
    if (kind !== "bills") setFormat("generic");
  }, [kind]);

  if (locked)
    return <UpgradePanel {...PAYABLES_COPY.accounting} icon={FileSpreadsheet} />;

  if (!canExport) {
    return (
      <div className="glass mx-auto max-w-xl rounded-2xl p-8 text-center">
        <FileSpreadsheet size={22} className="mx-auto text-slate-500" />
        <h1 className="mt-3 text-lg font-semibold text-white">
          Exporting isn&apos;t available to your role
        </h1>
        <p className="mt-2 text-sm text-slate-400">
          Ask an administrator, or an accountant on your team, to produce the file.
        </p>
      </div>
    );
  }

  const layouts = (settings?.formats ?? []).filter((f) => f.kinds.includes(kind));
  const layout = layouts.find((f) => f.key === format) ?? layouts[0];
  const records = preview?.records ?? [];
  const chosen = records.filter((r) => !excluded.has(r.id));
  const allChosen = excluded.size === 0;

  async function runExport() {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const body = { kind, format: layout?.key ?? "generic" };
      // Omit the id list when everything is selected, so "export all" means
      // all - including anything that became eligible since this screen loaded.
      if (!allChosen) body.ids = chosen.map((r) => r.id);
      const { data } = await api.post("/api/accounting/exports", body);
      await downloadFile(
        `/api/accounting/exports/${data.export.id}/download`,
        data.export.filename,
      );
      setNotice(
        `Exported ${data.export.recordCount} ${kind === "vendors" ? "suppliers" : kind}.` +
          (data.moreAfterLimit
            ? ` ${data.moreAfterLimit} more are waiting; they go in the next file.`
            : "") +
          " Import it, then come back and confirm it below.",
      );
      loadPreview();
      loadBatches();
      loadSettings();
    } catch (err) {
      setError(apiError(err, "That didn't work."));
      loadPreview();
    } finally {
      setBusy(false);
    }
  }

  function changed() {
    loadBatches();
    loadPreview();
    loadSettings();
  }

  const setupNeeded = kind === "bills" && preview && !preview.ready;

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-2xl font-semibold tracking-tight text-white">Export to accounting</h1>
        <p className="mt-1 max-w-3xl text-sm text-slate-400">
          Produce a file to import into QuickBooks, Xero, Zoho Books, or to hand
          to your accountant. <strong className="font-medium text-slate-200">Nothing is sent
          anywhere automatically</strong> — you import the file yourself, and each
          one is tracked, so an invoice can never be in two files at once.
        </p>
      </header>

      {error && (
        <p className="flex items-start gap-2 rounded-xl border border-rose-500/30 bg-rose-500/10 p-4 text-sm text-rose-100">
          <AlertTriangle size={16} className="mt-0.5 shrink-0" /> {error}
        </p>
      )}
      {notice && (
        <p className="flex items-start gap-2 rounded-xl border border-emerald-500/25 bg-emerald-500/10 p-4 text-sm text-emerald-100">
          <Check size={16} className="mt-0.5 shrink-0" /> {notice}
        </p>
      )}

      {settings && (
        <AccountSetup
          key={JSON.stringify([settings.settings, settings.accounts])}
          data={settings}
          canConfigure={canConfigure}
          onSaved={() => { loadSettings(); loadPreview(); }}
          defaultOpen={Boolean(settings.setup?.length)}
        />
      )}

      <Card title="What to export">
        <div className="flex flex-wrap gap-2">
          {KINDS.map(([value, label]) => (
            <button
              key={value}
              type="button"
              onClick={() => setKind(value)}
              className={cn(
                "rounded-full border px-3.5 py-1.5 text-xs font-medium transition-colors",
                kind === value
                  ? "border-brand-400/40 bg-brand-500/15 text-brand-100"
                  : "border-white/10 text-slate-400 hover:bg-white/5",
              )}
            >
              {label}
            </button>
          ))}
        </div>

        {layouts.length > 0 && (
          <div className="mt-4">
            <div className="text-xs font-medium text-slate-400">Format</div>
            <div className="mt-2 grid gap-2 sm:grid-cols-2">
              {layouts.map((f) => (
                <button
                  key={f.key}
                  type="button"
                  onClick={() => setFormat(f.key)}
                  className={cn(
                    "rounded-xl border p-3 text-left transition-colors",
                    (layout?.key === f.key)
                      ? "border-brand-400/40 bg-brand-500/10"
                      : "border-white/[0.08] hover:border-white/20",
                  )}
                >
                  <div className="flex items-center gap-2">
                    <span className="text-sm font-medium text-white">{f.label}</span>
                    {!f.verified && (
                      <span className="rounded-full border border-amber-500/30 bg-amber-500/10 px-1.5 py-0.5 text-[10px] text-amber-200">
                        check headings
                      </span>
                    )}
                  </div>
                  {f.note && <p className="mt-1 text-[11px] leading-relaxed text-slate-500">{f.note}</p>}
                </button>
              ))}
            </div>
          </div>
        )}
        {kind !== "bills" && (
          <p className="mt-3 text-xs text-slate-500">
            {kind === "payments"
              ? "A register of payments you have recorded, for your accountant to book. Withholding tax is shown against each bill."
              : "Your suppliers' names, contacts and tax details. Payment details are never included."}
          </p>
        )}
      </Card>

      <Card
        title="What would go in this file"
        right={
          preview && !setupNeeded && (
            <Button size="sm" onClick={runExport} disabled={busy || chosen.length === 0}>
              {busy ? <Loader2 size={14} className="animate-spin" /> : <Download size={14} />}
              Export {chosen.length} {kind === "vendors" ? "supplier" : kind.replace(/s$/, "")}
              {chosen.length === 1 ? "" : "s"}
            </Button>
          )
        }
      >
        {preview === null ? (
          <p className="flex items-center gap-2 text-sm text-slate-500">
            <Loader2 size={14} className="animate-spin" /> Checking…
          </p>
        ) : preview === false ? (
          <p className="text-sm text-slate-500">Couldn&apos;t load that.</p>
        ) : (
          <div className="space-y-4">
            <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1 text-sm text-slate-300">
              <span>
                <strong className="font-semibold text-white">{preview.count}</strong> ready
              </span>
              {Object.keys(preview.totals).length > 0 && <Totals totals={preview.totals} />}
              {preview.alreadyExported > 0 && (
                <span className="text-xs text-slate-500">
                  {preview.alreadyExported} already exported
                </span>
              )}
              {preview.moreAfterLimit > 0 && (
                <span className="text-xs text-amber-200/80">
                  {preview.moreAfterLimit} more beyond this file&apos;s limit
                </span>
              )}
            </div>

            {preview.adjustments > 0 && (
              <p className="text-xs text-slate-400">
                {preview.adjustments} bill{preview.adjustments === 1 ? "" : "s"} include an
                adjustment line, where the invoice&apos;s itemised lines didn&apos;t add up to its
                total. It&apos;s labelled in the file, so the bill matches the invoice.
              </p>
            )}

            {records.length > 0 && (
              <ul className="max-h-72 divide-y divide-white/[0.05] overflow-y-auto rounded-xl border border-white/[0.07]">
                {records.map((r) => {
                  const on = !excluded.has(r.id);
                  return (
                    <li key={r.id} className="flex items-start gap-3 px-3.5 py-2.5 text-sm">
                      <input
                        type="checkbox"
                        checked={on}
                        aria-label={`Include ${r.ref}`}
                        onChange={() =>
                          setExcluded((prev) => {
                            const next = new Set(prev);
                            if (next.has(r.id)) next.delete(r.id);
                            else next.add(r.id);
                            return next;
                          })
                        }
                        className="mt-1 h-4 w-4 rounded border-white/20 bg-ink-900/60"
                      />
                      <div className="min-w-0 flex-1">
                        <div className={cn("truncate", on ? "text-white" : "text-slate-500")}>
                          {r.ref || "(no reference)"}
                          {r.counterparty && <span className="text-slate-500"> · {r.counterparty}</span>}
                        </div>
                        {r.notes?.map((n) => (
                          <div key={n} className="text-[11px] text-slate-500">{n}</div>
                        ))}
                      </div>
                      {r.amount && (
                        <div className="shrink-0 tabular-nums text-slate-300">
                          {formatMoney(r.amount, r.currency)}
                        </div>
                      )}
                    </li>
                  );
                })}
              </ul>
            )}
            {records.length === 0 && !setupNeeded && (
              <p className="text-sm text-slate-500">
                {preview.alreadyExported > 0
                  ? "Everything that can go has already been exported."
                  : "Nothing is ready to export yet."}
              </p>
            )}

            {preview.heldCount > 0 && (
              <div>
                <button
                  type="button"
                  onClick={() => setShowHeld((v) => !v)}
                  className="inline-flex items-center gap-1.5 text-xs text-amber-200 hover:text-white"
                >
                  <AlertTriangle size={14} />
                  {preview.heldCount} held back — {showHeld ? "hide" : "see why"}
                </button>
                {showHeld && (
                  <ul className="mt-2 space-y-1.5">
                    {preview.held.map((h) => (
                      <li key={h.id} className="rounded-lg border border-white/[0.06] bg-white/[0.02] px-3 py-2 text-xs">
                        <Link
                          to={`/dashboard/extractions/${h.id}`}
                          className="font-medium text-brand-200 hover:text-white"
                        >
                          {h.ref || "(no reference)"}
                        </Link>
                        {h.counterparty && <span className="text-slate-500"> · {h.counterparty}</span>}
                        <div className={cn("mt-0.5", HELD_STYLE[h.code] ?? "text-slate-400")}>
                          {h.reasons.join(" ")}
                        </div>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}
          </div>
        )}
      </Card>

      <Card
        title="Files you've exported"
        hint="Each file is kept and can be downloaded again exactly as it was. After importing one, say so — and if your accounting software has a bills report, upload it to check nothing was silently dropped."
      >
        {batches === null ? (
          <p className="flex items-center gap-2 text-sm text-slate-500">
            <Loader2 size={14} className="animate-spin" /> Loading…
          </p>
        ) : batches.length === 0 ? (
          <p className="text-sm text-slate-500">You haven&apos;t exported anything yet.</p>
        ) : (
          <ul className="space-y-2">
            {batches.map((batch) => (
              <Batch key={batch.id} batch={batch} canVoid={canVoid} onChanged={changed} />
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}
