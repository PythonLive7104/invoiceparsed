import { useCallback, useEffect, useState } from "react";
import { Check, Loader2, Pencil, Tag, X } from "lucide-react";
import { api, apiError } from "@/lib/api";
import { useAuth } from "@/lib/auth.jsx";
import { PERMISSIONS } from "@/lib/permissions";
import { cn } from "@/lib/utils";

/**
 * What kind of spend this invoice is, and why the system thinks so.
 *
 * The category is not decoration: an approval rule can route on it and a
 * withholding rule can match on it. So the screen says where it came from —
 * the purchase order, one of your rules, or you — because somebody deciding
 * whether to trust the routing it caused needs to know whether a keyword
 * guessed it or a person chose it.
 *
 * An uncategorized invoice says WHY it is uncategorized (usually: no rule
 * covers it), since that is the question anybody looking at an empty field
 * actually has.
 *
 * Setting one by hand is never overwritten by a later re-categorization, and
 * clearing it hands the invoice back to the rules.
 */

const SOURCE_TEXT = {
  order: "from the purchase order it bills",
  rule: "from one of your category rules",
  manual: "set by hand",
};

export function InvoiceCategory({ extractionId }) {
  const { can, has } = useAuth();
  const canEdit = can(PERMISSIONS.documentsWrite);
  const enabled = has("payables");

  const [data, setData] = useState(null);
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  const load = useCallback(() => {
    if (!enabled) return undefined;
    let active = true;
    api
      .get(`/api/categories/invoices/${extractionId}`)
      .then(({ data: body }) => active && setData(body))
      .catch(() => active && setData(false));
    return () => {
      active = false;
    };
  }, [extractionId, enabled]);

  useEffect(load, [load]);

  if (!enabled || data === false || data === null) return null;

  async function save(next) {
    setBusy(true);
    setError(null);
    try {
      await api.put(`/api/categories/invoices/${extractionId}`, {
        category: next,
      });
      setEditing(false);
      load();
    } catch (err) {
      setError(apiError(err, "That didn't save."));
    } finally {
      setBusy(false);
    }
  }

  const { category, source, suggestion, categories = [] } = data;

  return (
    <div className="rounded-xl border border-white/10 bg-white/[0.03] px-4 py-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1">
          <span className="flex items-center gap-1.5 text-xs font-medium uppercase tracking-wide text-slate-500">
            <Tag size={13} /> Category
          </span>

          {editing ? (
            <>
              <input
                list={`categories-${extractionId}`}
                value={value}
                maxLength={120}
                autoFocus
                onChange={(e) => setValue(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") save(value);
                  if (e.key === "Escape") setEditing(false);
                }}
                placeholder="e.g. Telecoms"
                aria-label="Category"
                className="h-8 w-48 rounded-lg border border-white/10 bg-ink-900/60 px-2.5 text-sm text-white placeholder:text-slate-600 outline-none focus:border-brand-400/60"
              />
              <datalist id={`categories-${extractionId}`}>
                {categories.map((name) => (
                  <option key={name} value={name} />
                ))}
              </datalist>
            </>
          ) : category ? (
            <span className="rounded-full border border-brand-400/25 bg-brand-500/10 px-2.5 py-0.5 text-xs font-semibold text-brand-200">
              {category}
            </span>
          ) : (
            <span className="text-sm text-slate-400">Uncategorized</span>
          )}

          {!editing && (
            <span className="text-xs text-slate-500">
              {category
                ? SOURCE_TEXT[source] ?? ""
                : suggestion?.reason ?? ""}
            </span>
          )}
        </div>

        {canEdit && (
          <div className="flex items-center gap-1.5">
            {editing ? (
              <>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => save(value)}
                  className="inline-flex items-center gap-1 rounded-md border border-brand-400/40 bg-brand-500/15 px-2.5 py-1 text-xs font-medium text-brand-100 transition-colors hover:bg-brand-500/25 disabled:opacity-50"
                >
                  {busy ? (
                    <Loader2 size={12} className="animate-spin" />
                  ) : (
                    <Check size={12} />
                  )}
                  Save
                </button>
                <button
                  type="button"
                  onClick={() => setEditing(false)}
                  className="grid h-7 w-7 place-items-center rounded-md text-slate-400 hover:bg-white/5"
                  aria-label="Cancel"
                >
                  <X size={14} />
                </button>
              </>
            ) : (
              <>
                <button
                  type="button"
                  onClick={() => {
                    setValue(category ?? "");
                    setEditing(true);
                  }}
                  className="inline-flex items-center gap-1 rounded-md border border-white/15 px-2.5 py-1 text-xs text-slate-300 transition-colors hover:bg-white/5"
                >
                  <Pencil size={12} /> {category ? "Change" : "Set"}
                </button>
                {/* Only offered for a category somebody set by hand: clearing a
                    rule's category would just be re-applied, so a button that
                    appears to do nothing is worse than no button. */}
                {source === "manual" && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => save("")}
                    className={cn(
                      "rounded-md px-2 py-1 text-xs text-slate-500 transition-colors",
                      "hover:bg-white/5 hover:text-slate-300 disabled:opacity-50",
                    )}
                    title="Clear it and let your rules decide"
                  >
                    Let rules decide
                  </button>
                )}
              </>
            )}
          </div>
        )}
      </div>
      {error && <p className="mt-2 text-xs text-rose-300">{error}</p>}
    </div>
  );
}
