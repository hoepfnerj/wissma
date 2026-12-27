// Small UI pieces shared by several views (breadcrumbs, list rows, new-set dialog).
import {
  $, $$, dayLabel, esc, formatDate, isoDay, nextWorkdays, shortDayLabel, t,
} from "../common";
import type { Course, SessionRow, SetSummary } from "../types";
import { busyStudentsDialog, closeModal, confirmBox, openModal, type BusyStudent } from "./dialogs";
import { api } from "./state";

/** Breadcrumb navigation, e.g. crumbs(["Übersicht", "#/"], ["English 9a", "#/course/3"], "Vokabeln").
 *  Entries with a link are clickable, a plain string is the current page. */
export function crumbs(...items: (string | [string, string])[]): string {
  return `<nav class="crumbs no-print">${items.map((it) => (Array.isArray(it)
    ? `<a href="${it[1]}">${esc(it[0])}</a>` : `<span>${esc(it)}</span>`)).join('<span class="sep">›</span>')}</nav>`;
}

export const today = (): string => isoDay(0);

/** Warning for a course that ends within the next two weeks (else ""). */
export function endingSoonHtml(endDate: string): string {
  if (endDate > isoDay(14)) return "";
  const [y, m, d] = endDate.split("-").map(Number);
  const [ty, tm, td] = isoDay(0).split("-").map(Number);
  const days = Math.round((Date.UTC(y, m - 1, d) - Date.UTC(ty, tm - 1, td)) / 86400000);
  return `<div class="ending-soon">⚠ ${esc(t("t.course_ending_soon", { days: Math.max(0, days), date: dayLabel(endDate) }))}</div>`;
}

export function setRows(sets: SetSummary[], { showCourse = false }: { showCourse?: boolean } = {}): string {
  if (!sets.length) return "";
  return sets.map((s) => `
    <a class="list-item ${s.lesson_date === today() ? "today" : ""}" href="#/set/${s.id}">
      <span class="date-badge ${s.lesson_date ? "" : "none"}">${s.lesson_date ? esc(dayLabel(s.lesson_date)) : t("t.no_date")}</span>
      <strong>${esc(s.title)}</strong>
      <span class="muted small">${t("t.n_questions", { n: s.count })}</span>
      ${showCourse && s.course ? `<span class="muted small">· ${esc(s.course)}</span>` : ""}
    </a>`).join("");
}

export function sessionRows(sessions: SessionRow[], { showCourse = false }: { showCourse?: boolean } = {}): string {
  return sessions.map((s) => `
    <a class="list-item" href="#/report/${s.id}"><strong>${formatDate(s.started_at)}</strong>
      ${showCourse ? `<span>${esc(s.course)}</span>` : ""}
      <span class="muted small">${t("t.n_rounds", { n: s.rounds })}</span>
      <span class="spacer"></span><span class="muted small">${t("t.report_link")}</span></a>`).join("");
}

/** Past lessons, 5 per page. Renders into `el` and wires its own buttons. */
export const SESSIONS_PER_PAGE = 5;
export function pagedSessions(el: HTMLElement, sessions: SessionRow[], opts: { showCourse?: boolean } = {}): void {
  let page = 0;
  const pages = Math.max(1, Math.ceil(sessions.length / SESSIONS_PER_PAGE));
  const draw = () => {
    const part = sessions.slice(page * SESSIONS_PER_PAGE, (page + 1) * SESSIONS_PER_PAGE);
    el.innerHTML = `<div class="list">${sessionRows(part, opts) || `<div class="empty">${t("t.no_lessons")}</div>`}</div>
      ${pages > 1 ? `<div class="pager">
        <button class="icon" data-page="-1" ${page === 0 ? "disabled" : ""}>${t("t.newer")}</button>
        <span class="muted small">${t("t.page_of", { page: page + 1, pages, n: sessions.length })}</span>
        <button class="icon" data-page="1" ${page >= pages - 1 ? "disabled" : ""}>${t("t.older")}</button></div>` : ""}`;
  };
  el.onclick = (e) => {
    const b = (e.target as HTMLElement).closest<HTMLElement>("[data-page]");
    if (!b) return;
    e.stopPropagation();
    page = Math.min(pages - 1, Math.max(0, page + Number(b.dataset.page)));
    draw();
  };
  draw();
}

