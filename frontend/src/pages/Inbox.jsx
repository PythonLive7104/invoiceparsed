import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertTriangle,
  Check,
  Copy,
  Inbox as InboxIcon,
  Loader2,
  Mail,
  Plus,
  RefreshCw,
  ShieldAlert,
  Trash2,
} from "lucide-react";
import { api, apiError } from "@/lib/api";
import { Button } from "@/components/ui/Button";
import { useAuth } from "@/lib/auth.jsx";
import { PERMISSIONS } from "@/lib/permissions";
import { cn, formatDate } from "@/lib/utils";
import {
  PAYABLES,
  PAYABLES_COPY,
  UpgradePanel,
} from "@/components/dashboard/UpgradePanel";

/**
 * The address suppliers email invoices to, who may use it, and what arrived.
 *
 * Opens on the quarantine, because that is the work. A log that opens on
 * everything processed hides the three messages nobody has looked at, and the
 * first legitimate supplier to email you is always unlisted.
 *
 * Two things are stated plainly rather than implied:
 *
 * - The inbox is **off** until somebody turns it on, and the screen says so
 *   next to the switch rather than letting an address look live when it is
 *   not.
 * - Releasing a held message **allows the sender**; it does not resurrect the
 *   documents, because attachments are never stored. Pretending otherwise
 *   would have somebody waiting for invoices that are never going to appear.
 */

const STATUS_STYLE = {
  processed: { label: "Processed", tone: "border-emerald-500/25 bg-emerald-500/[0.07] text-emerald-200" },
  quarantined: { label: "Held", tone: "border-amber-500/30 bg-amber-500/10 text-amber-200" },
  rejected: { label: "Refused", tone: "border-rose-500/30 bg-rose-500/10 text-rose-200" },
  no_attachments: { label: "Nothing attached", tone: "border-white/15 bg-white/[0.05] text-slate-300" },
};

const FILTERS = [
  ["quarantined", "Held"],
  ["processed", "Processed"],
  ["rejected", "Refused"],
  ["no_attachments", "Nothing attached"],
  ["all", "Everything"],
];

