import { Link } from "react-router-dom";
import { ArrowRight, Check, Lock } from "lucide-react";
import { Button } from "@/components/ui/Button";

/**
 * What a payables page shows an organization whose plan does not include it.
 *
 * Deliberately not a blank page or a redirect. Somebody who arrives here is
 * interested, and the useful thing to show them is what the module actually
 * does — the server has already refused the data, so this is a sales surface,
 * not a security boundary.
 */

/** The capability name, matching plans.py. */
export const PAYABLES = "payables";

export function UpgradePanel({
  title,
  blurb,
  points = [],
  plan = "Pro",
  icon: Icon = Lock,
}) {
  return (
    <div className="glass mx-auto max-w-2xl rounded-2xl p-7 sm:p-9">
      <span className="grid h-12 w-12 place-items-center rounded-2xl bg-brand-500/10 text-brand-300 ring-1 ring-inset ring-brand-400/20">
        <Icon size={22} />
      </span>

      <h1 className="mt-5 text-xl font-semibold tracking-tight text-white sm:text-2xl">
        {title}
      </h1>
      <p className="mt-2 text-sm leading-relaxed text-slate-400">{blurb}</p>

      {points.length > 0 && (
        <ul className="mt-6 space-y-2.5">
          {points.map((point) => (
            <li key={point} className="flex items-start gap-2.5 text-sm text-slate-300">
              <Check size={15} className="mt-0.5 shrink-0 text-brand-400" />
              <span>{point}</span>
            </li>
          ))}
        </ul>
      )}

      <div className="mt-7 flex flex-wrap items-center gap-3">
        <Button to="/dashboard/billing" className="group">
          Upgrade to {plan}
          <ArrowRight
            size={16}
            className="transition-transform group-hover:translate-x-0.5"
          />
        </Button>
        <Link
          to="/pricing"
          className="text-sm text-slate-400 transition-colors hover:text-white"
        >
          Compare plans
        </Link>
      </div>

      <p className="mt-5 text-xs text-slate-500">
        Extraction, history and exports are unaffected by your plan's payables
        setting. This covers accounts payable only: suppliers, purchase orders,
        deliveries, invoice matching, approvals, payment tracking and bank
        reconciliation.
      </p>
    </div>
  );
}

