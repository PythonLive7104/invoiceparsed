import { useEffect, useState } from "react";
import {
  CalendarClock,
  Loader2,
  Scale,
  TrendingDown,
  TrendingUp,
  Wallet,
} from "lucide-react";
import { api } from "@/lib/api";
import { cn, formatDate, formatMoney } from "@/lib/utils";
import { DataTable } from "@/components/dashboard/Charts";

/**
 * How this supplier has actually behaved — and how we have treated them.
 *
 * The "how we pay them" block is not a courtesy. A supplier scorecard that
 * only grades the supplier is a document for winning arguments, so days-to-pay
 * is measured against our own due dates and shown in the same card, with a
 * note saying so in as many words when we are the problem.
 *
 * Price movements describe rather than conclude. A unit price that doubled may
 * be a currency move, a different grade of the same item, or a smaller order
 * losing its discount; the row gives both prices and how many invoices they
 * came from, and leaves the judgement to somebody who knows which.
 *
 * Every figure arrives with its sample size, because "average invoice 2.4m"
 * out of three documents is a different claim from the same number out of two
 * hundred.
 */

const NOTE_STYLE = {
  "financial discrepancy": "border-rose-500/25 bg-rose-500/[0.07] text-rose-100",
  "unusual activity": "border-amber-500/25 bg-amber-500/[0.07] text-amber-100",
};

function Block({ icon: Icon, title, hint, children }) {
  return (
    <div className="rounded-xl border border-white/[0.07] bg-white/[0.02] p-4">
      <h3 className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-slate-400">
        {Icon && <Icon size={13} />} {title}
      </h3>
      {hint && <p className="mt-1 text-[11px] text-slate-500">{hint}</p>}
      <div className="mt-3">{children}</div>
    </div>
  );
}

function Pair({ label, value, hint }) {
  return (
    <div className="flex items-baseline justify-between gap-3 py-1">
      <span className="text-xs text-slate-400">{label}</span>
      <span className="text-right">
        <span className="text-sm font-medium tabular-nums text-white">
          {value}
        </span>
        {hint && (
          <span className="ml-1.5 text-[11px] text-slate-500">{hint}</span>
        )}
      </span>
    </div>
  );
}

