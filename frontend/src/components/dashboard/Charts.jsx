import { useId, useState } from "react";
import { cn, formatMoney } from "@/lib/utils";

/**
 * The chart primitives for the reporting screens. Hand-built rather than
 * pulled from a charting library: three bar shapes and a stat tile is the
 * whole requirement, and a 300KB dependency to draw a rectangle would be the
 * largest thing in the bundle.
 *
 * The specs are fixed rather than per-chart, which is what makes a set of
 * charts read as one system:
 *
 *   · bars at most 24px thick, never filling their slot — the leftover is air
 *   · a 4px rounded data-end, square at the baseline
 *   · a 2px gap in the SURFACE colour between adjacent bars, never a border
 *     drawn around them: ink that is not data
 *   · hairline solid axes one step off the surface, never dashed
 *   · values in text tokens, never in the series colour — a mark beside the
 *     text carries identity, and brand-300 as text on a dark surface is
 *     unreadable
 *   · a single series gets no legend; the heading already names it
 *
 * Every chart here has a table twin, because a value a colourblind reader or
 * a screen reader cannot get to is a value the chart did not publish. The
 * tooltip enhances; it never gates.
 */

/** One series, one colour. Slot 1 of the brand ramp. */
export const SERIES = "#6366f1";

/**
 * The ordered ramp for ageing bands — one hue, monotone lightness, validated
 * against the dark surface (adjacent ΔL ≥ 0.06, dim end ≥ 2:1 contrast).
 *
 * Deliberately brightest at the WORST band. On a dark surface a darker step
 * recedes, so running the ramp the conventional way would make "90+ days
 * overdue" the faintest thing on the screen.
 */
export const AGEING_RAMP = ["#4338ca", "#6366f1", "#818cf8", "#a5b4fc", "#c7d2fe"];

/** 1,284 · 12.9K · 4.2M — for axis ticks and tight labels only. */
export function compact(value) {
  const n = Number(value);
  if (!Number.isFinite(n)) return "—";
  const abs = Math.abs(n);
  if (abs >= 1_000_000) return `${(n / 1_000_000).toFixed(abs >= 10_000_000 ? 0 : 1)}M`;
  if (abs >= 10_000) return `${(n / 1000).toFixed(abs >= 100_000 ? 0 : 1)}K`;
  return new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 }).format(n);
}

/* ─── Stat tile ────────────────────────────────────────────────────────────
   The form when the story is one number. Proportional figures, not tabular:
   equal-width digits make a three-digit number look loose at this size. */
export function StatTile({ label, value, hint, tone = "slate", icon: Icon }) {
  const tones = {
    slate: "border-white/[0.07] bg-white/[0.02]",
    amber: "border-amber-500/25 bg-amber-500/[0.07]",
    rose: "border-rose-500/25 bg-rose-500/[0.07]",
    brand: "border-brand-400/25 bg-brand-500/[0.07]",
  };
  return (
    <div className={cn("rounded-xl border p-4", tones[tone])}>
      <div className="flex items-center gap-1.5 text-xs text-slate-400">
        {Icon && <Icon size={13} className="shrink-0" />}
        {label}
      </div>
      <div className="mt-1.5 text-2xl font-semibold text-white">{value}</div>
      {hint && <div className="mt-0.5 text-[11px] text-slate-500">{hint}</div>}
    </div>
  );
}

/* ─── Shared chrome ───────────────────────────────────────────────────────── */
function Empty({ children }) {
  return <p className="py-6 text-sm text-slate-500">{children}</p>;
}

/**
 * Chart or table, chosen by the reader.
 *
 * Not a nicety: the table is the WCAG-clean equivalent of every chart on the
 * page, so no value is reachable only by hovering a coloured rectangle.
 */
export function ChartCard({ title, subtitle, children, table, right }) {
  const [showTable, setShowTable] = useState(false);
  const id = useId();
  return (
    <section className="glass rounded-2xl p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="text-sm font-semibold text-white">{title}</h2>
          {subtitle && (
            <p className="mt-0.5 text-xs text-slate-500">{subtitle}</p>
          )}
        </div>
        <div className="flex items-center gap-2">
          {right}
          {table && (
            <button
              type="button"
              aria-expanded={showTable}
              aria-controls={id}
              onClick={() => setShowTable((v) => !v)}
              className="rounded-md border border-white/10 px-2.5 py-1 text-[11px] text-slate-400 transition-colors hover:bg-white/5 hover:text-slate-200"
            >
              {showTable ? "Chart" : "Table"}
            </button>
          )}
        </div>
      </div>
      <div id={id} className="mt-4">
        {showTable && table ? table : children}
      </div>
    </section>
  );
}

/**
 * A ranked horizontal bar: magnitude by identity.
 *
 * Values ride the tip of each bar. With at most a dozen rows that is the
 * readable pattern rather than a number on every point of a dense series —
 * and it means the chart publishes its values without a tooltip.
 */
