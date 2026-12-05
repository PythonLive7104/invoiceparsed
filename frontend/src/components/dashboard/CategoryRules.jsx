import { useCallback, useEffect, useState } from "react";
import { Loader2, Plus, RefreshCw, Tags, Trash2 } from "lucide-react";
import { api, apiError } from "@/lib/api";
import { Button } from "@/components/ui/Button";
import { useAuth } from "@/lib/auth.jsx";
import { PERMISSIONS } from "@/lib/permissions";
import { cn } from "@/lib/utils";

/**
 * Keyword and supplier mappings that give each invoice a spend category.
 *
 * The coverage figure is at the top on purpose. It is the number that says
 * whether this feature is doing anything: an organization whose invoices are
 * 90% uncategorized has rules that do not fit what it actually buys, and no
 * report grouped by category will tell it anything. Showing the rules without
 * showing their coverage would let somebody write five rules and believe the
 * problem was solved.
 *
 * "Apply to existing invoices" exists because rules get written after the
 * invoices arrive — you set up mappings once you have seen what you buy — and
 * without it they would only ever affect future uploads.
 *
 * Rules are deactivated, not deleted: invoices point at the rule that
 * categorized them, and somebody will ask why.
 */

const EMPTY = { category: "", keyword: "", supplierId: "", priority: "0" };

const INPUT =
  "mt-1 w-full rounded-lg border border-white/10 bg-ink-950/60 px-3 py-2 text-sm text-white placeholder:text-slate-600 focus:border-brand-400/50 focus:outline-none";

function Field({ label, hint, error, children }) {
  return (
    <label className="block">
      <span className="text-xs font-medium text-slate-400">{label}</span>
      {children}
      {error ? (
        <span className="mt-1 block text-[11px] text-rose-300">{error}</span>
      ) : hint ? (
        <span className="mt-1 block text-[11px] text-slate-500">{hint}</span>
      ) : null}
    </label>
  );
}

export function CategoryRules() {
  const { can, has } = useAuth();
  const canConfigure = can(PERMISSIONS.organizationSettings);
  if (!has("payables")) return null;

  return <Inner canConfigure={canConfigure} />;
}