export function SupplierScorecard({ supplierId }) {
  const [card, setCard] = useState(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let active = true;
    api
      .get(`/api/performance/suppliers/${supplierId}`)
      .then(({ data }) => active && setCard(data.scorecard))
      .catch(() => active && setFailed(true));
    return () => {
      active = false;
    };
  }, [supplierId]);

  if (failed) return null;
  if (!card)
    return (
      <div className="glass rounded-2xl p-5">
        <p className="flex items-center gap-2 text-sm text-slate-500">
          <Loader2 size={14} className="animate-spin" /> Working out the
          figures…
        </p>
      </div>
    );

  const { volume, position, cadence, payment, billing, prices, notes } = card;
  const nothingYet =
    volume.length === 0 && payment.measured === 0 && billing.matchedInvoices === 0;

  return (
    <div className="glass rounded-2xl p-5 sm:p-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-white">
            How this supplier has behaved
          </h2>
          <p className="mt-1 text-xs text-slate-400">
            Every figure totalled from your own records, with the number of
            invoices behind it.
          </p>
        </div>
      </div>

      {nothingYet ? (
        <p className="mt-4 text-sm text-slate-500">
          Nothing to report yet. This fills in as invoices from this supplier
          arrive.
        </p>
      ) : (
        <>
          {notes.length > 0 && (
            <ul className="mt-4 space-y-2">
              {notes.map((note) => (
                <li
                  key={`${note.code}-${note.message.slice(0, 24)}`}
                  className={cn(
                    "rounded-lg border px-3 py-2 text-xs leading-relaxed",
                    NOTE_STYLE[note.label] ??
                      "border-white/10 bg-white/[0.03] text-slate-300",
                  )}
                >
                  {note.message}
                </li>
              ))}
            </ul>
          )}

          <div className="mt-4 grid gap-4 lg:grid-cols-2">
            <Block icon={Wallet} title="What you buy">
              {volume.length === 0 ? (
                <p className="text-xs text-slate-500">No invoices yet.</p>
              ) : (
                volume.map((row) => (
                  <div key={row.currency} className="mb-3 last:mb-0">
                    <Pair
                      label={`Invoiced (${row.currency})`}
                      value={formatMoney(row.invoiced, row.currency)}
                      hint={`${row.invoices} invoice${
                        row.invoices === 1 ? "" : "s"
                      }`}
                    />
                    <Pair
                      label="Average"
                      value={formatMoney(row.average, row.currency)}
                    />
                    <Pair
                      label="Largest"
                      value={formatMoney(row.largest, row.currency)}
                    />
                  </div>
                ))
              )}
            </Block>

            <Block icon={Scale} title="What you owe them">
              {position.length === 0 ? (
                <p className="text-xs text-slate-500">Nothing outstanding.</p>
              ) : (
                position.map((row) => (
                  <div key={row.currency} className="mb-3 last:mb-0">
                    <Pair
                      label={`Outstanding (${row.currency})`}
                      value={formatMoney(row.outstanding, row.currency)}
                      hint={`${row.openInvoices} open`}
                    />
                    {Number(row.overdue) > 0 && (
                      <div className="flex items-baseline justify-between gap-3 py-1">
                        <span className="text-xs text-rose-300/80">
                          Of which overdue
                        </span>
                        <span className="text-sm font-medium tabular-nums text-rose-200">
                          {formatMoney(row.overdue, row.currency)}
                        </span>
                      </div>
                    )}
                  </div>
                ))
              )}
            </Block>

            <Block
              icon={CalendarClock}
              title="How you pay them"
              hint="Measured against your own due dates. This block is about you."
            >
              {payment.measured === 0 ? (
                <p className="text-xs text-slate-500">
                  No settled invoice has both a due date and a payment date
                  yet.
                </p>
              ) : (
                <>
                  <Pair
                    label="On time"
                    value={payment.onTime}
                    hint={`of ${payment.measured}`}
                  />
                  <Pair label="Late" value={payment.late} />
                  {payment.averageDaysLate !== null && (
                    <Pair
                      label="Average when late"
                      value={`${payment.averageDaysLate} days`}
                      hint={
                        payment.worstDaysLate
                          ? `worst ${payment.worstDaysLate}`
                          : undefined
                      }
                    />
                  )}
                </>
              )}
            </Block>

            <Block icon={Scale} title="Whether their invoices are right">
              {billing.matchedInvoices === 0 ? (
                <p className="text-xs text-slate-500">
                  No invoice from this supplier has been matched to an order
                  yet.
                </p>
              ) : (
                <>
                  <Pair
                    label="Matched to an order"
                    value={billing.matchedInvoices}
                  />
                  <Pair label="Agreed with it" value={billing.clean} />
                  <Pair
                    label="Disagreed"
                    value={billing.discrepancies}
                    hint={
                      billing.discrepancyRate !== null
                        ? `${billing.discrepancyRate}%`
                        : undefined
                    }
                  />
                  {billing.disputes > 0 && (
                    <Pair label="Disputed by you" value={billing.disputes} />
                  )}
                </>
              )}
            </Block>
          </div>

          {cadence.firstInvoice && (
            <p className="mt-4 text-xs text-slate-500">
              Invoicing since {formatDate(cadence.firstInvoice)} · last on{" "}
              {formatDate(cadence.lastInvoice)}
              {cadence.invoicesPerMonth &&
                ` · about ${cadence.invoicesPerMonth} a month over ${cadence.activeMonths} months`}
              .
            </p>
          )}

          {prices.length > 0 && (
            <div className="mt-5">
              <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-400">
                What their prices have done
              </h3>
              <p className="mt-1 text-[11px] text-slate-500">
                First price seen against the last, for items billed at least
                three times. A move has many ordinary explanations — a
                currency, a grade, a lost discount.
              </p>
              <div className="mt-3">
                <DataTable
                  columns={[
                    { key: "item", label: "Item" },
                    { key: "first", label: "First", numeric: true },
                    { key: "last", label: "Last", numeric: true },
                    { key: "change", label: "Change", numeric: true },
                    { key: "seen", label: "Invoices", numeric: true },
                  ]}
                  rows={prices.map((row, i) => ({
                    key: `${row.item}-${i}`,
                    item: row.item,
                    first: formatMoney(row.firstPrice, row.currency),
                    last: formatMoney(row.lastPrice, row.currency),
                    change: (
                      <span
                        className={cn(
                          "inline-flex items-center gap-1",
                          Number(row.changePercent) > 0
                            ? "text-amber-200"
                            : "text-emerald-200",
                        )}
                      >
                        {Number(row.changePercent) > 0 ? (
                          <TrendingUp size={12} />
                        ) : (
                          <TrendingDown size={12} />
                        )}
                        {row.changePercent}%
                      </span>
                    ),
                    seen: row.observations,
                  }))}
                />
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}