export function BarRows({ rows, currency, max, colorFor }) {
  if (!rows.length) return <Empty>Nothing to show yet.</Empty>;
  const ceiling =
    max ?? rows.reduce((m, row) => Math.max(m, Number(row.value) || 0), 0);

  return (
    <ul className="space-y-2.5">
      {rows.map((row, i) => {
        const value = Number(row.value) || 0;
        const share = ceiling > 0 ? Math.max((value / ceiling) * 100, 0.6) : 0;
        return (
          <li key={row.key ?? row.label}>
            <div className="flex items-baseline justify-between gap-3 text-xs">
              <span className="min-w-0 truncate text-slate-300">{row.label}</span>
              <span className="shrink-0 tabular-nums text-slate-200">
                {formatMoney(row.value, row.currency ?? currency)}
              </span>
            </div>
            {/* The track is the surface showing through, not a filled bar:
                a second fill behind the data reads as data. */}
            <div
              className="mt-1 h-2.5 w-full overflow-hidden rounded-sm bg-white/[0.04]"
              role="img"
              aria-label={`${row.label}: ${formatMoney(
                row.value,
                row.currency ?? currency,
              )}${row.note ? `, ${row.note}` : ""}`}
            >
              <div
                className="h-full rounded-r-[4px]"
                style={{
                  width: `${share}%`,
                  backgroundColor: colorFor ? colorFor(row, i) : SERIES,
                }}
                title={`${row.label} · ${formatMoney(
                  row.value,
                  row.currency ?? currency,
                )}${row.note ? ` · ${row.note}` : ""}`}
              />
            </div>
            {row.note && (
              <div className="mt-1 text-[11px] text-slate-500">{row.note}</div>
            )}
          </li>
        );
      })}
    </ul>
  );
}

/**
 * Columns over time. One chart per currency rather than one chart with two
 * scales: the alignment of two y-axes is arbitrary, so a dual-axis chart
 * invents a correlation that is not in the data.
 *
 * Only the tallest column is labelled. The rest are carried by the axis and
 * the hover title, and by the table view.
 */
export function Columns({ rows, currency }) {
  if (!rows.length) return <Empty>Nothing to show yet.</Empty>;
  const ceiling = rows.reduce((m, row) => Math.max(m, Number(row.value) || 0), 0);
  const tallest = rows.reduce(
    (best, row, i) => ((Number(row.value) || 0) > (Number(rows[best].value) || 0) ? i : best),
    0,
  );

  return (
    <div>
      <div className="flex h-40 items-end gap-[2px]">
        {rows.map((row, i) => {
          const value = Number(row.value) || 0;
          const share = ceiling > 0 ? Math.max((value / ceiling) * 100, 1) : 0;
          return (
            <div
              key={row.key ?? row.label}
              className="group relative flex min-w-0 flex-1 flex-col items-center justify-end"
            >
              {i === tallest && value > 0 && (
                <span className="mb-1 whitespace-nowrap text-[10px] tabular-nums text-slate-400">
                  {compact(value)}
                </span>
              )}
              {/* Capped at 24px and centred, so a wide card gives the bars air
                  instead of fat blocks. */}
              <div
                className="w-full max-w-[24px] rounded-t-[4px] transition-opacity group-hover:opacity-80"
                style={{ height: `${share}%`, backgroundColor: SERIES }}
                role="img"
                aria-label={`${row.label}: ${formatMoney(row.value, currency)}`}
                title={`${row.label} · ${formatMoney(row.value, currency)}${
                  row.note ? ` · ${row.note}` : ""
                }`}
              />
            </div>
          );
        })}
      </div>
      {/* Hairline baseline, solid, one step off the surface. */}
      <div className="mt-1 h-px w-full bg-white/10" />
      <div className="mt-1.5 flex gap-[2px]">
        {rows.map((row, i) => (
          <div
            key={row.key ?? row.label}
            className="min-w-0 flex-1 text-center text-[10px] text-slate-500"
          >
            {/* Every other tick on a crowded axis, so labels never collide. */}
            {rows.length <= 8 || i % 2 === 0 ? row.shortLabel ?? row.label : ""}
          </div>
        ))}
      </div>
    </div>
  );
}

/** The table twin. Plain, aligned, and the thing a screen reader reads. */
export function DataTable({ columns, rows }) {
  if (!rows.length) return <Empty>Nothing to show yet.</Empty>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b border-white/[0.07] text-left text-xs text-slate-500">
            {columns.map((column) => (
              <th
                key={column.key}
                scope="col"
                className={cn(
                  "pb-2 pr-3 font-medium",
                  column.numeric && "text-right",
                )}
              >
                {column.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr
              key={row.key ?? i}
              className="border-b border-white/[0.04] last:border-0"
            >
              {columns.map((column) => (
                <td
                  key={column.key}
                  className={cn(
                    "py-2 pr-3",
                    column.numeric
                      ? "text-right tabular-nums text-slate-200"
                      : "text-slate-300",
                  )}
                >
                  {row[column.key] ?? "—"}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
