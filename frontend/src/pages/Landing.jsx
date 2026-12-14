import { useState } from "react";
import { Link } from "react-router-dom";
import {
  Upload,
  ScanLine,
  FileJson,
  Check,
  Code2,
  ShieldCheck,
  Layers,
  Gauge,
  Clock,
  Receipt,
  ArrowRight,
  ClipboardList,
  GitCompareArrows,
  PackageCheck,
  Stamp,
  Landmark,
  Wallet,
  BarChart3,
  FileSpreadsheet,
  ShieldAlert,
  Sparkles,
  User,
  Building2,
  ListChecks,
  Copy,
  Tags,
  FileSearch,
  Smartphone,
} from "lucide-react";
import { MarketingNav } from "@/components/marketing/MarketingNav";
import { Hero } from "@/components/marketing/Hero";
import { TryItFree } from "@/components/marketing/TryItFree";
import { Footer } from "@/components/marketing/Footer";
import { Reveal } from "@/components/ui/Reveal";
import { Button } from "@/components/ui/Button";
import { SEO } from "@/components/seo/SEO";
import { FaqSection } from "@/components/seo/FaqSection";
import { SITE_FAQS } from "@/content/registry";
import { PAGE_META } from "@/content/pages";
import {
  ANSWER,
  AUDIENCES,
  CONTROL_SECTION,
  FEATURES,
  PAYABLES_SECTION,
  REPORTING,
  STATS,
  STEPS,
} from "@/content/home";
import { PLANS, plansForSegment } from "@/lib/plans";
import { cn } from "@/lib/utils";

// Homepage copy is the single source of truth in src/content/home.js (shared
// with the build-time prerenderer). It references icons by name; map them to
// lucide components here.
const ICONS = {
  Upload, ScanLine, FileJson, Gauge, Clock, ShieldCheck, Layers, User,
  Building2, ClipboardList, GitCompareArrows, PackageCheck, Stamp, Landmark,
  Receipt, Wallet, BarChart3, ShieldAlert, Sparkles, FileSpreadsheet,
  ListChecks, Copy, Tags, FileSearch, Smartphone,
};
const audiences = AUDIENCES;
const features = FEATURES;
const steps = STEPS;

const CYCLE_BOXES = [
  ["Capture", "Upload, phone camera, or email to your own inbox address with an approved-sender list."],
  ["Extract", "AI reads invoices, receipts and bank statements into structured data, with a confidence score on every field."],
  ["Match", "Three-way check of each invoice against what was ordered and what arrived. Price rises and short deliveries are flagged."],
  ["Approve", "Route each invoice to the right person by amount, department or supplier, with VAT and withholding checks."],
  ["Pay & reconcile", "Ageing payables ledger, bank-statement reconciliation, and tracked CSV exports for your accountant."],
  ["Report & ask", "Totals come from SQL, not estimates. Ask in plain English; the assistant cannot invent a number."],
];

