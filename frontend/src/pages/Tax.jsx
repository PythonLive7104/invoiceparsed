import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertTriangle,
  Check,
  Loader2,
  Plus,
  Receipt,
  ShieldCheck,
  Trash2,
  X,
} from "lucide-react";
import { api, apiError } from "@/lib/api";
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
 * Tax: what VAT we expect to see, what we withhold at source, and what we
 * still owe the revenue authority.
 *
 * Opens on the remittance list rather than on the settings, because the
 * settings are configured once and the remittances have a deadline. Every row
 * in that list is money already kept out of a supplier's payment that has not
 * yet been paid over — the one thing on this screen that gets a business
 * fined.
 *
 * Withholding is off until somebody turns it on, and the page says so plainly
 * rather than showing an empty rules table that looks broken.
 */

/** 1st, 2nd, 3rd, 21st - because "22st" is the kind of detail that makes a
 *  finance screen look like nobody read it. */
function ordinal(day) {
  const n = Number(day) || 21;
  const tens = n % 100;
  if (tens >= 11 && tens <= 13) return `${n}th`;
  return `${n}${["th", "st", "nd", "rd"][n % 10] ?? "th"}`;
}

const EMPTY_RULE = {
  name: "",
  rate: "",
  category: "",
  supplierType: "",
  minimumAmount: "",
  priority: "0",
  note: "",
};

function Field({ label, hint, children }) {
  return (
    <label className="block">
      <span className="text-xs font-medium text-slate-400">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-[11px] text-slate-500">{hint}</span>}
    </label>
  );
}

const INPUT =
  "mt-1 w-full rounded-lg border border-white/10 bg-ink-950/60 px-3 py-2 text-sm text-white placeholder:text-slate-600 focus:border-brand-400/50 focus:outline-none";

function Toggle({ checked, onChange, label, hint, disabled }) {
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className="flex w-full items-start gap-3 rounded-xl border border-white/[0.07] bg-white/[0.02] p-4 text-left transition-colors hover:border-white/15 disabled:opacity-60"
    >
      <span
        className={cn(
          "mt-0.5 grid h-5 w-9 shrink-0 place-items-center rounded-full transition-colors",
          checked ? "bg-brand-500/80" : "bg-white/10",
        )}
      >
        <span
          className={cn(
            "block h-4 w-4 rounded-full bg-white transition-transform",
            checked ? "translate-x-2" : "-translate-x-2",
          )}
        />
      </span>
      <span className="min-w-0">
        <span className="block text-sm font-medium text-white">{label}</span>
        {hint && (
          <span className="mt-0.5 block text-xs leading-relaxed text-slate-400">
            {hint}
          </span>
        )}
      </span>
    </button>
  );
}

