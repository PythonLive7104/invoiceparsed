import { useState } from "react";
import {
  Building2,
  Hash,
  Calendar,
  CalendarClock,
  Coins,
  FileText,
  Copy,
  Check,
  Download,
  Code2,
  Pencil,
  PlusCircle,
  Trash2,
  Save,
  X,
  Loader2,
  Image as ImageIcon,
  AlertCircle,
  Mail,
  Phone,
  Landmark,
} from "lucide-react";
import { Button } from "@/components/ui/Button";
import { cn, formatMoney, numericInput } from "@/lib/utils.js";
import { api, apiError, downloadFile } from "@/lib/api";
import { DocumentViewer } from "@/components/dashboard/DocumentViewer";
import { LockedActions } from "@/components/dashboard/LockedActions";
import { ValidationPanel } from "@/components/dashboard/ValidationPanel";
import { DuplicateWarning } from "@/components/dashboard/DuplicateWarning";
import { CorrectionTrail } from "@/components/dashboard/CorrectionTrail";
import { PoMatchPanel } from "@/components/dashboard/PoMatchPanel";
import { InvoiceApproval } from "@/components/dashboard/InvoiceApproval";
import { InvoiceTax } from "@/components/dashboard/InvoiceTax";
import { InvoiceFlags } from "@/components/dashboard/InvoiceFlags";
import { InvoiceCategory } from "@/components/dashboard/InvoiceCategory";

/** True when at least one of `keys` has a value on `obj`. */
function hasAny(obj, keys) {
  return !!obj && keys.some((k) => present(obj[k]));
}

/**
 * True when a value is worth showing as a row.
 *
 * Deliberately not `!!value`: money arrives as an exact decimal STRING, so a
 * real zero is "0.00" (truthy) while a numeric 0 is falsy. Using truthiness
 * would hide a genuine zero discount. Only null/undefined/"" count as absent.
 */
function present(value) {
  return value !== null && value !== undefined && value !== "";
}

const BANK_LABELS = {
  bank_name: "Bank",
  account_name: "Account name",
  account_number: "Account number",
  iban: "IBAN",
  swift: "SWIFT/BIC",
  sort_code: "Sort code",
};

/** Section heading + responsive grid, shared by the detail blocks below. */
function Section({ title, children }) {
  return (
    <div className="mt-4">
      <h4 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
        {title}
      </h4>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">{children}</div>
    </div>
  );
}

const setVendor = (setInvoice, key, v) =>
  setInvoice((inv) => ({ ...inv, vendor: { ...inv.vendor, [key]: v } }));

const setCustomer = (setInvoice, key, v) =>
  setInvoice((inv) => ({ ...inv, customer: { ...inv.customer, [key]: v } }));

