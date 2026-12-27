import type { BoardRow, PendingAnswer, StudentDevice, StudentMessage, StudentState } from "./student-types";
import { installReady, isIOS, isStandalone, onInstallChange, triggerInstall } from "./install";
import { $, ApiError, LETTERS, LiveSocket, WakeLock, api, applyLang, esc, formatTime, multiline, restoreLang, t, toast } from "./common";

const DEVICE_KEY = "wissma.device";
const LANG_KEY = "wissma.lang.student";
restoreLang(LANG_KEY); // language of the school the iPad was in last time
const app = $("#app");
const modal = $("#modal");
const wake = new WakeLock();

let device: StudentDevice | null = loadDevice();
let state: StudentState | null = null;
let socket: LiveSocket | null = null;
let pending: PendingAnswer | null = null; // answer not yet confirmed by the server
let deadline = 0;   // local clock time when the round ends
let ticker: ReturnType<typeof setInterval> | undefined;
let offlineTimer: ReturnType<typeof setTimeout> | undefined;
const RECAP_MS = 15000;  // how long the end-of-lesson summary stays
let recapDone = 0;       // id of the lesson whose summary was dismissed / timed out
let recapTimer: ReturnType<typeof setTimeout> | undefined;
let recapShown = 0;      // id of the lesson whose timeout is running

let showRecoveryNext = false; // a new identity was just made: show its recovery code
function showPendingRecovery(): void {
  if (!showRecoveryNext) return;
  showRecoveryNext = false;
  void openRecoveryDialog(); // right away, so the student writes it down while it is new
}

function saveDevice(): void {
  localStorage.setItem(DEVICE_KEY, JSON.stringify(device));
}

function loadDevice(): StudentDevice | null {
  try { return JSON.parse(localStorage.getItem(DEVICE_KEY) as string); } catch { return null; }
}


function joinCodeFromUrl(): string | null {
  const m = location.pathname.match(/^\/(?:join|j)\/([A-Za-z0-9]{3,8})$/);
  if (m) return m[1].toUpperCase();
  const q = new URLSearchParams(location.search).get("join");
  return q ? q.toUpperCase() : null;
}

// ------------------------------------------------------------------ setup
// A device (nickname + icon) is only created by the server when the iPad joins its first
// course successfully; opening the start page alone creates nothing.
async function join(code: string, { quiet = false, announce = true }: { quiet?: boolean; announce?: boolean } = {}): Promise<boolean> {
  code = code.toUpperCase().replace(/[^A-Z0-9]/g, "");
  try {
    const res = await api<{ course: string; device?: StudentDevice & { recovery_code: string } }>("/api/device/join", {
      method: "POST", body: { id: device?.id, secret: device?.secret, code },
    });
    if (res.device) { // first course: the server just created this iPad's identity
      const { recovery_code: recovery, ...identity } = res.device;
      device = { ...identity, recovery };
      saveDevice();
    }
    localStorage.setItem(`wissma.joined.${code}`, "1");
    if (announce) toast(t("s.joined", { name: res.course }), "ok");
    if (!socket) connect();
    if (res.device) showRecoveryNext = true; // the caller shows it once its own dialog is closed
    return true;
  } catch (err) {
    const e = err as ApiError;
    if (e.status === 401 && device) { // device unknown on the server (e.g. after a reset)
      resetDevice();
      return join(code, { quiet, announce });
    }
    if (!quiet || e.status === 404) toast(e.message, "error");
    return false;
  }
}

function resetDevice() {
  localStorage.removeItem(DEVICE_KEY);
  device = null;
}

function connect(): void {
  socket = new LiveSocket("/ws/student", { id: device!.id, secret: device!.secret }, {
    onMessage: async (msg: StudentMessage) => {
      if (msg.type === "error" && msg.code === "auth") {
        socket!.stop();
        socket = null;
        resetDevice(); // unknown to the server: back to the start page, a new course join makes a new device
        renderLanding();
        return;
      }
      if (msg.type === "state") onState(msg);
    },
    onStatus: (online: boolean) => {
      clearTimeout(offlineTimer);
      if (online) $("#offline").classList.add("hidden");
      else offlineTimer = setTimeout(() => $("#offline").classList.remove("hidden"), 1500);
    },
  });
}

