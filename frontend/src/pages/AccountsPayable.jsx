import { Link } from "react-router-dom";
import {
  ArrowRight,
  BarChart3,
  Building2,
  Check,
  ClipboardList,
  GitCompareArrows,
  Landmark,
  PackageCheck,
  Receipt,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Clock,
  FileSpreadsheet,
  Stamp,
  Users,
  Wallet,
  XCircle,
} from "lucide-react";
import { MarketingNav } from "@/components/marketing/MarketingNav";
import { Footer } from "@/components/marketing/Footer";
import { Button } from "@/components/ui/Button";
import { Reveal } from "@/components/ui/Reveal";
import { SEO } from "@/components/seo/SEO";
import { PAGE_META } from "@/content/pages";
import { PAYABLES_SECTION, REPORTING } from "@/content/home";

/**
 * The accounts-payable story, stated at length.
 *
 * The homepage has to sell extraction in five seconds to a visitor who may
 * only ever want a CSV. That leaves no room to explain what the product
 * actually becomes once a business has more than one person spending money,
 * so visitors kept concluding it was a parser and nothing else. This page
 * exists for the reader who has already decided their problem is bigger than
 * data entry: a finance lead, an owner, a bookkeeper losing arguments with
 * suppliers.
 *
 * Every claim here must be something the product does today. The temptation
 * on a page like this is to describe the roadmap in the present tense; a
 * prospect who signs up for a feature that is not there churns the same week
 * and tells people why.
 */

const ICONS = {
  Building2, ClipboardList, PackageCheck, GitCompareArrows, Stamp, Receipt,
  Wallet, Landmark, BarChart3, Clock, ShieldAlert, Sparkles,
  FileSpreadsheet,
};

const LEAKS = [
  {
    title: "The price crept up and nobody noticed",
    body: "A supplier quotes ₦4,200 a unit and invoices ₦4,650 three months later. On a spreadsheet nothing looks wrong — the arithmetic is correct. The only way to catch it is to compare the invoice with the order, every time, on every line.",
  },
  {
    title: "You were billed for more than arrived",
    body: "Forty cartons ordered, thirty-six delivered, forty invoiced. The delivery note is in somebody's drawer and the invoice is already in the payment run.",
  },
  {
    title: "The same invoice was paid twice",
    body: "Once from the emailed PDF, once from the printed copy the supplier chased with. Nothing connects the two until the month-end reconciliation, if then.",
  },
  {
    title: "Somebody committed money nobody approved",
    body: "The goods are already on site, so the invoice gets paid and the approval becomes a formality. The control existed on paper and failed in practice.",
  },
];

const CONTROLS = [
  "Eight roles, so the person entering invoices need not be the person approving them.",
  "Nobody can approve a purchase order they raised themselves — enforced by the server, not by convention.",
  "Supplier bank details sit behind their own permission, so a scanned document can never silently change where money goes.",
  "Tolerances you set, so ordinary rounding does not cry wolf and real variances still stop the payment.",
  "A discrepancy can be accepted, but only by someone with approval authority, only with a written reason, and the finding stays on the record with their name against it.",
  "Every approval, rejection, question and acceptance is kept as an event, in order, with who did it and when.",
];

