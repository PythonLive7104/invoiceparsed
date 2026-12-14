// Homepage marketing content — single source of truth shared by the React
// landing page (Hero/Landing) and the build-time prerenderer, so the live app
// and the crawler-visible static HTML never drift. Pure JS (no JSX/aliases) so
// scripts/prerender.mjs can import it at build time. Icons are referenced by
// lucide-react export name and mapped to components in the React components.
//
// Positioning note (read before editing the headline): InvoiceParsed is an
// accounts-payable platform whose front door is extraction. Both halves have
// to be legible here. Lead only with extraction and every visitor concludes
// the product stops at a CSV download — which is what happened, and what this
// copy exists to fix. Lead only with "AP automation" and we lose the search
// traffic and the try-it-in-ten-seconds hook that brings people in at all.
// So: the headline carries the business promise, the subhead names extraction
// as the way in, and ANSWER spells out the whole cycle for answer engines.

export const HERO = {
  eyebrow: "AI invoice extraction — no templates, no setup",
  // Title is split so the React Hero can style the highlight, while the
  // prerenderer can emit a plain <h1> with the same words.
  title: {
    lead: "Turn any invoice into ",
    highlight: "clean, structured data",
    tail: " in seconds.",
  },
  subhead:
    "Drop in a PDF or a photo and AI pulls out the vendor, dates, line items, tax and totals, with a confidence score on every field. Export to Excel, CSV or JSON. When you are ready, the same record carries on into matching, approval and payment.",
  primaryCta: { label: "Extract your first invoice", to: "/signup" },
  secondaryCta: { label: "See what comes next", href: "#payables" },
  trust: ["< 5 sec average", "Confidence score on every field", "No credit card · 5 free invoices"],
};

// Answer-first paragraph for AEO (answer engines / featured snippets). Kept
// visually subtle on the page but crawler-visible, and baked into the static HTML.
export const ANSWER =
  "InvoiceParsed is an AI-powered accounts payable platform. It starts by extracting data from invoices, receipts and bank statements — turning a PDF or image into structured data (vendor, line items, tax and totals) in seconds, exportable to Excel, a QuickBooks-compatible CSV, or JSON, with a confidence score on every field and no templates to build. Every plan also validates the arithmetic and dates, flags duplicate invoices, shows each document beside its extracted fields for review with an audit trail of corrections, and works from a phone camera. From the Pro plan it runs the rest of the payables cycle on top of that: supplier records, purchase orders with approval, goods receipts, three-way matching that checks each invoice against what was ordered and what actually arrived, approval workflows that route an invoice to the right person by amount, department or supplier, payment tracking with an ageing payables ledger, bank-statement reconciliation, configurable tax rules covering VAT checks and withholding tax deducted at source, and a reporting suite whose every figure is totalled in SQL rather than estimated — spend by month, supplier and department, ageing bands, and what falls due next. It flags price rises, over-invoicing, short deliveries and anything billed against an order nobody approved — before the money leaves. Documents arrive by upload, by phone camera, or by email to a per-organization address with an approved-sender list. Approved, matched invoices can be exported as tracked CSV files for your accountant or your accounting software's import, with each invoice kept to one file at a time. You can ask questions about what you owe and who you spend with in plain English: an assistant picks one of a fixed set of reports and words the result, every figure is totalled from your own records, and it cannot invent a number. It never moves money by itself.";

export const STATS = [
  ["5 sec", "Avg. extraction"],
  ["0", "Templates to build"],
  ["3-way", "Order ↔ delivery ↔ invoice"],
  ["8 roles", "Separation of duties"],
];

export const FEATURES = [
  { icon: "ScanLine", title: "Every field, scored", desc: "Vendor, invoice number, dates, line items, subtotal, tax and total — each with a confidence score, so you review only what the AI was unsure about." },
  { icon: "Layers", title: "PDF & image, any layout", desc: "Upload PDFs or photos. Handles messy scans, multi-page invoices and unusual layouts." },
  { icon: "FileJson", title: "Excel, CSV & JSON export", desc: "One click to an Excel (.xlsx) workbook, a QuickBooks-compatible CSV, or a strict JSON payload — straight into your accounting software." },
  { icon: "Clock", title: "Seconds, not hours", desc: "What took a bookkeeper 6 hours a week now happens the moment you drop a file." },
  { icon: "GitCompareArrows", title: "Three-way matching", desc: "Pro: every invoice checked against the order it bills and the delivery that arrived. Price rises, over-invoicing, short deliveries and lines nobody ordered are flagged before payment." },
  { icon: "ShieldCheck", title: "Private by design", desc: "Your documents are processed for extraction only — no training, no resale of your data." },
];