export default function Tax() {
  const { can, has } = useAuth();
  const locked = !has(PAYABLES);
  const canConfigure = can(PERMISSIONS.organizationSettings);
  const canRemit = can(PERMISSIONS.paymentsWrite);

  const [settings, setSettings] = useState(null);
  const [suggestions, setSuggestions] = useState(null);
  const [rules, setRules] = useState([]);
  const [remittances, setRemittances] = useState(null);
  const [draft, setDraft] = useState(null);
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);
  const [fieldErrors, setFieldErrors] = useState({});
  const [notice, setNotice] = useState(null);

  const load = useCallback(() => {
    if (locked) return undefined;
    let active = true;
    api
      .get("/api/tax/settings")
      .then(({ data }) => {
        if (!active) return;
        setSettings(data.settings);
        setSuggestions(data.suggestions);
      })
      .catch(() => {});
    api
      .get("/api/tax/rules")
      .then(({ data }) => active && setRules(data.rules))
      .catch(() => {});
    api
      .get("/api/tax/remittances")
      .then(({ data }) => active && setRemittances(data))
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [locked]);

  useEffect(load, [load]);

  if (locked) return <UpgradePanel {...PAYABLES_COPY.tax} icon={Receipt} />;

  async function patchSettings(patch) {
    setBusy("settings");
    setError(null);
    try {
      const { data } = await api.put("/api/tax/settings", patch);
      setSettings(data.settings);
      load();
    } catch (err) {
      setError(apiError(err, "That didn't save."));
    } finally {
      setBusy(null);
    }
  }

  async function saveRule() {
    setBusy("rule");
    setError(null);
    setFieldErrors({});
    try {
      const body = { ...draft };
      if (!body.minimumAmount) delete body.minimumAmount;
      if (draft.id) await api.patch(`/api/tax/rules/${draft.id}`, body);
      else await api.post("/api/tax/rules", body);
      setDraft(null);
      load();
    } catch (err) {
      setFieldErrors(err?.response?.data?.fields ?? {});
      setError(apiError(err, "That rule wasn't saved."));
    } finally {
      setBusy(null);
    }
  }

  async function deactivate(id) {
    setBusy(id);
    try {
      await api.delete(`/api/tax/rules/${id}`);
      load();
    } catch (err) {
      setError(apiError(err, "That didn't work."));
    } finally {
      setBusy(null);
    }
  }

  async function markRemitted(row) {
    const reference = window.prompt(
      `Remittance reference or receipt number for ${
        row.invoiceNumber || "this invoice"
      }?`,
    );
    if (!reference) return;
    setBusy(row.extractionId);
    setError(null);
    try {
      await api.post(`/api/tax/invoices/${row.extractionId}/remit`, {
        reference,
      });
      setNotice("Remittance recorded.");
      load();
    } catch (err) {
      setError(apiError(err, "That didn't work."));
    } finally {
      setBusy(null);
    }
  }

  const items = remittances?.items ?? [];
  const byCurrency = remittances?.summary?.byCurrency ?? [];
  const overdue = items.filter((row) => row.overdue).length;

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-2xl font-semibold tracking-tight text-white">
          Tax &amp; withholding
        </h1>
        <p className="mt-1 text-sm text-slate-400">
          What VAT you expect on a purchase invoice, what you deduct at source,
          and what you still owe the revenue authority.
        </p>
      </header>

      {error && (
        <div className="flex items-start gap-2 rounded-xl border border-rose-500/30 bg-rose-500/10 p-4 text-sm text-rose-100">
          <AlertTriangle size={16} className="mt-0.5 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {notice && (
        <div className="flex items-center justify-between gap-2 rounded-xl border border-emerald-500/25 bg-emerald-500/10 p-4 text-sm text-emerald-100">
          <span className="flex items-center gap-2">
            <Check size={16} /> {notice}
          </span>
          <button type="button" onClick={() => setNotice(null)}>
            <X size={14} />
          </button>
        </div>
      )}

      {/* The deadline first. Everything else here is configured once. */}
      <section className="glass rounded-2xl p-5 sm:p-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold text-white">
              Withheld, not yet remitted
            </h2>
            <p className="mt-1 text-xs text-slate-400">
              Money already kept out of a supplier&apos;s payment. Due by the{" "}
              {ordinal(remittances?.remittanceDayOfMonth)} of the month after
              it was withheld.
            </p>
          </div>
          {overdue > 0 && (
            <span className="rounded-full border border-rose-500/30 bg-rose-500/10 px-3 py-1 text-xs font-semibold text-rose-200">
              {overdue} overdue
            </span>
          )}
        </div>

        {byCurrency.length > 0 && (
          <div className="mt-4 grid gap-3 sm:grid-cols-3">
            {byCurrency.map((row) => (
              <div
                key={row.currency}
                className="rounded-xl border border-white/[0.07] bg-ink-950/40 p-4"
              >
                <div className="text-xs text-slate-500">{row.currency}</div>
                <div className="mt-1 text-lg font-semibold text-white">
                  {formatMoney(row.toRemit, row.currency)}
                </div>
                <div className="mt-1 text-[11px] text-slate-500">
                  to remit · {formatMoney(row.remitted, row.currency)} already
                  paid over
                </div>
              </div>
            ))}
          </div>
        )}

        {remittances === null ? (
          <p className="mt-4 flex items-center gap-2 text-sm text-slate-500">
            <Loader2 size={14} className="animate-spin" /> Loading…
          </p>
        ) : items.length === 0 ? (
          <p className="mt-4 text-sm text-slate-500">
            Nothing is waiting to be remitted.
          </p>
        ) : (
          <div className="mt-4 overflow-x-auto">
            <table className="w-full min-w-[640px] text-sm">
              <thead>
                <tr className="border-b border-white/[0.07] text-left text-xs text-slate-500">
                  <th className="pb-2 pr-3 font-medium">Invoice</th>
                  <th className="pb-2 pr-3 font-medium">Supplier</th>
                  <th className="pb-2 pr-3 text-right font-medium">Withheld</th>
                  <th className="pb-2 pr-3 font-medium">Due</th>
                  <th className="pb-2 font-medium" />
                </tr>
              </thead>
              <tbody>
                {items.map((row) => (
                  <tr
                    key={row.extractionId}
                    className="border-b border-white/[0.04] last:border-0"
                  >
                    <td className="py-2.5 pr-3">
                      <Link
                        to={`/dashboard/extractions/${row.extractionId}`}
                        className="text-brand-200 hover:text-white"
                      >
                        {row.invoiceNumber || "—"}
                      </Link>
                    </td>
                    <td className="py-2.5 pr-3 text-slate-300">
                      {row.supplierName || row.vendorName || "—"}
                    </td>
                    <td className="py-2.5 pr-3 text-right tabular-nums text-white">
                      {formatMoney(row.amount, row.currency)}
                      {row.rate && (
                        <span className="ml-1 text-[11px] text-slate-500">
                          @ {row.rate}%
                        </span>
                      )}
                    </td>
                    <td
                      className={cn(
                        "py-2.5 pr-3",
                        row.overdue ? "text-rose-300" : "text-slate-400",
                      )}
                    >
                      {formatDate(row.dueOn)}
                    </td>
                    <td className="py-2.5 text-right">
                      {canRemit && (
                        <button
                          type="button"
                          disabled={busy === row.extractionId}
                          onClick={() => markRemitted(row)}
                          className="rounded-md border border-white/15 px-2.5 py-1 text-xs text-slate-300 transition-colors hover:bg-white/5 disabled:opacity-50"
                        >
                          Mark remitted
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* Settings */}
      <section className="glass rounded-2xl p-5 sm:p-6">
        <h2 className="text-base font-semibold text-white">Tax settings</h2>
        <p className="mt-1 text-xs text-slate-400">
          These are yours to set. Rates change by statute and by jurisdiction,
          so nothing here is a claim about what the law requires of you —
          confirm them with whoever files your returns.
        </p>

        {settings === null ? (
          <p className="mt-4 flex items-center gap-2 text-sm text-slate-500">
            <Loader2 size={14} className="animate-spin" /> Loading…
          </p>
        ) : (
          <div className="mt-5 space-y-4">
            <div className="grid gap-4 sm:grid-cols-2">
              <Field
                label="Expected VAT rate (%)"
                hint={
                  suggestions?.nigerianVatRate
                    ? `Leave empty not to check. Nigeria's headline rate is ${suggestions.nigerianVatRate}%.`
                    : "Leave empty not to check."
                }
              >
                <input
                  className={INPUT}
                  defaultValue={settings.expectedVatRate ?? ""}
                  placeholder="e.g. 7.5"
                  disabled={!canConfigure}
                  onBlur={(e) => {
                    const value = e.target.value.trim();
                    if ((settings.expectedVatRate ?? "") === value) return;
                    patchSettings({ expectedVatRate: value || null });
                  }}
                />
              </Field>
              <Field
                label="Your tax identification number"
                hint="Shown on nothing yet; kept for your records."
              >
                <input
                  className={INPUT}
                  defaultValue={settings.taxIdentificationNumber ?? ""}
                  disabled={!canConfigure}
                  onBlur={(e) => {
                    const value = e.target.value.trim();
                    if ((settings.taxIdentificationNumber ?? "") === value) return;
                    patchSettings({ taxIdentificationNumber: value });
                  }}
                />
              </Field>
            </div>

            <Toggle
              checked={settings.withholdingEnabled}
              disabled={!canConfigure || busy === "settings"}
              onChange={(value) => patchSettings({ withholdingEnabled: value })}
              label="Withhold tax at source"
              hint="When on, InvoiceParsed suggests a deduction on invoices your rules cover. It never applies one by itself."
            />
            <Toggle
              checked={settings.withholdingOnGross}
              disabled={!canConfigure || busy === "settings"}
              onChange={(value) => patchSettings({ withholdingOnGross: value })}
              label="Calculate withholding on the VAT-inclusive total"
              hint="Off is usually right: withholding applies to the value of the supply, and VAT is the revenue authority's money passing through the supplier."
            />

            <Field
              label="Remittance due on day"
              hint="Of the month after the tax was withheld. 21 in Nigeria. Capped at 28 so the date exists in February."
            >
              <input
                className={INPUT}
                type="number"
                min="1"
                max="28"
                defaultValue={settings.remittanceDayOfMonth}
                disabled={!canConfigure}
                onBlur={(e) => {
                  const value = Number(e.target.value);
                  if (value === settings.remittanceDayOfMonth) return;
                  patchSettings({ remittanceDayOfMonth: value });
                }}
              />
            </Field>

            {!canConfigure && (
              <p className="text-xs text-slate-500">
                Only an administrator can change these. You are seeing them
                because what gets deducted from a payment is part of knowing
                what the payment is.
              </p>
            )}
          </div>
        )}
      </section>

      {/* Rules */}
      <section className="glass rounded-2xl p-5 sm:p-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold text-white">
              Withholding rules
            </h2>
            <p className="mt-1 text-xs text-slate-400">
              The highest-priority active rule whose every condition matches
              wins, and only that one. A rule with no conditions is your
              catch-all.
            </p>
          </div>
          {canConfigure && !draft && (
            <Button size="sm" onClick={() => setDraft({ ...EMPTY_RULE })}>
              <Plus size={15} /> Add rule
            </Button>
          )}
        </div>

        {draft && (
          <div className="mt-5 rounded-xl border border-brand-400/25 bg-brand-500/[0.05] p-4">
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Name">
                <input
                  className={INPUT}
                  value={draft.name}
                  placeholder="e.g. Professional services"
                  onChange={(e) => setDraft({ ...draft, name: e.target.value })}
                />
                {fieldErrors.name && (
                  <span className="mt-1 block text-[11px] text-rose-300">
                    {fieldErrors.name}
                  </span>
                )}
              </Field>
              <Field label="Rate (%)" hint="As a percentage, so 5 for 5%.">
                <input
                  className={INPUT}
                  value={draft.rate}
                  placeholder="e.g. 5"
                  onChange={(e) => setDraft({ ...draft, rate: e.target.value })}
                />
                {fieldErrors.rate && (
                  <span className="mt-1 block text-[11px] text-rose-300">
                    {fieldErrors.rate}
                  </span>
                )}
              </Field>
              <Field
                label="Supplier type"
                hint="Rates often differ between companies and individuals."
              >
                <select
                  className={INPUT}
                  value={draft.supplierType}
                  onChange={(e) =>
                    setDraft({ ...draft, supplierType: e.target.value })
                  }
                >
                  <option value="">Any</option>
                  <option value="company">Company</option>
                  <option value="individual">Individual</option>
                </select>
              </Field>
              <Field
                label="Category"
                hint="Matched against the category on the purchase order this invoice bills."
              >
                <input
                  className={INPUT}
                  value={draft.category}
                  onChange={(e) =>
                    setDraft({ ...draft, category: e.target.value })
                  }
                />
              </Field>
              <Field
                label="Minimum amount"
                hint="Nothing is withheld below this. Leave empty for no floor."
              >
                <input
                  className={INPUT}
                  value={draft.minimumAmount}
                  onChange={(e) =>
                    setDraft({ ...draft, minimumAmount: e.target.value })
                  }
                />
              </Field>
              <Field label="Priority" hint="Higher wins.">
                <input
                  className={INPUT}
                  type="number"
                  value={draft.priority}
                  onChange={(e) =>
                    setDraft({ ...draft, priority: e.target.value })
                  }
                />
              </Field>
            </div>
            <Field label="Note" hint="Why this rate, for whoever reads it next.">
              <input
                className={INPUT}
                value={draft.note}
                onChange={(e) => setDraft({ ...draft, note: e.target.value })}
              />
            </Field>
            <div className="mt-4 flex flex-wrap gap-2">
              <Button size="sm" disabled={busy === "rule"} onClick={saveRule}>
                {busy === "rule" ? (
                  <Loader2 size={14} className="animate-spin" />
                ) : (
                  <Check size={14} />
                )}
                {draft.id ? "Save rule" : "Add rule"}
              </Button>
              <Button size="sm" variant="secondary" onClick={() => setDraft(null)}>
                Cancel
              </Button>
            </div>
          </div>
        )}

        {rules.length === 0 ? (
          <p className="mt-4 text-sm text-slate-500">
            No rules yet. Without one, nothing is ever suggested.
          </p>
        ) : (
          <ul className="mt-5 space-y-2">
            {rules.map((rule) => (
              <li
                key={rule.id}
                className={cn(
                  "flex flex-wrap items-center justify-between gap-3 rounded-xl border p-4",
                  rule.active
                    ? "border-white/[0.07] bg-white/[0.02]"
                    : "border-white/[0.04] bg-white/[0.01] opacity-60",
                )}
              >
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-sm font-medium text-white">
                      {rule.name}
                    </span>
                    <span className="rounded-full border border-brand-400/25 bg-brand-500/10 px-2 py-0.5 text-[11px] font-semibold text-brand-200">
                      {rule.rate}%
                    </span>
                    {!rule.active && (
                      <span className="text-[11px] text-slate-500">inactive</span>
                    )}
                  </div>
                  <p className="mt-1 text-xs text-slate-400">
                    {[
                      rule.supplierType && `${rule.supplierType} suppliers`,
                      rule.category && `category “${rule.category}”`,
                      rule.minimumAmount &&
                        `from ${rule.minimumAmount} upwards`,
                      `priority ${rule.priority}`,
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </p>
                  {rule.note && (
                    <p className="mt-1 text-[11px] italic text-slate-500">
                      {rule.note}
                    </p>
                  )}
                </div>
                {canConfigure && rule.active && (
                  <div className="flex gap-2">
                    <button
                      type="button"
                      onClick={() =>
                        setDraft({
                          id: rule.id,
                          name: rule.name,
                          rate: rule.rate ?? "",
                          category: rule.category ?? "",
                          supplierType: rule.supplierType ?? "",
                          minimumAmount: rule.minimumAmount ?? "",
                          priority: String(rule.priority ?? 0),
                          note: rule.note ?? "",
                        })
                      }
                      className="rounded-md border border-white/15 px-2.5 py-1 text-xs text-slate-300 transition-colors hover:bg-white/5"
                    >
                      Edit
                    </button>
                    <button
                      type="button"
                      disabled={busy === rule.id}
                      onClick={() => deactivate(rule.id)}
                      className="rounded-md border border-white/15 px-2.5 py-1 text-xs text-slate-400 transition-colors hover:bg-white/5 hover:text-rose-200 disabled:opacity-50"
                      title="Deactivate. Invoices withheld under this rule keep pointing at it."
                    >
                      <Trash2 size={13} />
                    </button>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>

      <p className="flex items-start gap-2 rounded-xl border border-emerald-500/20 bg-emerald-500/[0.06] p-4 text-xs leading-relaxed text-emerald-50/80">
        <ShieldCheck size={16} className="mt-0.5 shrink-0 text-emerald-400" />
        InvoiceParsed records what you withheld and what you remitted. It does
        not file your returns and it never pays anybody — including the revenue
        authority.
      </p>
    </div>
  );
}
