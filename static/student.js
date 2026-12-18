import { $, LETTERS, LiveSocket, WakeLock, api, esc, formatTime, multiline, t, toast } from "/static/common.js";

const DEVICE_KEY = "wissma.device";
const app = $("#app");
const modal = $("#modal");
const wake = new WakeLock();

let device = loadDevice();
let state = null;
let socket = null;
let pending = null; // answer not yet confirmed by the server
let deadline = 0;   // local clock time when the round ends
let ticker = null;
let offlineTimer = null;

function loadDevice() {
  try { return JSON.parse(localStorage.getItem(DEVICE_KEY)); } catch { return null; }
}

const isIOS = /iPad|iPhone|iPod/.test(navigator.userAgent)
  || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
const isStandalone = navigator.standalone === true
  || matchMedia("(display-mode: standalone)").matches;

function joinCodeFromUrl() {
  const m = location.pathname.match(/^\/j\/([A-Za-z0-9]{3,8})$/);
  if (m) return m[1].toUpperCase();
  const q = new URLSearchParams(location.search).get("join");
  return q ? q.toUpperCase() : null;
}

// ------------------------------------------------------------------ setup
async function ensureDevice() {
  while (!device) {
    try {
      device = await api("/api/device", { method: "POST" });
      localStorage.setItem(DEVICE_KEY, JSON.stringify(device));
    } catch {
      app.innerHTML = `<div class="center"><p>${t("s.no_server")}</p>
        <p class="muted">${t("s.retry")}</p></div>`;
      await new Promise((r) => setTimeout(r, 3000));
    }
  }
}

async function join(code, { quiet = false } = {}) {
  code = code.toUpperCase().replace(/[^A-Z0-9]/g, "");
  try {
    const res = await api("/api/device/join", {
      method: "POST", body: { id: device.id, secret: device.secret, code },
    });
    localStorage.setItem(`wissma.joined.${code}`, "1");
    toast(t("s.joined", { name: res.course }), "ok");
    return true;
  } catch (e) {
    if (e.status === 401) { // device unknown on the server (e.g. after a reset)
      resetDevice();
      await ensureDevice();
      return join(code, { quiet });
    }
    if (!quiet || e.status === 404) toast(e.message, "error");
    return false;
  }
}

function resetDevice() {
  localStorage.removeItem(DEVICE_KEY);
  device = null;
}

function connect() {
  socket = new LiveSocket("/ws/student", { id: device.id, secret: device.secret }, {
    onMessage: async (msg) => {
      if (msg.type === "error" && msg.code === "auth") {
        socket.stop();
        resetDevice();
        await ensureDevice();
        connect();
        return;
      }
      if (msg.type === "state") onState(msg);
    },
    onStatus: (online) => {
      clearTimeout(offlineTimer);
      if (online) $("#offline").classList.add("hidden");
      else offlineTimer = setTimeout(() => $("#offline").classList.remove("hidden"), 1500);
    },
  });
}

function onState(msg) {
  state = msg;
  const r = state.round;
  if (pending) {
    if (!r || r.id !== pending.round_id || state.phase !== "open") pending = null;
    else if (r.my_answer === pending.option) pending = null;
    else socket.send({ cmd: "answer", ...pending }); // e.g. sent while offline
  }
  if (state.phase === "open") {
    deadline = Date.now() + state.remaining_ms;
    wake.acquire();
  } else {
    wake.release();
  }
  render();
}

// ------------------------------------------------------------------ render
function header() {
  const me = state?.me || device;
  const course = state?.course ? `<span>· ${esc(state.course)}</span>` : "";
  return `<div class="top"><span class="me">${esc(me.emoji)} ${esc(me.nickname)}</span>${course}</div>`;
}

function render() {
  clearInterval(ticker);
  if (!state) return;
  const fn = { idle: renderIdle, lobby: renderLobby, open: renderRound,
    closed: renderRound, revealed: renderRound }[state.phase] || renderIdle;
  const board = state.board?.length ? boardHtml(state.board) : "";
  app.classList.toggle("has-board", !!board);
  app.innerHTML = fn() + board;
  if (state.phase === "open") {
    tick();
    ticker = setInterval(tick, 250);
  }
}

function renderIdle() {
  const me = state.me;
  const courses = state.courses?.length
    ? `<div class="courses card"><strong>${t("s.your_courses")}</strong><ul>${state.courses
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
  </div>`;
}

function renderLobby() {
  return `${header()}<div class="center">
    <div class="avatar">${esc(state.me.emoji)}</div>
    <h1>${esc(state.me.nickname)}</h1>
    <p class="muted">${esc(state.course)} · ${esc(state.teacher)}</p>
    <div class="waiting">${t(state.has_rounds ? "s.wait_next" : "s.wait_first")}</div>
  </div>`;
}

