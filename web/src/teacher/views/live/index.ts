// Live lesson view: layout, event wiring and the teacher socket.
import {
  $, LiveSocket, esc, formatTime, t, toast,
} from "../../../common";
import { confirmBox, confirmDeleteStudent, confirmRenameStudent, studentMenu } from "../../dialogs";
import { api, app, logout, view } from "../../state";
import { loadSet, renderQList, startQuestion, upcoming } from "./questions";
import { onState, renderCurrent } from "./render";
import type { LiveCtx } from "./types";
import type { QuestionSet, SetSummary } from "../../../types";

export async function viewLive(sessionId: string): Promise<void> {
  const L: LiveCtx = {
    sets: await api<SetSummary[]>("/api/teacher/sets"),
    setCache: new Map<number, QuestionSet>(),
    st: null, // latest state pushed by the server
    socket: null,
    deadline: 0,
    ticker: null,
    quickCorrect: null,
    justClosed: false, // animate the "round over" banner only once
    picked: null, // question index clicked in the list (preview, not started yet)
    duration: Number(localStorage.getItem("wissma.duration") || 60),
    setId: null, // chosen when the first state (with course_id) arrives
    courseId: null,
    send(msg: Record<string, unknown>): void {
      if (!L.socket || !L.socket.send(msg)) toast(t("t.no_connection"), "error");
    },
  };

  view.innerHTML = `
    <div class="live-top">
      <a href="#/" class="btn ghost" title="${esc(t("t.back_title"))}">←</a>
      <h1 id="courseName">…</h1>
      <span class="conn" id="conn"></span>
      <span class="spacer"></span>
      <button data-cmd="board" id="boardBtn" title="${esc(t("t.board_title"))}">${t("t.board_show")}</button>
      <button data-cmd="lock" id="lockBtn" title="${esc(t("t.lock_title"))}">${t("t.lock")}</button>
      <button data-cmd="pause" id="pauseBtn" title="${esc(t("t.pause_title"))}">${t("t.pause")}</button>
      <button class="danger" data-act="end">${t("t.end_lesson")}</button>
    </div>
    <div class="live-grid">
      <div>
        <div class="card current" id="current"></div>
        <div class="card preview hidden" id="preview"></div>
        <div class="card" style="margin-top:1rem" id="history"></div>
      </div>
      <div class="side">
        <div class="card">
          <div class="row"><strong>${t("t.quick")}</strong><span class="spacer"></span>
            <select id="duration" style="width:auto">
              ${[20, 30, 45, 60, 90, 120, 180, 300].map((s) => `<option value="${s}" ${s === L.duration ? "selected" : ""}>⏱ ${formatTime(s * 1000)}</option>`).join("")}
            </select></div>
          <div class="row" style="margin-top:.6rem">
            <button data-quick="abcd">A B C D</button>
            <button data-quick="tf">${t("letter_tf")}</button>
          </div>
          <p class="muted small" style="margin:.5rem 0 0">${t("t.quick_hint")}</p>
        </div>
        <div class="card">
          <div class="row"><strong>${t("t.questions")}</strong><span class="spacer"></span>
            <select id="setSel" style="width:auto;max-width:65%"></select></div>
          <div class="qlist" id="qlist"></div>
        </div>
        <div class="card"><details id="devDetails"><summary id="devSummary">${t("t.devices")}</summary><div class="chips" id="chips"></div>
          <p class="muted small" style="margin:.5rem 0 0">${t("t.chips_hint")}</p></details></div>
      </div>
    </div>`;


  // -------------------------------------------------------- events
  /** Select a question for preview (starting it needs "Frage starten"). */
  function pick(i: number | null): void {
    // Preparing the next question after the reveal: clear the students' screens
    // (back to the waiting view, like before the first question).
    if (i !== null && L.st?.phase === "revealed") L.send({ cmd: "lobby" });
    L.picked = i;
    renderQList(L);
    renderCurrent(L);
    if (i !== null) {
      $(L.st?.phase === "open" ? "#preview" : "#current").scrollIntoView({ block: "nearest", behavior: "smooth" });
    }
  }

  // One handler per data attribute; a click runs at most one of them
  // (the first whose attribute is on the clicked element or an ancestor).
  const actions: [string, (el: HTMLElement) => void | Promise<void>][] = [
    ["[data-cmd]", (el) => {
      const cmd = el.dataset.cmd;
      L.send(cmd === "extend" ? { cmd, seconds: 30 } : { cmd });
    }],
    ["[data-quick]", (el) => {
      // A previewed set question must not cover the spontaneous round's result later.
      L.picked = null;
      renderQList(L);
      L.send({ cmd: "start", quick: el.dataset.quick, duration: L.duration });
    }],
    ["[data-show-next]", () => pick(upcoming(L))],
    ["[data-next]", () => {
      const i = upcoming(L);
      if (i !== null) startQuestion(L, i);
    }],
    ["[data-qi]", (el) => {
      if (!(el as HTMLButtonElement).disabled) pick(Number(el.dataset.qi));
    }],
    ["[data-unpick]", () => pick(null)],
    ["[data-reveal]", () => {
      // A question prepared earlier must not cover the result: the reveal shows
      // it to teacher and students; "Next" afterwards clears the students' screens.
      L.picked = null;
      L.send({ cmd: "reveal", explanation: true, correct: L.quickCorrect });
    }],
    ["[data-mark]", (el) => {
      if ((L.st?.phase !== "open" && L.st?.phase !== "closed") || L.st.round?.kind === "set") return;
      const i = Number(el.dataset.mark);
      L.quickCorrect = L.quickCorrect === i ? null : i;
      renderCurrent(L);
    }],
    ["[data-dev]", async (el) => {
      const { dev, name } = el.dataset;
      if (!dev || name === undefined) return;
      const choice = await studentMenu(name);
      if (choice === "reroll") {
        if (await confirmRenameStudent(name)) L.send({ cmd: "reroll", device_id: dev });
      }
      else if (choice === "delete" && await confirmDeleteStudent(name)) {
        await api(`/api/teacher/courses/${L.courseId}/devices/${dev}`, { method: "DELETE" });
        toast(t("t.student_deleted", { name }), "ok");
      }
    }],
    ["[data-act=end]", async () => {
      if (await confirmBox(t("t.end_confirm"), { ok: t("t.end"), danger: true })) L.send({ cmd: "end" });
    }],
  ];

  view.onclick = async (e: MouseEvent) => {
    const target = e.target as HTMLElement;
    for (const [sel, handler] of actions) {
      const el = target.closest<HTMLElement>(sel);
      if (el) { await handler(el); return; }
    }
  };

  $<HTMLSelectElement>("#duration").onchange = (e) => {
    L.duration = Number((e.target as HTMLSelectElement).value);
    localStorage.setItem("wissma.duration", String(L.duration));
  };
  $<HTMLSelectElement>("#setSel").onchange = async (e) => {
    L.setId = Number((e.target as HTMLSelectElement).value) || null;
    L.picked = null;
    if (L.courseId) localStorage.setItem(`wissma.lastSet.${L.courseId}`, String(L.setId));
    renderQList(L);
    await loadSet(L, L.setId);
    renderQList(L);
    if (L.st) renderCurrent(L);
  };
  $<HTMLDetailsElement>("#devDetails").open = localStorage.getItem("wissma.devOpen") !== "0"; // open by default
  $<HTMLDetailsElement>("#devDetails").ontoggle = (e) => localStorage.setItem("wissma.devOpen", (e.target as HTMLDetailsElement).open ? "1" : "0");

  // -------------------------------------------------------- connect
  renderQList(L);
  let offlineTimer: ReturnType<typeof setTimeout> | undefined;
  L.socket = new LiveSocket(`/ws/teacher/${sessionId}`, app.token, {
    // msg: any - server messages are a union of several shapes
    onMessage: (msg: any) => {
      if (msg.type === "state") onState(L, msg);
      else if (msg.type === "ended" || (msg.type === "error" && msg.code === "ended")) {
        L.socket?.stop();
        toast(t("t.lesson_ended"), "ok");
        location.hash = `#/report/${sessionId}`;
      } else if (msg.type === "error" && msg.code === "auth") {
        L.socket?.stop();
        logout();
      } else if (msg.type === "error") {
        toast(msg.message || t("err.generic"), "error");
      }
    },
    onStatus: (online: boolean) => {
      clearTimeout(offlineTimer);
      if (online) $("#offline").classList.add("hidden");
      else offlineTimer = setTimeout(() => $("#offline").classList.remove("hidden"), 1500);
    },
  });

  app.cleanup = () => {
    L.socket?.stop();
    if (L.ticker !== null) clearInterval(L.ticker);
    clearTimeout(offlineTimer);
    view.onclick = null;
  };
}
