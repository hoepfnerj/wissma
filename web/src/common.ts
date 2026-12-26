// Shared helpers for student, teacher and admin pages.

import { LANG, LOCALE, setLang, t } from "./i18n";

export { LANG, LANGUAGE_NAMES, LOCALE, t } from "./i18n";

/** "Copy" icon for small icon buttons (class `copy-join` in common.css). */
export const COPY_ICON = `<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/></svg>`;

/** Page texts that live in the HTML shell and follow the language. */
function syncShell(): void {
  document.documentElement.lang = LANG;
  const offline = document.querySelector("#offline");
  if (offline) offline.textContent = t("page.offline");
  const titleKey = document.body.dataset.titleKey;
  if (titleKey) document.title = t(titleKey);
}

/** Start with the language this page showed last time (`key` in localStorage),
 * so there is no flash of the wrong language before the server answers. */
export function restoreLang(key: string): void {
  try { setLang(localStorage.getItem(key)); } catch { /* storage not available */ }
  syncShell();
}

/** The server told the school's language: switch to it and remember it.
 * Returns true if the language changed (the caller re-renders). */
export function applyLang(lang: string | undefined, key: string): boolean {
  if (!lang) return false;
  try { localStorage.setItem(key, lang); } catch { /* storage not available */ }
  const changed = setLang(lang);
  if (changed) syncShell();
  return changed;
}

export const LETTERS = "ABCDEF";

const HTML_ESCAPES: Record<string, string> = {
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
};

