// Live view: rendering of the current round, side panel and incoming state.
import {
  $, LETTERS, esc, formatTime, multiline, t,
} from "../../../common";
import { bars, pctCorrect } from "../../bars";
import { copyJoinBtn } from "../../dialogs";
import type { TeacherState } from "../../../types";
import type { LiveCtx } from "./types";
import { chooseSet, loadSet, previewHtml, renderQList, renderSetSelect, upcoming } from "./questions";

export function renderPreview(L: LiveCtx): void {
  const box = $("#preview");
  // Separate card only while a round is running (timer must stay visible);
  // otherwise the preview replaces the main panel.
  if (!L.st || L.st.phase !== "open" || L.picked === null || upcoming(L) !== L.picked) {
    box.classList.add("hidden");
    box.innerHTML = "";
    return;
  }
  box.classList.remove("hidden");
  box.innerHTML = `<div class="row" style="flex-wrap:nowrap"><div class="not-started" style="flex:1">${t("t.not_started")}</div>
      <button class="icon ghost" data-unpick title="${esc(t("t.close_preview"))}">✕</button></div>
    <div class="phase-label">${t("t.preview")}</div>
    ${previewHtml(L, L.picked)}
    <div class="actions"><button class="primary big" data-next
      title="${esc(t(L.st.phase === "open" ? "t.start_q_title_running" : "t.start_q_title"))}">${t("t.start_q")}</button></div>`;
}

export function nextButton(L: LiveCtx, primary: boolean): string {
  const i = upcoming(L);
  if (i === null || (L.picked !== null && i === L.picked)) return "";
  return `<button class="${primary ? "primary big" : ""}" data-show-next title="${esc(t("t.next_title"))}">${t("t.next")}</button>`;
}

export function renderCurrent(L: LiveCtx): void {
  const box = $("#current");
  const st = L.st;
  if (!st) return;
  const r = st.round;
  if (L.ticker !== null) clearInterval(L.ticker);
  if (st.phase === "lobby" || !r) {
    const i = upcoming(L);
    renderPreview(L);
    box.classList.toggle("not-started-card", i !== null);
    box.innerHTML = `${i !== null ? `<div class="not-started">${t("t.not_started")}</div>` : ""}

      ${i !== null ? `${previewHtml(L, i)}
        <div class="actions"><button class="primary big" data-next>${t("t.start_q")}</button></div>`
        : `<p class="q muted">${t("t.pick_question")}</p>`}
      <p class="muted" style="margin-top:1.5rem">${t(st.history.length ? "t.ipads_wait_next" : "t.ipads_wait_first")}</p>`;
    return;
  }
  renderPreview(L);
  if (st.phase !== "open" && L.picked !== null && upcoming(L) === L.picked) {
    box.classList.add("not-started-card");
    box.innerHTML = `<div class="not-started">${t("t.not_started")}</div>
      ${previewHtml(L, L.picked)}
      <div class="actions"><button class="primary big" data-next>${t("t.start_q")}</button>
        <span class="spacer"></span><button data-unpick>${t("t.back_to_result")}</button></div>`;
    return;
  }
  box.classList.remove("not-started-card");
  const qtext = r.text ? multiline(r.text) : `<span class="muted">${r.kind === "tf" ? t("letter_tf") : t("quick_abcd")} ${t("t.on_board")}</span>`;

  if (st.phase === "open") {
    const pct = r.expected ? Math.round((r.answered * 100) / r.expected) : 0;
    box.innerHTML = `<div class="row">${st.paused
        ? `<span class="live-chip paused">${t("t.round_paused", { n: r.idx })}</span>`
        : `<span class="live-chip">${t("t.round_running", { n: r.idx })}</span>`}<span class="spacer"></span>
        <span class="big-timer" id="bigTimer"></span></div>
      <p class="q">${qtext}</p>
      ${r.kind === "set" ? `<div class="opts-plain">${r.options.map((o: string, i: number) => `<div class="${i === r.correct ? "is-correct" : ""}"><span class="letter c${i}">${LETTERS[i]}</span>${esc(o)}</div>`).join("")}</div>`
        : `<p class="muted small">${t("t.mark_correct_hint")}</p>
           <div class="opts-plain mark-opts">${r.options.map((o: string, i: number) => `<div class="${i === L.quickCorrect ? "is-correct" : ""}" data-mark="${i}"><span class="letter c${i}">${LETTERS[i]}</span>${r.kind === "abcd" ? "" : esc(o)}</div>`).join("")}</div>`}
      <div class="row"><strong style="font-size:1.3rem">${r.answered} / ${r.expected}</strong><span class="muted">${t("t.answers")}</span></div>
      <div class="progress"><div style="width:${pct}%"></div></div>
      <div class="actions">
        <button data-cmd="extend">+30 s</button>
        <button data-cmd="close">${t("t.close_round")}</button>
        <span class="spacer"></span>${nextButton(L, false)}
      </div>`;
    tick(L);
    L.ticker = setInterval(() => tick(L), 250);
    return;
  }

  // closed or revealed
  const quick = r.kind !== "set";
  const selectable = quick && st.phase === "closed";
  const revealed = st.phase === "revealed";
  // counts/participants/no_answer are always present once the round is closed
  const counts = r.counts ?? [];
  const participants = r.participants ?? 0;
  const noAnswerNames = r.no_answer ?? [];
  const pc = pctCorrect({ correct_count: r.correct === null ? null : counts[r.correct], answered: r.answered });
  const summary = r.correct !== null
    ? t("t.summary_correct_html", { ok: counts[r.correct], n: r.answered, pct: pc ?? 0 })
    : t("t.summary_answered", { n: r.answered, total: participants });
  const noAnswer = noAnswerNames.length
    ? `<p class="muted small">${t("t.no_answer_list", { n: noAnswerNames.length, names: noAnswerNames.map(esc).join(", ") })}</p>` : "";
  let actions;
  if (st.phase === "closed") {
    actions = `<button class="primary big" data-reveal>${t("t.reveal")}</button>
      <span class="spacer"></span>${nextButton(L, false)}`;
  } else {
    actions = `<span class="status-done">${t("t.revealed_status")}</span>
      <span class="spacer"></span>${nextButton(L, true)}`;
  }
  let banner = "";
  if (st.phase === "closed") {
    const reasons: Record<string, string[]> = {
      all: ["all", t("t.all_answered")],
      time: ["time", t("t.time_up")],
    };
    const [cls, title] = reasons[r.close_reason ?? "teacher"] || ["teacher", t("t.round_over")];
    banner = `<div class="round-over ${cls} ${L.justClosed ? "pop" : ""}">
      <div class="title">${title}</div>
      <div class="sub">${t("t.round_over_sub", { n: r.answered, total: participants })}</div></div>`;
    L.justClosed = false;
  }
  box.innerHTML = `${banner}<div class="phase-label">${t(st.phase === "closed" ? "t.round_closed" : "t.round_revealed", { n: r.idx })}</div>
    <p class="q">${qtext}</p>
    ${selectable ? `<p class="muted small">${t("t.mark_correct_hint")}</p>` : ""}
    <div>${bars(r, { selectable, selected: selectable ? L.quickCorrect : null })}</div>
    ${r.correct !== null ? `<p class="summary-line">${summary}</p>` : ""}${noAnswer}
    ${r.explanation ? `<div class="card" style="background:#f6f8ff"><strong>${t("explanation")}${revealed ? "" : t("t.expl_on_reveal")}:</strong> ${multiline(r.explanation)}</div>` : ""}
    <div class="actions">${actions}</div>`;
}

