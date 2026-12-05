import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertTriangle,
  Check,
  Copy,
  Eye,
  Loader2,
  RotateCcw,
  Scale,
  ShieldAlert,
  TrendingUp,
} from "lucide-react";
import { api, apiError } from "@/lib/api";
import { useAuth } from "@/lib/auth.jsx";
import { PERMISSIONS } from "@/lib/permissions";
import { cn, formatMoney } from "@/lib/utils";
import { StatTile } from "@/components/dashboard/Charts";
import {
  PAYABLES,
  PAYABLES_COPY,
  UpgradePanel,
} from "@/components/dashboard/UpgradePanel";

/**
 * What looks wrong, and the evidence for saying so.
 *
 * The wording on this page is the feature. Every row is an assertion about
 * somebody's work or a supplier's honesty, made on the strength of a query,
 * so each one says what it saw rather than what it concluded: "3.4x the usual
 * invoice from this supplier", not "suspicious invoice". The word fraud
 * appears nowhere, and a test enforces that.
 *
 * Reviewing is not dismissing. It takes a written reason and keeps it, so the
 * explanations can be audited rather than just the findings — which is why
 * "Show reviewed" exists at all.
 *
 * An empty page is the good outcome and says so plainly, rather than looking
 * broken.
 */

const LABEL_STYLE = {
  "financial discrepancy": {
    icon: Scale,
    chip: "border-rose-500/30 bg-rose-500/10 text-rose-200",
    card: "border-rose-500/25 bg-rose-500/[0.05]",
  },
  "requires investigation": {
    icon: ShieldAlert,
    chip: "border-amber-500/30 bg-amber-500/10 text-amber-200",
    card: "border-amber-500/25 bg-amber-500/[0.05]",
  },
  "potential duplicate": {
    icon: Copy,
    chip: "border-violet-500/30 bg-violet-500/10 text-violet-200",
    card: "border-violet-500/25 bg-violet-500/[0.05]",
  },
  "unusual activity": {
    icon: TrendingUp,
    chip: "border-white/15 bg-white/[0.06] text-slate-200",
    card: "border-white/[0.09] bg-white/[0.02]",
  },
};

const EVIDENCE_LABELS = {
  rule: "Matched on",
  score: "Strength",
  duplicateOfId: "Earlier document",
  invoiceNumber: "Invoice number",
  occurrences: "Times used",
  purchaseOrderId: "Purchase order",
  blocking: "Blocking findings",
  review: "Findings to review",
  outcome: "Match outcome",
  supplierId: "Supplier",
  field: "Field",
  from: "Was",
  to: "Now",
  source: "Source",
  amount: "Amount",
  average: "Supplier average",
  multiple: "Multiple",
  sampleSize: "Invoices compared",
  currency: "Currency",
  invoiceDate: "Invoice date",
  amountPaid: "Recorded as paid",
  approvalState: "Approval",
  total: "Invoice total",
  withheld: "Withheld",
  excess: "Excess",
  expectedRate: "Expected rate",
  actualRate: "Actual rate",
  tax: "Tax charged",
  subtotal: "Net value",
  withheldOn: "Withheld on",
  dueOn: "Was due",
  daysLate: "Days late",
  dueDate: "Due date",
};

// Keys that are an internal id rather than something to read.
const HIDDEN_EVIDENCE = new Set([
  "duplicateOfId",
  "purchaseOrderId",
  "supplierId",
]);