// The controls between "we read it" and "we matched it". Its own section
// because they are a different promise from both neighbours: FEATURES is
// extraction, PAYABLES_SECTION is the purchasing cycle, and this is "can you
// trust what came out, and who changed it". Each card says which plan it is on,
// because most of it is on every plan and the page must not imply otherwise -
// nor promise Free users something that needs Pro.
export const CONTROL_SECTION = {
  eyebrow: "Step two · check and review",
  title: "Trust the data before it moves on",
  blurb:
    "Reading an invoice is only useful if you can tell when it was read wrongly. Every document is checked, compared with what you already hold, and reviewed against the original, with a record of every change.",
  features: [
    {
      icon: "ListChecks",
      plan: "All plans",
      title: "Validation you can configure",
      desc: "Line items must add up to the subtotal, the subtotal plus tax to the total, and dates must make sense (missing, malformed, due before issued, suspiciously old). Choose which fields your organization requires and how confident the AI must be before a value passes. Validation reports a problem and never silently changes a figure.",
    },
    {
      icon: "Copy",
      plan: "All plans",
      title: "Duplicate detection",
      desc: "The same file, the same invoice number from one supplier, the same supplier, amount and date, or a near match a few days apart. Matches are shown side by side for a person to confirm or dismiss. Nothing is deleted or rejected automatically.",
    },
    {
      icon: "FileSearch",
      plan: "All plans",
      title: "Review against the original",
      desc: "The scanned document sits next to the extracted fields. Correct any value and the original reading, your change, who made it, when and why are kept as an audit trail. Low-confidence fields are flagged so you review what the AI was unsure about.",
    },
    {
      icon: "Smartphone",
      plan: "All plans",
      title: "Capture and review on your phone",
      desc: "Photograph a receipt or invoice with your camera, then review the result on a card layout built for a small screen. Install it to your home screen from the browser; there is nothing to download from a store.",
    },
    {
      icon: "Tags",
      plan: "Pro",
      title: "Automatic categories",
      desc: "Keyword and supplier rules file each invoice under a category, which then routes approvals and groups your spend reports. A purchase order's category always wins over a keyword guess, a person's choice wins over a rule, and each invoice shows which of the three decided.",
    },
    {
      icon: "Gauge",
      plan: "Pro",
      title: "Supplier scorecards",
      desc: "Spend, invoice counts and price movements per supplier, with the sample size beside every figure. How quickly you pay them is measured too, because a scorecard that only grades the supplier is no use for running the relationship.",
    },
  ],
};

// The accounts-payable module (Pro and above). Separate from FEATURES because
// it is a different promise: FEATURES is "we read your documents accurately",
// this is "we tell you whether to pay them, and track what you did". Collapsing
// the two would bury the second in a grid of twelve cards.
export const PAYABLES_SECTION = {
  eyebrow: "Pro plan · the full payables cycle",
  title: "Then decide whether to pay it",
  blurb:
    "Extraction tells you what an invoice says. Accounts payable tells you whether it matches what you agreed to buy and what actually turned up, who authorized it, and whether it has been paid — the oldest controls in finance, and the ones spreadsheets cannot do.",
  features: [
    {
      icon: "Building2",
      title: "Supplier records",
      desc: "One record per business you buy from, built automatically as invoices arrive. Spend totalled per supplier and per currency, duplicate suppliers flagged on tax ID and name, and bank details held behind their own permission so a scanned document can never silently change where money goes — with everyone trusted with those details emailed the moment they do change, showing only the last four digits, because invoice-redirection fraud works precisely by nobody being told.",
    },
    {
      icon: "ClipboardList",
      title: "Purchase orders",
      desc: "Record what you agreed to buy, with line items, taxes and delivery dates. Totals are computed from the lines, never accepted from a form. Approval is a separate permission from raising an order, and nobody can approve an order they raised themselves. Send the supplier a PDF that marks anything unapproved as not an authorization to supply.",
    },
    {
      icon: "PackageCheck",
      title: "Deliveries & goods receipts",
      desc: "Record what actually arrived, line by line, including what came damaged or was rejected. Partial deliveries are normal and handled as such. Once you start recording receipts, matching becomes three-way on its own — an invoice for goods that never arrived stops being payable.",
    },
    {
      icon: "GitCompareArrows",
      title: "Three-way matching",
      desc: "Each arriving invoice is linked to its order and compared line by line against both the order and the receipt — unit prices, quantities, tax rates and totals. Price rises, quantities above what was ordered or above what was delivered, lines nobody ordered, and invoices billed against an unapproved order are all flagged with both figures named. Over-invoicing is caught across several invoices, not just within one.",
    },
    {
      icon: "Stamp",
      title: "Approval workflows",
      desc: "Rules you write once — by amount, supplier, department or cost centre — route each order and each invoice to the right approver, in sequence or in parallel. Approvers can ask the submitter a question without rejecting. Delegate while someone is on leave. An invoice that disagrees with its purchase order cannot be sent for approval at all until the discrepancy is resolved or formally accepted.",
    },
    {
      icon: "Receipt",
      title: "VAT checks & withholding tax",
      desc: "Tax rules you configure, so the rate is the one your jurisdiction actually charges rather than one we guessed. VAT on an arriving invoice is checked against what you expect and a disagreement is reported, never silently corrected. Where tax is withheld at source, the deduction is calculated on the VAT-exclusive value, the invoice settles at what the supplier is genuinely owed, and what you still have to remit is listed against its deadline.",
    },
    {
      icon: "Wallet",
      title: "Payment tracking",
      desc: "Record what you have paid, in full or in part, and see an ageing payables ledger of what is still owed and what is overdue. Outstanding is totalled per currency and never summed across them. Payments are voided rather than deleted, so a correction stays on the record. It records payments; it never moves money by itself.",
    },
    {
      icon: "FileSpreadsheet",
      title: "Hand off to your accounting software",
      desc: "Export bills, payments and suppliers as CSV for your accountant, with layouts modelled on the QuickBooks, Xero and Zoho Books bill imports. Only invoices that are ready go in — approved, matched to their order, not disputed — and every bill balances to the cent. Each file is tracked, an invoice can only be in one at a time, and you can check a file against your software's own report to catch anything an import silently dropped. Nothing is sent anywhere automatically.",
    },
    {
      icon: "Landmark",
      title: "Bank reconciliation",
      desc: "Import a bank statement as CSV or Excel, or reuse one you already extracted, and InvoiceParsed suggests which recorded payment each line is — matched on reference, amount and date. Importing the same statement twice is recognised rather than duplicated, and bank charges are set aside with a reason so the unmatched list stays short.",
    },
  ],
  // Stated plainly because it is the first question a finance lead asks, and
  // because the product brief forbids it outright.
  assurance:
    "InvoiceParsed never makes a payment on your behalf. It tells you what is owed, what it was authorized against, and what you have already paid. Releasing the money stays with you and your bank.",
};

