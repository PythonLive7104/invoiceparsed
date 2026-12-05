import { useSyncExternalStore } from "react";

/**
 * Install-as-app state, shared by the banner, the sidebar link and Settings.
 *
 * The browser fires `beforeinstallprompt` once, early, and never again, so it
 * is captured here at import time (main.jsx imports this file) and held for
 * whichever component asks later. Dismissing the banner hides only the banner;
 * the install stays reachable from the sidebar and Settings.
 */
const KEY = "ip.install.dismissed";
const SNOOZE_DAYS = 30;

let deferred = null;
let installed = false;
const listeners = new Set();
const emit = () => listeners.forEach((l) => l());

function standalone() {
  return (
    window.matchMedia?.("(display-mode: standalone)").matches ||
    window.navigator.standalone === true
  );
}

if (typeof window !== "undefined") {
  installed = standalone();
  window.addEventListener("beforeinstallprompt", (e) => {
    e.preventDefault();
    deferred = e;
    emit();
  });
  window.addEventListener("appinstalled", () => {
    installed = true;
    deferred = null;
    emit();
  });
}

const ios = () =>
  typeof window !== "undefined" && /iphone|ipad|ipod/i.test(window.navigator.userAgent);

export function bannerSnoozed() {
  try {
    const at = Number(localStorage.getItem(KEY));
    return Boolean(at) && Date.now() - at < SNOOZE_DAYS * 864e5;
  } catch {
    return false;
  }
}

export function snoozeBanner() {
  try {
    localStorage.setItem(KEY, String(Date.now()));
  } catch {
    /* private mode: the banner simply shows again next visit */
  }
  emit();
}

export async function promptInstall() {
  if (!deferred) return;
  const e = deferred;
  deferred = null;
  emit();
  e.prompt();
  await e.userChoice;
}

// "ready" one-tap, "ios" manual steps, "installed", or "unavailable" (the
// browser offers no install, e.g. Firefox desktop).
function status() {
  if (installed) return "installed";
  if (deferred) return "ready";
  if (ios()) return "ios";
  return "unavailable";
}

const subscribe = (l) => {
  listeners.add(l);
  return () => listeners.delete(l);
};

export function useInstall() {
  return useSyncExternalStore(subscribe, status, () => "unavailable");
}
