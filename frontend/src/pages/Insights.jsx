import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertTriangle,
  BarChart3,
  Clock,
  Loader2,
  MessageSquareWarning,
  Wallet,
} from "lucide-react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth.jsx";
import { cn, formatMoney } from "@/lib/utils";
import {
  AGEING_RAMP,
  BarRows,
  ChartCard,
  Columns,
  DataTable,
  StatTile,
} from "@/components/dashboard/Charts";
import {
  PAYABLES,
  PAYABLES_COPY,
  UpgradePanel,
} from "@/components/dashboard/UpgradePanel";

/**
 * Where the money went, and what is still owed.
 *
 * Every figure on this page is a SQL aggregate computed by the server. None
 * of it is estimated, interpolated or explained by a model — a wrong number
 * on a finance screen is worse than no screen, because somebody acts on it.
 *
 * Two deliberate shapes:
 *
 * **One chart per currency, never one chart with two scales.** Totals are
 * never summed across currencies, so a monthly chart is drawn once per
 * currency as small multiples. A single plot with an NGN axis and a USD axis
 * would invent a relationship between them.
 *
 * **"Unassigned" is shown, not hidden.** Spend with no supplier, no matched
 * order or an unreadable date gets its own row. Dropping it would make the
 * breakdowns disagree with the monthly total, and a report that does not add
 * up is a report nobody believes again — usually correctly.
 */

const MONTH_RANGES = [
  [6, "6 months"],
  [12, "12 months"],
  [24, "24 months"],
];

const DIMENSION_LABELS = {
  category: "Category",
  department: "Department",
  costCenter: "Cost centre",
  project: "Project",
};

const BUCKET_LABELS = {
  current: "Not yet due",
  d1_30: "1–30 days late",
  d31_60: "31–60 days late",
  d61_90: "61–90 days late",
  d90_plus: "Over 90 days late",
};

const BUCKET_ORDER = ["current", "d1_30", "d31_60", "d61_90", "d90_plus"];

/** Group rows by currency, preserving the order they arrived in. */
function byCurrency(rows = []) {
  const out = new Map();
  for (const row of rows) {
    if (!out.has(row.currency)) out.set(row.currency, []);
    out.get(row.currency).push(row);
  }
  return [...out.entries()];
}

function monthLabel(period) {
  if (period === "unassigned") return "No date";
  const [year, month] = period.split("-");
  const date = new Date(Number(year), Number(month) - 1, 1);
  if (Number.isNaN(date.getTime())) return period;
  return date.toLocaleDateString("en-US", { month: "short", year: "2-digit" });
}

