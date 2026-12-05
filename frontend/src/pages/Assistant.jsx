import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertTriangle,
  ArrowRight,
  HelpCircle,
  Info,
  Loader2,
  Send,
  Sparkles,
} from "lucide-react";
import { api, apiError } from "@/lib/api";
import { useAuth } from "@/lib/auth.jsx";
import { PERMISSIONS } from "@/lib/permissions";
import { formatDate, formatMoney } from "@/lib/utils";
import { DataTable } from "@/components/dashboard/Charts";
import {
  PAYABLES,
  PAYABLES_COPY,
  UpgradePanel,
} from "@/components/dashboard/UpgradePanel";

/**
 * Ask a question about your accounts, in plain English.
 *
 * The thing to understand before changing this screen is what the model is
 * and is not doing. It chooses ONE of a fixed set of reports and, at most,
 * words the result. Every figure in the table is totalled by the database from
 * your own records. So the screen shows three things separately and never
 * blends them:
 *
 *   1. a one-line summary built by the server from the figures (always shown);
 *   2. the model's own wording, only if it passed the check that every number
 *      in it already appears in the result;
 *   3. the table itself, which is the answer.
 *
 * A "How this was worked out" disclosure says which report ran and with which
 * parameters, because the difference between what was asked and what ran is
 * exactly what a sceptical reader is checking.
 *
 * The suggested questions run reports directly with no model involved, so they
 * work with no API key and cost nothing — which is why they sit above the
 * text box rather than under it.
 */

let nextId = 1;

function cell(column, row) {
  const value = row[column.key];
  if (value === null || value === undefined || value === "") return "—";
  if (column.type === "money") return formatMoney(value, row.currency);
  if (column.type === "date") return formatDate(value);
  if (column.type === "int") return Number(value).toLocaleString();
  return String(value);
}

function ResultTable({ result }) {
  if (!result.rows.length) {
    return <p className="text-sm text-slate-500">Nothing to show.</p>;
  }
  const first = result.columns[0]?.key;
  const columns = result.columns.map((c) => ({
    key: c.key,
    label: c.label,
    numeric: c.type === "money" || c.type === "int",
  }));
  const rows = result.rows.map((row, i) => {
    const out = { key: i };
    for (const column of result.columns) {
      const text = cell(column, row);
      out[column.key] =
        column.key === first && row.href ? (
          <Link to={row.href} className="text-brand-200 hover:text-white">
            {text}
          </Link>
        ) : (
          text
        );
    }
    return out;
  });
  return <DataTable columns={columns} rows={rows} />;
}

