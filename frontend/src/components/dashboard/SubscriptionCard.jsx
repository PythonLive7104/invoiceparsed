import { useEffect, useState } from "react";
import { AlertCircle, CalendarClock, CreditCard, Loader2 } from "lucide-react";
import { Button } from "@/components/ui/Button";
import { api, apiError } from "@/lib/api";
import { useAuth } from "@/lib/auth.jsx";
import { PERMISSIONS } from "@/lib/permissions";

// Mirrors bachs.ENTITLING_STATUSES: statuses in which the customer still has
// paid access, and therefore something worth cancelling.
const ENTITLING = new Set(["trialing", "active", "past_due"]);

function formatDate(iso) {
  if (!iso) return null;
  return new Date(iso).toLocaleDateString(undefined, { dateStyle: "long" });
}

/**
 * The account's live subscription, with a cancel action.
 *
 * Cancelling is at period end, never immediate: the customer has paid through
 * the current period and keeps access until it closes. So this card never
 * changes the displayed plan itself - the provider's webhook does that when the
 * period ends. Renders nothing without a subscription (free accounts, and demo
 * mode where no provider is configured), because an empty card would imply
 * there is something to manage.
 */
export function SubscriptionCard() {
  const { can } = useAuth();
  const [sub, setSub] = useState(null);
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    api
      .get("/api/billing/subscription")
      .then(({ data }) => setSub(data.subscription))
      .catch(() => {});
  }, []);

  if (!sub || !ENTITLING.has(sub.status)) return null;

  const canManage = can(PERMISSIONS.billingManage);
  const ends = formatDate(sub.currentPeriodEnd);

  async function cancel() {
    setBusy(true);
    setError("");
    try {
      const { data } = await api.post("/api/billing/cancel");
      setSub(data.subscription);
      setConfirming(false);
    } catch (err) {
      setError(apiError(err, "Couldn't cancel your subscription. Please try again."));
    }
    setBusy(false);
  }

  return (
    <div className="glass rounded-2xl p-6">
      <div className="flex items-center gap-2">
        <CreditCard size={18} className="text-brand-300" />
        <h3 className="text-base font-semibold text-white">Your subscription</h3>
      </div>

      <p className="mt-2 text-sm text-slate-300">
        <span className="capitalize">{sub.plan}</span> plan
        {sub.status === "past_due" && (
          <span className="ml-2 rounded-full bg-amber-500/15 px-2 py-0.5 text-xs text-amber-300">
            Payment overdue
          </span>
        )}
      </p>

      {sub.cancelAtPeriodEnd ? (
        <div className="mt-4 flex items-start gap-2.5 rounded-xl border border-amber-400/20 bg-amber-500/[0.06] px-4 py-3 text-sm text-amber-200">
          <CalendarClock size={16} className="mt-0.5 shrink-0" />
          <span>
            Your subscription is cancelled.{" "}
            {ends
              ? `You keep ${sub.plan} access until ${ends}, then move to the Free plan.`
              : `You keep ${sub.plan} access until the end of the period you've paid for, then move to the Free plan.`}
          </span>
        </div>
      ) : (
        <>
          {ends && <p className="mt-1 text-sm text-slate-400">Renews on {ends}.</p>}

          {canManage &&
            (confirming ? (
              <div className="mt-4 rounded-xl border border-white/10 bg-white/[0.02] p-4">
                <p className="text-sm text-slate-300">
                  Cancel your {sub.plan} subscription? You keep access
                  {ends ? ` until ${ends}` : " until the end of the period you've paid for"}, and
                  you won't be charged again. Nothing is deleted.
                </p>
                <div className="mt-3 flex gap-2">
                  <Button variant="secondary" onClick={cancel} disabled={busy} className="gap-1.5">
                    {busy && <Loader2 size={14} className="animate-spin" />}
                    Yes, cancel subscription
                  </Button>
                  <Button
                    variant="ghost"
                    onClick={() => {
                      setConfirming(false);
                      setError("");
                    }}
                    disabled={busy}
                  >
                    Keep my plan
                  </Button>
                </div>
              </div>
            ) : (
              <Button variant="secondary" onClick={() => setConfirming(true)} className="mt-4">
                Cancel subscription
              </Button>
            ))}
        </>
      )}

      {error && (
        <div className="mt-3 flex items-center gap-2 text-sm text-rose-300">
          <AlertCircle size={15} /> {error}
        </div>
      )}
    </div>
  );
}