function renderRound() {
  const r = state.round;
  const phase = state.phase;
  const mine = pending && pending.round_id === r.id ? pending.option : r.my_answer;
  const quick = r.kind !== "set";
  const text = r.text
    ? `<div class="q-text">${multiline(r.text)}</div>`
    : `<div class="q-text board">${t("s.board_question")}</div>`;

  const options = r.options.map((label, i) => {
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
    top = `<div class="q-head">${t("s.question_n", { n: r.idx })}${state.paused ? `<span class="paused-tag">${t("s.time_paused")}</span>` : ""}<span class="timer" id="timer"></span></div>
      <div class="timebar" id="timebar"><div></div></div>`;
    bottom = mine === null || mine === undefined
      ? `<div class="hint">${t("s.tap_answer")}</div>`
      : `<div class="hint saved">${t("s.saved")}</div>`;
  } else if (phase === "closed") {
    const title = { time: t("s.time_up"), all: t("s.all_answered") }[r.close_reason]
      || t("s.round_over");
    const sub = mine === null || mine === undefined
      ? t("s.no_answer_given")
      : t("s.your_answer_html", { letter: LETTERS[mine] });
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
      result = `<div class="result bad">${t("s.wrong", { letter: LETTERS[r.correct] })}</div>`;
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
const CROWN_COLORS = { 1: "#f2b705", 2: "#aab4c3", 3: "#c27a3e" };
const CROWN_NAMES = { 1: "s.gold", 2: "s.silver", 3: "s.bronze" };

function crown(n) {
  return `<svg class="crown" viewBox="0 0 24 18" role="img" aria-label="${esc(t("s.crown", { name: t(CROWN_NAMES[n]) }))}">
    <path d="M2 5.5l5.2 4.2L12 2l4.8 7.7L22 5.5 20 16H4z" fill="${CROWN_COLORS[n]}"
      stroke="rgba(0,0,0,.28)" stroke-width="1.1" stroke-linejoin="round"/></svg>`;
}

function boardHtml(board) {
  const me = board.find((x) => x.me);
  const rows = board.map((x) => `<li class="${x.me ? "me" : ""} ${x.crown ? `top${x.crown}` : ""}">
      <span class="rk">${x.crown ? crown(x.crown) : `${x.rank}.`}</span>
      <span class="nm">${esc(x.emoji)} ${esc(x.nickname)}</span>
      <span class="pts">${x.points}</span></li>`).join("");
  const mine = me && me.points > 0 ? ` <span class="board-me">${t("s.your_rank", { rank: me.rank })}</span>` : "";
  return `<section class="board" id="board"><h3>${t("s.leaderboard")}${mine}</h3><ol>${rows}</ol></section>`;
}

function tick() {
  const timer = $("#timer");
  const bar = $("#timebar");
  if (!timer || !state || state.phase !== "open") return;
  const left = state.paused ? state.remaining_ms : Math.max(0, deadline - Date.now());
  timer.textContent = `${state.paused ? "⏸ " : ""}${formatTime(left)}`;
  timer.classList.toggle("paused", !!state.paused);
  const low = left < 10000;
  timer.classList.toggle("low", low);
  bar.classList.toggle("low", low);
  bar.firstElementChild.style.width = `${Math.min(100, (left / state.duration_ms) * 100)}%`;
}

// ------------------------------------------------------------------ actions
app.addEventListener("click", (e) => {
  const opt = e.target.closest("[data-opt]");
  if (opt && state?.phase === "open") {
    const option = Number(opt.dataset.opt);
    pending = { round_id: state.round.id, option };
    socket.send({ cmd: "answer", ...pending });
    render();
    return;
  }
  if (e.target.closest("[data-act=join]")) openJoinDialog();
});

function openJoinDialog() {
  modal.innerHTML = `<form class="card stack" id="joinForm">
    <h2>${t("s.join_title")}</h2>
    <p class="muted">${t("s.join_hint")}</p>
    <input class="code" name="code" maxlength="8" autocomplete="off" autocorrect="off"
      autocapitalize="characters" spellcheck="false" placeholder="${esc(t("s.join_placeholder"))}" required>
    <div class="row end"><button type="button" data-close>${t("cancel")}</button>
      <button class="primary">${t("s.join")}</button></div>
  </form>`;
  modal.classList.remove("hidden");
  modal.querySelector("input").focus();
  modal.querySelector("[data-close]").onclick = closeModal;
  modal.querySelector("form").onsubmit = async (e) => {
    e.preventDefault();
    if (await join(e.target.code.value)) closeModal();
  };
}

function closeModal() {
  modal.classList.add("hidden");
  modal.innerHTML = "";
}

function renderInstallHint(code) {
  app.innerHTML = `<div class="center install">
    <div class="avatar">📲</div>
    <h1>${t("s.install_title")}</h1>
    <p class="muted">${t("s.install_once")}</p>
    <ol class="card">
      <li>${t("s.install_1_html")}</li>
      <li>${t("s.install_2_html")}</li>
      <li>${t("s.install_3_html")}</li>
    </ol>
    <p class="muted">${t("s.install_code")} <span class="code">${esc(code)}</span></p>
    <button class="ghost" id="inBrowser">${t("s.in_browser")}</button>
  </div>`;
  $("#inBrowser").onclick = () => {
    sessionStorage.setItem("wissma.inBrowser", "1");
    start();
  };
}

// ------------------------------------------------------------------ boot
async function start() {
  const code = joinCodeFromUrl();
  if (code && isIOS && !isStandalone && !sessionStorage.getItem("wissma.inBrowser")) {
    renderInstallHint(code);
    return;
  }
  await ensureDevice();
  if (code && !localStorage.getItem(`wissma.joined.${code}`)) await join(code, { quiet: true });
  if (location.pathname !== "/" || location.search) history.replaceState(null, "", "/");
  connect();
}

start();
