// "Install as app" support shared by the student and teacher pages.
// Chrome (Android/desktop) installs with one tap via the browser's own prompt; iOS Safari has no
// such API, so callers show the "Share -> Add to Home Screen" steps instead.

interface InstallPromptEvent extends Event { prompt(): Promise<void> }

export const isIOS = /iPad|iPhone|iPod/.test(navigator.userAgent)
  || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
export const isStandalone = (navigator as Navigator & { standalone?: boolean }).standalone === true
  || matchMedia("(display-mode: standalone)").matches;

let prompt: InstallPromptEvent | null = null;
const listeners: (() => void)[] = [];
const changed = () => listeners.forEach((f) => f());

window.addEventListener("beforeinstallprompt", (e) => {
  e.preventDefault();
  prompt = e as InstallPromptEvent;
  changed();
});
window.addEventListener("appinstalled", () => { prompt = null; changed(); });

/** Is there something to offer? Never inside the installed app. */
export function installReady(): boolean {
  return !isStandalone && (prompt !== null || isIOS);
}

/** Called whenever installReady() may have changed (the browser fires its event late). */
export function onInstallChange(f: () => void): void { listeners.push(f); }

/** Starts the browser's install prompt. false = none available (iOS): show the steps instead. */
export async function triggerInstall(): Promise<boolean> {
  if (!prompt) return false;
  const p = prompt;
  prompt = null; // a prompt can be used once
  try { await p.prompt(); } finally { changed(); }
  return true;
}