export default function Anomalies() {
  const { can, has } = useAuth();
  const locked = !has(PAYABLES);
  const canReview = can(PERMISSIONS.paymentsWrite);

  const [data, setData] = useState(null);
  const [label, setLabel] = useState("");
  const [showReviewed, setShowReviewed] = useState(false);
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(() => {
    if (locked) return undefined;
    let active = true;
    setLoading(true);
    const params = new URLSearchParams();
    if (label) params.set("label", label);
    if (showReviewed) params.set("includeReviewed", "1");
    api
      .get(`/api/anomalies?${params}`)
      .then(({ data: body }) => active && setData(body))
      .catch(() => active && setData({ anomalies: [], summary: {} }))
      .finally(() => active && setLoading(false));
    return () => {
      active = false;
    };
  }, [label, showReviewed, locked]);

  useEffect(load, [load]);

  if (locked)
    return <UpgradePanel {...PAYABLES_COPY.anomalies} icon={ShieldAlert} />;

  async function review(item) {
    const note = window.prompt(
      `Why is this acceptable?\n\n${item.title}\n\nThe reason is kept on the record with your name.`,
    );
    if (!note || !note.trim()) return;
    setBusy(`${item.code}:${item.subjectId}`);
    setError(null);
    try {
      await api.post("/api/anomalies/review", {
        code: item.code,
        subjectId: item.subjectId,
        note,
      });
      load();
    } catch (err) {
      setError(apiError(err, "That didn't work."));
    } finally {
      setBusy(null);
    }
  }

  async function reopen(item) {
    setBusy(`${item.code}:${item.subjectId}`);
    setError(null);
    try {
      await api.delete("/api/anomalies/review", {
        data: { code: item.code, subjectId: item.subjectId },
      });
      load();
    } catch (err) {
      setError(apiError(err, "That didn't work."));
    } finally {
      setBusy(null);
    }
  }

  const items = data?.anomalies ?? [];
  const summary = data?.summary ?? {};
  const labels = data?.labels ?? [];

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-2xl font-semibold tracking-tight text-white">
          Things worth a look
        </h1>
        <p className="mt-1 max-w-3xl text-sm text-slate-400">
          Each of these is a rule that fired, with the figures it fired on.
          None of them is an accusation — most have an ordinary explanation,
          and the point is that somebody gives it before the money goes out.
        </p>
      </header>

      {error && (
        <div className="flex items-start gap-2 rounded-xl border border-rose-500/30 bg-rose-500/10 p-4 text-sm text-rose-100">
          <AlertTriangle size={16} className="mt-0.5 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {labels.map((name) => {
          const style = LABEL_STYLE[name] ?? LABEL_STYLE["unusual activity"];
          return (
            <button
              key={name}
              type="button"
              onClick={() => setLabel(label === name ? "" : name)}
              className={cn(
                "rounded-xl text-left transition-all",
                label === name && "ring-1 ring-brand-400/50",
              )}
            >
              <StatTile
                label={name.charAt(0).toUpperCase() + name.slice(1)}
                value={summary[name] ?? 0}
                hint={label === name ? "Filtering by this" : undefined}
                icon={style.icon}
                tone={
                  (summary[name] ?? 0) === 0
                    ? "slate"
                    : name === "financial discrepancy"
                      ? "rose"
                      : name === "requires investigation"
                        ? "amber"
                        : "brand"
                }
              />
            </button>
          );
        })}
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="text-xs text-slate-500">
          {loading && !data ? (
            <span className="flex items-center gap-2">
              <Loader2 size={13} className="animate-spin" /> Checking…
            </span>
          ) : (
            <>
              {items.length} shown
              {label && (
                <>
                  {" · "}
                  <button
                    type="button"
                    onClick={() => setLabel("")}
                    className="underline hover:text-slate-300"
                  >
                    clear filter
                  </button>
                </>
              )}
            </>
          )}
        </div>
        <button
          type="button"
          onClick={() => setShowReviewed((v) => !v)}
          className={cn(
            "inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1.5 text-xs transition-colors",
            showReviewed
              ? "border-brand-400/40 bg-brand-500/15 text-brand-100"
              : "border-white/10 text-slate-400 hover:bg-white/5 hover:text-slate-200",
          )}
        >
          <Eye size={13} /> {showReviewed ? "Hiding nothing" : "Show reviewed"}
        </button>
      </div>

      {items.length === 0 && !loading ? (
        <div className="glass rounded-2xl p-8 text-center">
          <Check size={22} className="mx-auto text-emerald-400" />
          <h2 className="mt-3 text-base font-semibold text-white">
            Nothing is flagged
          </h2>
          <p className="mx-auto mt-1.5 max-w-md text-sm text-slate-400">
            No duplicates, no invoice disagreeing with its order, no payment
            details changed without somebody acknowledging it, and nothing
            charged far outside a supplier&apos;s usual range.
          </p>
        </div>
      ) : (
        <ul className={cn("space-y-3", loading && data && "opacity-60")}>
          {items.map((item) => {
            const style =
              LABEL_STYLE[item.label] ?? LABEL_STYLE["unusual activity"];
            const Icon = style.icon;
            const key = `${item.code}:${item.subjectId}`;
            const reviewed = Boolean(item.review);
            return (
              <li
                key={key}
                className={cn(
                  "rounded-2xl border p-5",
                  reviewed ? "border-white/[0.07] bg-white/[0.015]" : style.card,
                )}
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="flex min-w-0 items-start gap-3">
                    <Icon
                      size={18}
                      className={cn(
                        "mt-0.5 shrink-0",
                        reviewed ? "text-slate-500" : "text-slate-300",
                      )}
                    />
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <h3 className="text-sm font-semibold text-white">
                          {item.title}
                        </h3>
                        <span
                          className={cn(
                            "rounded-full border px-2 py-0.5 text-[10px] font-medium",
                            style.chip,
                          )}
                        >
                          {item.label}
                        </span>
                      </div>
                      <p className="mt-1.5 max-w-3xl text-sm leading-relaxed text-slate-400">
                        {item.message}
                      </p>

                      {item.subject && (
                        <div className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-slate-500">
                          <Link
                            to={item.subject.href}
                            className="text-brand-200 hover:text-white"
                          >
                            {item.subject.invoiceNumber ||
                              item.subject.vendorName ||
                              "Open"}
                          </Link>
                          {item.subject.vendorName &&
                            item.subject.invoiceNumber && (
                              <>
                                <span>·</span>
                                <span>{item.subject.vendorName}</span>
                              </>
                            )}
                          {item.subject.total && (
                            <>
                              <span>·</span>
                              <span className="tabular-nums">
                                {formatMoney(
                                  item.subject.total,
                                  item.subject.currency,
                                )}
                              </span>
                            </>
                          )}
                        </div>
                      )}

                      {/* The evidence, named. A finding somebody cannot check
                          is one they can only believe or ignore. */}
                      <dl className="mt-3 flex flex-wrap gap-x-5 gap-y-1.5">
                        {Object.entries(item.evidence ?? {})
                          .filter(
                            ([k, v]) =>
                              !HIDDEN_EVIDENCE.has(k) &&
                              v !== null &&
                              v !== undefined &&
                              v !== "",
                          )
                          .map(([k, v]) => (
                            <div key={k} className="text-[11px]">
                              <dt className="text-slate-500">
                                {EVIDENCE_LABELS[k] ?? k}
                              </dt>
                              <dd className="mt-0.5 font-mono text-slate-300">
                                {String(v)}
                              </dd>
                            </div>
                          ))}
                      </dl>

                      {reviewed && (
                        <p className="mt-3 rounded-lg border border-white/[0.06] bg-white/[0.02] px-3 py-2 text-xs italic text-slate-400">
                          “{item.review.note}” — {item.review.reviewedBy ?? "reviewed"}
                        </p>
                      )}
                    </div>
                  </div>

                  {canReview && (
                    <button
                      type="button"
                      disabled={busy === key}
                      onClick={() => (reviewed ? reopen(item) : review(item))}
                      className="inline-flex shrink-0 items-center gap-1.5 rounded-md border border-white/15 px-2.5 py-1.5 text-xs font-medium text-slate-200 transition-colors hover:bg-white/5 disabled:opacity-50"
                    >
                      {busy === key ? (
                        <Loader2 size={12} className="animate-spin" />
                      ) : reviewed ? (
                        <RotateCcw size={12} />
                      ) : (
                        <Check size={12} />
                      )}
                      {reviewed ? "Reopen" : "Explain this"}
                    </button>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