function Answer({ entry, onOption, onSuggestion }) {
  const { payload } = entry;
  const outcome = payload.outcome;

  if (outcome === "answered") {
    const { result } = payload;
    return (
      <div className="space-y-3">
        <p className="text-sm font-medium leading-relaxed text-white">
          {payload.narrative ?? payload.summary}
        </p>
        {payload.narrative && payload.summary && (
          <p className="text-xs text-slate-500">{payload.summary}</p>
        )}
        <ResultTable result={result} />
        {result.truncated && (
          <p className="text-xs text-slate-500">
            Showing the first {result.rows.length}. The full list is on the
            report.
          </p>
        )}
        {result.notes?.map((note) => (
          <p key={note} className="flex items-start gap-1.5 text-xs text-slate-500">
            <Info size={12} className="mt-0.5 shrink-0" /> {note}
          </p>
        ))}
        <div className="flex flex-wrap items-center justify-between gap-3">
          {result.href && (
            <Link
              to={result.href}
              className="inline-flex items-center gap-1 text-xs text-brand-200 hover:text-white"
            >
              Open the full report <ArrowRight size={12} />
            </Link>
          )}
          <details className="text-xs text-slate-500">
            <summary className="cursor-pointer select-none hover:text-slate-300">
              How this was worked out
            </summary>
            <p className="mt-1.5 max-w-xl leading-relaxed">{payload.how}</p>
          </details>
        </div>
      </div>
    );
  }

  if (outcome === "clarify") {
    return (
      <div className="space-y-3">
        <p className="flex items-start gap-2 text-sm text-slate-200">
          <HelpCircle size={15} className="mt-0.5 shrink-0 text-amber-300" />
          {payload.message}
        </p>
        {payload.options?.length > 0 && (
          <div className="flex flex-wrap gap-2">
            {payload.options.map((option) => (
              <button
                key={option}
                type="button"
                onClick={() => onOption(payload, option)}
                className="rounded-full border border-white/15 px-3 py-1.5 text-xs text-slate-200 transition-colors hover:bg-white/5"
              >
                {option}
              </button>
            ))}
          </div>
        )}
      </div>
    );
  }

  // unsupported, unavailable, error
  return (
    <div className="space-y-3">
      <p className="flex items-start gap-2 text-sm text-slate-300">
        <AlertTriangle size={15} className="mt-0.5 shrink-0 text-slate-400" />
        {payload.message}
      </p>
      {payload.suggestions?.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {payload.suggestions.map((s) => (
            <button
              key={s.operation}
              type="button"
              onClick={() => onSuggestion(s)}
              className="rounded-full border border-white/10 px-3 py-1.5 text-xs text-slate-300 transition-colors hover:bg-white/5"
            >
              {s.label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

/**
 * Who asked what, for roles with audit access.
 *
 * Collapsed by default and loaded only when opened: it is a review tool, not
 * something that belongs in the way of asking a question. Shows what was run
 * and whether the model's wording was accepted, never results - those are not
 * stored, deliberately.
 */
function QuestionLog() {
  const [open, setOpen] = useState(false);
  const [rows, setRows] = useState(null);

  useEffect(() => {
    if (!open || rows !== null) return undefined;
    let active = true;
    api
      .get("/api/assistant/log?perPage=25")
      .then(({ data }) => active && setRows(data.queries ?? []))
      .catch(() => active && setRows([]));
    return () => {
      active = false;
    };
  }, [open, rows]);

  const OUTCOME = {
    answered: "text-emerald-200",
    clarify: "text-amber-200",
    refused: "text-rose-200",
    error: "text-rose-200",
  };

  return (
    <details
      className="glass rounded-2xl p-4 text-sm"
      onToggle={(e) => setOpen(e.currentTarget.open)}
    >
      <summary className="cursor-pointer select-none text-slate-300 hover:text-white">
        Question log
      </summary>
      <p className="mt-2 text-xs text-slate-500">
        Everything asked here, by whom, and which report ran. Answers
        themselves are not kept.
      </p>
      {rows === null ? (
        <p className="mt-3 flex items-center gap-2 text-slate-500">
          <Loader2 size={13} className="animate-spin" /> Loading…
        </p>
      ) : rows.length === 0 ? (
        <p className="mt-3 text-slate-500">Nothing has been asked yet.</p>
      ) : (
        <div className="mt-3 overflow-x-auto">
          <table className="w-full min-w-[560px] text-xs">
            <thead>
              <tr className="border-b border-white/[0.07] text-left text-slate-500">
                <th className="pb-2 pr-3 font-medium">When</th>
                <th className="pb-2 pr-3 font-medium">Who</th>
                <th className="pb-2 pr-3 font-medium">Question</th>
                <th className="pb-2 pr-3 font-medium">Report</th>
                <th className="pb-2 font-medium">Outcome</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.id} className="border-b border-white/[0.04] last:border-0">
                  <td className="py-2 pr-3 text-slate-400">{formatDate(row.createdAt)}</td>
                  <td className="py-2 pr-3 text-slate-300">{row.user ?? "—"}</td>
                  <td className="max-w-[260px] truncate py-2 pr-3 text-slate-300" title={row.question ?? ""}>
                    {row.question ?? <span className="text-slate-500">suggested question</span>}
                  </td>
                  <td className="py-2 pr-3 font-mono text-slate-400">{row.operation ?? "—"}</td>
                  <td className={`py-2 ${OUTCOME[row.outcome] ?? "text-slate-300"}`}>
                    {row.outcome}
                    {row.narrativeRejected && (
                      <span className="ml-1 text-slate-500">
                        (wording discarded: {row.narrativeRejected.replace(/_/g, " ")})
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </details>
  );
}

export default function Assistant() {
  const { can, has } = useAuth();
  const locked = !has(PAYABLES);
  const allowed = can(PERMISSIONS.aiQuery);

  const [meta, setMeta] = useState(null);
  const [thread, setThread] = useState([]);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const bottomRef = useRef(null);

  const loadMeta = useCallback(() => {
    if (locked || !allowed) return undefined;
    let active = true;
    api
      .get("/api/assistant/operations")
      .then(({ data }) => active && setMeta(data))
      .catch(() => active && setMeta({ suggestions: [], freeText: false }));
    return () => {
      active = false;
    };
  }, [locked, allowed]);

  useEffect(loadMeta, [loadMeta]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [thread.length]);

  if (locked)
    return <UpgradePanel {...PAYABLES_COPY.assistant} icon={Sparkles} />;

  if (!allowed) {
    return (
      <div className="glass mx-auto max-w-xl rounded-2xl p-8 text-center">
        <Sparkles size={22} className="mx-auto text-slate-500" />
        <h1 className="mt-3 text-lg font-semibold text-white">
          The assistant isn&apos;t available to your role
        </h1>
        <p className="mt-2 text-sm text-slate-400">
          Ask an administrator if you need it. The same figures are on the
          Insights and Payables screens, which your role can open.
        </p>
      </div>
    );
  }

  // `asked` marks a typed question. Only those are sent back as history: a
  // suggestion ran a report directly and the model never saw it, so it is not
  // context a follow-up could be understood from.
  function add(label, payload, asked) {
    setThread((t) => [...t, { id: nextId++, label, payload, asked }]);
  }

  async function send(request, label, asked = false) {
    setBusy(true);
    setError(null);
    try {
      const { data } = await request();
      add(label, data, asked);
      loadMeta();
    } catch (err) {
      // Refusals the server explains (a held-back model, a failed lookup) come
      // back as a payload with an outcome; show those as an answer rather than
      // a red banner, because they are one.
      const body = err?.response?.data;
      if (body?.outcome) add(label, body, asked);
      else setError(apiError(err, "That didn't work."));
    } finally {
      setBusy(false);
    }
  }

  const history = thread
    .filter((entry) => entry.asked)
    .map((entry) => entry.label)
    .slice(-4);

  function ask(text) {
    const trimmed = text.trim();
    if (!trimmed || busy) return;
    setQuestion("");
    send(
      () => api.post("/api/assistant/ask", { question: trimmed, history }),
      trimmed,
      true,
    );
  }

  function suggest(suggestion) {
    if (busy) return;
    send(
      () => api.post("/api/assistant/run", { operation: suggestion.operation }),
      suggestion.label,
    );
  }

  function choose(payload, option) {
    if (busy) return;
    send(
      () =>
        api.post("/api/assistant/run", {
          operation: payload.operation.name,
          params: { ...(payload.params ?? {}), supplier: option },
        }),
      option,
    );
  }

  const suggestions = meta?.suggestions ?? [];
  const freeText = meta?.freeText;

  return (
    <div className="mx-auto flex max-w-4xl flex-col gap-5">
      <header>
        <h1 className="text-2xl font-semibold tracking-tight text-white">
          Ask your accounts
        </h1>
        <p className="mt-1 max-w-2xl text-sm text-slate-400">
          Ask about what you owe, who you spend with, what&apos;s late. Every
          figure comes straight from your own records — the assistant picks the
          right report and words the answer, and cannot make a number up.
        </p>
      </header>

      <section aria-label="Suggested questions">
        <div className="flex flex-wrap gap-2">
          {suggestions.map((s) => (
            <button
              key={s.operation}
              type="button"
              disabled={busy}
              onClick={() => suggest(s)}
              className="rounded-full border border-brand-400/25 bg-brand-500/[0.08] px-3.5 py-2 text-xs font-medium text-brand-100 transition-colors hover:bg-brand-500/15 disabled:opacity-50"
            >
              {s.label}
            </button>
          ))}
        </div>
        <p className="mt-2 text-[11px] text-slate-500">
          These run instantly and don&apos;t use the question allowance.
        </p>
      </section>

      <div className="min-h-[120px] space-y-4">
        {thread.length === 0 && (
          <p className="rounded-2xl border border-dashed border-white/10 p-6 text-center text-sm text-slate-500">
            Pick a question above, or type your own below.
          </p>
        )}

        {thread.map((entry) => (
          <div key={entry.id} className="space-y-2">
            <p className="ml-auto w-fit max-w-[85%] rounded-2xl rounded-br-md bg-brand-500/20 px-4 py-2 text-sm text-white">
              {entry.label}
            </p>
            <div className="glass rounded-2xl p-4 sm:p-5">
              <Answer entry={entry} onOption={choose} onSuggestion={suggest} />
            </div>
          </div>
        ))}

        {busy && (
          <p className="flex items-center gap-2 text-sm text-slate-500">
            <Loader2 size={14} className="animate-spin" /> Looking that up…
          </p>
        )}
        {error && (
          <p className="flex items-start gap-2 rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-sm text-rose-100">
            <AlertTriangle size={15} className="mt-0.5 shrink-0" /> {error}
          </p>
        )}
        <div ref={bottomRef} />
      </div>

      <form
        className="sticky bottom-0 -mx-1 bg-gradient-to-t from-ink-950 via-ink-950/95 to-transparent px-1 pb-1 pt-4"
        onSubmit={(e) => {
          e.preventDefault();
          ask(question);
        }}
      >
        <div className="flex gap-2">
          <input
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            disabled={!freeText || busy}
            maxLength={500}
            aria-label="Ask a question"
            placeholder={
              freeText
                ? "e.g. Which suppliers are we late paying?"
                : "Typing your own question isn't switched on here — use the suggestions above."
            }
            className="min-w-0 flex-1 rounded-xl border border-white/10 bg-ink-900/80 px-4 py-3 text-sm text-white placeholder:text-slate-600 focus:border-brand-400/50 focus:outline-none disabled:opacity-60"
          />
          <button
            type="submit"
            disabled={!freeText || busy || !question.trim()}
            className="inline-flex items-center gap-2 rounded-xl bg-brand-gradient px-4 py-3 text-sm font-medium text-white shadow-glow-sm transition-opacity disabled:opacity-40"
          >
            <Send size={15} /> Ask
          </button>
        </div>
        {freeText && meta?.dailyLimit && (
          <p className="mt-1.5 text-[11px] text-slate-500">
            {meta.askedToday} of {meta.dailyLimit} typed questions used today.
          </p>
        )}
      </form>

      {can(PERMISSIONS.auditRead) && <QuestionLog />}
    </div>
  );
}