// ---------------------------------------------------------------- new release
// The server reports the release id of its frontend. If this page is older (the iPad kept the
// app in memory across a deploy), reload it – but only while waiting, never during a question.
const myVersion = document.querySelector<HTMLMetaElement>('meta[name="wissma-version"]')?.content || "";

function maybeReload(): void {
  const v = state?.version;
  if (!myVersion || !v || v === myVersion) return;
  const recapOn = state!.recap && state!.recap.id !== recapDone;
  const waiting = (state!.phase === "lobby" || state!.phase === "idle") && !recapOn;
  if (!waiting || pending) return;
  const last = Number(sessionStorage.getItem("wissma.reloaded") || 0);
  if (Date.now() - last < 60000) return; // never loop
  sessionStorage.setItem("wissma.reloaded", String(Date.now()));
  location.reload();
}

function onState(msg: StudentState): void {
  state = msg;
  applyLang(msg.lang, LANG_KEY); // the school's language; render() below uses it
  const r = state.round;
  if (pending) {
    if (!r || r.id !== pending.round_id || state.phase !== "open") pending = null;
    else if (r.my_answer === pending.option) pending = null;
    else socket!.send({ cmd: "answer", ...pending }); // e.g. sent while offline
  }
  if (state.phase === "open") {
    deadline = Date.now() + state.remaining_ms!;
    wake.acquire();
  } else {
    wake.release();
  }
  render();
  maybeReload();
}

// ------------------------------------------------------------------ render
function header(): string {
  const me = state?.me || device!;
  const course = state?.course ? `<span>· ${esc(state.course)}</span>` : "";
  const school = state?.school ? `<span class="school">${esc(state.school)}</span>` : "";
  return `<div class="top"><span class="me">${esc(me.emoji)} ${esc(me.nickname)}</span>${course}${school}</div>`;
}

function render(): void {
  clearInterval(ticker);
  if (!state) return;
  landing = false;
  // The lesson summary is shown while waiting (idle, or the lobby of another lesson the student
  // returned to); a question that opens meanwhile takes priority and consumes the summary.
  const waiting = state.phase === "idle" || state.phase === "lobby";
  if (state.recap && !waiting) recapDone = state.recap.id;
  const recap = waiting && state.recap && state.recap.id !== recapDone ? state.recap : null;
  if (recap) {
    if (recapShown !== recap.id) {
      recapShown = recap.id;
      clearTimeout(recapTimer);
      recapTimer = setTimeout(dismissRecap, RECAP_MS);
    }
    app.classList.remove("has-board");
    app.innerHTML = renderRecap(recap.points, recap.total, recap.rank, recap.rank_before);
    return;
  }
  const fn: () => string = ({ idle: renderIdle, lobby: renderLobby, open: renderRound,
    closed: renderRound, revealed: renderRound } as Record<string, () => string>)[state.phase] || renderIdle;
  // Leaderboard only while waiting (for the lesson / the next question), never during a round.
  const board = waiting && state.board?.length ? boardHtml(state.board) : "";
  app.classList.toggle("has-board", !!board);
  app.innerHTML = fn() + board;
  if (state.phase === "open") {
    tick();
    ticker = setInterval(tick, 250);
  }
}

/** Moved up / down / stayed in the course leaderboard compared with before the lesson. */
function rankMoveHtml(rank?: number | null, before?: number | null): string {
  if (!rank || !before) return "";
  const diff = before - rank; // positive: climbed
  const [key, cls] = diff > 0 ? ["s.recap_up", "up"] : diff < 0 ? ["s.recap_down", "down"] : ["s.recap_same", "same"];
  return `<p class="rank-move ${cls}">${t(key, { rank, n: Math.abs(diff) })}</p>`;
}

