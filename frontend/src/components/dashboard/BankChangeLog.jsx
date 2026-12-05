import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Check, FileWarning, Loader2, ShieldAlert, UserCheck } from "lucide-react";
import { api, apiError } from "@/lib/api";
import { useAuth } from "@/lib/auth.jsx";
import { PERMISSIONS } from "@/lib/permissions";
import { cn, formatDate } from "@/lib/utils";

/**
 * Every change to this supplier's payment details, and who made it.
 *
 * Shown under the payment-details card, where somebody about to pay this
 * supplier will actually see it. "These details have changed four times this
 * year" is a more interesting fact than any one of the four changes, which is
 * why acknowledged changes stay on the list rather than disappearing.
 *
 * Values are masked by the server — the last four characters and no more.
 * This component never receives an account number, which is deliberate: the
 * audit trail should not be a second place to read one.
 *
 * Acknowledging puts a name against the change. It is not a dismiss button:
 * a control somebody can clear anonymously becomes a habit.
 */
export function BankChangeLog({ supplierId }) {
  const { can } = useAuth();
  const canAcknowledge = can(PERMISSIONS.supplierBankRead);

  const [changes, setChanges] = useState(null);
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);

  const load = useCallback(() => {
    let active = true;
    api
      .get(`/api/suppliers/${supplierId}/bank-changes`)
      .then(({ data }) => active && setChanges(data.changes))
      .catch(() => active && setChanges([]));
    return () => {
      active = false;
    };
  }, [supplierId]);

  useEffect(load, [load]);

  async function acknowledge(id) {
    setBusy(id);
    setError(null);
    try {
      await api.post(`/api/suppliers/bank-changes/${id}/acknowledge`);
      load();
    } catch (err) {
      setError(apiError(err, "That didn't work."));
    } finally {
      setBusy(null);
    }
  }

  // Nothing has ever changed: say nothing rather than show an empty table.
  if (!changes || changes.length === 0) return null;

  const unacknowledged = changes.filter((c) => !c.acknowledgedAt);

  return (
    <div
      className={cn(
        "glass rounded-2xl border p-5 sm:p-6",
        unacknowledged.length ? "border-amber-500/30" : "border-white/[0.07]",
      )}
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="flex items-center gap-2 text-sm font-semibold text-white">
            <ShieldAlert
              size={15}
              className={
                unacknowledged.length ? "text-amber-300" : "text-slate-400"
              }
            />
            Payment detail history
          </h2>
          <p className="mt-1 text-xs text-slate-400">
            {unacknowledged.length
              ? `${unacknowledged.length} change${
                  unacknowledged.length === 1 ? "" : "s"
                } nobody has acknowledged. Confirm by a channel you chose, not one you were given.`
              : "Every change, and who made it. Only the last few characters are shown."}
          </p>
        </div>
      </div>

      {error && <p className="mt-3 text-xs text-rose-300">{error}</p>}

      <ul className="mt-4 space-y-2">
        {changes.map((change) => {
          const fromDocument = change.source === "document";
          return (
            <li
              key={change.id}
              className={cn(
                "rounded-xl border p-3.5",
                change.acknowledgedAt
                  ? "border-white/[0.06] bg-white/[0.015]"
                  : "border-amber-400/25 bg-amber-500/[0.07]",
              )}
            >
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2 text-sm">
                    <span className="font-medium text-white">
                      {FIELD_LABELS[change.field] ?? change.field}
                    </span>
                    <span className="font-mono text-xs text-slate-400">
                      {change.oldMasked ?? "not set"} →{" "}
                      <span className="text-slate-200">
                        {change.newMasked ?? "not set"}
                      </span>
                    </span>
                  </div>
                  <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] text-slate-500">
                    <span>{formatDate(change.changedAt)}</span>
                    <span>·</span>
                    {fromDocument ? (
                      <span className="inline-flex items-center gap-1 text-amber-200/80">
                        <FileWarning size={11} /> taken from an uploaded
                        document — nobody chose it
                      </span>
                    ) : (
                      <span>by {change.changedBy ?? "somebody no longer here"}</span>
                    )}
                    {!change.notified && (
                      <>
                        <span>·</span>
                        <span className="text-amber-200/70">
                          alert email not sent
                        </span>
                      </>
                    )}
                  </div>
                  {change.acknowledgedAt && (
                    <div className="mt-1.5 flex items-center gap-1.5 text-[11px] text-emerald-200/80">
                      <UserCheck size={11} />
                      Acknowledged by {change.acknowledgedBy ?? "an administrator"}{" "}
                      on {formatDate(change.acknowledgedAt)}
                    </div>
                  )}
                </div>
                {!change.acknowledgedAt && canAcknowledge && (
                  <button
                    type="button"
                    disabled={busy === change.id}
                    onClick={() => acknowledge(change.id)}
                    className="inline-flex shrink-0 items-center gap-1.5 rounded-md border border-white/15 px-2.5 py-1.5 text-xs font-medium text-slate-200 transition-colors hover:bg-white/5 disabled:opacity-50"
                  >
                    {busy === change.id ? (
                      <Loader2 size={12} className="animate-spin" />
                    ) : (
                      <Check size={12} />
                    )}
                    I knew about this
                  </button>
                )}
              </div>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

const FIELD_LABELS = {
  bank_name: "Bank name",
  bank_account_name: "Account name",
  bank_account_number: "Account number",
  bank_iban: "IBAN",
  bank_swift: "SWIFT / BIC",
  bank_sort_code: "Sort code",
};

/**
 * An organization-wide banner: payment details changed somewhere and nobody
 * has said they knew.
 *
 * On the supplier list rather than the dashboard home, because this is where
 * somebody goes when they are about to deal with suppliers, and because the
 * dashboard home belongs to extraction. Renders nothing when the list is
 * empty, which is the normal case — a permanent empty banner is furniture.
 */
export function BankChangeBanner() {
  const { can } = useAuth();
  const [changes, setChanges] = useState([]);

  useEffect(() => {
    if (!can(PERMISSIONS.supplierBankRead)) return undefined;
    let active = true;
    api
      .get("/api/suppliers/bank-changes")
      .then(({ data }) => active && setChanges(data.changes))
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [can]);

  if (changes.length === 0) return null;

  const suppliers = [...new Set(changes.map((c) => c.supplierName).filter(Boolean))];

  return (
    <div className="rounded-xl border border-amber-500/30 bg-amber-500/[0.08] p-4">
      <div className="flex items-start gap-3">
        <ShieldAlert size={18} className="mt-0.5 shrink-0 text-amber-300" />
        <div className="min-w-0">
          <div className="text-sm font-semibold text-white">
            Payment details changed for{" "}
            {suppliers.length === 1
              ? suppliers[0]
              : `${suppliers.length} suppliers`}
          </div>
          <p className="mt-1 text-xs leading-relaxed text-amber-100/80">
            {changes.length} change{changes.length === 1 ? "" : "s"} nobody has
            acknowledged. Open the supplier to see what moved, and confirm it by
            a channel you chose — not one you were given.
          </p>
          <ul className="mt-2 flex flex-wrap gap-2">
            {changes.slice(0, 6).map((change) => (
              <li key={change.id}>
                <Link
                  to={`/dashboard/suppliers/${change.supplierId}`}
                  className="inline-block rounded-md border border-amber-400/25 px-2 py-1 text-[11px] text-amber-100 transition-colors hover:bg-amber-500/15"
                >
                  {change.supplierName ?? "Supplier"} ·{" "}
                  {FIELD_LABELS[change.field] ?? change.field}
                </Link>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </div>
  );
}