function Inner({ canConfigure }) {
  const [data, setData] = useState(null);
  const [suppliers, setSuppliers] = useState([]);
  const [draft, setDraft] = useState(null);
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);
  const [fieldErrors, setFieldErrors] = useState({});
  const [notice, setNotice] = useState(null);

  const load = useCallback(() => {
    let active = true;
    api
      .get("/api/categories")
      .then(({ data: body }) => active && setData(body))
      .catch(() => active && setData({ rules: [], categories: [], coverage: {} }));
    api
      .get("/api/suppliers?perPage=100")
      .then(({ data: body }) => active && setSuppliers(body.suppliers ?? []))
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);

  useEffect(load, [load]);

  async function save() {
    setBusy("save");
    setError(null);
    setFieldErrors({});
    try {
      const body = { ...draft };
      if (!body.keyword) delete body.keyword;
      if (!body.supplierId) delete body.supplierId;
      if (draft.id) await api.patch(`/api/categories/rules/${draft.id}`, body);
      else await api.post("/api/categories/rules", body);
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
      await api.delete(`/api/categories/rules/${id}`);
      load();
    } catch (err) {
      setError(apiError(err, "That didn't work."));
    } finally {
      setBusy(null);
    }
  }

  async function recategorize() {
    setBusy("recategorize");
    setError(null);
    try {
      const { data: body } = await api.post("/api/categories/recategorize");
      setNotice(
        body.changed === 0
          ? "Nothing changed — every invoice already has the category your rules give it."
          : `${body.changed} invoice${body.changed === 1 ? "" : "s"} recategorized.`,
      );
      load();
    } catch (err) {
      setError(apiError(err, "That didn't work."));
    } finally {
      setBusy(null);
    }
  }

  const rules = data?.rules ?? [];
  const coverage = data?.coverage ?? {};

  return (
    <div className="glass rounded-2xl p-5 sm:p-6">
      <div className="flex items-start gap-3">
        <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-brand-500/10 text-brand-300 ring-1 ring-inset ring-brand-400/20">
          <Tags size={18} />
        </span>
        <div className="min-w-0">
          <h2 className="text-sm font-semibold text-white">Spend categories</h2>
          <p className="mt-1 text-xs leading-relaxed text-slate-400">
            Map a keyword or a supplier to a category, and arriving invoices
            get one automatically. The category drives your spend reports and
            can route approvals, so these are rules you write rather than
            guesses a model makes.
          </p>
        </div>
      </div>

      {/* The number that says whether any of this is working. */}
      {coverage.total > 0 && (
        <div className="mt-5 rounded-xl border border-white/[0.07] bg-white/[0.02] p-4">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <span className="text-xs text-slate-400">Invoices with a category</span>
            <span className="text-sm font-semibold text-white">
              {coverage.coveragePercent ?? 0}%
            </span>
          </div>
          <div className="mt-2 h-2 w-full overflow-hidden rounded-sm bg-white/[0.06]">
            <div
              className="h-full rounded-r-[4px] bg-brand-500"
              style={{ width: `${coverage.coveragePercent ?? 0}%` }}
            />
          </div>
          <p className="mt-2 text-[11px] text-slate-500">
            {coverage.uncategorized} of {coverage.total} uncategorized
            {coverage.bySource?.order
              ? ` · ${coverage.bySource.order} from a purchase order`
              : ""}
            {coverage.bySource?.rule ? ` · ${coverage.bySource.rule} by rule` : ""}
            {coverage.bySource?.manual
              ? ` · ${coverage.bySource.manual} set by hand`
              : ""}
          </p>
        </div>
      )}

      {error && <p className="mt-4 text-xs text-rose-300">{error}</p>}
      {notice && (
        <p className="mt-4 rounded-lg border border-emerald-500/25 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-100">
          {notice}
        </p>
      )}

      {canConfigure && (
        <div className="mt-5 flex flex-wrap gap-2">
          {!draft && (
            <Button size="sm" onClick={() => setDraft({ ...EMPTY })}>
              <Plus size={15} /> Add rule
            </Button>
          )}
          {rules.length > 0 && (
            <Button
              size="sm"
              variant="secondary"
              disabled={busy === "recategorize"}
              onClick={recategorize}
            >
              {busy === "recategorize" ? (
                <Loader2 size={14} className="animate-spin" />
              ) : (
                <RefreshCw size={14} />
              )}
              Apply to existing invoices
            </Button>
          )}
        </div>
      )}

      {draft && (
        <div className="mt-4 rounded-xl border border-brand-400/25 bg-brand-500/[0.05] p-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <Field
              label="Category"
              hint="Whatever your books call it."
              error={fieldErrors.category}
            >
              <input
                className={INPUT}
                list="known-categories"
                value={draft.category}
                placeholder="e.g. Telecoms"
                onChange={(e) => setDraft({ ...draft, category: e.target.value })}
              />
              <datalist id="known-categories">
                {(data?.categories ?? []).map((name) => (
                  <option key={name} value={name} />
                ))}
              </datalist>
            </Field>
            <Field
              label="Keyword"
              hint="Matched against the supplier name and the line descriptions."
              error={fieldErrors.keyword}
            >
              <input
                className={INPUT}
                value={draft.keyword}
                placeholder="e.g. data bundle"
                onChange={(e) => setDraft({ ...draft, keyword: e.target.value })}
              />
            </Field>
            <Field
              label="Supplier"
              hint="Leave as Any to match on the keyword alone."
              error={fieldErrors.supplierId}
            >
              <select
                className={INPUT}
                value={draft.supplierId}
                onChange={(e) =>
                  setDraft({ ...draft, supplierId: e.target.value })
                }
              >
                <option value="">Any supplier</option>
                {suppliers.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Priority" hint="Higher wins. Only one rule applies.">
              <input
                className={INPUT}
                type="number"
                value={draft.priority}
                onChange={(e) => setDraft({ ...draft, priority: e.target.value })}
              />
            </Field>
          </div>
          <div className="mt-4 flex flex-wrap gap-2">
            <Button size="sm" disabled={busy === "save"} onClick={save}>
              {busy === "save" && <Loader2 size={14} className="animate-spin" />}
              {draft.id ? "Save rule" : "Add rule"}
            </Button>
            <Button size="sm" variant="secondary" onClick={() => setDraft(null)}>
              Cancel
            </Button>
          </div>
        </div>
      )}

      {data === null ? (
        <p className="mt-4 flex items-center gap-2 text-sm text-slate-500">
          <Loader2 size={14} className="animate-spin" /> Loading…
        </p>
      ) : rules.length === 0 ? (
        <p className="mt-4 text-sm text-slate-500">
          No rules yet, so invoices only get a category from the purchase order
          they bill, or from somebody setting one by hand.
        </p>
      ) : (
        <ul className="mt-4 space-y-2">
          {rules.map((rule) => (
            <li
              key={rule.id}
              className={cn(
                "flex flex-wrap items-center justify-between gap-3 rounded-xl border p-3.5",
                rule.active
                  ? "border-white/[0.07] bg-white/[0.02]"
                  : "border-white/[0.04] bg-white/[0.01] opacity-60",
              )}
            >
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="rounded-full border border-brand-400/25 bg-brand-500/10 px-2 py-0.5 text-[11px] font-semibold text-brand-200">
                    {rule.category}
                  </span>
                  {!rule.active && (
                    <span className="text-[11px] text-slate-500">inactive</span>
                  )}
                </div>
                <p className="mt-1 text-xs text-slate-400">
                  {[
                    rule.keyword && `contains “${rule.keyword}”`,
                    rule.supplierId &&
                      `from ${
                        suppliers.find((s) => s.id === rule.supplierId)?.name ??
                        "a specific supplier"
                      }`,
                    `priority ${rule.priority}`,
                    rule.matchCount === 0
                      ? "never matched"
                      : `matched ${rule.matchCount}×`,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </p>
              </div>
              {canConfigure && rule.active && (
                <div className="flex gap-2">
                  <button
                    type="button"
                    onClick={() =>
                      setDraft({
                        id: rule.id,
                        category: rule.category,
                        keyword: rule.keyword ?? "",
                        supplierId: rule.supplierId ?? "",
                        priority: String(rule.priority ?? 0),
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
                    title="Deactivate. Invoices categorized by this rule keep pointing at it."
                    className="rounded-md border border-white/15 px-2.5 py-1 text-xs text-slate-400 transition-colors hover:bg-white/5 hover:text-rose-200 disabled:opacity-50"
                  >
                    <Trash2 size={13} />
                  </button>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
