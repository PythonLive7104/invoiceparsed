import { useCallback, useEffect, useState } from "react";
import { Check, ListChecks, Loader2, RotateCcw } from "lucide-react";
import { api, apiError } from "@/lib/api";
import { Button } from "@/components/ui/Button";
import { useAuth } from "@/lib/auth.jsx";
import { PERMISSIONS } from "@/lib/permissions";
import { cn } from "@/lib/utils";

/**
 * What makes an invoice invalid here.
 *
 * Two things this screen has to get right, because both are easy to get wrong
 * in a way nobody notices:
 *
 * - **"Using the defaults" and "requiring nothing" are different states**, and
 *   the card says which one it is in. Collapsing them would have somebody
 *   deliberately turn every requirement off and find the defaults back the
 *   next time they looked.
 * - Changing these changes what gets **reported**, never what was extracted.
 *   Said on the card, because "validation" sounds like something that might
 *   correct the numbers, and it never does.
 *
 * Verdicts are recomputed on read, so a change here takes effect on documents
 * already in the system without re-extracting anything — worth saying, since
 * the alternative assumption is that it only applies to future uploads.
 */
export function ValidationSettings() {
  const { can } = useAuth();
  const canConfigure = can(PERMISSIONS.organizationSettings);

  const [data, setData] = useState(null);
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);

  const load = useCallback(() => {
    let active = true;
    api
      .get("/api/validation/settings")
      .then(({ data: body }) => active && setData(body.settings))
      .catch(() => active && setData(false));
    return () => {
      active = false;
    };
  }, []);

  useEffect(load, [load]);

  if (data === false) return null;

  async function save(patch, message) {
    setBusy("save");
    setError(null);
    setNotice(null);
    try {
      const { data: body } = await api.put("/api/validation/settings", patch);
      setData(body.settings);
      if (message) setNotice(message);
    } catch (err) {
      setError(apiError(err, "That didn't save."));
    } finally {
      setBusy(null);
    }
  }

  function toggle(field) {
    const current = data.requiredFields;
    const next = current.includes(field)
      ? current.filter((f) => f !== field)
      : [...current, field];
    save({ requiredFields: next });
  }

  return (
    <div className="glass rounded-2xl p-5 sm:p-6">
      <div className="flex items-start gap-3">
        <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-brand-500/10 text-brand-300 ring-1 ring-inset ring-brand-400/20">
          <ListChecks size={18} />
        </span>
        <div className="min-w-0">
          <h2 className="text-sm font-semibold text-white">
            What makes an invoice invalid
          </h2>
          <p className="mt-1 text-xs leading-relaxed text-slate-400">
            A document missing one of these is flagged for review rather than
            quietly accepted. This changes what gets <em>reported</em> — never
            what was extracted, which is never altered. Verdicts are
            recalculated as documents are read, so a change here applies to
            everything already in the system.
          </p>
        </div>
      </div>

      {data === null ? (
        <p className="mt-5 flex items-center gap-2 text-sm text-slate-500">
          <Loader2 size={14} className="animate-spin" /> Loading…
        </p>
      ) : (
        <>
          {error && <p className="mt-4 text-xs text-rose-300">{error}</p>}
          {notice && (
            <p className="mt-4 rounded-lg border border-emerald-500/25 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-100">
              {notice}
            </p>
          )}

          <div className="mt-5 flex flex-wrap gap-2">
            {data.options.map((field) => {
              const on = data.requiredFields.includes(field);
              return (
                <button
                  key={field}
                  type="button"
                  disabled={!canConfigure || busy === "save"}
                  onClick={() => toggle(field)}
                  className={cn(
                    "inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-xs font-medium transition-colors disabled:opacity-60",
                    on
                      ? "border-brand-400/40 bg-brand-500/15 text-brand-100"
                      : "border-white/10 text-slate-400 hover:bg-white/5",
                  )}
                >
                  {on && <Check size={12} />}
                  {data.labels?.[field] ?? field}
                </button>
              );
            })}
          </div>

          <p className="mt-3 text-[11px] text-slate-500">
            {data.usingDefaults
              ? "Using the defaults. Changing anything here replaces them with your own list."
              : data.requiredFields.length === 0
                ? "Nothing is required. No invoice will be flagged for a missing field."
                : `Your own list of ${data.requiredFields.length} required field${
                    data.requiredFields.length === 1 ? "" : "s"
                  }.`}
          </p>

          <div className="mt-5 flex flex-wrap items-end gap-4 border-t border-white/[0.06] pt-5">
            <label className="block">
              <span className="text-xs font-medium text-slate-400">
                Flag fields read with confidence below
              </span>
              <input
                className="mt-1 w-28 rounded-lg border border-white/10 bg-ink-950/60 px-3 py-2 text-sm text-white placeholder:text-slate-600 focus:border-brand-400/50 focus:outline-none"
                defaultValue={data.lowConfidenceThreshold ?? ""}
                placeholder={String(data.defaultConfidenceThreshold ?? 0.55)}
                disabled={!canConfigure}
                onBlur={(e) => {
                  const value = e.target.value.trim();
                  if ((data.lowConfidenceThreshold ?? "") === value) return;
                  save({ lowConfidenceThreshold: value || null });
                }}
              />
              <span className="mt-1 block text-[11px] text-slate-500">
                Between 0 and 1. Leave empty for the default (
                {data.defaultConfidenceThreshold ?? 0.55}). Stricter suits
                clean digital PDFs; looser suits photographs.
              </span>
            </label>

            {canConfigure && !data.usingDefaults && (
              <Button
                size="sm"
                variant="secondary"
                disabled={busy === "save"}
                onClick={() =>
                  save({ requiredFields: null }, "Back to the defaults.")
                }
              >
                <RotateCcw size={14} /> Restore defaults
              </Button>
            )}
          </div>

          {!canConfigure && (
            <p className="mt-4 text-xs text-slate-500">
              Only an administrator can change these. You are seeing them
              because anybody asking why a document was flagged deserves to see
              the rule that flagged it.
            </p>
          )}
        </>
      )}
    </div>
  );
}