function renderRecap(points: number, total: number, rank?: number | null, before?: number | null): string {
  return `${header()}<div class="center recap">
    <div class="avatar">🏁</div>
    <h1>${t("s.recap_title")}</h1>
    <p class="muted">${t("s.recap_points")}</p>
    <div class="recap-points">${points}</div>
    <p class="muted">${t("s.recap_of", { total })}</p>
    ${rankMoveHtml(rank, before)}
    <button class="primary" data-act="recap-ok" style="margin-top:1rem">${t("s.recap_ok")}</button>
  </div>`;
}

function dismissRecap(): void {
  clearTimeout(recapTimer);
  if (state?.recap) recapDone = state.recap.id;
  render();
  maybeReload();
}

function renderIdle(): string {
  const me = state!.me;
  const courses = state!.courses?.length
    ? `<div class="courses card"><strong>${t("s.your_courses")}</strong><ul>${state!.courses!
      .map((c) => `<li>${esc(c.name)} <span class="muted">· ${esc(c.teacher)}</span></li>`)
      .join("")}</ul></div>`
    : `<p class="muted" style="margin-top:1.5rem">${t("s.no_courses")}</p>`;
  return `<div class="center">
    <div class="avatar">${esc(me.emoji)}</div>
    <h1>${esc(me.nickname)}</h1>
    <p class="muted">${t("s.your_nickname")}</p>
    <div class="waiting">${t("s.wait_teacher")}</div>
    ${courses}
    <button class="ghost" data-act="join" style="margin-top:.5rem">${t("s.join_btn")}</button>
    <button class="ghost small" data-act="recovery">${t("s.recovery_btn")}</button>
  </div>`;
}

function renderLobby(): string {
  return `${header()}<div class="center">
    <div class="avatar">${esc(state!.me.emoji)}</div>
    <h1>${esc(state!.me.nickname)}</h1>
    <p class="muted">${esc(state!.course)} · ${esc(state!.teacher)}</p>
    <div class="waiting">${t(state!.has_rounds ? "s.wait_next" : "s.wait_first")}</div>
  </div>`;
}

/** How an answer is named in texts: the letter (A, B, ...) – but for true/false the buttons show
 *  the words, so there the word ("Richtig"/"Falsch") is used instead of a letter nobody sees. */
function answerName(r: { kind: string; options: string[] }, i: number): string {
  return r.kind === "tf" ? esc(r.options[i]) : LETTERS[i];
}