export default function Inbox() {
  const { can, has } = useAuth();
  const locked = !has(PAYABLES);
  const canConfigure = can(PERMISSIONS.organizationSettings);

  const [settings, setSettings] = useState(null);
  const [configured, setConfigured] = useState(true);
  const [senders, setSenders] = useState([]);
  const [messages, setMessages] = useState(null);
  const [status, setStatus] = useState("quarantined");
  const [pattern, setPattern] = useState("");
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);

  const load = useCallback(() => {
    if (locked) return undefined;
    let active = true;
    api
      .get("/api/inbound/settings")
      .then(({ data }) => {
        if (!active) return;
        setSettings(data.settings);
        setConfigured(data.configured);
      })
      .catch(() => {});
    api
      .get("/api/inbound/senders")
      .then(({ data }) => active && setSenders(data.senders))
      .catch(() => {});
    api
      .get(`/api/inbound/messages?status=${status}&perPage=50`)
      .then(({ data }) => active && setMessages(data.messages))
      .catch(() => active && setMessages([]));
    return () => {
      active = false;
    };
  }, [locked, status]);

  useEffect(load, [load]);

  if (locked) return <UpgradePanel {...PAYABLES_COPY.inbox} icon={InboxIcon} />;

  async function act(key, request, message) {
    setBusy(key);
    setError(null);
    setNotice(null);
    try {
      const result = await request();
      if (message) setNotice(typeof message === "function" ? message(result) : message);
      load();
    } catch (err) {
      setError(apiError(err, "That didn't work."));
    } finally {
      setBusy(null);
    }
  }

  function copyAddress() {
    if (!settings?.address) return;
    navigator.clipboard?.writeText(settings.address).then(
      () => setNotice("Address copied."),
      () => setNotice(settings.address),
    );
  }

  const rows = messages ?? [];

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-2xl font-semibold tracking-tight text-white">
          Invoice inbox
        </h1>
        <p className="mt-1 max-w-3xl text-sm text-slate-400">
          Give suppliers an address to email invoices to, or forward them
          yourself. Anything from a sender you have approved goes straight into
          extraction; anything else is held for you to look at.
        </p>
      </header>

      {error && (
        <div className="flex items-start gap-2 rounded-xl border border-rose-500/30 bg-rose-500/10 p-4 text-sm text-rose-100">
          <AlertTriangle size={16} className="mt-0.5 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {notice && (
        <p className="rounded-xl border border-emerald-500/25 bg-emerald-500/10 px-4 py-3 text-sm text-emerald-100">
          {notice}
        </p>
      )}

      {/* The address, and whether it is actually live. */}
      <section className="glass rounded-2xl p-5 sm:p-6">
        {settings === null ? (
          <p className="flex items-center gap-2 text-sm text-slate-500">
            <Loader2 size={14} className="animate-spin" /> Loading…
          </p>
        ) : (
          <>
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div className="min-w-0">
                <h2 className="flex items-center gap-2 text-sm font-semibold text-white">
                  <Mail size={15} className="text-brand-300" /> Your address
                </h2>
                <p
                  className="mt-2 break-all font-mono text-sm text-brand-100"
                  data-testid="intake-address"
                >
                  {settings.address}
                </p>
                <p className="mt-2 text-xs text-slate-500">
                  Nobody can guess this, but it will get forwarded and pasted
                  into supplier portals — which is why the sender list below
                  matters more than the address does.
                </p>
              </div>
              <div className="flex flex-wrap gap-2">
                <Button size="sm" variant="secondary" onClick={copyAddress}>
                  <Copy size={14} /> Copy
                </Button>
                {canConfigure && (
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={busy === "rotate"}
                    onClick={() =>
                      act(
                        "rotate",
                        () => api.post("/api/inbound/settings/rotate"),
                        "New address issued. The old one stops working now.",
                      )
                    }
                  >
                    {busy === "rotate" ? (
                      <Loader2 size={14} className="animate-spin" />
                    ) : (
                      <RefreshCw size={14} />
                    )}
                    New address
                  </Button>
                )}
              </div>
            </div>

            {!configured && (
              <p className="mt-4 flex items-start gap-2 rounded-lg border border-amber-500/25 bg-amber-500/[0.08] px-3 py-2 text-xs leading-relaxed text-amber-100">
                <ShieldAlert size={14} className="mt-0.5 shrink-0" />
                Inbound mail is not wired up on this deployment yet, so this
                address will not receive anything. Ask whoever runs the server
                to set the inbound mail domain and signing secret.
              </p>
            )}

            <div className="mt-5 grid gap-3 sm:grid-cols-2">
              <button
                type="button"
                disabled={!canConfigure || busy === "toggle"}
                onClick={() =>
                  act("toggle", () =>
                    api.put("/api/inbound/settings", {
                      enabled: !settings.enabled,
                    }),
                  )
                }
                className={cn(
                  "flex items-start gap-3 rounded-xl border p-4 text-left transition-colors disabled:opacity-60",
                  settings.enabled
                    ? "border-emerald-500/25 bg-emerald-500/[0.07]"
                    : "border-white/[0.07] bg-white/[0.02] hover:border-white/15",
                )}
              >
                <span
                  className={cn(
                    "mt-0.5 grid h-5 w-9 shrink-0 place-items-center rounded-full transition-colors",
                    settings.enabled ? "bg-emerald-500/80" : "bg-white/10",
                  )}
                >
                  <span
                    className={cn(
                      "block h-4 w-4 rounded-full bg-white transition-transform",
                      settings.enabled ? "translate-x-2" : "-translate-x-2",
                    )}
                  />
                </span>
                <span className="min-w-0">
                  <span className="block text-sm font-medium text-white">
                    {settings.enabled ? "Accepting mail" : "Not accepting mail"}
                  </span>
                  <span className="mt-0.5 block text-xs leading-relaxed text-slate-400">
                    Off until you turn it on. An address that accepts documents
                    before anybody has decided who may send them is not
                    something to have switched on by default.
                  </span>
                </span>
              </button>

              <button
                type="button"
                disabled={!canConfigure || busy === "trust"}
                onClick={() =>
                  act("trust", () =>
                    api.put("/api/inbound/settings", {
                      trustKnownSuppliers: !settings.trustKnownSuppliers,
                    }),
                  )
                }
                className={cn(
                  "flex items-start gap-3 rounded-xl border p-4 text-left transition-colors disabled:opacity-60",
                  settings.trustKnownSuppliers
                    ? "border-brand-400/25 bg-brand-500/[0.07]"
                    : "border-white/[0.07] bg-white/[0.02] hover:border-white/15",
                )}
              >
                <span
                  className={cn(
                    "mt-0.5 grid h-5 w-9 shrink-0 place-items-center rounded-full transition-colors",
                    settings.trustKnownSuppliers ? "bg-brand-500/80" : "bg-white/10",
                  )}
                >
                  <span
                    className={cn(
                      "block h-4 w-4 rounded-full bg-white transition-transform",
                      settings.trustKnownSuppliers
                        ? "translate-x-2"
                        : "-translate-x-2",
                    )}
                  />
                </span>
                <span className="min-w-0">
                  <span className="block text-sm font-medium text-white">
                    Trust suppliers you already have on record
                  </span>
                  <span className="mt-0.5 block text-xs leading-relaxed text-slate-400">
                    An address matching a supplier&apos;s recorded email is
                    accepted without listing it separately.
                  </span>
                </span>
              </button>
            </div>

            {canConfigure && (
              <div className="mt-3 flex flex-wrap items-center gap-2 text-xs text-slate-400">
                <span>Mail from an unlisted sender is</span>
                {["quarantine", "reject"].map((option) => (
                  <button
                    key={option}
                    type="button"
                    onClick={() =>
                      act("action", () =>
                        api.put("/api/inbound/settings", {
                          unknownSenderAction: option,
                        }),
                      )
                    }
                    className={cn(
                      "rounded-md border px-2 py-1 transition-colors",
                      settings.unknownSenderAction === option
                        ? "border-brand-400/40 bg-brand-500/15 text-brand-100"
                        : "border-white/10 text-slate-400 hover:bg-white/5",
                    )}
                  >
                    {option === "quarantine" ? "held for review" : "refused"}
                  </button>
                ))}
              </div>
            )}
          </>
        )}
      </section>

      {/* Who may use it. */}
      <section className="glass rounded-2xl p-5 sm:p-6">
        <h2 className="text-sm font-semibold text-white">Allowed senders</h2>
        <p className="mt-1 text-xs text-slate-400">
          An address, or <span className="font-mono">@domain</span> for a whole
          company. Blocking one address inside an allowed domain works too.
        </p>

        {canConfigure && (
          <form
            className="mt-4 flex flex-wrap gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              if (!pattern.trim()) return;
              act(
                "add-sender",
                () =>
                  api.post("/api/inbound/senders", { pattern: pattern.trim() }),
                "Sender allowed.",
              ).then(() => setPattern(""));
            }}
          >
            <input
              value={pattern}
              onChange={(e) => setPattern(e.target.value)}
              placeholder="accounts@supplier.com or @supplier.com"
              className="min-w-[240px] flex-1 rounded-lg border border-white/10 bg-ink-950/60 px-3 py-2 text-sm text-white placeholder:text-slate-600 focus:border-brand-400/50 focus:outline-none"
            />
            <Button size="sm" type="submit" disabled={busy === "add-sender"}>
              {busy === "add-sender" ? (
                <Loader2 size={14} className="animate-spin" />
              ) : (
                <Plus size={14} />
              )}
              Allow
            </Button>
          </form>
        )}

        {senders.length === 0 ? (
          <p className="mt-4 text-sm text-slate-500">
            Nobody is on the list, so everything that arrives will be held.
          </p>
        ) : (
          <ul className="mt-4 flex flex-wrap gap-2">
            {senders.map((sender) => (
              <li
                key={sender.id}
                className={cn(
                  "inline-flex items-center gap-2 rounded-full border px-3 py-1.5 text-xs",
                  sender.kind === "blocked"
                    ? "border-rose-500/30 bg-rose-500/10 text-rose-200"
                    : "border-white/10 bg-white/[0.04] text-slate-200",
                )}
              >
                <span className="font-mono">{sender.pattern}</span>
                {sender.kind === "blocked" && <span>blocked</span>}
                {canConfigure && (
                  <button
                    type="button"
                    aria-label={`Remove ${sender.pattern}`}
                    disabled={busy === sender.id}
                    onClick={() =>
                      act(sender.id, () =>
                        api.delete(`/api/inbound/senders/${sender.id}`),
                      )
                    }
                    className="text-slate-500 transition-colors hover:text-rose-300"
                  >
                    <Trash2 size={12} />
                  </button>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>

      {/* What arrived. */}
      <section className="glass rounded-2xl p-5 sm:p-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-sm font-semibold text-white">What arrived</h2>
          <div className="flex flex-wrap gap-1.5">
            {FILTERS.map(([value, label]) => (
              <button
                key={value}
                type="button"
                onClick={() => setStatus(value)}
                className={cn(
                  "rounded-md px-2.5 py-1 text-xs transition-colors",
                  status === value
                    ? "bg-brand-500/20 text-white"
                    : "text-slate-400 hover:bg-white/5 hover:text-slate-200",
                )}
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        {messages === null ? (
          <p className="mt-4 flex items-center gap-2 text-sm text-slate-500">
            <Loader2 size={14} className="animate-spin" /> Loading…
          </p>
        ) : rows.length === 0 ? (
          <p className="mt-4 text-sm text-slate-500">
            {status === "quarantined"
              ? "Nothing is waiting for review."
              : "Nothing here."}
          </p>
        ) : (
          <ul className="mt-4 space-y-2">
            {rows.map((row) => {
              const style = STATUS_STYLE[row.status] ?? STATUS_STYLE.rejected;
              return (
                <li
                  key={row.id}
                  className="rounded-xl border border-white/[0.07] bg-white/[0.02] p-4"
                >
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="truncate text-sm font-medium text-white">
                          {row.subject || "(no subject)"}
                        </span>
                        <span
                          className={cn(
                            "rounded-full border px-2 py-0.5 text-[10px] font-medium",
                            style.tone,
                          )}
                        >
                          {style.label}
                        </span>
                      </div>
                      <p className="mt-1 text-xs text-slate-400">
                        from <span className="font-mono">{row.from || "unknown"}</span>
                        {" · "}
                        {formatDate(row.receivedAt)}
                        {row.attachmentCount > 0 &&
                          ` · ${row.acceptedCount}/${row.attachmentCount} attachment${
                            row.attachmentCount === 1 ? "" : "s"
                          } used`}
                      </p>
                      {row.reason && (
                        <p className="mt-1.5 text-xs leading-relaxed text-slate-500">
                          {row.reason}
                        </p>
                      )}
                      {row.attachments.length > 0 && (
                        <p className="mt-1.5 flex flex-wrap gap-1.5">
                          {row.attachments.map((name) => (
                            <span
                              key={name}
                              className="rounded bg-white/[0.05] px-1.5 py-0.5 font-mono text-[10px] text-slate-400"
                            >
                              {name}
                            </span>
                          ))}
                        </p>
                      )}
                      {row.released && (
                        <p className="mt-1.5 flex items-center gap-1.5 text-[11px] text-emerald-200/80">
                          <Check size={11} /> Sender allowed by{" "}
                          {row.releasedBy ?? "an administrator"}
                        </p>
                      )}
                    </div>

                    {row.status === "quarantined" && !row.released && canConfigure && (
                      <button
                        type="button"
                        disabled={busy === row.id}
                        onClick={() =>
                          act(
                            row.id,
                            () =>
                              api.post(`/api/inbound/messages/${row.id}/release`),
                            (result) => result?.data?.note,
                          )
                        }
                        className="inline-flex shrink-0 items-center gap-1.5 rounded-md border border-white/15 px-2.5 py-1.5 text-xs font-medium text-slate-200 transition-colors hover:bg-white/5 disabled:opacity-50"
                      >
                        {busy === row.id ? (
                          <Loader2 size={12} className="animate-spin" />
                        ) : (
                          <Check size={12} />
                        )}
                        Allow this sender
                      </button>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
        )}

        <p className="mt-4 text-xs text-slate-500">
          Allowing a sender means their next message is processed. It cannot
          recover a held message&apos;s attachments — those are never stored —
          so ask the supplier to resend.{" "}
          <Link to="/dashboard/history" className="text-brand-200 underline">
            Processed documents appear in history
          </Link>
          .
        </p>
      </section>
    </div>
  );
}
