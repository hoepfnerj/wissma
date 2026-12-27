// Dashboard: courses, sets and past lessons overview.
import {
  $, dayLabel, esc, t,
} from "../../common";
import { closeModal, copyJoinBtn, copyText, courseDialog, openModal } from "../dialogs";
import { api, app, view } from "../state";
import type { Course, SessionRow, SetSummary, YearBoard } from "../../types";
import { endingSoonHtml, newSetDialog, pagedSessions, setRows, startButton, startLesson, today } from "../ui";

export async function viewDashboard(): Promise<void> {
  const [courses, sets, archived, yearBoards] = await Promise.all([
    api<Course[]>("/api/teacher/courses"), api<SetSummary[]>("/api/teacher/sets"),
    api<SessionRow[]>("/api/teacher/sessions?archived=true"),
    api<YearBoard[]>("/api/teacher/year-boards"),
  ]);
  const unassigned = sets.filter((s) => !s.course_id);

  view.innerHTML = `
  <section>
    <div class="section-head"><h2>${t("t.my_courses")}</h2><button data-act="new-course">${t("t.add_course")}</button></div>
    ${courses.length ? `<div class="grid-cards">${courses.map((c) => {
      const own = sets.filter((s) => s.course_id === c.id); // sorted by date
      const todays = own.find((s) => s.lesson_date === today());
      return `<div class="card course-card">
        <div class="row" style="flex-wrap:nowrap"><a class="course-title" href="#/course/${c.id}"><h3>${esc(c.name)}</h3></a></div>
        <div class="muted small">${t("t.n_devices", { n: c.devices })} · ${t("t.code")} <span class="code">${esc(c.join_code)}</span>${copyJoinBtn(c.join_code)}</div>
        <div class="muted small">${t("t.course_ends_on", { date: dayLabel(c.end_date) })}</div>
        ${endingSoonHtml(c.end_date)}
        <div class="set-pick">
          <label for="setpick-${c.id}">${t("t.question_set")}</label>
          <div class="row" style="flex-wrap:nowrap">
            <select id="setpick-${c.id}" data-setpick="${c.id}" class="${todays ? "has-today" : ""}">
              <option value="">${t("t.no_set_opt")}</option>
              ${own.map((s) => `<option value="${s.id}" ${s === todays ? "selected" : ""} ${s.lesson_date === today() ? 'data-today="1"' : ""}>${esc(s.lesson_date ? `${dayLabel(s.lesson_date)} · ` : "")}${esc(s.title)} (${s.count})</option>`).join("")}
            </select>
            <a class="btn icon ghost ${todays ? "" : "hidden"}" data-edit-set="${c.id}" href="${todays ? `#/set/${todays.id}` : "#/"}" title="${esc(t("t.edit_set"))}">✎</a>
            <button class="icon" data-new-set="${c.id}" title="${esc(t("t.add_set"))}" aria-label="${esc(t("t.add_set"))}">＋</button>
          </div>
        </div>
        <div class="row">${startButton(c)}
          <a class="btn" href="#/course/${c.id}">${t("t.open_course")}</a></div>
      </div>`;
    }).join("")}</div>`
      : `<div class="card empty">${t("t.no_courses")}</div>`}
  </section>

  ${unassigned.length ? `<section>
    <div class="section-head"><h2>${t("t.unassigned_sets")}</h2></div>
    <div class="list">${setRows(unassigned)}</div>
    <p class="muted small">${t("t.unassigned_hint")}</p></section>` : ""}

  ${yearBoards.length ? `<section><details><summary>${t("t.year_boards", { n: yearBoards.length })}</summary>
    <div class="stack" style="margin-top:.6rem">${yearBoards.map((b) => `<div class="card">
      <h3 style="margin:0">${esc(b.course_name)}</h3>
      <div class="muted small">${t("t.course_ended_on", { date: dayLabel(b.course_end) })}</div>
      <ol class="year-board">${b.rows.map((r) => `<li value="${r.rank}">${esc(r.emoji)} ${esc(r.nickname)} · ${t("t.year_points", { n: r.points })}</li>`).join("")}</ol>
    </div>`).join("")}</div></details></section>` : ""}

  ${archived.length ? `<section><details><summary>${t("t.archived_lessons", { n: archived.length })}</summary>
    <div id="archivedSessions" style="margin-top:.6rem"></div></details></section>` : ""}

  <section class="muted small">
    <button class="ghost small" data-act="device">${t("t.add_device")}</button>
  </section>`;
  if (archived.length) pagedSessions($("#archivedSessions"), archived, { showCourse: true });

  view.onclick = async (e) => {
    const target = e.target as HTMLElement;
    const start = target.closest<HTMLElement>("[data-start]");
    if (start) {
      // Hand the chosen set (possibly none) over to the live view.
      const pick = view.querySelector<HTMLSelectElement>(`[data-setpick="${start.dataset.start}"]`);
      sessionStorage.setItem(`wissma.startSet.${start.dataset.start}`, pick?.value ?? "");
      await startLesson(start.dataset.start as string);
      return;
    }
    const open = target.closest<HTMLElement>("[data-open-course]");
    if (open) {
      const pick = view.querySelector<HTMLSelectElement>(`[data-setpick="${open.dataset.openCourse}"]`);
      if (pick?.dataset.changed) sessionStorage.setItem(`wissma.startSet.${open.dataset.openCourse}`, pick.value);
      return; // the link navigates
    }
    const ns = target.closest<HTMLElement>("[data-new-set]");
    if (ns) { await newSetDialog(Number(ns.dataset.newSet)); return; }
    const act = target.closest<HTMLElement>("[data-act]")?.dataset.act;
    if (act === "new-course") {
      const body = await courseDialog(t("t.new_course"), {}, t("create"));
      if (body) {
        const c = await api<Course>("/api/teacher/courses", { method: "POST", body });
        sessionStorage.setItem(`wissma.courseTab.${c.id}`, "join"); // new course: show joining first
        location.hash = `#/course/${c.id}`;
      }
    } else if (act === "device") {
      const s = await api<{ code: string; link: string }>("/api/teacher/setup-code", { method: "POST" });
      const link = `${location.origin}${s.link}`;
      const box = openModal(`<h2>${t("t.add_device_title")}</h2>
        <p>${t("t.add_device_html", { host: esc(location.host) })}</p>
        <p class="code join-code" style="font-size:2rem">${esc(s.code)}</p>
        <p class="muted small">${t("t.add_device_link")} <br><a href="${esc(link)}">${esc(link)}</a><br>
        ${t("t.add_device_valid")}</p>
        <div class="row end"><button data-copy>${t("t.copy_link")}</button><button class="primary" data-x>${t("t.done")}</button></div>`);
      $("[data-x]", box).onclick = closeModal;
      $("[data-copy]", box).onclick = () => copyText(link, t("t.link"));
    }
  };
  view.onchange = (e) => {
    const target = e.target as HTMLElement;
    const pick = target.closest<HTMLSelectElement>("[data-setpick]");
    if (!pick) return;
    pick.dataset.changed = "1";
    pick.classList.toggle("has-today", pick.selectedOptions[0]?.dataset.today === "1");
    const edit = view.querySelector<HTMLAnchorElement>(`[data-edit-set="${pick.dataset.setpick}"]`) as HTMLAnchorElement; // always rendered with the select
    edit.classList.toggle("hidden", !pick.value);
    edit.href = pick.value ? `#/set/${pick.value}` : "#/";
  };
  app.cleanup = () => { view.onclick = null; view.onchange = null; };
}