/** Quick-pick buttons for the next 5 working days. */
export function dayButtons(selected: string | null): string {
  return `<div class="day-picks">${nextWorkdays(5).map((d) => `<button type="button"
    class="icon ${d === selected ? "active" : ""}" data-pick-day="${d}">${shortDayLabel(d)}</button>`).join("")}</div>`;
}

/** Wire day buttons inside `root` to a date input; `onPick(iso)` optional. */
export function wireDayButtons(root: ParentNode, input: HTMLInputElement, onPick?: (iso: string) => void): void {
  const mark = () => $$("[data-pick-day]", root).forEach((b) => {
    b.classList.toggle("active", b.dataset.pickDay === input.value);
  });
  $$("[data-pick-day]", root).forEach((b) => {
    b.onclick = () => { input.value = b.dataset.pickDay ?? ""; mark(); onPick?.(input.value); };
  });
  input.addEventListener("change", mark);
}

/** Dialog: new question set with optional course and date. */
export async function newSetDialog(courseId: number | null = null): Promise<void> {
  const courses = await api<Course[]>("/api/teacher/courses");
  const box = openModal(`<h2>${t("t.new_set")}</h2>
    <form class="stack">
      <div><label>${t("t.title")}</label><input name="title" placeholder="${esc(t("t.title_placeholder"))}" required></div>
      <div><label>${t("t.course")}</label><select name="course">
        ${courses.map((c) => `<option value="${c.id}" ${c.id === courseId ? "selected" : ""}>${esc(c.name)}</option>`).join("")}
        <option value="" ${courseId ? "" : "selected"}>${t("t.no_course_opt")}</option></select></div>
      <div><label>${t("t.lesson_date_opt")}</label>
        <input name="date" type="date" style="width:auto">${dayButtons(null)}</div>
      <div class="row end"><button type="button" data-x>${t("cancel")}</button>
        <button class="primary">${t("create")}</button></div>
    </form>`);
  const form = $<HTMLFormElement>("form", box);
  // not form.title etc.: `title` would resolve to HTMLElement.title in the DOM typings
  const title = $<HTMLInputElement>("[name=title]", form);
  const course = $<HTMLSelectElement>("[name=course]", form);
  const date = $<HTMLInputElement>("[name=date]", form);
  title.focus();
  wireDayButtons(box, date);
  $("[data-x]", box).onclick = closeModal;
  form.onsubmit = async (e) => {
    e.preventDefault();
    const res = await api<{ id: number }>("/api/teacher/sets", {
      method: "POST",
      body: {
        title: title.value.trim(), questions: [],
        course_id: Number(course.value) || null, lesson_date: date.value || null,
      },
    });
    closeModal();
    location.hash = `#/set/${res.id}`;
  };
}

export async function startLesson(courseId: number | string): Promise<void> {
  // One lesson at a time: ask before ending another running one.
  const courses = await api<Course[]>("/api/teacher/courses");
  const other = courses.find((c) => c.session_id && String(c.id) !== String(courseId));
  if (other && !(await confirmBox(t("t.stop_other_html", { name: esc(other.name) }),
    { ok: t("t.stop_other_ok"), danger: true }))) return;
  // Students still connected to ANOTHER teacher's lesson: start with or without them.
  const busy = await api<BusyStudent[]>(`/api/teacher/courses/${courseId}/busy-students`);
  let choice = "";
  if (busy.length) {
    const c = await busyStudentsDialog(busy);
    if (!c) return;
    choice = c;
  }
  const res = await api<{ session_id: number }>(
    `/api/teacher/courses/${courseId}/session?stop_others=${other ? "true" : "false"}${choice ? `&busy=${choice}` : ""}`,
    { method: "POST" });
  location.hash = `#/live/${res.session_id}`;
}

export function startButton(c: { id: number; session_id?: number | null }): string {
  return c.session_id
    ? `<a class="btn ok" href="#/live/${c.session_id}" data-open-course="${c.id}">${t("t.lesson_running")}</a>`
    : `<button class="primary" data-start="${c.id}">${t("t.start_lesson")}</button>`;
}