export function tick(L: LiveCtx): void {
  const el = $<HTMLElement>("#bigTimer");
  const st = L.st;
  if (!el || !st) return;
  const left = st.paused ? st.remaining_ms ?? 0 : L.deadline - Date.now();
  el.textContent = formatTime(left);
  el.classList.toggle("low", left < 10000);
  el.classList.toggle("paused", !!st.paused);
}

export function renderSide(L: LiveCtx): void {
  const st = L.st;
  if (!st) return;
  $("#courseName").innerHTML = `${esc(st.course)}${st.join_code
    ? ` <span class="course-code" title="${esc(t("t.join_code_title"))}">${t("t.code_n_html", { code: esc(st.join_code) })}</span>${copyJoinBtn(st.join_code)}` : ""}`;
  const pauseBtn = $<HTMLButtonElement>("#pauseBtn");
  const paused = st.phase === "open" && st.paused;
  pauseBtn.disabled = st.phase !== "open";
  pauseBtn.textContent = paused ? t("t.resume") : t("t.pause");
  pauseBtn.classList.toggle("active", paused);
  const boardBtn = $<HTMLButtonElement>("#boardBtn");
  boardBtn.textContent = st.show_board ? t("t.board_hide") : t("t.board_show");
  boardBtn.classList.toggle("active", !!st.show_board);
  boardBtn.disabled = st.phase === "open"; // only between questions
  const lockBtn = $("#lockBtn");
  lockBtn.textContent = st.join_locked ? t("t.unlock") : t("t.lock");
  lockBtn.classList.toggle("active", !!st.join_locked);
  const conn = $("#conn");
  conn.classList.toggle("none", !st.online);
  conn.innerHTML = st.online
    ? `<span class="dot on"></span>${t("t.connected_html", { n: st.online, total: st.enrolled })}`
    : t("t.none_connected");
  $("#devSummary").textContent = t("t.devices_online", { n: st.online });
  $("#chips").innerHTML = st.devices.map((d) => `<button class="chip ${d.online ? "on" : ""} ${d.answered ? "answered" : ""}"
    data-dev="${esc(d.id)}" data-name="${esc(d.nickname)}">${esc(d.emoji)} ${esc(d.nickname)}${d.answered ? " ✓" : ""}</button>`).join("")
    || `<span class="muted small">${t("t.no_devices")}</span>`;
  const hist = st.history.slice().reverse();
  $("#history").innerHTML = `<strong>${t("t.history")}</strong>${hist.length ? hist.map((h) => {
    const p = pctCorrect(h);
    return `<div class="history-row"><span>${h.idx}.</span><span class="t">${esc(h.text || (h.kind === "tf" ? t("quick_tf_short") : t("quick_abcd")))}</span>
      <span class="muted">${h.answered}/${h.participants}</span><strong>${p === null ? "" : `${p} %`}</strong></div>`;
  }).join("") : `<p class="muted small">${t("t.no_rounds")}</p>`}`;
}

export function onState(L: LiveCtx, msg: TeacherState): void {
  const prevRound = L.st?.round?.id;
  if (L.st?.phase === "open" && msg.phase === "closed") L.justClosed = true;
  const prevHistLen = L.st?.history.length;
  const first = L.st === null;
  L.st = msg;
  if (first) {
    L.courseId = L.st.course_id;
    chooseSet(L);
    renderSetSelect(L);
    loadSet(L, L.setId).then(() => { renderQList(L); renderCurrent(L); }).catch(() => null);
  }
  if (L.st.round?.id !== prevRound) L.quickCorrect = null;
  if (L.st.phase === "open") L.deadline = Date.now() + (L.st.remaining_ms ?? 0);
  renderSide(L);
  renderCurrent(L);
  if (prevHistLen !== L.st.history.length) renderQList(L);
}
