import { useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertCircle,
  Copy,
  Download,
  Eye,
  FileText,
  Inbox,
  Landmark,
  Loader2,
  Receipt,
  Sheet,
  Trash2,
} from "lucide-react";
import { Button } from "@/components/ui/Button";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { cn, formatDate, formatMoney } from "@/lib/utils";
import { api, downloadFile } from "@/lib/api";
import { ValidationBadge } from "@/components/dashboard/ValidationPanel";

const DOC_META = {
  receipt: { label: "Receipt", Icon: Receipt },
  statement: { label: "Statement", Icon: Landmark },
};

/** The list row carries a flat status + count; the badge wants the object. */
function validationOf(it) {
  if (!it.validationStatus) return null;
  return { status: it.validationStatus, issueCount: it.issueCount ?? 0 };
}

function exportName(it) {
  return it.invoiceNumber || it.vendorName || "invoice";
}

/* ─── Pieces, shared by both layouts ──────────────────────────────────────
   Extracted rather than duplicated. An eight-column table and a stacked card
   showing the same row is exactly where two renderings drift: the table grows
   a badge, the card does not, and nobody notices because nobody reviews both
   on the same screen. */

function DocIdentity({ item }) {
  const meta = DOC_META[item.docType];
  const Icon = meta?.Icon || FileText;
  return (
    <div className="flex items-center gap-3">
      <span className="grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-brand-500/12 text-brand-300">
        <Icon size={15} />
      </span>
      <div className="min-w-0">
        <div className="flex items-center gap-2">
          <span className="truncate font-medium text-white">
            {item.vendorName || "Unknown vendor"}
          </span>
          {meta && (
            <span className="shrink-0 rounded-full bg-white/[0.06] px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-slate-400">
              {meta.label}
            </span>
          )}
        </div>
        <div className="truncate text-xs text-slate-500">{item.fileName}</div>
      </div>
    </div>
  );
}

function StatusBadge({ item, showError = true }) {
  const completed = item.status === "completed";
  const processing = item.status === "processing";
  const failed = !completed && !processing;
  return (
    <>
      <span
        className={cn(
          "inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium",
          processing
            ? "bg-amber-500/15 text-amber-300"
            : failed
              ? "bg-red-500/15 text-red-300"
              : "bg-emerald-500/15 text-emerald-300",
        )}
      >
        {processing ? (
          <Loader2 size={12} className="animate-spin" />
        ) : failed ? (
          <AlertCircle size={12} />
        ) : null}
        {processing ? "Processing" : failed ? "Failed" : "Completed"}
      </span>
      {showError && failed && item.errorMessage && (
        <div
          className="mt-1 max-w-[220px] truncate text-xs text-red-300/80"
          title={item.errorMessage}
        >
          {item.errorMessage}
        </div>
      )}
    </>
  );
}

function Checks({ item }) {
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <ValidationBadge validation={validationOf(item)} />
      {item.duplicateCount > 0 && (
        <span
          className="inline-flex items-center gap-1 rounded-full border border-rose-500/30 bg-rose-500/10 px-2 py-0.5 text-xs font-medium text-rose-300"
          title="Possible duplicate of another document"
        >
          <Copy size={11} /> {item.duplicateCount}
        </span>
      )}
    </div>
  );
}

/**
 * `touch` gives every control a 40px box instead of 32px. Below that a thumb
 * misses, and the two controls here that matter on a phone are "open this"
 * and "delete this" — which must not be neighbours a thumb can confuse.
 */
function RowActions({ item, onDelete, touch = false }) {
  const completed = item.status === "completed";
  const box = cn(
    "grid place-items-center rounded-lg text-slate-400 transition-colors",
    touch ? "h-10 w-10" : "h-8 w-8",
  );
  return (
    <div className={cn("flex items-center gap-1", touch && "gap-2")}>
      {completed && (
        <>
          <Link
            to={`/dashboard/extractions/${item.id}`}
            className={cn(box, "hover:bg-white/[0.06] hover:text-white")}
            title="View"
            aria-label="View extraction"
          >
            <Eye size={touch ? 17 : 15} />
          </Link>
          <button
            type="button"
            onClick={() =>
              downloadFile(
                `/api/extractions/${item.id}/csv`,
                `${exportName(item)}.csv`,
              )
            }
            className={cn(box, "hover:bg-white/[0.06] hover:text-white")}
            title="Download CSV"
            aria-label="Download CSV"
          >
            <Download size={touch ? 17 : 15} />
          </button>
          <button
            type="button"
            onClick={() =>
              downloadFile(
                `/api/extractions/${item.id}/xlsx`,
                `${exportName(item)}.xlsx`,
              )
            }
            className={cn(box, "hover:bg-white/[0.06] hover:text-white")}
            title="Download Excel"
            aria-label="Download Excel"
          >
            <Sheet size={touch ? 17 : 15} />
          </button>
        </>
      )}
      <button
        type="button"
        onClick={() => onDelete(item)}
        className={cn(box, "hover:bg-red-500/15 hover:text-red-300")}
        title="Delete"
        aria-label="Delete extraction"
      >
        <Trash2 size={touch ? 17 : 15} />
      </button>
    </div>
  );
}

/**
 * Processing history rows.
 *
 * Controlled: filtering, searching and paging all happen on the server, so this
 * renders exactly what it is given. It used to filter a fixed array in the
 * browser, which only ever worked because the API returned at most 300 rows -
 * anything older was invisible and unsearchable.
 *
 * Two layouts, one set of pieces. Below `md` the eight-column table becomes a
 * list of cards: reviewing an extraction is one of the two things the product
 * brief asks to work on a phone, and a 680px-wide table in a horizontal
 * scroller is not that - the vendor is visible and the total, the status and
 * the actions are all off-screen, which is the wrong half.
 */
