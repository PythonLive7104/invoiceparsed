import { Link } from "react-router-dom";
import { MarketingNav } from "@/components/marketing/MarketingNav";
import { Footer } from "@/components/marketing/Footer";
import { Button } from "@/components/ui/Button";
import { SEO } from "@/components/seo/SEO";
import { PAGE_META } from "@/content/pages";

export default function About() {
  const meta = PAGE_META["/about"];
  return (
    <div className="min-h-screen bg-ink-950">
      <SEO title={meta.title} description={meta.description} path="/about" />
      <MarketingNav />

      <main className="mx-auto w-full max-w-3xl px-5 pb-20 pt-28">
        <h1 className="text-3xl font-semibold tracking-tight text-white sm:text-4xl">
          About InvoiceParsed
        </h1>
        {/* Answer-first paragraph (AEO) */}
        <p className="mt-6 text-lg leading-relaxed text-slate-200">
          InvoiceParsed is an AI-powered accounts payable platform. We turn
          invoice PDFs and images into clean, structured data — vendor, line
          items, tax and totals — in seconds, and then run the work that
          follows: checking each invoice against the order you raised and the
          delivery you received, routing it to whoever has to authorize it, and
          tracking what you paid until your records and your bank agree.
        </p>

        <div className="mt-8 space-y-5 text-base leading-relaxed text-slate-300">
          <h2 className="text-xl font-semibold text-white">Our mission</h2>
          <p>
            Bookkeeping shouldn't mean retyping numbers off a PDF. We believe small
            teams deserve the same automation that large enterprises buy expensive
            software for — without the setup, templates or per-vendor configuration.
          </p>
          <h2 className="text-xl font-semibold text-white">How it works</h2>
          <p>
            InvoiceParsed uses modern AI vision models that understand invoice
            layouts, so extraction works across formats and even on scans and
            photos. Every field comes back with a confidence score, and you can
            export to JSON or CSV or push data through our REST API and webhooks.
            From there, Pro plans carry the document through the rest of the
            job: supplier records, purchase orders with approval, goods receipts,
            three-way matching against the order and the delivery, approval
            workflows, payment tracking and bank reconciliation. We never move
            money ourselves — we tell you what is owed, what authorized it, and
            what has already been paid.
          </p>
          <h2 className="text-xl font-semibold text-white">Who it's for</h2>
          <p>
            From solo freelancers logging client invoices to finance teams
            running a full payables cycle at volume, InvoiceParsed scales from a
            free plan to high-volume Business usage. We build for growing
            businesses — particularly in Nigeria and across Africa — where the
            controls large enterprises buy expensive software for are needed
            just as badly and almost never affordable.
          </p>
        </div>

        <div className="mt-12 flex flex-wrap items-center gap-4">
          <Button to="/signup">Start free</Button>
          <Link to="/pricing" className="text-sm text-slate-400 hover:text-white">
            See pricing →
          </Link>
        </div>
      </main>
      <Footer />
    </div>
  );
}