// Reporting, kept out of PAYABLES_SECTION on purpose: that section is the
// cycle a document goes through, and this is the view over all of them. Folding
// it in would make a nine-card grid where the ninth card is a different kind of
// claim from the other eight.
export const REPORTING = {
  eyebrow: "Pro plan",
  title: "And see what it adds up to",
  blurb:
    "Every figure totalled by the database, never estimated. Nothing on these screens is a guess a model made about your money.",
  points: [
    {
      icon: "BarChart3",
      title: "Where the money went",
      desc: "Invoiced value by month, by supplier, and by the department, cost centre, category or project that committed it — with spend that was never attributed to an order shown rather than quietly dropped.",
    },
    {
      icon: "Clock",
      title: "What is still owed",
      desc: "Ageing bands from not-yet-due through to over ninety days late, what falls due in the next seven and thirty days kept separate from what is already overdue, and who is owed what.",
    },
    {
      icon: "ShieldAlert",
      title: "What looks wrong",
      desc: "Eleven rule-based checks, including duplicates, figures that disagree with the order, changed supplier bank details, unusual amounts, overpayments and unremitted tax. Each shows the figures it fired on. Nothing is ever called fraud.",
    },
    {
      icon: "Sparkles",
      title: "Ask in plain English",
      desc: "Ask what you owe, who you spend the most with, or what is late, and get an answer from your own records. The assistant only chooses which of a fixed set of reports to run and words the result — it never sees your database, cannot return supplier payment details, and any figure it quotes must already be in the result or its wording is thrown away. Every question is logged with who asked it.",
    },
    {
      icon: "Receipt",
      title: "What the tax came to",
      desc: "VAT your suppliers charged you and tax you withheld from them, side by side, per currency — and never summed across currencies, because that total would be meaningless and look authoritative.",
    },
  ],
};

export const STEPS = [
  { icon: "Upload", title: "Get it in", desc: "Drag & drop a PDF or image, photograph it on your phone, or give suppliers an address to email invoices to. Up to 10MB per document." },
  { icon: "ScanLine", title: "Extract", desc: "Our AI reads the document and structures every field in seconds." },
  { icon: "GitCompareArrows", title: "Match", desc: "On Pro, the invoice is checked against your purchase order and your delivery, and anything that does not agree is flagged." },
  { icon: "Stamp", title: "Approve", desc: "Your rules route it to whoever has to sign off — by amount, supplier or department — and the decision stays on the record." },
  { icon: "Landmark", title: "Pay & reconcile", desc: "Deduct any tax withheld at source, record the payment, watch the ageing ledger clear, and match it to your bank statement. Export to your accounting software or pull it via the API." },
];

export const AUDIENCES = [
  {
    id: "personal",
    icon: "User",
    eyebrow: "For individuals",
    title: "Freelancers & sole traders",
    desc: "Stop logging client invoices into a spreadsheet by hand. Drag in a PDF, get clean data and a CSV in seconds — and reclaim hours every week.",
    points: ["Simple drag & drop", "CSV export for your books", "Accurate line-item capture", "Starts free"],
  },
  {
    id: "business",
    icon: "Building2",
    eyebrow: "For businesses",
    title: "Teams, agencies & finance ops",
    desc: "Run the whole payables cycle, not just the data entry: suppliers, purchase orders, deliveries, three-way matching, approval workflows, tax and withholding, payment tracking and bank reconciliation — with batch upload, a REST API and webhooks feeding your accounting stack.",
    points: [
      "Invoice inbox by email",
      "Suppliers, POs & deliveries",
      "Three-way invoice matching",
      "Approval rules & delegation",
      "Payables ledger & bank reconciliation",
      "VAT checks & withholding tax",
      "Spend analytics & ageing reports",
      "8 roles, separation of duties",
      "REST API + webhooks",
    ],
  },
];
