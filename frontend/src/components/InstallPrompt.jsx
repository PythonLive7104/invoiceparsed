import { useEffect, useState } from "react";
import { useLocation } from "react-router-dom";
import { FileText, Share, X } from "lucide-react";

const KEY = "ip.install.dismissed";
const SNOOZE_DAYS = 30;

function snoozed() {
  try {
    const at = Number(localStorage.getItem(KEY));
    return Boolean(at) && Date.now() - at < SNOOZE_DAYS * 864e5;
  } catch {
    return false;
  }
}

function alreadyInstalled() {
  return (
    window.matchMedia?.("(display-mode: standalone)").matches ||
    window.navigator.standalone === true
  );
}

function isIos() {
  return /iphone|ipad|ipod/i.test(window.navigator.userAgent);
}

/**
 * "Keep InvoiceParsed on your home screen": an installable web app instead of
 * a store app. Same account, nothing to download. Only shown inside the signed-in
 * app, never when already installed, and a "Not now" is remembered for 30 days.
 * Chrome/Edge/Android give a one-tap Install; iPhone has no such API, so it gets
 * the two-step Share > Add to Home Screen instruction.
 */
export function InstallPrompt() {
  const { pathname } = useLocation();
  const [event, setEvent] = useState(null);
  const [ios, setIos] = useState(false);
  const [hidden, setHidden] = useState(true);

  useEffect(() => {
    if (alreadyInstalled() || snoozed()) return undefined;
    const onPrompt = (e) => {
      e.preventDefault();
      setEvent(e);
      setHidden(false);
    };
    const onInstalled = () => setHidden(true);
    window.addEventListener("beforeinstallprompt", onPrompt);
    window.addEventListener("appinstalled", onInstalled);
    if (isIos()) {
      setIos(true);
      setHidden(false);
    }
    return () => {
      window.removeEventListener("beforeinstallprompt", onPrompt);
      window.removeEventListener("appinstalled", onInstalled);
    };
  }, []);

  const inApp = pathname.startsWith("/dashboard");
  if (hidden || !inApp || (!event && !ios)) return null;

  const dismiss = () => {
    try {
      localStorage.setItem(KEY, String(Date.now()));
    } catch {
      /* private mode: it will simply show again next visit */
    }
    setHidden(true);
  };

  const install = async () => {
    if (!event) return;
    event.prompt();
    try {
      await event.userChoice;
    } finally {
      setEvent(null);
      setHidden(true);
    }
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
          {event ? (
            "Opens full screen from an icon, like an app — same account, nothing to download."
          ) : (
            <>
              Tap <Share size={12} className="mx-0.5 inline align-[-2px]" /> Share, then{" "}
              <b className="font-medium text-slate-300">Add to Home Screen</b>.
            </>
          )}
        </p>
      </div>
      {event && (
        <button
          type="button"
          onClick={install}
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
