// SEO metadata for the non-article static pages. Single source of truth shared
// by the React <SEO> components and the build-time prerenderer, so the runtime
// head and the static (crawler-visible) head never drift apart. Pure JS.

export const PAGE_META = {
  "/": {
    title: "AI invoice extraction & accounts payable",
    description:
      "AI accounts payable: extract invoices, receipts & bank statements with no templates, then match each invoice to its purchase order and delivery, route it for approval, and track payment against your bank. Free plan, paid from $19/mo.",
    schema: ["software", "faq"],
  },
  "/pricing": {
    title: "Pricing — InvoiceParsed",
    titleRaw: true,
    description:
      "Pricing for invoice, receipt and bank statement extraction. Start free with 5 documents/month, then scale to Starter, Pro and Business — Pro adds the full accounts-payable cycle: suppliers, purchase orders, deliveries, three-way matching, approval workflows, payment tracking, bank reconciliation and API access.",
    schema: ["faq"],
  },
  "/accounts-payable": {
    title: "Accounts payable software for growing businesses",
    description:
      "AI accounts payable: supplier records, purchase orders, goods receipts, three-way invoice matching, approval workflows, VAT checks, withholding tax, payment tracking and bank reconciliation — on top of AI invoice extraction. Flags price rises, over-invoicing and short deliveries before you pay. Never moves your money.",
    schema: [],
  },
  "/about": {
    title: "About InvoiceParsed",
    description:
      "InvoiceParsed helps freelancers and growing businesses eliminate manual data entry from invoices, receipts and bank statements with fast, accurate AI extraction — and on Pro, run the whole accounts-payable cycle: purchase orders, deliveries, three-way matching, approvals, tax and payments. Learn about our mission.",
    schema: [],
  },
  "/faq": {
    title: "InvoiceParsed FAQ — AI invoice extraction questions",
    titleRaw: true,
    description:
      "Answers to common questions about InvoiceParsed: accuracy, supported formats for invoices, receipts and bank statements, pricing, the free plan, API access and more.",
    schema: ["faq"],
  },
  "/docs": {
    title: "API Documentation — InvoiceParsed",
    titleRaw: true,
    description:
      "InvoiceParsed REST API docs: extract invoices, receipts and bank statements via /api/extract. Auth, endpoints, code examples (cURL, Python, Node.js) and webhooks.",
    schema: [],
  },
  "/contact": {
    title: "Contact InvoiceParsed",
    description:
      "Get in touch with the InvoiceParsed team — questions about invoice, receipt or bank statement extraction, pricing, the API, or your account.",
    schema: [],
  },
  "/blog": {
    title: "Blog — invoice automation guides",
    description:
      "Guides on AI extraction for invoices, receipts and bank statements, OCR, and automating financial data entry for freelancers and small businesses.",
    schema: [],
  },
  "/compare": {
    title: "Comparisons — InvoiceParsed",
    titleRaw: true,
    description:
      "How InvoiceParsed compares to manual data entry and traditional OCR for extracting invoice, receipt and bank statement data.",
    schema: [],
  },
  "/use-cases": {
    title: "Use cases — InvoiceParsed",
    titleRaw: true,
    description:
      "How freelancers, small businesses and finance teams use InvoiceParsed to automate invoice, receipt and bank statement data extraction.",
    schema: [],
  },
};