/** The copy for each payables page, so three pages describe one paywall once. */
export const PAYABLES_COPY = {
  suppliers: {
    title: "Supplier records are a Pro feature",
    blurb:
      "Keep one record per business you buy from, with every invoice attached to it automatically.",
    points: [
      "Invoices attach themselves to the right supplier on upload",
      "Spend per supplier, totalled per currency",
      "Duplicate-supplier detection on tax ID and name",
      "Bank details held behind their own permission, and never changed by a scan",
    ],
  },
  purchaseOrders: {
    title: "Purchase orders are a Pro feature",
    blurb:
      "Record what you have agreed to buy, get it approved, and send the supplier a PDF.",
    points: [
      "Line items, taxes and delivery dates, with totals the server computes",
      "Draft → approval → sent, with approval as a separate permission",
      "You cannot approve an order you raised yourself",
      "A downloadable PDF that marks anything unapproved as not an authorization",
    ],
  },
  approvals: {
    title: "Approval workflows are a Pro feature",
    blurb:
      "Decide who signs off what, by amount, department, supplier or project — and have the system route it there.",
    points: [
      "Rules by amount, department, cost centre, project, category or supplier",
      "Multi-level chains, with approvers at a level asked in parallel",
      "Delegation for holidays, with both names kept on every decision",
      "Questions, reminders and a full history of who decided what, and when",
    ],
  },
  payables: {
    title: "Payment tracking is a Pro feature",
    blurb:
      "What you owe, what you have paid, and what is late — without a spreadsheet.",
    points: [
      "Unpaid, partly paid, paid, overdue and disputed, kept up to date",
      "Outstanding totalled per currency, never summed across them",
      "Payments voided rather than deleted, so corrections stay on the record",
      "InvoiceParsed records payments — it never makes them",
    ],
  },
  reconciliation: {
    title: "Bank reconciliation is a Pro feature",
    blurb:
      "Check that the money you think you paid actually left the account, once, for the right amount.",
    points: [
      "Import a CSV or Excel statement, or reuse one you already extracted",
      "Matched on reference, amount and date, with the rest suggested",
      "Importing the same statement twice is counted, not duplicated",
      "Bank charges set aside with a reason, so unmatched stays a short list",
    ],
  },
  accounting: {
    title: "Exporting to accounting software is a Pro feature",
    blurb:
      "Produce bills, payments and supplier files for QuickBooks, Xero, Zoho Books or your accountant — each one tracked, so nothing goes in twice.",
    points: [
      "Only invoices that are ready go in: approved, matched to their order, not disputed",
      "Every bill balances to the cent, with any gap shown as a labelled adjustment line",
      "An invoice can be in only one file at a time, enforced by the database",
      "Check a file against your accounting software's own report to catch rows an import dropped",
    ],
  },
  assistant: {
    title: "The financial assistant is a Pro feature",
    blurb:
      "Ask about what you owe, who you spend with and what is late, in plain English — answered from your own records.",
    points: [
      "Every figure is totalled by the database; the assistant cannot make one up",
      "It picks one of a fixed set of reports and shows you which, with the parameters it used",
      "It can never see or return supplier payment details",
      "Every question is recorded, with who asked it",
    ],
  },
  inbox: {
    title: "The invoice inbox is a Pro feature",
    blurb:
      "Give suppliers an address to email invoices to. Anything from a sender you have approved goes straight into extraction.",
    points: [
      "An unguessable per-organization address, replaceable if it leaks",
      "An allow-list by address or whole domain, so a leaked address costs a held message rather than an open upload endpoint",
      "Everything that arrives is recorded, including what was refused — for when a supplier says they sent it",
      "Each attachment becomes its own invoice, through the same pipeline as an upload",
    ],
  },
  anomalies: {
    title: "Anomaly checks are a Pro feature",
    blurb:
      "Eleven rules over your own data, each one a query you can read and argue with. No model guesses at your invoices.",
    points: [
      "Duplicates, repeated invoice numbers, and invoices that disagree with their order",
      "Payment details changed without anybody acknowledging it",
      "Amounts far outside a supplier's own history — only once there is history to compare against",
      "Overpayments, payments against rejected invoices, and withheld tax past its remittance date",
    ],
  },
  insights: {
    title: "Insights are a Pro feature",
    blurb:
      "Where the money went, and what is still owed — totalled by the database, not estimated.",
    points: [
      "Invoiced value by month, supplier, department, cost centre, category and project",
      "Ageing bands: not yet due, 1–30, 31–60, 61–90 and over 90 days late",
      "What falls due in the next 7 and 30 days, kept apart from what is already late",
      "VAT charged to you and tax you withheld, per currency and never summed across them",
    ],
  },
  tax: {
    title: "Tax and withholding are a Pro feature",
    blurb:
      "Check the VAT a supplier charged, deduct withholding tax at source, and keep track of what you still owe the revenue authority.",
    points: [
      "Withholding rules by rate, supplier type, category and minimum amount",
      "An invoice with 5% withheld settles at 95% paid, rather than chasing a balance nobody is owed",
      "Deducting settles the supplier; remitting is tracked as the separate obligation it is",
      "A deadline-aged list of tax withheld but not yet paid over",
    ],
  },
  matching: {
    title: "Invoice matching is a Pro feature",
    blurb:
      "Every arriving invoice checked against the order it bills — prices, quantities, taxes and totals.",
    points: [
      "Invoices linked to their purchase order automatically on upload",
      "Price, quantity and tax discrepancies reported with both figures named",
      "Over-invoicing caught across several invoices, not just one",
      "Tolerances you set, and an accepted discrepancy recorded against a name",
    ],
  },
};