function renderRound(): string {
  const r = state!.round!;
  const phase = state!.phase;
  const mine = pending && pending.round_id === r.id ? pending.option : r.my_answer;
  const quick = r.kind !== "set";
  const text = r.text
    ? `<div class="q-text">${multiline(r.text)}</div>`
    : `<div class="q-text board">${t(r.kind === "tf" ? "s.board_question_tf" : "s.board_question")}</div>`;

  const options = r.options.map((label: string, i: number) => {
    const cls = [`opt`, `c${i}`];
    let mark = "";
    if (phase === "revealed" && r.correct !== null && r.correct !== undefined) {
      if (i === r.correct) { cls.push("correct"); mark = "✓"; }
      else if (i === mine) { cls.push("wrong"); mark = "✗"; }
      else cls.push("dim");
    } else if (i === mine) {
      cls.push("selected");
    } else if (phase !== "open") {
      cls.push("dim");
    }
    return `<button class="${cls.join(" ")}" data-opt="${i}" ${phase !== "open" ? "disabled" : ""}>
      <span class="letter">${LETTERS[i]}</span>
      <span class="optlabel">${esc(label)}</span><span class="mark">${mark}</span></button>`;
  }).join("");

  let top = `<div class="q-head">${t("s.question_n", { n: r.idx })}</div>`;
  let bottom = "";
  if (phase === "open") {
    top = `<div class="q-head">${t("s.question_n", { n: r.idx })}${state!.paused ? `<span class="paused-tag">${t("s.time_paused")}</span>` : ""}<span class="timer" id="timer"></span></div>
      <div class="timebar" id="timebar"><div></div></div>`;
    bottom = mine === null || mine === undefined
      ? `<div class="hint">${t("s.tap_answer")}</div>`
      : `<div class="hint saved">${t("s.saved")}</div>`;
  } else if (phase === "closed") {
    const title = ({ time: t("s.time_up"), all: t("s.all_answered") } as Record<string, string>)[r.close_reason as string]
      || t("s.round_over");
    const sub = mine === null || mine === undefined
      ? t("s.no_answer_given")
      : t("s.your_answer_html", { letter: answerName(r, mine) });
    top = `<div class="closed-banner"><div class="title">${title}</div>
      <div class="sub">${sub}</div>
      <div class="wait"><span class="pulse"></span>${t("s.wait_reveal")}</div></div>${top}`;
  } else if (phase === "revealed") {
    let result;
    if (r.correct === null || r.correct === undefined) {
      result = `<div class="result none">${t("s.revealed_look")}</div>`;
    } else if (mine === null || mine === undefined) {
      result = `<div class="result none">${t("s.no_answer")}</div>`;
    } else if (mine === r.correct) {
      result = `<div class="result ok">${t("s.correct")}</div>`;
    } else {
      result = `<div class="result bad">${t("s.wrong", { letter: answerName(r, r.correct) })}</div>`;
    }
    top = result + top;
    if (r.explanation) {
      bottom = `<div class="card explanation"><h3>${t("explanation")}</h3>${multiline(r.explanation)}</div>`;
    }
  }

  const grid = quick ? `grid ${r.kind}` : "";
  return `${header()}${top}${text}<div class="options ${grid}">${options}</div>${bottom}`;
}

// ------------------------------------------------------------------ leaderboard
const CROWN_COLORS: Record<number, string> = { 1: "#f2b705", 2: "#aab4c3", 3: "#c27a3e" };
const CROWN_NAMES: Record<number, string> = { 1: "s.gold", 2: "s.silver", 3: "s.bronze" };

function crown(n: number): string {
  return `<svg class="crown" viewBox="0 0 24 18" role="img" aria-label="${esc(t("s.crown", { name: t(CROWN_NAMES[n]) }))}">
    <path d="M2 5.5l5.2 4.2L12 2l4.8 7.7L22 5.5 20 16H4z" fill="${CROWN_COLORS[n]}"
      stroke="rgba(0,0,0,.28)" stroke-width="1.1" stroke-linejoin="round"/></svg>`;
}

function boardHtml(board: BoardRow[]): string {
  const me = board.find((x) => x.me);
  const rows = board.map((x) => `<li class="${x.me ? "me" : ""} ${x.crown ? `top${x.crown}` : ""}">
      <span class="rk">${x.crown ? crown(x.crown) : `${x.rank}.`}</span>
      <span class="nm">${esc(x.emoji)} ${esc(x.nickname)}</span>
      <span class="pts">${x.points}</span></li>`).join("");
  const mine = me && me.points > 0 ? ` <span class="board-me">${t("s.your_rank", { rank: me.rank })}</span>` : "";
  return `<section class="board" id="board"><h3>${t("s.leaderboard")}${mine}</h3><ol>${rows}</ol></section>`;
}

function tick(): void {
  const timer = $("#timer");
  const bar = $("#timebar");
  if (!timer || !state || state.phase !== "open") return;
  const left = state.paused ? state.remaining_ms! : Math.max(0, deadline - Date.now());
  timer.textContent = `${state.paused ? "⏸ " : ""}${formatTime(left)}`;
  timer.classList.toggle("paused", !!state.paused);
  const low = left < 10000;
  timer.classList.toggle("low", low);
  bar.classList.toggle("low", low);
  (bar.firstElementChild as HTMLElement).style.width = `${Math.min(100, (left / state.duration_ms!) * 100)}%`;
}