export function esc(value: unknown): string {
  return String(value ?? "").replace(/[&<>"']/g, (c) => HTML_ESCAPES[c]);
}

/** Escaped text with line breaks preserved. */
export function multiline(value: unknown): string {
  return esc(value).replace(/\n/g, "<br>");
}

/** Element lookup; the pages are static, so a missing element is a programming error. */
export const $ = <T extends Element = HTMLElement>(sel: string, root: ParentNode = document): T =>
  root.querySelector<T>(sel) as T;
export const $$ = <T extends Element = HTMLElement>(sel: string, root: ParentNode = document): T[] =>
  [...root.querySelectorAll<T>(sel)];

/** Error of a failed API call; `status` is the HTTP status code. */
export class ApiError extends Error {
  constructor(message: string, public status: number) {
    super(message);
  }
}

interface ApiOptions {
  method?: string;
  body?: unknown;
  token?: string | null;
}

export async function api<T = any>(path: string, { method = "GET", body, token }: ApiOptions = {}): Promise<T> {
  // X-Lang: error texts of requests without a signed-in teacher follow the page
  const headers: Record<string, string> = { "X-Lang": LANG };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (token) headers.Authorization = `Bearer ${token}`;
  const res = await fetch(path, {
    method, headers, body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) {
    let msg = t("err.status", { status: res.status });
    try { msg = (await res.json()).detail || msg; } catch { /* ignore */ }
    throw new ApiError(typeof msg === "string" ? msg : t("err.invalid"), res.status);
  }
  return res.json();
}

export function toast(message: string, kind: "info" | "ok" | "error" = "info"): void {
  let box = $("#toasts");
  if (!box) {
    box = document.createElement("div");
    box.id = "toasts";
    document.body.appendChild(box);
  }
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.textContent = message;
  box.appendChild(el);
  setTimeout(() => el.classList.add("hide"), 3200);
  setTimeout(() => el.remove(), 3700);
}

// Event handlers are async and don't catch failed API calls themselves:
// show those errors instead of failing silently. (401 is handled by the
// pages themselves: re-registration or sign-out.)
window.addEventListener("unhandledrejection", (e: PromiseRejectionEvent) => {
  const err = e.reason;
  if (err instanceof ApiError && err.status === 401) return;
  toast(err instanceof Error && err.message ? err.message : t("err.generic"), "error");
});

export function formatTime(ms: number): string {
  const s = Math.max(0, Math.ceil(ms / 1000));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

export function formatDate(ms: number): string {
  return new Date(ms).toLocaleString(LOCALE, {
    weekday: "short", day: "2-digit", month: "2-digit", year: "numeric",
    hour: "2-digit", minute: "2-digit",
  });
}

/**
 * WebSocket that authenticates with its first message, reconnects with
 * backoff, detects dead connections via ping/pong and reconnects as soon as
 * an iPad wakes up or the app comes back to the foreground.
 */
export interface LiveSocketHandlers {
  onMessage: (msg: any) => void;
  onStatus?: (online: boolean) => void;
}

export class LiveSocket {
  private retry = 0;
  private stopped = false;
  private ws: WebSocket | null = null;
  private lastSeen = 0;
  private heartbeat: ReturnType<typeof setInterval>;
  private reconnectTimer: ReturnType<typeof setTimeout> | undefined;
  private onMessage: (msg: any) => void;
  private onStatus: (online: boolean) => void;

  constructor(private path: string, private auth: unknown, { onMessage, onStatus }: LiveSocketHandlers) {
    this.onMessage = onMessage;
    this.onStatus = onStatus || (() => {});
    this.connect();
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) this.ensure();
    });
    window.addEventListener("online", () => this.ensure());
    window.addEventListener("pageshow", () => this.ensure());
    this.heartbeat = setInterval(() => this.ping(), 8000);
  }

  private connect(): void {
    if (this.stopped) return;
    clearTimeout(this.reconnectTimer);
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}${this.path}`);
    this.ws = ws;
    ws.onopen = () => {
      ws.send(JSON.stringify({ auth: this.auth }));
      this.retry = 0;
      this.lastSeen = Date.now();
      this.onStatus(true);
    };
    ws.onmessage = (e) => {
      this.lastSeen = Date.now();
      let msg;
      try { msg = JSON.parse(e.data); } catch { return; }
      if (msg.type === "pong") return;
      this.onMessage(msg);
    };
    ws.onclose = () => {
      if (this.ws !== ws) return;
      this.ws = null;
      this.onStatus(false);
      this.schedule();
    };
    ws.onerror = () => { try { ws.close(); } catch { /* ignore */ } };
  }

  private schedule(): void {
    if (this.stopped) return;
    clearTimeout(this.reconnectTimer);
    // Exponential backoff (400 ms … 8 s) with jitter, so a whole class of iPads does not
    // reconnect in lockstep after a server restart.
    const cap = Math.min(8000, 400 * 2 ** this.retry++);
    const delay = cap * (0.5 + Math.random() / 2);
    this.reconnectTimer = setTimeout(() => this.connect(), delay);
  }

  /** Reconnect immediately if the socket is not open (e.g. after wake-up). */
  ensure(): void {
    if (this.stopped) return;
    if (!this.ws || this.ws.readyState > 1) {
      this.retry = 0;
      this.connect();
    } else if (this.ws.readyState === 1) {
      this.ping();
    }
  }

  private ping(): void {
    const ws = this.ws;
    if (!ws || ws.readyState !== 1) return;
    if (Date.now() - this.lastSeen > 20000) {
      // No answer for too long: assume the connection is dead.
      this.ws = null;
      try { ws.close(); } catch { /* ignore */ }
      this.onStatus(false);
      this.connect();
      return;
    }
    ws.send(JSON.stringify({ cmd: "ping" }));
  }

  send(obj: unknown): boolean {
    if (this.ws && this.ws.readyState === 1) {
      this.ws.send(JSON.stringify(obj));
      return true;
    }
    this.ensure();
    return false;
  }

  stop(): void {
    this.stopped = true;
    clearInterval(this.heartbeat);
    clearTimeout(this.reconnectTimer);
    if (this.ws) { const ws = this.ws; this.ws = null; ws.close(); }
  }
}

/** Keeps the screen on while a round is running (where supported). */
export class WakeLock {
  private lock: WakeLockSentinel | null = null;
  private wanted = false;

  constructor() {
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden && this.wanted) this.acquire();
    });
  }
  async acquire(): Promise<void> {
    this.wanted = true;
    if (this.lock || !("wakeLock" in navigator)) return;
    try {
      this.lock = await navigator.wakeLock.request("screen");
      this.lock.addEventListener("release", () => { this.lock = null; });
    } catch { /* not allowed right now */ }
  }
  release(): void {
    this.wanted = false;
    if (this.lock) { this.lock.release().catch(() => {}); this.lock = null; }
  }
}

/** Local date as YYYY-MM-DD (offset in days from today). */
export function isoDay(offsetDays = 0): string {
  const d = new Date();
  d.setDate(d.getDate() + offsetDays);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

/** "heute"/"today", "morgen", "gestern" or e.g. "Mo, 15.12.2026" for a YYYY-MM-DD date. */
export function dayLabel(iso: string | null | undefined): string {
  if (!iso) return "";
  if (iso === isoDay(0)) return t("day.today");
  if (iso === isoDay(1)) return t("day.tomorrow");
  if (iso === isoDay(-1)) return t("day.yesterday");
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString(LOCALE, {
    weekday: "short", day: "2-digit", month: "2-digit", year: "numeric",
  });
}

/** The next `n` working days (Mon–Fri) as YYYY-MM-DD, starting today. */
export function nextWorkdays(n = 5): string[] {
  const out: string[] = [];
  for (let k = 0; out.length < n; k++) {
    const d = new Date();
    d.setDate(d.getDate() + k);
    if (d.getDay() !== 0 && d.getDay() !== 6) out.push(isoDay(k));
  }
  return out;
}

/** Short button label: "Heute", "Morgen" or e.g. "Fr 19.12." / "Fri 19/12" */
export function shortDayLabel(iso: string): string {
  if (iso === isoDay(0)) return t("day.Today");
  if (iso === isoDay(1)) return t("day.Tomorrow");
  const [y, m, d] = iso.split("-").map(Number);
  const date = new Date(y, m - 1, d);
  const wd = date.toLocaleDateString(LOCALE, { weekday: "short" }).replace(".", "");
  return t("day.short", { wd, d: String(d).padStart(2, "0"), m: String(m).padStart(2, "0") });
}