export default function Insights() {
  const { has } = useAuth();
  const locked = !has(PAYABLES);

  const [months, setMonths] = useState(12);
  const [spend, setSpend] = useState(null);
  const [payables, setPayables] = useState(null);
  const [performance, setPerformance] = useState([]);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);

  const load = useCallback(() => {
    if (locked) return undefined;
    let active = true;
    setLoading(true);
    Promise.all([
      api.get(`/api/analytics/spend?months=${months}`),
      api.get("/api/analytics/payables"),
      api.get("/api/performance/suppliers?limit=25"),
    ])
      .then(([a, b, c]) => {
        if (!active) return;
        setSpend(a.data);
        setPayables(b.data);
        setPerformance(c.data.suppliers ?? []);
        setFailed(false);
      })
      .catch(() => active && setFailed(true))
      .finally(() => active && setLoading(false));
    return () => {
      active = false;
    };
  }, [months, locked]);

  useEffect(load, [load]);

  if (locked) return <UpgradePanel {...PAYABLES_COPY.insights} icon={BarChart3} />;

  const headline = payables?.headline ?? {};
  const ageingRows = payables?.ageing ?? [];
  const dueWithin = payables?.dueWithin ?? {};

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-white">
            Insights
          </h1>
          <p className="mt-1 text-sm text-slate-400">
            Where the money went, and what is still owed. Every figure is
            totalled by the database, not estimated.
          </p>
        </div>
        {/* One filter row above everything it scopes, rather than a control
            per card: all the charts below read the same slice. */}
        <div className="inline-flex rounded-lg border border-white/10 bg-white/[0.03] p-1">
          {MONTH_RANGES.map(([value, label]) => (
            <button
              key={value}
              type="button"
              onClick={() => setMonths(value)}
              className={cn(
                "rounded-md px-3 py-1.5 text-xs font-medium transition-colors",
                months === value
                  ? "bg-brand-500/20 text-white"
                  : "text-slate-400 hover:text-white",
              )}
            >
              {label}
            </button>
          ))}
        </div>
      </header>

      {failed && (
        <div className="flex items-start gap-2 rounded-xl border border-rose-500/30 bg-rose-500/10 p-4 text-sm text-rose-100">
          <AlertTriangle size={16} className="mt-0.5 shrink-0" />
          <span>Those figures didn&apos;t load. Reload to try again.</span>
        </div>
      )}

      {loading && !spend && (
        <p className="flex items-center gap-2 text-sm text-slate-500">
          <Loader2 size={14} className="animate-spin" /> Totalling…
        </p>
      )}

      {/* Held at reduced opacity on refetch rather than replaced by a
          skeleton: no layout jump, and the previous answer stays readable
          while the next one arrives. */}
      <div className={cn("space-y-6", loading && spend && "opacity-60")}>
        {/* Counts, which are the one figure that can honestly span
            currencies. Amounts never are. */}
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <StatTile
            label="Open invoices"
            value={headline.open ?? "—"}
            hint="Anything not settled"
            icon={Wallet}
          />
          <StatTile
            label="Overdue"
            value={headline.overdue ?? "—"}
            hint="Past their due date"
            tone={headline.overdue ? "rose" : "slate"}
            icon={Clock}
          />
          <StatTile
            label="Awaiting first payment"
            value={headline.unpaid ?? "—"}
            icon={Wallet}
          />
          <StatTile
            label="Disputed"
            value={headline.disputed ?? "—"}
            hint="Somebody is arguing about these"
            tone={headline.disputed ? "amber" : "slate"}
            icon={MessageSquareWarning}
          />
        </div>

        {/* Ageing: ordered bands, so the ordered ramp rather than one flat
            colour. Brightest at the worst band. */}
        {byCurrency(ageingRows).map(([currency, rows]) => {
          const ordered = BUCKET_ORDER.map((bucket) =>
            rows.find((row) => row.bucket === bucket),
          ).filter(Boolean);
          return (
            <ChartCard
              key={`ageing-${currency}`}
              title={`Ageing — ${currency}`}
              subtitle="Outstanding to suppliers, net of payments and tax withheld at source."
              table={
                <DataTable
                  columns={[
                    { key: "band", label: "Band" },
                    { key: "invoices", label: "Invoices", numeric: true },
                    { key: "outstanding", label: "Outstanding", numeric: true },
                  ]}
                  rows={ordered.map((row) => ({
                    key: row.bucket,
                    band: BUCKET_LABELS[row.bucket] ?? row.bucket,
                    invoices: row.invoices,
                    outstanding: formatMoney(row.outstanding, currency),
                  }))}
                />
              }
            >
              <BarRows
                currency={currency}
                rows={ordered.map((row) => ({
                  key: row.bucket,
                  label: BUCKET_LABELS[row.bucket] ?? row.bucket,
                  value: row.outstanding,
                  note: `${row.invoices} invoice${row.invoices === 1 ? "" : "s"}`,
                }))}
                colorFor={(row) =>
                  AGEING_RAMP[BUCKET_ORDER.indexOf(row.key)] ?? AGEING_RAMP[0]
                }
              />
            </ChartCard>
          );
        })}

        {ageingRows.length === 0 && !loading && (
          <section className="glass rounded-2xl p-5">
            <h2 className="text-sm font-semibold text-white">Ageing</h2>
            <p className="mt-2 text-sm text-slate-500">
              Nothing is outstanding. Record some invoices and payments and
              this fills in.
            </p>
          </section>
        )}

        {/* Due soon, kept apart from ageing: merging what is late with what
            is coming hides whichever is smaller. */}
        <section className="glass rounded-2xl p-5">
          <h2 className="text-sm font-semibold text-white">Falling due</h2>
          <p className="mt-0.5 text-xs text-slate-500">
            Not yet late. What is already late is in the ageing bands above.
          </p>
          <div className="mt-4 grid gap-3 sm:grid-cols-2">
            {["7", "30"].map((window) => (
              <div
                key={window}
                className="rounded-xl border border-white/[0.07] bg-white/[0.02] p-4"
              >
                <div className="text-xs text-slate-400">
                  Within {window} days
                </div>
                {(dueWithin[window] ?? []).length === 0 ? (
                  <div className="mt-1.5 text-sm text-slate-500">Nothing</div>
                ) : (
                  <ul className="mt-1.5 space-y-1">
                    {dueWithin[window].map((row) => (
                      <li
                        key={row.currency}
                        className="flex items-baseline justify-between gap-2"
                      >
                        <span className="text-sm font-medium tabular-nums text-white">
                          {formatMoney(row.outstanding, row.currency)}
                        </span>
                        <span className="text-[11px] text-slate-500">
                          {row.invoices} invoice
                          {row.invoices === 1 ? "" : "s"}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            ))}
          </div>
        </section>

        {/* Spend over time, one chart per currency. */}
        {byCurrency(spend?.byMonth).map(([currency, rows]) => (
          <ChartCard
            key={`month-${currency}`}
            title={`Invoiced by month — ${currency}`}
            subtitle="Keyed on the invoice date, not the day it was uploaded."
            table={
              <DataTable
                columns={[
                  { key: "period", label: "Month" },
                  { key: "invoices", label: "Invoices", numeric: true },
                  { key: "invoiced", label: "Invoiced", numeric: true },
                  { key: "tax", label: "Tax charged", numeric: true },
                ]}
                rows={rows.map((row) => ({
                  key: row.period,
                  period: monthLabel(row.period),
                  invoices: row.invoices,
                  invoiced: formatMoney(row.invoiced, currency),
                  tax: formatMoney(row.tax, currency),
                }))}
              />
            }
          >
            <Columns
              currency={currency}
              rows={rows.map((row) => ({
                key: row.period,
                label: monthLabel(row.period),
                shortLabel: monthLabel(row.period).split(" ")[0],
                value: row.invoiced,
                note: `${row.invoices} invoice${row.invoices === 1 ? "" : "s"}`,
              }))}
            />
          </ChartCard>
        ))}

        <div className="grid gap-6 lg:grid-cols-2">
          <ChartCard
            title="Biggest suppliers"
            subtitle="By invoiced value. Grouped per currency."
            table={
              <DataTable
                columns={[
                  { key: "name", label: "Supplier" },
                  { key: "invoiced", label: "Invoiced", numeric: true },
                  { key: "outstanding", label: "Outstanding", numeric: true },
                ]}
                rows={(spend?.bySupplier ?? []).map((row, i) => ({
                  key: `${row.supplierId}-${row.currency}-${i}`,
                  name: row.name,
                  invoiced: formatMoney(row.invoiced, row.currency),
                  outstanding: formatMoney(row.outstanding, row.currency),
                }))}
              />
            }
          >
            <BarRows
              rows={(spend?.bySupplier ?? []).map((row, i) => ({
                key: `${row.supplierId}-${row.currency}-${i}`,
                label: row.name,
                currency: row.currency,
                value: row.invoiced,
                note:
                  Number(row.outstanding) > 0
                    ? `${formatMoney(row.outstanding, row.currency)} still owed`
                    : null,
              }))}
            />
          </ChartCard>

          <ChartCard
            title="Who is owed what"
            subtitle="Open balances, with the overdue part named."
            table={
              <DataTable
                columns={[
                  { key: "name", label: "Supplier" },
                  { key: "outstanding", label: "Outstanding", numeric: true },
                  { key: "overdue", label: "Overdue", numeric: true },
                ]}
                rows={(payables?.bySupplier ?? []).map((row, i) => ({
                  key: `${row.supplierId}-${row.currency}-${i}`,
                  name: row.name,
                  outstanding: formatMoney(row.outstanding, row.currency),
                  overdue: formatMoney(row.overdue, row.currency),
                }))}
              />
            }
          >
            <BarRows
              rows={(payables?.bySupplier ?? []).map((row, i) => ({
                key: `${row.supplierId}-${row.currency}-${i}`,
                label: row.name,
                currency: row.currency,
                value: row.outstanding,
                note:
                  Number(row.overdue) > 0
                    ? `${formatMoney(row.overdue, row.currency)} overdue`
                    : null,
              }))}
            />
          </ChartCard>
        </div>

        {/* A table, not four more charts: four dimensions of a dozen rows
            each is a table, and pretending otherwise would be decoration. */}
        <section className="glass rounded-2xl p-5">
          <h2 className="text-sm font-semibold text-white">
            Spend by department, cost centre, category and project
          </h2>
          <p className="mt-0.5 text-xs text-slate-500">
            Inherited from the purchase order each invoice bills — the
            department that committed the spend is the one it belongs to.
            Invoices with no order are shown as unassigned.
          </p>
          <div className="mt-4 grid gap-5 sm:grid-cols-2">
            {Object.entries(DIMENSION_LABELS).map(([key, label]) => {
              const rows = spend?.byDimension?.[key] ?? [];
              return (
                <div key={key}>
                  <h3 className="text-xs font-medium text-slate-400">{label}</h3>
                  <div className="mt-2">
                    <DataTable
                      columns={[
                        { key: "value", label: label },
                        { key: "invoiced", label: "Invoiced", numeric: true },
                      ]}
                      rows={rows.map((row, i) => ({
                        key: `${row.value}-${row.currency}-${i}`,
                        value:
                          row.value === "unassigned" ? "Unassigned" : row.value,
                        invoiced: formatMoney(row.invoiced, row.currency),
                      }))}
                    />
                  </div>
                </div>
              );
            })}
          </div>
        </section>

        {/* Per-supplier health, as distinct from the spend ranking above:
            the question here is whether a relationship is working, not which
            supplier is biggest. Each row opens that supplier's scorecard. */}
        <section className="glass rounded-2xl p-5">
          <h2 className="text-sm font-semibold text-white">
            Supplier performance
          </h2>
          <p className="mt-0.5 text-xs text-slate-500">
            Open a supplier for how promptly you have paid them, whether their
            invoices agree with your orders, and what their prices have done.
          </p>
          <div className="mt-4">
            <DataTable
              columns={[
                { key: "name", label: "Supplier" },
                { key: "invoices", label: "Invoices", numeric: true },
                { key: "invoiced", label: "Invoiced", numeric: true },
                { key: "average", label: "Average", numeric: true },
                { key: "outstanding", label: "Outstanding", numeric: true },
                { key: "overdue", label: "Overdue", numeric: true },
                { key: "disputes", label: "Disputes", numeric: true },
                { key: "last", label: "Last invoice" },
              ]}
              rows={performance.map((row, i) => ({
                key: `${row.supplierId}-${row.currency}-${i}`,
                name: (
                  <Link
                    to={`/dashboard/suppliers/${row.supplierId}`}
                    className="text-brand-200 hover:text-white"
                  >
                    {row.name}
                  </Link>
                ),
                invoices: row.invoices,
                invoiced: formatMoney(row.invoiced, row.currency),
                average: formatMoney(row.average, row.currency),
                outstanding: formatMoney(row.outstanding, row.currency),
                overdue: row.overdueInvoices || "—",
                disputes: row.disputes || "—",
                last: row.lastInvoice ?? "—",
              }))}
            />
          </div>
        </section>

        <section className="glass rounded-2xl p-5">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 className="text-sm font-semibold text-white">Tax</h2>
              <p className="mt-0.5 text-xs text-slate-500">
                VAT suppliers charged you, and tax you withheld from them.
                These move in opposite directions.
              </p>
            </div>
            <Link
              to="/dashboard/tax"
              className="text-xs text-brand-200 underline hover:text-white"
            >
              Tax &amp; withholding
            </Link>
          </div>
          <div className="mt-4">
            <DataTable
              columns={[
                { key: "currency", label: "Currency" },
                { key: "taxCharged", label: "VAT charged", numeric: true },
                { key: "withheld", label: "Withheld", numeric: true },
                { key: "remitted", label: "Remitted", numeric: true },
                { key: "toRemit", label: "Still to remit", numeric: true },
              ]}
              rows={(spend?.tax ?? []).map((row) => ({
                key: row.currency,
                currency: row.currency,
                taxCharged: formatMoney(row.taxCharged, row.currency),
                withheld: formatMoney(row.withheld, row.currency),
                remitted: formatMoney(row.remitted, row.currency),
                toRemit: formatMoney(row.toRemit, row.currency),
              }))}
            />
          </div>
        </section>
      </div>
    </div>
  );
}