// ------------------------------------------------------------------ actions
app.addEventListener("click", (e) => {
  const target = e.target as HTMLElement;
  const opt = target.closest<HTMLElement>("[data-opt]");
  if (opt && state?.phase === "open") {
    const option = Number(opt.dataset.opt);
    pending = { round_id: state.round!.id, option };
    socket!.send({ cmd: "answer", ...pending });
    render();
    return;
  }
  if (target.closest("[data-act=recap-ok]")) { dismissRecap(); return; }
  if (target.closest("[data-act=install]")) {
    void triggerInstall().then((prompted) => { if (!prompted) renderInstallHint(null); });
    return;
  }
  if (target.closest("[data-act=join]")) openJoinDialog();
  if (target.closest("[data-act=recovery]")) void openRecoveryDialog();
  if (target.closest("[data-act=restore]")) openRestoreDialog();
});

// ------------------------------------------------------------------ recovery code
/** Asks the server for a (new) recovery code for this iPad and remembers it. */
async function newRecoveryCode(): Promise<void> {
  if (!device) return;
  const res = await api<{ code: string }>("/api/device/recovery-code", { method: "POST", body: { id: device.id, secret: device.secret } });
  device.recovery = res.code;
  saveDevice();
}

async function openRecoveryDialog(): Promise<void> {
  if (!device) return;
  try {
    if (!device.recovery) await newRecoveryCode(); // an iPad from before codes existed
  } catch (err) {
    toast((err as ApiError).message, "error");
    return;
  }
  modal.innerHTML = `<div class="card stack">
    <h2>${t("s.recovery_title")}</h2>
    <div class="code" style="font-size:2.2rem;text-align:center;user-select:text;-webkit-user-select:text" id="recoveryCode">${esc(device.recovery as string)}</div>
    <p class="muted">${t("s.recovery_hint")}</p>
    <div class="row end"><button type="button" data-new title="${esc(t("s.recovery_new_hint"))}">${t("s.recovery_new")}</button>
      <button type="button" class="primary" data-close>${t("close")}</button></div>
  </div>`;
  modal.classList.remove("hidden");
  (modal.querySelector("[data-close]") as HTMLElement).onclick = closeModal;
  (modal.querySelector("[data-new]") as HTMLElement).onclick = async () => {
    try {
      await newRecoveryCode();
      $("#recoveryCode").textContent = device!.recovery as string;
      toast(t("s.recovery_new_hint"), "ok");
    } catch (err) {
      toast((err as ApiError).message, "error");
    }
  };
}

function openRestoreDialog(): void {
  modal.innerHTML = `<form class="card stack" id="restoreForm">
    <h2>${t("s.restore_title")}</h2>
    <p class="muted">${t("s.restore_hint")}</p>
    <input class="code" name="code" maxlength="12" autocomplete="off" autocorrect="off"
      autocapitalize="characters" spellcheck="false" placeholder="${esc(t("s.restore_placeholder"))}" required>
    <div class="row end"><button type="button" data-close>${t("cancel")}</button>
      <button class="primary">${t("s.restore")}</button></div>
  </form>`;
  modal.classList.remove("hidden");
  modal.querySelector("input")!.focus();
  (modal.querySelector("[data-close]") as HTMLElement).onclick = closeModal;
  modal.querySelector("form")!.onsubmit = async (e) => {
    e.preventDefault();
    const bare = (e.target as HTMLFormElement).code.value.toUpperCase().replace(/[^A-Z0-9]/g, "");
    try {
      const res = await api<StudentDevice>("/api/device/restore", { method: "POST", body: { code: bare } });
      socket?.stop(); // its old connection must not react to the server's goodbye with a reset
      socket = null;
      device = { ...res, recovery: `${bare.slice(0, 4)}-${bare.slice(4)}` };
      saveDevice();
      closeModal();
      toast(t("s.restored", { name: res.nickname }), "ok");
      connect();
    } catch (err) {
      toast((err as ApiError).message, "error");
    }
  };
}

