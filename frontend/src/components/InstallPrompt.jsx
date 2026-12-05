import { useState } from "react";
import { useLocation } from "react-router-dom";
import { FileText, Share, X } from "lucide-react";
import { bannerSnoozed, promptInstall, snoozeBanner, useInstall } from "@/lib/install";

/**
 * "Keep InvoiceParsed on your home screen": an installable web app instead of
 * a store app. Shown only inside the signed-in app, never once installed, and
 * "Not now" hides it for 30 days. It can always be found again under the
 * "Install app" link in the sidebar and in Settings.
 */
export function InstallPrompt() {
  const { pathname } = useLocation();
  const status = useInstall();
  const [gone, setGone] = useState(false);

  if (gone || bannerSnoozed() || !pathname.startsWith("/dashboard")) return null;
  if (status !== "ready" && status !== "ios") return null;

  const dismiss = () => {
    snoozeBanner();
    setGone(true);
  };

  return (
    <div
      role="region"
      aria-label="Install InvoiceParsed"
      className="fixed inset-x-3 bottom-3 z-40 mx-auto flex max-w-2xl items-center gap-3 rounded-2xl border border-white/10 bg-ink-900/95 p-3 shadow-2xl backdrop-blur sm:bottom-5"
    >
      <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-brand-gradient text-white">
        <FileText size={20} />
      </span>
      <div className="min-w-0 flex-1">
        <div className="text-sm font-semibold text-white">Keep InvoiceParsed on your home screen</div>
        <p className="text-xs text-slate-400">
          {status === "ready" ? (
            "Opens full screen from an icon, like an app — same account, nothing to download. Find it later under Install app."
          ) : (
            <>
              Tap <Share size={12} className="mx-0.5 inline align-[-2px]" /> Share, then{" "}
              <b className="font-medium text-slate-300">Add to Home Screen</b>.
            </>
          )}
        </p>
      </div>
      {status === "ready" && (
        <button
          type="button"
          onClick={async () => {
            await promptInstall();
            setGone(true);
          }}
          className="shrink-0 rounded-full bg-brand-500 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-400"
        >
          Install
        </button>
      )}
      <button
        type="button"
        onClick={dismiss}
        className="shrink-0 rounded-full px-2 py-2 text-xs font-medium text-slate-400 hover:text-white"
      >
        <span className="hidden sm:inline">Not now</span>
        <X size={16} className="sm:hidden" aria-label="Not now" />
      </button>
    </div>
  );
}