export default function AccountsPayable() {
  const meta = PAGE_META["/accounts-payable"];

  return (
    <div className="min-h-screen bg-ink-950">
      <SEO title={meta.title} description={meta.description} path="/accounts-payable" />
      <MarketingNav />

      <main>
        <section className="relative overflow-hidden pb-16 pt-28 sm:pt-36">
          <div className="pointer-events-none absolute -top-40 left-1/2 h-[420px] w-[760px] -translate-x-1/2 rounded-full bg-radial-glow blur-2xl" />
          <div className="container-page relative max-w-3xl">
            <span className="inline-flex items-center gap-1.5 rounded-full border border-brand-400/25 bg-brand-500/10 px-3 py-1 text-xs font-semibold text-brand-300">
              Accounts payable · Pro plan
            </span>
            <h1 className="mt-5 text-balance text-4xl font-semibold leading-[1.1] tracking-tight text-white sm:text-5xl">
              Accounts payable for growing businesses
            </h1>
            <p className="mt-6 text-lg leading-relaxed text-slate-300">
              InvoiceParsed is more than an invoice parser. It runs the whole
              payables cycle: it reads the supplier document, checks it against
              the order you raised and the delivery you received, routes it to
              whoever has to authorize it, and tracks what you paid until your
              records and your bank statement agree.
            </p>
            <p className="mt-4 text-base leading-relaxed text-slate-400">
              Extraction is where it starts, not where it stops. The point of
              clean data is to be able to ask the question that matters:{" "}
              <em className="text-slate-300">should we pay this?</em>
            </p>
            <div className="mt-9 flex flex-wrap items-center gap-3">
              <Button to="/signup" size="lg" className="group">
                Start free
                <ArrowRight size={18} className="transition-transform group-hover:translate-x-0.5" />
              </Button>
              <Button to="/pricing" variant="outline" size="lg">
                See pricing
              </Button>
            </div>
          </div>
        </section>

        {/* Problem first. A control is only worth reading about once you can
            see the loss it prevents. */}
        <section className="border-y border-white/[0.06] bg-white/[0.015] py-20">
          <div className="container-page">
            <Reveal className="mx-auto max-w-2xl text-center">
              <span className="text-sm font-semibold text-brand-400">Why it matters</span>
              <h2 className="mt-3 text-balance text-3xl font-semibold tracking-tight text-white sm:text-4xl">
                Four ways money leaves a growing business quietly
              </h2>
              <p className="mt-4 text-slate-400">
                None of these is fraud. They are what happens when purchasing,
                receiving and paying live in different places — an inbox, a
                WhatsApp thread, a drawer and a spreadsheet.
              </p>
            </Reveal>
            <div className="mt-12 grid gap-5 sm:grid-cols-2">
              {LEAKS.map((leak, i) => (
                <Reveal key={leak.title} delay={i * 0.05}>
                  <div className="glass h-full rounded-2xl p-6">
                    <h3 className="text-base font-semibold text-white">{leak.title}</h3>
                    <p className="mt-2 text-sm leading-relaxed text-slate-400">{leak.body}</p>
                  </div>
                </Reveal>
              ))}
            </div>
          </div>
        </section>

        {/* The cycle, read from the shared content source so this page and the
            homepage cannot describe the product differently. */}
        <section className="py-20 sm:py-24">
          <div className="container-page">
            <Reveal className="mx-auto max-w-2xl text-center">
              <span className="text-sm font-semibold text-brand-400">What you get</span>
              <h2 className="mt-3 text-balance text-3xl font-semibold tracking-tight text-white sm:text-4xl">
                The whole cycle, on one record
              </h2>
            </Reveal>
            <div className="mt-12 space-y-4">
              {PAYABLES_SECTION.features.map((f, i) => {
                const Icon = ICONS[f.icon];
                return (
                  <Reveal key={f.title} delay={i * 0.04}>
                    <div className="glass flex flex-col gap-4 rounded-2xl p-6 sm:flex-row sm:gap-6 sm:p-7">
                      <div className="grid h-11 w-11 shrink-0 place-items-center rounded-xl bg-brand-500/10 text-brand-300 ring-1 ring-inset ring-brand-400/20">
                        <Icon size={20} />
                      </div>
                      <div className="min-w-0">
                        <div className="flex items-baseline gap-2">
                          <span className="text-xs font-semibold tabular-nums text-brand-400">
                            {String(i + 1).padStart(2, "0")}
                          </span>
                          <h3 className="text-lg font-semibold text-white">{f.title}</h3>
                        </div>
                        <p className="mt-2 text-sm leading-relaxed text-slate-400">{f.desc}</p>
                      </div>
                    </div>
                  </Reveal>
                );
              })}
            </div>
          </div>
        </section>

        <section className="py-20">
          <div className="container-page">
            <Reveal className="mx-auto max-w-2xl text-center">
              <span className="text-sm font-semibold text-brand-400">
                Reporting
              </span>
              <h2 className="mt-3 text-balance text-3xl font-semibold tracking-tight text-white sm:text-4xl">
                {REPORTING.title}
              </h2>
              <p className="mt-4 text-slate-400">{REPORTING.blurb}</p>
            </Reveal>
            <div className="mt-12 grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
              {REPORTING.points.map((point, i) => {
                const Icon = ICONS[point.icon];
                return (
                  <Reveal key={point.title} delay={i * 0.05}>
                    <div className="glass h-full rounded-2xl p-6">
                      <div className="grid h-10 w-10 place-items-center rounded-xl bg-brand-500/10 text-brand-300 ring-1 ring-inset ring-brand-400/20">
                        <Icon size={18} />
                      </div>
                      <h3 className="mt-4 text-base font-semibold text-white">
                        {point.title}
                      </h3>
                      <p className="mt-2 text-sm leading-relaxed text-slate-400">
                        {point.desc}
                      </p>
                    </div>
                  </Reveal>
                );
              })}
            </div>
          </div>
        </section>

        <section className="border-y border-white/[0.06] bg-white/[0.015] py-20">
          <div className="container-page grid gap-12 lg:grid-cols-2">
            <Reveal>
              <span className="text-sm font-semibold text-brand-400">Controls</span>
              <h2 className="mt-3 text-balance text-3xl font-semibold tracking-tight text-white sm:text-4xl">
                Separation of duties, actually enforced
              </h2>
              <p className="mt-4 text-slate-400">
                A control that can be clicked past is not a control. These are
                enforced on the server, on every request, whatever the screen
                happens to show.
              </p>
              <div className="mt-8 flex items-center gap-3 text-sm text-slate-400">
                <Users size={18} className="text-brand-300" />
                Invite your team, assign roles, and see who did what.
              </div>
            </Reveal>
            <Reveal delay={0.08}>
              <ul className="space-y-4">
                {CONTROLS.map((c) => (
                  <li key={c} className="flex items-start gap-3">
                    <Check size={18} className="mt-0.5 shrink-0 text-brand-400" />
                    <span className="text-sm leading-relaxed text-slate-300">{c}</span>
                  </li>
                ))}
              </ul>
            </Reveal>
          </div>
        </section>

        {/* Said plainly and early. It is the first question a finance lead
            asks, and the honest answer is a feature, not a limitation. */}
        <section className="py-20">
          <div className="container-page max-w-3xl">
            <div className="rounded-2xl border border-emerald-500/20 bg-emerald-500/[0.06] p-7">
              <div className="flex items-start gap-3">
                <ShieldCheck size={22} className="mt-0.5 shrink-0 text-emerald-400" />
                <div>
                  <h2 className="text-xl font-semibold text-white">
                    We never move your money
                  </h2>
                  <p className="mt-3 text-sm leading-relaxed text-emerald-50/85">
                    {PAYABLES_SECTION.assurance}
                  </p>
                  <p className="mt-3 text-sm leading-relaxed text-emerald-50/70">
                    You pay your supplier however you already do — bank
                    transfer, cheque, cash. You record it here, and InvoiceParsed
                    keeps the ledger, the ageing and the reconciliation honest.
                    No payment rails, no bank mandate, no standing authority
                    over your account.
                  </p>
                </div>
              </div>
            </div>

            <div className="mt-8 rounded-2xl border border-white/10 bg-white/[0.02] p-7">
              <div className="flex items-start gap-3">
                <XCircle size={22} className="mt-0.5 shrink-0 text-slate-400" />
                <div>
                  <h2 className="text-xl font-semibold text-white">
                    What this is not
                  </h2>
                  <ul className="mt-3 space-y-2 text-sm leading-relaxed text-slate-400">
                    <li>· Not a general ledger. It feeds your accounting software; it does not replace it.</li>
                    <li>· Not a payment processor. See above.</li>
                    <li>· Not an ERP rollout. A purchase order takes a minute to raise, and matching configures itself from the first delivery you record.</li>
                  </ul>
                </div>
              </div>
            </div>
          </div>
        </section>

        <section className="border-t border-white/[0.06] py-20">
          <div className="container-page max-w-3xl text-center">
            <h2 className="text-balance text-3xl font-semibold tracking-tight text-white sm:text-4xl">
              Built for businesses that outgrew the spreadsheet
            </h2>
            <p className="mt-4 text-lg leading-relaxed text-slate-400">
              Multi-currency from the first invoice, so spend totals stay
              honest whether you buy in naira, dollars or euros. Bank
              statements import from CSV or Excel. Batch upload, a REST API and
              webhooks for the volume end, and a free plan for the owner who
              just wants to stop retyping PDFs.
            </p>
            <div className="mt-9 flex flex-wrap items-center justify-center gap-3">
              <Button to="/signup" size="lg">
                Start free <ArrowRight size={18} />
              </Button>
              <Link to="/contact" className="text-sm text-slate-400 hover:text-white">
                or talk to us →
              </Link>
            </div>
            <p className="mt-4 text-sm text-slate-500">
              Extraction is free on every plan. The payables cycle is included
              from Pro.
            </p>
          </div>
        </section>
      </main>

      <Footer />
    </div>
  );
}