function openJoinDialog(): void {
  modal.innerHTML = `<form class="card stack" id="joinForm">
    <h2>${t("s.join_title")}</h2>
    <p class="muted">${t("s.join_hint")}</p>
    <input class="code" name="code" maxlength="8" autocomplete="off" autocorrect="off"
      autocapitalize="characters" spellcheck="false" placeholder="${esc(t("s.join_placeholder"))}" required>
    <div class="row end"><button type="button" data-close>${t("cancel")}</button>
      <button class="primary">${t("s.join")}</button></div>
  </form>`;
  modal.classList.remove("hidden");
  modal.querySelector("input")!.focus();
  (modal.querySelector("[data-close]") as HTMLElement).onclick = closeModal;
  modal.querySelector("form")!.onsubmit = async (e) => {
    e.preventDefault();
    if (await join((e.target as HTMLFormElement).code.value)) {
      closeModal();
      showPendingRecovery();
    }
  };
}

function closeModal(): void {
  modal.classList.add("hidden");
  modal.innerHTML = "";
}

function renderInstallHint(code: string | null): void {
  landing = false;
  app.innerHTML = `<div class="center install">
    <div class="avatar">📲</div>
    <h1>${t("s.install_title")}</h1>
    <p class="muted">${t("s.install_once")}</p>
    <ol class="card">
      <li>${t("s.install_1_html")}</li>
      <li>${t("s.install_2_html")}</li>
      <li>${t("s.install_3_html")}</li>
    </ol>
    <p class="muted">${t("s.install_already")}</p>
    ${code ? `<p class="muted">${t("s.install_code")} <span class="code">${esc(code)}</span></p>` : ""}
    <button class="ghost" id="inBrowser">${t(code ? "s.in_browser" : "s.back")}</button>
  </div>`;
  $("#inBrowser").onclick = () => {
    if (!code) { renderLanding(); return; } // opened from the start page: just go back
    sessionStorage.setItem("wissma.inBrowser", "1");
    start();
  };
}

// ------------------------------------------------------------------ boot
async function start(): Promise<void> {
  const code = joinCodeFromUrl();
  if (code && isIOS && !isStandalone && !sessionStorage.getItem("wissma.inBrowser")) {
    renderInstallHint(code);
    return;
  }
  // Always (re)join: the server ignores a repeat, and a stale "joined" flag (student deleted by the
  // teacher, course recreated) must not make the link do nothing. Only announce the first time.
  if (code) await join(code, { quiet: true, announce: !localStorage.getItem(`wissma.joined.${code}`) });
  if (location.pathname !== "/" || location.search) history.replaceState(null, "", "/");
  if (device) { if (!socket) connect(); } else renderLanding();
  showPendingRecovery();
}

/** Start page of an iPad that has not joined any course yet: no name, no icon. */
function renderLanding(): void {
  state = null;
  landing = true;
  app.classList.remove("has-board");
  // Install button: Android/Chrome can install with one tap (browser prompt); iOS Safari only
  // allows "Share -> Add to Home Screen", so the button shows the steps. Not in the installed app.
  const canInstall = installReady();
  // Installing comes first and is the prominent button; joining follows (plain, not primary).
  const install = canInstall ? `<button class="primary big" data-act="install">${t("s.install_btn")}</button>` : "";
  const steps = t(canInstall ? "s.new_steps_install_html" : "s.new_steps_html");
  app.innerHTML = `<div class="center">
    <img class="app-icon" src="/static/icons/icon-192.png" alt="" width="96" height="96">
    <h1>wissma</h1>
    ${install}
    <button class="${canInstall ? "big" : "primary big"}" data-act="join">${t("s.join_btn")}</button>
    <div class="card new-here">
      <strong>${t("s.new_title")}</strong>
      <ol>${steps}</ol>
      ${canInstall ? `<p class="muted new-here-note">${t("s.new_direct")}</p>` : ""}
    </div>
    <button class="ghost" data-act="restore">${t("s.restore_btn")}</button>
  </div>`;
}

let landing = false; // the start page without identity is on screen
onInstallChange(() => { if (landing) renderLanding(); });

start();
