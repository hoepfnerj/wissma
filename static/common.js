// Shared helpers for student, teacher and admin pages.

import { LOCALE, t } from "/static/i18n.js";

export { LANG, LOCALE, t } from "/static/i18n.js";

export const LETTERS = "ABCDEF";

export function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[c]);
}

/** Escaped text with line breaks preserved. */
export function multiline(value) {
  return esc(value).replace(/\n/g, "<br>");
}

export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

export async function api(path, { method = "GET", body, token } = {}) {
  const headers = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (token) headers.Authorization = `Bearer ${token}`;
  const res = await fetch(path, {
    method, headers, body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) {
    let msg = t("err.status", { status: res.status });
    try { msg = (await res.json()).detail || msg; } catch { /* ignore */ }
    const err = new Error(typeof msg === "string" ? msg : t("err.invalid"));
    err.status = res.status;
    throw err;
  }
  return res.json();
}

export function toast(message, kind = "info") {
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

export function formatTime(ms) {
  const s = Math.max(0, Math.ceil(ms / 1000));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

export function formatDate(ms) {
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
export class LiveSocket {
  constructor(path, auth, { onMessage, onStatus }) {
    this.path = path;
    this.auth = auth;
    this.onMessage = onMessage;
    this.onStatus = onStatus || (() => {});
    this.retry = 0;
    this.stopped = false;
    this.ws = null;
    this.lastSeen = 0;
    this.connect();
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) this.ensure();
    });
    window.addEventListener("online", () => this.ensure());
    window.addEventListener("pageshow", () => this.ensure());
    this.heartbeat = setInterval(() => this.ping(), 8000);
  }

  connect() {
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

  schedule() {
    if (this.stopped) return;
    clearTimeout(this.reconnectTimer);
    const delay = Math.min(8000, 400 * 2 ** this.retry++);
    this.reconnectTimer = setTimeout(() => this.connect(), delay);
  }

  /** Reconnect immediately if the socket is not open (e.g. after wake-up). */
  ensure() {
    if (this.stopped) return;
    if (!this.ws || this.ws.readyState > 1) {
      this.retry = 0;
      this.connect();
    } else if (this.ws.readyState === 1) {
      this.ping();
    }
  }

  ping() {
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

  send(obj) {
    if (this.ws && this.ws.readyState === 1) {
      this.ws.send(JSON.stringify(obj));
      return true;
    }
    this.ensure();
    return false;
  }

  stop() {
    this.stopped = true;
    clearInterval(this.heartbeat);
    clearTimeout(this.reconnectTimer);
    if (this.ws) { const ws = this.ws; this.ws = null; ws.close(); }
  }
}

/** Keeps the screen on while a round is running (where supported). */
export class WakeLock {
  constructor() {
    this.lock = null;
    this.wanted = false;
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden && this.wanted) this.acquire();
    });
  }
  async acquire() {
    this.wanted = true;
    if (this.lock || !("wakeLock" in navigator)) return;
    try {
      this.lock = await navigator.wakeLock.request("screen");
      this.lock.addEventListener("release", () => { this.lock = null; });
    } catch { /* not allowed right now */ }
  }
  release() {
    this.wanted = false;
    if (this.lock) { this.lock.release().catch(() => {}); this.lock = null; }
  }
}

/** Local date as YYYY-MM-DD (offset in days from today). */
export function isoDay(offsetDays = 0) {
  const d = new Date();
  d.setDate(d.getDate() + offsetDays);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

/** "heute"/"today", "morgen", "gestern" or e.g. "Mo, 15.12.2026" for a YYYY-MM-DD date. */
export function dayLabel(iso) {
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
export function nextWorkdays(n = 5) {
  const out = [];
  for (let k = 0; out.length < n; k++) {
    const d = new Date();
    d.setDate(d.getDate() + k);
    if (d.getDay() !== 0 && d.getDay() !== 6) out.push(isoDay(k));
  }
  return out;
}

/** Short button label: "Heute", "Morgen" or e.g. "Fr 19.12." / "Fri 19/12" */
export function shortDayLabel(iso) {
  if (iso === isoDay(0)) return t("day.Today");
  if (iso === isoDay(1)) return t("day.Tomorrow");
  const [y, m, d] = iso.split("-").map(Number);
  const date = new Date(y, m - 1, d);
  const wd = date.toLocaleDateString(LOCALE, { weekday: "short" }).replace(".", "");
  return t("day.short", { wd, d: String(d).padStart(2, "0"), m: String(m).padStart(2, "0") });
}
