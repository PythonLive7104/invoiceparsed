import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertTriangle,
  Check,
  Loader2,
  Receipt,
  Undo2,
} from "lucide-react";
import { api, apiError } from "@/lib/api";
import { useAuth } from "@/lib/auth.jsx";
import { PERMISSIONS } from "@/lib/permissions";
import { cn, formatMoney } from "@/lib/utils";

/**
 * Tax withheld from this invoice, and what the supplier will therefore be
 * paid.
 *
 * Renders nothing unless there is something to say — withholding switched on
 * with a rule that covers this invoice, a deduction already recorded, or a
 * VAT figure that disagrees with what the organization expects. A panel
 * explaining that no tax applies, on every receipt, is noise that teaches
 * people to skip the area.
 *
 * The net payable is stated outright rather than left as a subtraction. It is
 * the figure somebody is about to type into their bank, and making them do
 * the arithmetic is how the wrong amount gets sent.
 */
export function InvoiceTax({ extractionId }) {
  const { can } = useAuth();
  const canWithhold = can(PERMISSIONS.paymentsWrite);

  const [data, setData] = useState(null);
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);
  const [warnings, setWarnings] = useState([]);
  const [rate, setRate] = useState("");

  const load = useCallback(() => {
    let active = true;
    api
      .get(`/api/tax/invoices/${extractionId}`)
      .then(({ data: body }) => active && setData(body))
      .catch(() => active && setData(false));
    return () => {
      active = false;
    };
  }, [extractionId]);

  useEffect(load, [load]);

  async function act(key, request) {
    setBusy(key);
    setError(null);
    setWarnings([]);
    try {
      const { data: body } = await request();
      setData(body);
      setWarnings(body.warnings ?? []);
      setRate("");
    } catch (err) {
      setError(apiError(err, "That didn't work."));
    } finally {
      setBusy(null);
    }
  }

  if (!data) return null;

  const { withholding, suggestion, vatCheck, currency } = data;
  const applied = withholding?.applied;
  const hasSomethingToSay = applied || suggestion?.applicable || vatCheck;
  if (!hasSomethingToSay) return null;

  const suggested = suggestion?.rate ?? "";

  return (
    <div
      className={cn(
        "rounded-xl border p-4",
        applied
          ? "border-brand-400/25 bg-brand-500/[0.06]"
          : "border-white/10 bg-white/[0.03]",
      )}
    >
      <div className="flex items-start gap-3">
        <Receipt
          size={18}
          className={cn(
            "mt-0.5 shrink-0",
            applied ? "text-brand-300" : "text-slate-400",
          )}
        />
        <div className="min-w-0 flex-1">
          <div className="text-sm font-semibold text-white">
            {applied ? "Tax withheld at source" : "Withholding tax applies"}
          </div>

          {applied ? (
            <div className="mt-2 space-y-1 text-sm">
              <div className="flex flex-wrap items-baseline gap-x-2 text-slate-300">
                <span className="tabular-nums text-white">
                  {formatMoney(withholding.amount, currency)}
                </span>
                {withholding.rate && (
                  <span className="text-xs text-slate-500">
                    at {withholding.rate}%
                  </span>
                )}
                {withholding.appliedBy && (
                  <span className="text-xs text-slate-500">
                    · recorded by {withholding.appliedBy}
                  </span>
                )}
              </div>
              <div className="text-xs text-slate-400">
                The supplier is owed{" "}
                <span className="font-medium text-white">
                  {formatMoney(data.netPayable, currency)}
                </span>{" "}
                of {formatMoney(data.total, currency)}. The difference is owed
                to the revenue authority.
              </div>
              {withholding.remitted ? (
                <div className="flex items-center gap-1.5 text-xs text-emerald-200/80">
                  <Check size={12} /> Remitted
                  {withholding.remittanceReference &&
                    ` · ${withholding.remittanceReference}`}
                </div>
              ) : (
                <div className="text-xs text-amber-200/80">
                  Not yet remitted
                  {withholding.remittanceDue && ` · due ${withholding.remittanceDue}`}
                  .{" "}
                  <Link
                    to="/dashboard/tax"
                    className="underline hover:text-white"
                  >
                    Remittances
                  </Link>
                </div>
              )}
            </div>
          ) : (
            <p className="mt-1 text-xs leading-relaxed text-slate-400">
              {suggestion.rule?.name
                ? `“${suggestion.rule.name}” suggests ${suggestion.rate}% of ${formatMoney(suggestion.base, currency)} — ${formatMoney(suggestion.amount, currency)}.`
                : "A withholding rule covers this invoice."}{" "}
              Nothing is deducted until you record it.
            </p>
          )}
        </div>
      </div>

      {vatCheck && (
        <div className="mt-3 flex items-start gap-2 rounded-lg border border-amber-400/20 bg-amber-500/10 px-3 py-2">
          <AlertTriangle size={14} className="mt-0.5 shrink-0 text-amber-300" />
          <p className="text-xs leading-relaxed text-amber-100/90">
            {vatCheck.message} The supplier&apos;s figure has not been changed.
          </p>
        </div>
      )}

      {warnings.map((warning) => (
        <p
          key={warning}
          className="mt-3 rounded-lg border border-amber-400/20 bg-amber-500/10 px-3 py-2 text-xs leading-relaxed text-amber-100/90"
        >
          {warning}
        </p>
      ))}

      {error && <p className="mt-3 text-xs text-rose-300">{error}</p>}

      {canWithhold && !withholding.remitted && (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          {!applied && (
            <>
              <input
                value={rate}
                onChange={(e) => setRate(e.target.value)}
                placeholder={suggested ? `${suggested}` : "Rate %"}
                aria-label="Withholding rate as a percentage"
                className="w-24 rounded-md border border-white/10 bg-ink-950/60 px-2.5 py-1.5 text-xs text-white placeholder:text-slate-600 focus:border-brand-400/50 focus:outline-none"
              />
              <button
                type="button"
                disabled={busy === "apply" || !(rate.trim() || suggested)}
                onClick={() =>
                  act("apply", () =>
                    api.post(`/api/tax/invoices/${extractionId}/withhold`, {
                      rate: rate.trim() || suggested,
                      ruleId: suggestion?.rule?.id,
                    }),
                  )
                }
                className="inline-flex items-center gap-1.5 rounded-md border border-brand-400/40 bg-brand-500/15 px-3 py-1.5 text-xs font-medium text-brand-100 transition-colors hover:bg-brand-500/25 disabled:opacity-50"
              >
                {busy === "apply" ? (
                  <Loader2 size={12} className="animate-spin" />
                ) : (
                  <Check size={12} />
                )}
                Withhold
              </button>
            </>
          )}
          {applied && (
            <button
              type="button"
              disabled={busy === "clear"}
              onClick={() =>
                act("clear", () =>
                  api.delete(`/api/tax/invoices/${extractionId}/withhold`),
                )
              }
              className="inline-flex items-center gap-1.5 rounded-md border border-white/15 px-3 py-1.5 text-xs font-medium text-slate-300 transition-colors hover:bg-white/5 disabled:opacity-50"
            >
              <Undo2 size={12} /> Remove deduction
            </button>
          )}
        </div>
      )}
    </div>
  );
}
