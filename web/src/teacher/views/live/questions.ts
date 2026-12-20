// Live view: question set selection, preview and the question list.
import {
  $, LETTERS, dayLabel, esc, isoDay, multiline, t,
} from "../../../common";
import type { ApiQuestion, QuestionSet, SetSummary } from "../../../types";
import { api } from "../../state";
import type { LiveCtx } from "./types";

/** Set chosen on the dashboard (may be "none"); otherwise today's set of
 *  this course, else the last used one, else the newest. */
/** Question set selected in the dropdown, once loaded. */
function currentSet(L: LiveCtx): QuestionSet | undefined {
  return L.setId === null ? undefined : L.setCache.get(L.setId);
}

export function chooseSet(L: LiveCtx): void {
  const handed = sessionStorage.getItem(`wissma.startSet.${L.courseId}`);
  if (handed !== null) {
    sessionStorage.removeItem(`wissma.startSet.${L.courseId}`);
    L.setId = L.sets.some((s: SetSummary) => s.id === Number(handed)) ? Number(handed) : null;
    return;
  }
  const own = L.sets.filter((s: SetSummary) => s.course_id === L.courseId);
  const last = Number(localStorage.getItem(`wissma.lastSet.${L.courseId}`));
  L.setId = (own.find((s: SetSummary) => s.lesson_date === isoDay(0))
    || own.find((s: SetSummary) => s.id === last) || own[0])?.id ?? null;
}

export function setOption(L: LiveCtx, s: SetSummary): string {
  const date = s.lesson_date ? `${dayLabel(s.lesson_date)} · ` : "";
  return `<option value="${s.id}" ${s.id === L.setId ? "selected" : ""}>${esc(date + s.title)} (${s.count})</option>`;
}

export function renderSetSelect(L: LiveCtx): void {
  const own = L.sets.filter((s: SetSummary) => s.course_id === L.courseId);
  const other = L.sets.filter((s) => s.course_id !== L.courseId);
  $<HTMLSelectElement>("#setSel").innerHTML = `<option value="" ${L.setId ? "" : "selected"}>${t("t.choose_set")}</option>
    ${own.length ? `<optgroup label="${esc(L.st?.course || t("t.this_course_group"))}">${own.map((s) => setOption(L, s)).join("")}</optgroup>` : ""}
    ${other.length ? `<optgroup label="${esc(t("t.other_courses"))}">${other.map((s) => setOption(L, s)).join("")}</optgroup>` : ""}`;
}

// -------------------------------------------------------- data helpers
export async function loadSet(L: LiveCtx, id: number | null): Promise<QuestionSet | null> {
  if (!id) return null;
  if (!L.setCache.has(id)) L.setCache.set(id, await api(`/api/teacher/sets/${id}`));
  return L.setCache.get(id) ?? null;
}

export function askedIndexes(L: LiveCtx): { asked: Set<number>; lastIdx: number } {
  const asked = new Set<number>();
  let lastIdx = -1;
  for (const h of L.st?.history || []) {
    if (h.source?.set_id === L.setId) { asked.add(h.source.index); lastIdx = h.source.index; }
  }
  return { asked, lastIdx };
}

export function validQ(L: LiveCtx, q: Partial<ApiQuestion>): boolean {
  return !!(q.text?.trim() && (q.options?.length ?? 0) >= 2 && q.correct !== undefined && q.options?.[q.correct]?.trim());
}

/** Next question: the one after the last asked from this set, skipping asked/invalid ones. */
export function nextQuestionIndex(L: LiveCtx): number | null {
  const set = currentSet(L);
  if (!set) return null;
  const { asked, lastIdx } = askedIndexes(L);
  const n = set.questions.length;
  for (let k = 1; k <= n; k++) {
    const i = (lastIdx + k) % n;
    if (!asked.has(i) && validQ(L, set.questions[i])) return i;
  }
  return null;
}

/** Question that "Frage starten" / "Nächste Frage" will start. */
export function upcoming(L: LiveCtx): number | null {
  const set = currentSet(L);
  if (L.picked !== null && set && validQ(L, set.questions[L.picked] || {})) return L.picked;
  return nextQuestionIndex(L);
}

export function previewHtml(L: LiveCtx, i: number): string {
  const all = currentSet(L)?.questions;
  if (!all) return "";
  const q = all[i];
  const asked = askedIndexes(L).asked.has(i);
  return `<p class="q">${multiline(q.text)} <span class="q-num">${t("t.q_of", { i: i + 1, n: all.length })}</span></p>
    <div class="opts-plain">${q.options.map((o: string, k: number) => `<div class="${k === q.correct ? "is-correct" : ""}">
      <span class="letter c${k}">${LETTERS[k]}</span>${esc(o)}</div>`).join("")}</div>
    ${q.explanation ? `<p class="small muted"><strong>${t("explanation")}:</strong> ${multiline(q.explanation)}</p>` : ""}
    ${asked ? `<p class="small muted">${t("t.already_asked")}</p>` : ""}`;
}

export function startQuestion(L: LiveCtx, i: number): void {
  const set = currentSet(L);
  const q = set?.questions[i];
  if (!q || !validQ(L, q)) return;
  L.picked = null;
  // Last open question of the set -> its reveal shows the final leaderboard.
  const { asked } = askedIndexes(L);
  const last = set.questions.every((x: ApiQuestion, k: number) => k === i || asked.has(k) || !validQ(L, x));
  L.send({ cmd: "start", question: q, duration: L.duration, source: { set_id: L.setId, index: i }, last });
  // The server dates a used set "today"; mirror that in the selector.
  const meta = L.sets.find((s) => s.id === L.setId);
  if (meta && meta.lesson_date !== isoDay(0)) { meta.lesson_date = isoDay(0); renderSetSelect(L); }
}

// -------------------------------------------------------- rendering
export function renderQList(L: LiveCtx): void {
  const box = $("#qlist");
  const set = currentSet(L);
  if (!set) {
    box.innerHTML = `<p class="muted small" style="padding:0 .4rem">${!L.sets.length ? t("t.no_sets_yet_html") : L.setId ? t("t.loading") : t("t.pick_set")}</p>`;
    return;
  }
  const { asked } = askedIndexes(L);
  // The selection stays on the question being asked until another one is picked.
  const src = L.st?.round?.source;
  const current = L.st && L.st.phase !== "lobby" && L.picked === null && src?.set_id === L.setId ? src.index : null;
  const next = current === null ? upcoming(L) : null;
  box.innerHTML = set.questions.length ? set.questions.map((q: ApiQuestion, i: number) => {
    const valid = validQ(L, q);
    return `<button class="qrow ${asked.has(i) ? "asked" : ""} ${valid ? "" : "invalid"} ${i === next ? "next" : ""} ${i === L.picked || i === current ? "picked" : ""}"
      data-qi="${i}" ${valid ? "" : `disabled title="${esc(t("t.incomplete"))}"`}>
      <span class="n">${asked.has(i) ? "✓" : i + 1}</span><span class="t">${esc(q.text || t("t.no_text"))}</span></button>`;
  }).join("") : `<p class="muted small">${t("t.set_empty")}</p>`;
}