export default function Landing() {
  const [segment, setSegment] = useState("personal");
  const planIds = plansForSegment(segment);

  return (
    <main className="relative">
      <SEO title={PAGE_META["/"].title} description={PAGE_META["/"].description} path="/" />

      <MarketingNav />
      <Hero />

      {/* Answer-first text for answer engines, kept as screen-reader text so the
          page and the crawled HTML say the same thing; sighted visitors get the
          boxes below instead of a wall of text. */}
      <p className="sr-only">{ANSWER}</p>

      <section aria-label="How InvoiceParsed works" className="container-page pb-6">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {CYCLE_BOXES.map(([title, text], i) => (
            <Reveal key={title} delay={i * 0.06}>
              <div className="group h-full rounded-xl border border-white/[0.08] bg-white/[0.03] p-4 transition duration-300 hover:-translate-y-1 hover:border-brand-400/40 hover:bg-white/[0.05]">
                <div className="text-xs font-semibold text-brand-400">Step {i + 1}</div>
                <div className="mt-1 font-semibold text-white">{title}</div>
                <p className="mt-1 text-sm leading-relaxed text-slate-400">{text}</p>
              </div>
            </Reveal>
          ))}
        </div>
        <p className="mt-3 text-center text-sm text-slate-500">It never moves money by itself.</p>
      </section>

      {/* Try-before-signup — the first thing a visitor can actually do. */}
      <TryItFree />

      <section className="border-y border-white/[0.06] bg-white/[0.015] py-8">
        <div className="container-page grid grid-cols-2 gap-6 text-center sm:grid-cols-4">
          {STATS.map(([stat, label]) => (
            <div key={label}>
              <div className="text-2xl font-semibold text-white sm:text-3xl">{stat}</div>
              <div className="mt-1 text-xs text-slate-500 sm:text-sm">{label}</div>
            </div>
          ))}
        </div>
      </section>

      <section id="features" className="relative py-24 sm:py-32">
        <div className="container-page">
          <Reveal className="mx-auto max-w-2xl text-center">
            <span className="text-sm font-semibold text-brand-400">Step one · extraction</span>
            <h2 className="mt-3 text-balance text-4xl font-semibold tracking-tight text-white sm:text-5xl">
              Built to kill manual data entry
            </h2>
            <p className="mt-4 text-lg text-slate-400">
              Accurate data is where payables starts. InvoiceParsed reads your
              invoices, receipts and statements first — then checks them against
              what you agreed to buy and what actually arrived.
            </p>
          </Reveal>

          <div className="mt-16 grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
            {features.map((f, i) => {
              const Icon = ICONS[f.icon];
              return (
              <Reveal key={f.title} delay={i * 0.05}>
                <div className="group glass h-full rounded-2xl p-6 transition-all duration-300 hover:-translate-y-1 hover:border-brand-400/30">
                  <div className="grid h-11 w-11 place-items-center rounded-xl bg-brand-500/10 text-brand-300 ring-1 ring-inset ring-brand-400/20 transition-colors group-hover:bg-brand-500/20">
                    <Icon size={20} />
                  </div>
                  <h3 className="mt-5 text-lg font-semibold text-white">{f.title}</h3>
                  <p className="mt-2 text-sm leading-relaxed text-slate-400">{f.desc}</p>
                </div>
              </Reveal>
              );
            })}
          </div>
        </div>
      </section>

      {/* Controls between extraction and the purchasing cycle: validation,
          duplicates, review, mobile, categories, scorecards. Each card carries
          its plan, since most of it is free and some of it is Pro. */}
      <section id="controls" className="relative py-24 sm:py-28">
        <div className="container-page">
          <Reveal className="mx-auto max-w-2xl text-center">
            <span className="text-sm font-semibold text-brand-400">{CONTROL_SECTION.eyebrow}</span>
            <h2 className="mt-3 text-balance text-4xl font-semibold tracking-tight text-white sm:text-5xl">
              {CONTROL_SECTION.title}
            </h2>
            <p className="mt-4 text-lg text-slate-400">{CONTROL_SECTION.blurb}</p>
          </Reveal>

          <div className="mt-14 grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
            {CONTROL_SECTION.features.map((f, i) => {
              const Icon = ICONS[f.icon];
              return (
                <Reveal key={f.title} delay={i * 0.05}>
                  <div className="group glass h-full rounded-2xl p-6 transition-all duration-300 hover:-translate-y-1 hover:border-brand-400/30">
                    <div className="flex items-start justify-between">
                      <div className="grid h-11 w-11 place-items-center rounded-xl bg-brand-500/10 text-brand-300 ring-1 ring-inset ring-brand-400/20 transition-colors group-hover:bg-brand-500/20">
                        <Icon size={20} />
                      </div>
                      <span
                        className={cn(
                          "rounded-full px-2.5 py-0.5 text-xs font-medium",
                          f.plan === "All plans"
                            ? "bg-emerald-500/10 text-emerald-300"
                            : "bg-brand-500/10 text-brand-300",
                        )}
                      >
                        {f.plan}
                      </span>
                    </div>
                    <h3 className="mt-5 text-lg font-semibold text-white">{f.title}</h3>
                    <p className="mt-2 text-sm leading-relaxed text-slate-400">{f.desc}</p>
                  </div>
                </Reveal>
              );
            })}
          </div>
        </div>
      </section>

      {/* Accounts payable (Pro). Placed after the extraction features and
          before the audience split, so the page reads: what it does → what
          happens next → who that is for. */}
      <section id="payables" className="relative border-y border-white/[0.06] bg-white/[0.015] py-24 sm:py-32">
        <div className="container-page">
          <Reveal className="mx-auto max-w-2xl text-center">
            <span className="inline-flex items-center gap-1.5 rounded-full border border-brand-400/25 bg-brand-500/10 px-3 py-1 text-xs font-semibold text-brand-300">
              {PAYABLES_SECTION.eyebrow}
            </span>
            <h2 className="mt-4 text-balance text-4xl font-semibold tracking-tight text-white sm:text-5xl">
              {PAYABLES_SECTION.title}
            </h2>
            <p className="mt-4 text-lg text-slate-400">{PAYABLES_SECTION.blurb}</p>
          </Reveal>

          <div className="mt-16 grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
            {PAYABLES_SECTION.features.map((f, i) => {
              const Icon = ICONS[f.icon];
              return (
                <Reveal key={f.title} delay={i * 0.05}>
                  <div className="group glass h-full rounded-2xl p-6 transition-all duration-300 hover:-translate-y-1 hover:border-brand-400/30 sm:p-7">
                    <div className="grid h-11 w-11 place-items-center rounded-xl bg-brand-500/10 text-brand-300 ring-1 ring-inset ring-brand-400/20 transition-colors group-hover:bg-brand-500/20">
                      <Icon size={20} />
                    </div>
                    <h3 className="mt-5 text-lg font-semibold text-white">{f.title}</h3>
                    <p className="mt-2 text-sm leading-relaxed text-slate-400">{f.desc}</p>
                  </div>
                </Reveal>
              );
            })}
          </div>

          {/* The brief forbids moving money, so the page says so outright
              rather than leaving a finance lead to wonder. */}
          <Reveal className="mx-auto mt-10 max-w-3xl">
            <div className="flex items-start gap-3 rounded-2xl border border-emerald-500/20 bg-emerald-500/[0.06] p-5">
              <ShieldCheck size={20} className="mt-0.5 shrink-0 text-emerald-400" />
              <p className="text-sm leading-relaxed text-emerald-50/85">
                {PAYABLES_SECTION.assurance}
              </p>
            </div>
          </Reveal>

          <Reveal className="mt-10 text-center">
            <Button to="/signup" size="lg" className="group">
              Start free
              <ArrowRight size={18} className="transition-transform group-hover:translate-x-0.5" />
            </Button>
            <p className="mt-3 text-sm text-slate-500">
              Extraction is free on every plan. Suppliers, purchase orders,
              deliveries, matching, approvals, payment tracking and bank
              reconciliation are included from Pro.
            </p>
          </Reveal>
        </div>
      </section>

      <section id="reporting" className="relative py-20 sm:py-24">
        <div className="container-page">
          <Reveal className="mx-auto max-w-2xl text-center">
            <span className="inline-flex items-center gap-1.5 rounded-full border border-brand-400/25 bg-brand-500/10 px-3 py-1 text-xs font-semibold text-brand-300">
              {REPORTING.eyebrow}
            </span>
            <h2 className="mt-4 text-balance text-4xl font-semibold tracking-tight text-white sm:text-5xl">
              {REPORTING.title}
            </h2>
            <p className="mt-4 text-lg text-slate-400">{REPORTING.blurb}</p>
          </Reveal>

          <div className="mt-14 grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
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

      {/* Who it's for — B2C + B2B */}
      <section id="who" className="relative py-20 sm:py-24">
        <div className="container-page">
          <Reveal className="mx-auto max-w-2xl text-center">
            <span className="text-sm font-semibold text-brand-400">Built for both</span>
            <h2 className="mt-3 text-balance text-4xl font-semibold tracking-tight text-white sm:text-5xl">
              From solo freelancers to finance teams
            </h2>
          </Reveal>

          <div className="mt-14 grid gap-6 lg:grid-cols-2">
            {audiences.map((a, i) => {
              const Icon = ICONS[a.icon];
              return (
              <Reveal key={a.id} delay={i * 0.08}>
                <div className="glass h-full rounded-2xl p-8">
                  <div className="flex items-center gap-3">
                    <span className="grid h-11 w-11 place-items-center rounded-xl bg-brand-gradient text-white shadow-glow-sm">
                      <Icon size={20} />
                    </span>
                    <span className="text-sm font-semibold text-brand-300">{a.eyebrow}</span>
                  </div>
                  <h3 className="mt-5 text-2xl font-semibold text-white">{a.title}</h3>
                  <p className="mt-3 text-slate-400">{a.desc}</p>
                  <ul className="mt-6 grid grid-cols-2 gap-3">
                    {a.points.map((p) => (
                      <li key={p} className="flex items-start gap-2 text-sm text-slate-300">
                        <Check size={16} className="mt-0.5 shrink-0 text-brand-400" />
                        {p}
                      </li>
                    ))}
                  </ul>
                  <div className="mt-7">
                    <Button
                      to="/signup"
                      variant={a.id === "business" ? "primary" : "secondary"}
                      onClick={() => setSegment(a.id)}
                    >
                      Start free
                      <ArrowRight size={16} />
                    </Button>
                  </div>
                </div>
              </Reveal>
              );
            })}
          </div>
        </div>
      </section>

      <section id="how" className="relative py-24 sm:py-28">
        <div className="container-page">
          <Reveal className="mx-auto max-w-2xl text-center">
            <span className="text-sm font-semibold text-brand-400">How it works</span>
            <h2 className="mt-3 text-balance text-4xl font-semibold tracking-tight text-white sm:text-5xl">
              From document to payment in {steps.length} steps
            </h2>
          </Reveal>

          <div className="relative mt-16 grid gap-6 sm:grid-cols-2 lg:grid-cols-5">
            <div className="pointer-events-none absolute left-0 right-0 top-12 hidden h-px bg-gradient-to-r from-transparent via-brand-500/40 to-transparent lg:block" />
            {steps.map((s, i) => {
              const Icon = ICONS[s.icon];
              return (
              <Reveal key={s.title} delay={i * 0.1}>
                <div className="glass relative h-full rounded-2xl p-6 text-center">
                  <div className="mx-auto grid h-14 w-14 place-items-center rounded-2xl bg-brand-gradient text-white shadow-glow-sm">
                    <Icon size={24} />
                  </div>
                  <div className="mt-5 text-xs font-semibold uppercase tracking-wider text-brand-400">
                    Step {i + 1}
                  </div>
                  <h3 className="mt-1 text-xl font-semibold text-white">{s.title}</h3>
                  <p className="mt-2 text-sm leading-relaxed text-slate-400">{s.desc}</p>
                </div>
              </Reveal>
              );
            })}
          </div>
        </div>
      </section>

      <section id="api" className="relative py-24 sm:py-28">
        <div className="container-page">
          <div className="glass gradient-border overflow-hidden rounded-3xl">
            <div className="grid items-center gap-10 p-8 sm:p-12 lg:grid-cols-2">
              <Reveal>
                <span className="inline-flex items-center gap-2 rounded-full border border-white/10 bg-white/[0.04] px-3 py-1 text-xs font-medium text-accent-cyan">
                  <Code2 size={14} /> Developer-first
                </span>
                <h2 className="mt-4 text-balance text-3xl font-semibold tracking-tight text-white sm:text-4xl">
                  A REST API that just returns clean invoices
                </h2>
                <p className="mt-4 text-slate-400">
                  POST a file, get structured JSON back. Wire InvoiceParsed into your accounting
                  workflow, ERP, or internal tools. Available on the Pro plan.
                </p>
                <div className="mt-7 flex flex-wrap gap-3">
                  <Button to="/docs" variant="secondary">
                    Read the API docs <ArrowRight size={16} />
                  </Button>
                  <Button to="/signup" variant="outline">
                    Get API access
                  </Button>
                </div>
              </Reveal>

              <Reveal delay={0.1} className="min-w-0">
                <div className="overflow-hidden rounded-2xl border border-white/10 bg-ink-950/80">
                  <div className="flex items-center gap-1.5 border-b border-white/[0.06] px-4 py-2.5">
                    <span className="h-2.5 w-2.5 rounded-full bg-red-400/70" />
                    <span className="h-2.5 w-2.5 rounded-full bg-amber-400/70" />
                    <span className="h-2.5 w-2.5 rounded-full bg-emerald-400/70" />
                    <span className="ml-2 text-[11px] text-slate-500">Terminal</span>
                  </div>
                  <pre className="overflow-x-auto whitespace-pre p-5 font-mono text-[12px] leading-relaxed text-slate-300 sm:text-[12.5px]">
                    <span className="text-slate-500"># Extract an invoice</span>
                    {"\n"}
                    <span className="text-accent-violet">curl</span> -X POST{" \\"}
                    {"\n  "}https://api.invoiceparsed.com/extract{" \\"}
                    {"\n  "}-H{" "}
                    <span className="text-emerald-300">"Authorization: Bearer $KEY"</span>
                    {" \\"}
                    {"\n  "}-F <span className="text-emerald-300">"file=@invoice.pdf"</span>
                    {"\n\n"}
                    <span className="text-slate-500"># → 200 OK</span>
                    {"\n"}
                    <span className="text-accent-cyan">
                      {'{ "vendor": {…}, "total": 1620.00 }'}
                    </span>
                  </pre>
                </div>
              </Reveal>
            </div>
          </div>
        </div>
      </section>

      <section id="pricing" className="relative py-24 sm:py-32">
        <div className="container-page">
          <Reveal className="mx-auto max-w-2xl text-center">
            <span className="text-sm font-semibold text-brand-400">Pricing</span>
            <h2 className="mt-3 text-balance text-4xl font-semibold tracking-tight text-white sm:text-5xl">
              Simple, volume-based pricing
            </h2>
            <p className="mt-4 text-lg text-slate-400">
              Start free. Upgrade when invoices pile up. Cancel anytime.
            </p>

            {/* Audience toggle: Individuals (B2C) / Businesses (B2B) */}
            <div className="mt-8 inline-flex rounded-full border border-white/10 bg-white/[0.03] p-1">
              {[
                { id: "personal", label: "For individuals", icon: User },
                { id: "business", label: "For businesses", icon: Building2 },
              ].map((t) => (
                <button
                  key={t.id}
                  onClick={() => setSegment(t.id)}
                  className={cn(
                    "inline-flex items-center gap-2 rounded-full px-4 py-2 text-sm font-medium transition-all",
                    segment === t.id
                      ? "bg-brand-gradient text-white shadow-glow-sm"
                      : "text-slate-400 hover:text-white",
                  )}
                >
                  <t.icon size={15} /> {t.label}
                </button>
              ))}
            </div>
          </Reveal>

          <div
            className={cn(
              "mt-12 grid items-stretch gap-6",
              planIds.length >= 3 ? "lg:grid-cols-3" : "sm:grid-cols-2 lg:mx-auto lg:max-w-3xl",
            )}
          >
            {planIds.map((id, i) => {
              const plan = PLANS[id];
              const featured = plan.highlighted || (segment === "business" && id === "business");
              return (
                <Reveal key={id} delay={i * 0.08}>
                  <div
                    className={cn(
                      "relative flex h-full flex-col rounded-2xl p-7",
                      featured ? "gradient-border bg-white/[0.04] shadow-glow" : "glass",
                    )}
                  >
                    {featured && (
                      <span className="absolute -top-3 left-1/2 -translate-x-1/2 rounded-full bg-brand-gradient px-3 py-1 text-xs font-semibold text-white shadow-glow-sm">
                        {segment === "business" && id === "business" ? "Best for teams" : "Most popular"}
                      </span>
                    )}
                    <div className="flex items-center gap-2">
                      <Receipt size={18} className="text-brand-300" />
                      <h3 className="text-lg font-semibold text-white">{plan.name}</h3>
                    </div>
                    <div className="mt-4 flex items-end gap-1">
                      <span className="text-5xl font-semibold tracking-tight text-white">
                        ${plan.price}
                      </span>
                      <span className="mb-1.5 text-sm text-slate-500">/mo</span>
                    </div>
                    <p className="mt-2 text-sm text-slate-400">{plan.tagline}</p>

                    <ul className="mt-6 space-y-3">
                      {plan.features.map((feat) => (
                        <li key={feat} className="flex items-start gap-2.5 text-sm text-slate-300">
                          <Check size={17} className="mt-0.5 shrink-0 text-brand-400" />
                          {feat}
                        </li>
                      ))}
                    </ul>

                    <div className="mt-8 pt-2">
                      <Button
                        to="/signup"
                        variant={featured ? "primary" : "secondary"}
                        className="w-full"
                      >
                        {plan.price === 0 ? "Start free" : `Choose ${plan.name}`}
                      </Button>
                    </div>
                  </div>
                </Reveal>
              );
            })}
          </div>
        </div>
      </section>

      <section className="relative py-20">
        <div className="container-page">
          <Reveal className="glass relative overflow-hidden rounded-3xl px-8 py-16 text-center sm:px-16">
            <div className="pointer-events-none absolute -top-24 left-1/2 h-72 w-[640px] -translate-x-1/2 rounded-full bg-radial-glow blur-2xl" />
            <h2 className="relative text-balance text-4xl font-semibold tracking-tight text-white sm:text-5xl">
              Stop typing invoices. Start controlling them.
            </h2>
            <p className="relative mx-auto mt-4 max-w-xl text-lg text-slate-400">
              Freelancers reclaim hours every week. Finance teams get the order,
              the delivery, the approval and the payment on one record. Your
              first 5 invoices are on us.
            </p>
            <div className="relative mt-9 flex flex-col items-center justify-center gap-3 sm:flex-row">
              <Button to="/signup" size="lg">
                Get started free <ArrowRight size={18} />
              </Button>
              <Link to="/login" className="text-sm text-slate-400 hover:text-white">
                or sign in →
              </Link>
            </div>
            <div className="relative mt-8 flex flex-wrap items-center justify-center gap-4">
              <a
                href="https://www.producthunt.com/products/invoiceparsed?embed=true&utm_source=badge-featured&utm_medium=badge&utm_campaign=badge-invoiceparsed"
                target="_blank"
                rel="noopener noreferrer"
              >
                <img
                  alt="InvoiceParsed - Extract invoices, receipts & bank statements with AI | Product Hunt"
                  width="250"
                  height="54"
                  src="https://api.producthunt.com/widgets/embed-image/v1/featured.svg?post_id=1170163&theme=dark&t=1781676755175"
                />
              </a>
              <a
                href="https://www.spotlitely.com/l/invoiceparsed-ai"
                target="_blank"
                rel="noopener noreferrer"
              >
                <img
                  src="https://www.spotlitely.com/badge.svg"
                  alt="Featured on Spotlitely"
                  width="172"
                  height="20"
                />
              </a>
            </div>
          </Reveal>
        </div>
      </section>

      <section className="container-page py-16 sm:py-20">
        {/* FAQPage JSON-LD is emitted by the prerenderer (single source of truth). */}
        <FaqSection faqs={SITE_FAQS} emitSchema={false} />
      </section>

      <Footer />
    </main>
  );
}