export function HistoryTable({ items, emptyState = "none", onChanged }) {
  const [toDelete, setToDelete] = useState(null); // item pending confirmation
  const [deleting, setDeleting] = useState(false);

  async function confirmDelete() {
    if (!toDelete) return;
    setDeleting(true);
    try {
      await api.delete(`/api/extractions/${toDelete.id}`);
      setToDelete(null);
      onChanged?.();
    } catch {
      /* ignore */
    }
    setDeleting(false);
  }

  // "none" means the organization has no documents at all; "filtered" means the
  // current filters matched nothing. Telling those apart stops a filtered view
  // from looking like an empty account.
  if (items.length === 0 && emptyState === "none") {
    return (
      <div className="glass flex flex-col items-center justify-center rounded-2xl px-6 py-20 text-center">
        <span className="grid h-14 w-14 place-items-center rounded-2xl bg-white/[0.04] text-slate-500">
          <Inbox size={26} />
        </span>
        <h3 className="mt-5 text-lg font-semibold text-white">No extractions yet</h3>
        <p className="mt-1.5 max-w-xs text-sm text-slate-400">
          Process your first invoice, receipt or statement and it&apos;ll show up here.
        </p>
        <Button to="/dashboard" className="mt-6">
          Extract a document
        </Button>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {/* Phones and small tablets: one card per document, with the total and
          the status where a thumb can reach them. */}
      <div className="space-y-3 md:hidden">
        {items.map((item) => (
          <div key={item.id} className="glass rounded-2xl p-4">
            <DocIdentity item={item} />
            <div className="mt-3 flex items-end justify-between gap-3">
              <div className="min-w-0">
                <div className="text-lg font-semibold tabular-nums text-white">
                  {formatMoney(item.total, item.currency)}
                </div>
                <div className="mt-0.5 truncate text-xs text-slate-500">
                  {item.invoiceNumber ? `${item.invoiceNumber} · ` : ""}
                  {formatDate(item.invoiceDate || item.createdAt)}
                </div>
              </div>
              <StatusBadge item={item} showError={false} />
            </div>
            {item.status !== "completed" &&
              item.status !== "processing" &&
              item.errorMessage && (
                <p className="mt-2 text-xs leading-relaxed text-red-300/80">
                  {item.errorMessage}
                </p>
              )}
            <div className="mt-3 flex flex-wrap items-center justify-between gap-3 border-t border-white/[0.06] pt-3">
              <Checks item={item} />
              <RowActions item={item} onDelete={setToDelete} touch />
            </div>
          </div>
        ))}
        {items.length === 0 && (
          <p className="glass rounded-2xl px-5 py-10 text-center text-sm text-slate-500">
            Nothing matches these filters.
          </p>
        )}
      </div>

      {/* Desks: the full table, which fits without scrolling from md up. */}
      <div className="glass hidden overflow-hidden rounded-2xl md:block">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[680px] text-sm">
            <thead>
              <tr className="border-b border-white/[0.06] text-left text-xs uppercase tracking-wider text-slate-500">
                <th className="px-5 py-3.5 font-medium">Vendor / File</th>
                <th className="px-4 py-3.5 font-medium">Invoice #</th>
                <th className="px-4 py-3.5 font-medium">Date</th>
                <th className="px-4 py-3.5 text-right font-medium">Total</th>
                <th className="px-4 py-3.5 font-medium">Status</th>
                <th className="px-4 py-3.5 font-medium">Checks</th>
                <th className="px-4 py-3.5 font-medium">Uploaded by</th>
                <th className="px-4 py-3.5 text-right font-medium">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/[0.05]">
              {items.map((it) => (
                <tr key={it.id} className="group transition-colors hover:bg-white/[0.02]">
                  <td className="px-5 py-3.5">
                    <DocIdentity item={it} />
                  </td>
                  <td className="px-4 py-3.5 text-slate-300">
                    {it.invoiceNumber || "—"}
                  </td>
                  <td className="px-4 py-3.5 text-slate-400">
                    {formatDate(it.invoiceDate || it.createdAt)}
                  </td>
                  <td className="px-4 py-3.5 text-right font-medium tabular-nums text-white">
                    {formatMoney(it.total, it.currency)}
                  </td>
                  <td className="px-4 py-3.5">
                    <StatusBadge item={it} />
                  </td>
                  <td className="px-4 py-3.5">
                    <Checks item={it} />
                  </td>
                  <td className="px-4 py-3.5 text-xs text-slate-400">
                    <div className="truncate">{it.uploadedBy || "—"}</div>
                    {it.processingMs ? (
                      <div className="text-slate-600">
                        {(it.processingMs / 1000).toFixed(1)}s
                      </div>
                    ) : null}
                  </td>
                  <td className="px-4 py-3.5">
                    <div className="flex items-center justify-end">
                      <RowActions item={it} onDelete={setToDelete} />
                    </div>
                  </td>
                </tr>
              ))}
              {items.length === 0 && (
                <tr>
                  <td colSpan={8} className="px-5 py-10 text-center text-sm text-slate-500">
                    Nothing matches these filters.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      <ConfirmDialog
        open={!!toDelete}
        title="Delete this extraction?"
        description={
          toDelete
            ? `“${toDelete.vendorName || toDelete.fileName || "This document"}” and its uploaded files will be permanently removed. This can't be undone.`
            : ""
        }
        confirmLabel="Delete"
        loading={deleting}
        onConfirm={confirmDelete}
        onClose={() => !deleting && setToDelete(null)}
      />
    </div>
  );
}
