import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  CheckCircle2,
  Loader2,
  Send,
  ShieldAlert,
  ShieldCheck,
  Undo2,
  XCircle,
} from "lucide-react";
import { api, apiError } from "@/lib/api";
import { useAuth } from "@/lib/auth.jsx";
import { PERMISSIONS } from "@/lib/permissions";
import { cn } from "@/lib/utils";
import {
  ApprovalBadge,
  ApprovalChain,
} from "@/components/dashboard/ApprovalStatus";

/**
 * Whether this invoice has been authorized for payment.
 *
 * Renders nothing when no approval rule covers the invoice. Most documents a
 * business processes need nobody's signature, and a panel saying "no approval
 * required" on every receipt is noise that teaches people to skip the whole
 * area.
 *
 * The submit button is absent — not merely disabled — while matching blocks
 * the invoice, and the reasons are listed. There is exactly one way to accept
 * a matching discrepancy (the override on the matching panel, which needs
 * approval authority), and offering a second route here would be a way around
 * a control rather than a shortcut through it.
 */
export function InvoiceApproval({ extractionId }) {
  const { can } = useAuth();
  const canSubmit = can(PERMISSIONS.documentsWrite);

  const [data, setData] = useState(null);
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);

  const load = useCallback(() => {
    let active = true;
    api
      .get(`/api/approvals/invoices/${extractionId}`)
      .then(({ data: body }) => active && setData(body))
      .catch(() => active && setData({ requiresApproval: false }));
    return () => {
      active = false;
    };
  }, [extractionId]);

  useEffect(load, [load]);

  async function act(key, request) {
    setBusy(key);
    setError(null);
    try {
      await request();
      load();
    } catch (err) {
      setError(apiError(err, "That didn't work."));
    } finally {
      setBusy(null);
    }
  }

  if (data === null || !data.requiresApproval) return null;

  const { state, request, blockers = [] } = data;
  const approved = state === "approved";
  const rejected = state === "rejected";
  const pending = state === "pending";

  const tone = approved
    ? "border-emerald-500/25 bg-emerald-500/[0.06]"
    : rejected
      ? "border-rose-500/30 bg-rose-500/[0.07]"
      : pending
        ? "border-amber-500/30 bg-amber-500/[0.07]"
        : "border-white/10 bg-white/[0.03]";

  const Icon = approved ? ShieldCheck : rejected ? XCircle : ShieldAlert;

  return (
    <div className={cn("rounded-xl border p-4", tone)}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex items-start gap-3">
          <Icon
            size={18}
            className={cn(
              "mt-0.5 shrink-0",
              approved ? "text-emerald-400"
                : rejected ? "text-rose-400"
                  : pending ? "text-amber-400" : "text-slate-400",
            )}
          />
          <div className="min-w-0">
            <div className="text-sm font-semibold text-white">
              {approved
                ? "Approved for payment"
                : rejected
                  ? "Rejected"
                  : pending
                    ? "Awaiting approval"
                    : "Needs approval before payment"}
            </div>
            <p className="mt-0.5 text-xs text-slate-400">
              {data.rule?.name
                ? `Under “${data.rule.name}”.`
                : "An approval rule covers this invoice."}
              {!state && " It has not been sent for approval yet."}
            </p>
          </div>
        </div>
        {state && <ApprovalBadge status={state} />}
      </div>

      {blockers.length > 0 && (
        <div className="mt-3 rounded-lg border border-rose-400/20 bg-rose-500/10 px-3 py-2">
          <p className="text-xs font-medium text-rose-100">
            This cannot be sent for approval until it matches its purchase
            order:
          </p>
          <ul className="mt-1.5 space-y-1">
            {blockers.map((reason) => (
              <li key={reason} className="text-xs leading-relaxed text-rose-100/90">
                · {reason}
              </li>
            ))}
          </ul>
          <Link
            to="/dashboard/matching"
            className="mt-2 inline-block text-xs text-rose-200 underline hover:text-white"
          >
            Resolve or accept these on the matching screen
          </Link>
        </div>
      )}

      {request && (
        <ApprovalChain
          steps={request.steps}
          currentLevel={request.currentLevel}
          className="mt-3"
        />
      )}

      {request?.outcomeComment && (
        <p className="mt-3 text-xs italic text-slate-400">
          “{request.outcomeComment}”
        </p>
      )}

      {error && <p className="mt-3 text-xs text-rose-300">{error}</p>}

      <div className="mt-3 flex flex-wrap gap-2">
        {canSubmit && data.canSubmit && (
          <button
            type="button"
            disabled={busy === "submit"}
            onClick={() =>
              act("submit", () =>
                api.post(`/api/approvals/invoices/${extractionId}/submit`),
              )
            }
            className="inline-flex items-center gap-1.5 rounded-md border border-brand-400/40 bg-brand-500/15 px-3 py-1.5 text-xs font-medium text-brand-100 transition-colors hover:bg-brand-500/25 disabled:opacity-50"
          >
            {busy === "submit" ? (
              <Loader2 size={12} className="animate-spin" />
            ) : (
              <Send size={12} />
            )}
            Send for approval
          </button>
        )}
        {canSubmit && pending && (
          <button
            type="button"
            disabled={busy === "withdraw"}
            onClick={() =>
              act("withdraw", () =>
                api.post(`/api/approvals/invoices/${extractionId}/withdraw`),
              )
            }
            className="inline-flex items-center gap-1.5 rounded-md border border-white/15 px-3 py-1.5 text-xs font-medium text-slate-300 transition-colors hover:bg-white/5 disabled:opacity-50"
          >
            <Undo2 size={12} /> Withdraw
          </button>
        )}
        {pending && (
          <Link
            to="/dashboard/approvals"
            className="inline-flex items-center gap-1.5 rounded-md border border-white/15 px-3 py-1.5 text-xs font-medium text-slate-300 transition-colors hover:bg-white/5"
          >
            Open approvals
          </Link>
        )}
      </div>

      {approved && (
        <p className="mt-3 flex items-center gap-1.5 text-xs text-emerald-200/80">
          <CheckCircle2 size={12} /> Cleared for payment.
        </p>
      )}
    </div>
  );
}
