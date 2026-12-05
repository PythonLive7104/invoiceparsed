import { useEffect, useState } from "react";
import { Copy, Scale, ShieldAlert, TrendingUp } from "lucide-react";
import { Link } from "react-router-dom";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth.jsx";
import { cn } from "@/lib/utils";

/**
 * Anything the anomaly checks have noticed about THIS invoice.
 *
 * The "Worth a look" page lists everything across the organization, which is
 * the right shape for somebody doing a review and the wrong one for somebody
 * who has just opened an invoice to pay it. This puts the findings where the
 * decision is made.
 *
 * Two kinds are left out because the invoice card already shows them in more
 * detail: possible duplicates (the duplicate warning) and disagreements with a
 * purchase order (the matching panel). Saying it twice is how people learn to
 * stop reading the box.
 *
 * Renders nothing when there is nothing to say, and nothing at all on a plan
 * without the reports — a warning panel that explains it has no warnings is
 * noise.
 */

const ALREADY_SHOWN = new Set(["duplicate_document", "order_discrepancy"]);

const STYLE = {
  "financial discrepancy": { icon: Scale, tone: "border-rose-500/25 bg-rose-500/[0.06]" },
  "requires investigation": { icon: ShieldAlert, tone: "border-amber-500/25 bg-amber-500/[0.06]" },
  "potential duplicate": { icon: Copy, tone: "border-violet-500/25 bg-violet-500/[0.06]" },
  "unusual activity": { icon: TrendingUp, tone: "border-white/10 bg-white/[0.03]" },
};

export function InvoiceFlags({ extractionId }) {
  const { has } = useAuth();
  const enabled = has("payables");
  const [items, setItems] = useState([]);

  useEffect(() => {
    // No request at all on a plan without the reports: it would only come
    // back as a 402, once per invoice opened.
    if (!enabled) return undefined;
    let active = true;
    api
      .get(`/api/anomalies/invoices/${extractionId}`)
      .then(({ data }) => {
        if (!active) return;
        setItems(
          (data.anomalies ?? []).filter((a) => !ALREADY_SHOWN.has(a.code)),
        );
      })
      .catch(() => active && setItems([]));
    return () => {
      active = false;
    };
  }, [extractionId, enabled]);

  if (!enabled || items.length === 0) return null;

  return (
    <div className="space-y-2" role="region" aria-label="Worth a look on this invoice">
      {items.map((item) => {
        const style = STYLE[item.label] ?? STYLE["unusual activity"];
        const Icon = style.icon;
        return (
          <div
            key={`${item.code}:${item.subjectId}`}
            className={cn("rounded-xl border px-4 py-3", style.tone)}
          >
            <div className="flex items-start gap-3">
              <Icon size={16} className="mt-0.5 shrink-0 text-slate-300" />
              <div className="min-w-0">
                <div className="text-sm font-medium text-white">{item.title}</div>
                <p className="mt-0.5 text-xs leading-relaxed text-slate-400">
                  {item.message}
                </p>
                <p className="mt-1.5 text-[11px] text-slate-500">
                  {item.label} ·{" "}
                  <Link
                    to="/dashboard/anomalies"
                    className="text-brand-200 underline hover:text-white"
                  >
                    review and explain
                  </Link>
                </p>
              </div>
            </div>
          </div>
        );
      })}
    </div>
  );
}