export function InvoiceCard({ invoice: initial, extractionId, fileName, validation: initialValidation, duplicates: initialDuplicates, corrections: initialCorrections, poMatch: initialPoMatch = null, initialShowDoc = false, splitView = false, onUpdated, locked = false, onLockedAction }) {
  const [invoice, setInvoice] = useState(initial);
  const [saved, setSaved] = useState(initial); // last persisted version (for cancel)
  const [editing, setEditing] = useState(false);
  const [showJson, setShowJson] = useState(false);
  const [showDoc, setShowDoc] = useState(initialShowDoc);
  const [copied, setCopied] = useState(false);
  const [savingState, setSavingState] = useState("idle"); // idle|saving|saved|error
  const [saveErr, setSaveErr] = useState(null);

  async function saveEdits() {
    if (!extractionId) {
      setSaved(invoice);
      setEditing(false);
      return;
    }
    setSavingState("saving");
    setSaveErr(null);
    try {
      const { data } = await api.patch(`/api/extractions/${extractionId}`, { invoice });
      setInvoice(data.invoice);
      setSaved(data.invoice);
      setValidation(data.validation ?? null);
      setDupes(data.duplicates ?? []);
      setCorrections(data.corrections ?? []);
      setPoMatch(data.poMatch ?? null);
      setEditing(false);
      setSavingState("saved");
      setTimeout(() => setSavingState("idle"), 2000);
      onUpdated?.(data);
    } catch (err) {
      setSaveErr(apiError(err, "Couldn't save changes."));
      setSavingState("error");
    }
  }

  function cancelEdits() {
    setInvoice(saved);
    setEditing(false);
    setSaveErr(null);
    setSavingState("idle");
  }

  // The server recomputes validation on every read, so a save returns a fresh
  // verdict. Holding it in state means correcting a total clears the warning
  // immediately instead of leaving a stale one on screen.
  const [validation, setValidation] = useState(initialValidation ?? null);
  const [dupes, setDupes] = useState(initialDuplicates ?? []);
  const [corrections, setCorrections] = useState(initialCorrections ?? []);
  // Only ever used as a yes/no: does this organization use purchase orders?
  // The panel below loads its own state, because it is the one thing on this
  // card that changes without the document changing.
  const [poMatch, setPoMatch] = useState(initialPoMatch);
  const currency = invoice.currency || "USD";
  // Only the bank fields actually present, in a stable display order.
  const bankRows = Object.entries(BANK_LABELS)
    .map(([key, label]) => [label, invoice.vendor?.bank_details?.[key]])
    .filter(([, value]) => present(value));
  const conf = invoice.confidence || {};
  const scores = Object.values(conf).filter((v) => typeof v === "number");
  const overall = scores.length ? scores.reduce((a, b) => a + b, 0) / scores.length : null;

  function copyJson() {
    navigator.clipboard.writeText(JSON.stringify(invoice, null, 2));
    setCopied(true);
    setTimeout(() => setCopied(false), 1600);
  }

  function downloadJson() {
    const blob = new Blob([JSON.stringify(invoice, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${invoice.invoice_number || "invoice"}.json`;
    a.click();
    URL.revokeObjectURL(url);
  }

  function downloadCsv() {
    if (!extractionId) return;
    const name = `${invoice.invoice_number || invoice.vendor?.name || "invoice"}.csv`;
    downloadFile(`/api/extractions/${extractionId}/csv`, name);
  }

  function downloadXlsx() {
    if (!extractionId) return;
    const name = `${invoice.invoice_number || invoice.vendor?.name || "invoice"}.xlsx`;
    downloadFile(`/api/extractions/${extractionId}/xlsx`, name);
  }

  function updateLine(idx, patch) {
    setInvoice((inv) => ({
      ...inv,
      line_items: inv.line_items.map((li, i) => (i === idx ? { ...li, ...patch } : li)),
    }));
  }

  return (
    <div className="glass overflow-hidden rounded-2xl">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-white/[0.06] px-5 py-4 sm:px-6">
        <div className="flex min-w-0 items-center gap-2.5">
          <span className="grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-brand-500/15 text-brand-300 ring-1 ring-inset ring-brand-400/20">
            <FileText size={17} />
          </span>
          <div className="min-w-0">
            <div className="truncate text-sm font-semibold text-white">
              {invoice.vendor?.name || "Extracted invoice"}
            </div>
            {fileName && <div className="truncate text-xs text-slate-500">{fileName}</div>}
          </div>
          {overall != null && <ConfidenceBadge score={overall} />}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {locked ? (
            <LockedActions onClick={onLockedAction} />
          ) : editing ? (
            <>
              <Button size="sm" onClick={saveEdits} disabled={savingState === "saving"}>
                {savingState === "saving" ? <Loader2 size={14} className="animate-spin" /> : <Save size={14} />}
                Save changes
              </Button>
              <button
                onClick={cancelEdits}
                className="inline-flex h-9 items-center gap-1.5 rounded-lg px-3 text-xs font-medium text-slate-300 transition-colors hover:bg-white/[0.06]"
              >
                <X size={14} /> Cancel
              </button>
            </>
          ) : (
            <>
              <button
                onClick={() => setEditing(true)}
                className="inline-flex h-9 items-center gap-1.5 rounded-lg px-3 text-xs font-medium text-slate-300 transition-colors hover:bg-white/[0.06]"
              >
                <Pencil size={14} /> Edit
              </button>
              {extractionId && !splitView && (
                <button
                  onClick={() => setShowDoc((s) => !s)}
                  className={cn(
                    "inline-flex h-9 items-center gap-1.5 rounded-lg px-3 text-xs font-medium transition-colors",
                    showDoc
                      ? "bg-brand-500/20 text-brand-100 ring-1 ring-inset ring-brand-400/30"
                      : "text-slate-300 hover:bg-white/[0.06]",
                  )}
                >
                  <ImageIcon size={14} /> Original
                </button>
              )}
              <button
                onClick={() => setShowJson((s) => !s)}
                className="inline-flex h-9 items-center gap-1.5 rounded-lg px-3 text-xs font-medium text-slate-300 transition-colors hover:bg-white/[0.06]"
              >
                <Code2 size={14} /> {showJson ? "Fields" : "JSON"}
              </button>
              <button
                onClick={copyJson}
                className="inline-flex h-9 items-center gap-1.5 rounded-lg px-3 text-xs font-medium text-slate-300 transition-colors hover:bg-white/[0.06]"
              >
                {copied ? <Check size={14} className="text-emerald-400" /> : <Copy size={14} />}
                {copied ? "Copied" : "Copy"}
              </button>
              <Button size="sm" variant="secondary" onClick={downloadJson}>
                <Download size={14} /> JSON
              </Button>
              {extractionId && (
                <Button size="sm" variant="secondary" onClick={downloadCsv}>
                  <Download size={14} /> CSV
                </Button>
              )}
              {extractionId && (
                <Button size="sm" onClick={downloadXlsx}>
                  <Download size={14} /> Excel
                </Button>
              )}
            </>
          )}
        </div>
      </div>

      {savingState === "saved" && (
        <div className="flex items-center gap-2 border-b border-white/[0.06] bg-emerald-500/[0.07] px-5 py-2.5 text-xs text-emerald-300 sm:px-6">
          <Check size={14} /> Changes saved.
        </div>
      )}
      {saveErr && (
        <div className="flex items-center gap-2 border-b border-white/[0.06] bg-red-500/[0.08] px-5 py-2.5 text-xs text-red-300 sm:px-6">
          <AlertCircle size={14} /> {saveErr}
        </div>
      )}

      {showDoc && extractionId && !splitView && (
        <div className="border-b border-white/[0.06] p-4 sm:p-5">
          <DocumentViewer extractionId={extractionId} />
        </div>
      )}

      {showJson ? (
        <pre className="max-h-[520px] overflow-auto bg-ink-950/60 p-5 font-mono text-[12.5px] leading-relaxed text-slate-300">
          {JSON.stringify(invoice, null, 2)}
        </pre>
      ) : (
        <div className="p-5 sm:p-6">
          {/* Above the fields on purpose: the verdict is what tells you whether
              to trust what follows. */}
          {dupes.length > 0 && extractionId && (
            <div className="mb-4">
              <DuplicateWarning
                extractionId={extractionId}
                duplicates={dupes}
                onResolved={setDupes}
              />
            </div>
          )}
          {validation && (
            <div className="mb-5">
              <ValidationPanel validation={validation} />
            </div>
          )}
          {/* Below validation, above the fields. Validation answers "can this
              document be trusted"; this answers "may it be paid" — and the
              second question is only worth asking once the first is settled.
              Rendered only where the organization actually uses purchase
              orders, which the server decides by sending poMatch at all. */}
          {poMatch !== null && extractionId && (
            <div className="mb-5">
              <PoMatchPanel extractionId={extractionId} />
            </div>
          )}
          {/* After matching, because approval depends on it: an invoice that
              disagrees with its order cannot be sent for approval, and the
              reason is on the panel above. The component renders nothing
              where no rule covers the invoice. */}
          {extractionId && (
            <div className="mb-5">
              <InvoiceApproval extractionId={extractionId} />
            </div>
          )}
          {/* Last of the three, because it answers the narrowest question:
              given that this may be paid, how much actually goes to the
              supplier. Renders nothing unless withholding applies or the VAT
              disagrees with what the organization expects. */}
          {extractionId && (
            <div className="mb-5">
              <InvoiceTax extractionId={extractionId} />
            </div>
          )}
          {/* What the anomaly checks noticed about this invoice, and what kind
              of spend it is. Both render nothing where there is nothing to say
              or the plan does not include them. */}
          {extractionId && (
            <div className="mb-5 space-y-3">
              <InvoiceFlags extractionId={extractionId} />
              <InvoiceCategory extractionId={extractionId} />
            </div>
          )}
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <MetaField icon={<Building2 size={15} />} label="Vendor" value={invoice.vendor?.name}
              editing={editing} confidence={conf.vendor}
              onChange={(v) => setInvoice((inv) => ({ ...inv, vendor: { ...inv.vendor, name: v } }))} />
            <MetaField icon={<Hash size={15} />} label="Invoice #" value={invoice.invoice_number}
              editing={editing} confidence={conf.invoice_number}
              onChange={(v) => setInvoice((inv) => ({ ...inv, invoice_number: v }))} />
            <MetaField icon={<Coins size={15} />} label="Currency" value={invoice.currency}
              editing={editing} confidence={conf.currency}
              onChange={(v) => setInvoice((inv) => ({ ...inv, currency: v }))} />
            <MetaField icon={<Calendar size={15} />} label="Invoice date" value={invoice.invoice_date}
              editing={editing} confidence={conf.invoice_date}
              onChange={(v) => setInvoice((inv) => ({ ...inv, invoice_date: v }))} />
            <MetaField icon={<CalendarClock size={15} />} label="Due date" value={invoice.due_date}
              editing={editing} confidence={conf.due_date}
              onChange={(v) => setInvoice((inv) => ({ ...inv, due_date: v }))} />
            <MetaField icon={<FileText size={15} />} label="Payment terms" value={invoice.payment_terms}
              editing={editing} confidence={conf.payment_terms}
              onChange={(v) => setInvoice((inv) => ({ ...inv, payment_terms: v }))} />
            {/* A PO reference is how this invoice will later be matched to a
                purchase order, so it is shown even when absent while editing. */}
            {(invoice.purchase_order_reference || editing) && (
              <MetaField icon={<Hash size={15} />} label="PO reference"
                value={invoice.purchase_order_reference}
                editing={editing} confidence={conf.purchase_order_reference}
                onChange={(v) => setInvoice((inv) => ({ ...inv, purchase_order_reference: v }))} />
            )}
          </div>

          {(hasAny(invoice.vendor, ["address", "email", "phone", "tax_id", "registration_number"]) || editing) && (
            <Section title="Vendor">
              <MetaField icon={<Building2 size={15} />} label="Address" value={invoice.vendor?.address}
                editing={editing} confidence={conf.vendor}
                onChange={(v) => setVendor(setInvoice, "address", v)} />
              <MetaField icon={<Mail size={15} />} label="Email" value={invoice.vendor?.email}
                editing={editing} confidence={conf.vendor}
                onChange={(v) => setVendor(setInvoice, "email", v)} />
              <MetaField icon={<Phone size={15} />} label="Phone" value={invoice.vendor?.phone}
                editing={editing} confidence={conf.vendor}
                onChange={(v) => setVendor(setInvoice, "phone", v)} />
              <MetaField icon={<Landmark size={15} />} label="Tax ID" value={invoice.vendor?.tax_id}
                editing={editing} confidence={conf.vendor}
                onChange={(v) => setVendor(setInvoice, "tax_id", v)} />
              <MetaField icon={<Landmark size={15} />} label="Reg. number"
                value={invoice.vendor?.registration_number}
                editing={editing} confidence={conf.vendor}
                onChange={(v) => setVendor(setInvoice, "registration_number", v)} />
            </Section>
          )}

          {/* Who was billed. Distinguishes an invoice you RECEIVED from one you
              issued, which decides whether it is a payable at all. */}
          {(hasAny(invoice.customer, ["name", "address", "email", "phone", "tax_id"]) || editing) && (
            <Section title="Billed to">
              <MetaField icon={<Building2 size={15} />} label="Customer" value={invoice.customer?.name}
                editing={editing} confidence={conf.customer}
                onChange={(v) => setCustomer(setInvoice, "name", v)} />
              <MetaField icon={<Building2 size={15} />} label="Address" value={invoice.customer?.address}
                editing={editing} confidence={conf.customer}
                onChange={(v) => setCustomer(setInvoice, "address", v)} />
              <MetaField icon={<Mail size={15} />} label="Email" value={invoice.customer?.email}
                editing={editing} confidence={conf.customer}
                onChange={(v) => setCustomer(setInvoice, "email", v)} />
              <MetaField icon={<Landmark size={15} />} label="Tax ID" value={invoice.customer?.tax_id}
                editing={editing} confidence={conf.customer}
                onChange={(v) => setCustomer(setInvoice, "tax_id", v)} />
            </Section>
          )}

          {/* Read-only: payment instructions are exactly what invoice-redirection
              fraud alters, so they are displayed for verification but never
              edited here. */}
          {bankRows.length > 0 && (
            <Section title="Payment details">
              {bankRows.map(([label, value]) => (
                <MetaField key={label} icon={<Landmark size={15} />} label={label}
                  value={value} editing={false} confidence={conf.vendor} />
              ))}
            </Section>
          )}

          <div className="mt-6">
            <div className="mb-2 flex items-center justify-between">
              <h4 className="flex items-center gap-2 text-sm font-semibold text-white">
                Line items <ConfidenceDot score={conf.line_items} />
              </h4>
              {editing && (
                <button
                  onClick={() =>
                    setInvoice((inv) => ({
                      ...inv,
                      line_items: [
                        ...inv.line_items,
                        { description: "", quantity: null, unit_price: null, amount: null },
                      ],
                    }))
                  }
                  className="inline-flex items-center gap-1.5 text-xs font-medium text-brand-300 hover:text-brand-200"
                >
                  <PlusCircle size={14} /> Add row
                </button>
              )}
            </div>

            <div className="overflow-hidden rounded-xl border border-white/[0.07]">
              <table className="w-full text-sm">
                <thead>
                  <tr className="bg-white/[0.03] text-left text-xs uppercase tracking-wider text-slate-500">
                    <th className="px-4 py-2.5 font-medium">Description</th>
                    <th className="px-3 py-2.5 text-right font-medium">Qty</th>
                    <th className="px-3 py-2.5 text-right font-medium">Unit price</th>
                    <th className="px-4 py-2.5 text-right font-medium">Amount</th>
                    {editing && <th className="w-10" />}
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/[0.05]">
                  {invoice.line_items.length === 0 && (
                    <tr>
                      <td colSpan={editing ? 5 : 4} className="px-4 py-6 text-center text-sm text-slate-500">
                        No line items detected.
                      </td>
                    </tr>
                  )}
                  {invoice.line_items.map((li, idx) => (
                    <tr key={idx} className="text-slate-200">
                      <td className="px-4 py-2.5">
                        <CellInput editing={editing} value={li.description ?? ""}
                          onChange={(v) => updateLine(idx, { description: v })}
                          display={li.description || "—"} />
                      </td>
                      <td className="px-3 py-2.5 text-right tabular-nums">
                        <CellInput editing={editing} numeric align="right" value={li.quantity ?? ""}
                          onChange={(v) => updateLine(idx, { quantity: numericInput(v) })}
                          display={li.quantity ?? "—"} />
                      </td>
                      <td className="px-3 py-2.5 text-right tabular-nums">
                        <CellInput editing={editing} numeric align="right" value={li.unit_price ?? ""}
                          onChange={(v) => updateLine(idx, { unit_price: numericInput(v) })}
                          display={formatMoney(li.unit_price, currency)} />
                      </td>
                      <td className="px-4 py-2.5 text-right font-medium tabular-nums">
                        <CellInput editing={editing} numeric align="right" value={li.amount ?? ""}
                          onChange={(v) => updateLine(idx, { amount: numericInput(v) })}
                          display={formatMoney(li.amount, currency)} />
                      </td>
                      {editing && (
                        <td className="px-2 text-center">
                          <button
                            onClick={() =>
                              setInvoice((inv) => ({
                                ...inv,
                                line_items: inv.line_items.filter((_, i) => i !== idx),
                              }))
                            }
                            className="text-slate-500 transition-colors hover:text-red-400"
                          >
                            <Trash2 size={14} />
                          </button>
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div className="mt-5 flex justify-end">
            <div className="w-full max-w-xs space-y-1.5">
              <TotalRow label="Subtotal" value={formatMoney(invoice.subtotal, currency)} confidence={conf.subtotal} />
              {present(invoice.discount) && (
                <TotalRow label="Discount" value={formatMoney(invoice.discount, currency)} confidence={conf.discount} />
              )}
              <TotalRow
                label={present(invoice.tax_percentage) ? `Tax (${invoice.tax_percentage}%)` : "Tax"}
                value={formatMoney(invoice.tax, currency)} confidence={conf.tax} />
              {present(invoice.shipping) && (
                <TotalRow label="Shipping" value={formatMoney(invoice.shipping, currency)} confidence={conf.shipping} />
              )}
              {present(invoice.other_charges) && (
                <TotalRow label="Other charges" value={formatMoney(invoice.other_charges, currency)} confidence={conf.other_charges} />
              )}
              <div className="flex items-center justify-between border-t border-white/10 pt-2.5">
                <span className="flex items-center gap-2 text-sm font-semibold text-white">
                  Total <ConfidenceDot score={conf.total} />
                </span>
                <span className="text-lg font-semibold text-white tabular-nums">
                  {formatMoney(invoice.total, currency)}
                </span>
              </div>
              {present(invoice.amount_paid) && (
                <TotalRow label="Amount paid" value={formatMoney(invoice.amount_paid, currency)} confidence={conf.amount_paid} />
              )}
              {present(invoice.balance_due) && (
                <div className="flex items-center justify-between border-t border-white/10 pt-2.5">
                  <span className="flex items-center gap-2 text-sm font-semibold text-amber-300">
                    Balance due <ConfidenceDot score={conf.balance_due} />
                  </span>
                  <span className="text-base font-semibold text-amber-300 tabular-nums">
                    {formatMoney(invoice.balance_due, currency)}
                  </span>
                </div>
              )}
            </div>
          </div>

          <CorrectionTrail corrections={corrections} />
        </div>
      )}
    </div>
  );
}

function MetaField({ icon, label, value, editing, onChange, confidence }) {
  return (
    <div className="rounded-xl border border-white/[0.06] bg-white/[0.02] px-3.5 py-3">
      <div className="flex items-center justify-between gap-1.5 text-xs font-medium uppercase tracking-wider text-slate-500">
        <span className="flex items-center gap-1.5">
          <span className="text-slate-500">{icon}</span>
          {label}
        </span>
        <ConfidenceDot score={confidence} />
      </div>
      {editing ? (
        <input
          value={value ?? ""}
          onChange={(e) => onChange(e.target.value)}
          className="mt-1.5 h-8 w-full rounded-md border border-white/10 bg-ink-950/60 px-2 text-sm text-white outline-none focus:border-brand-400/60"
        />
      ) : (
        <div className="mt-1 truncate text-sm font-medium text-white">{value || "—"}</div>
      )}
    </div>
  );
}

function CellInput({ editing, value, onChange, display, numeric, align }) {
  if (!editing) return display;
  return (
    <input
      value={value}
      inputMode={numeric ? "decimal" : "text"}
      onChange={(e) => onChange(e.target.value)}
      className={cn(
        "h-8 w-full rounded-md border border-white/10 bg-ink-950/60 px-2 text-sm text-white outline-none focus:border-brand-400/60",
        align === "right" && "text-right",
      )}
    />
  );
}

function TotalRow({ label, value, confidence }) {
  return (
    <div className="flex items-center justify-between text-sm">
      <span className="flex items-center gap-2 text-slate-400">
        {label} <ConfidenceDot score={confidence} />
      </span>
      <span className="text-slate-200 tabular-nums">{value}</span>
    </div>
  );
}

function confColor(score) {
  if (typeof score !== "number") return null;
  if (score >= 0.9) return { dot: "bg-emerald-400", text: "text-emerald-400" };
  if (score >= 0.7) return { dot: "bg-amber-400", text: "text-amber-400" };
  return { dot: "bg-red-400", text: "text-red-400" };
}

function ConfidenceDot({ score }) {
  const c = confColor(score);
  if (!c) return null;
  const pct = Math.round(score * 100);
  return (
    <span title={`Extraction confidence: ${pct}%`} className="inline-flex items-center gap-1">
      <span className={cn("h-1.5 w-1.5 rounded-full", c.dot)} />
      <span className={cn("text-[10px] font-semibold tabular-nums", c.text)}>{pct}%</span>
    </span>
  );
}

function ConfidenceBadge({ score }) {
  const c = confColor(score);
  if (!c) return null;
  return (
    <span
      title="Average field confidence"
      className="inline-flex shrink-0 items-center gap-1.5 rounded-full bg-white/[0.05] px-2.5 py-1 text-[11px] font-medium text-slate-300"
    >
      <span className={cn("h-1.5 w-1.5 rounded-full", c.dot)} />
      {Math.round(score * 100)}% confident
    </span>
  );
}
