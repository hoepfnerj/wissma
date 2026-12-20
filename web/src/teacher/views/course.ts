// Course page: join code, students, sets, lessons.
import {
  $, esc, formatDate, t, toast,
} from "../../common";
import { confirmDeleteCourse, confirmDeleteStudent, copyJoinBtn, copyText, courseDialog } from "../dialogs";
import { api, app, view } from "../state";
import type { Course, CourseDetail, CourseDevice, SessionRow, SetSummary } from "../../types";
import { crumbs, newSetDialog, pagedSessions, setRows, startButton, startLesson } from "../ui";

function devicesHtml(devices: CourseDevice[]): string {
  if (!devices.length) return `<p class="muted">${t("t.no_devices_joined")}</p>`;
  return `<table>
    <tr><th>${t("t.col_name")}</th><th>${t("t.col_joined")}</th><th>${t("t.col_last_seen")}</th><th></th></tr>
    ${devices.map((d) => `<tr data-row="${esc(d.id)}"><td data-name-cell>${esc(d.emoji)} ${esc(d.nickname)}</td>
      <td class="small muted">${formatDate(d.joined_at)}</td>
      <td class="small muted">${d.last_seen ? formatDate(d.last_seen) : "–"}</td>
      <td style="text-align:right"><button class="icon" data-reroll="${esc(d.id)}" title="${esc(t("t.new_name_title"))}">${t("t.new_name")}</button>
      <button class="icon danger" data-remove="${esc(d.id)}" data-name="${esc(d.nickname)}">${t("delete")}</button></td></tr>`).join("")}
    </table>`;
}

export async function viewCourse(id: number): Promise<void> {
  const [c, sets, sessions, courses] = await Promise.all([
    api<CourseDetail>(`/api/teacher/courses/${id}`), api<SetSummary[]>(`/api/teacher/sets?course_id=${id}`),
    api<SessionRow[]>(`/api/teacher/sessions?course_id=${id}`), api<Course[]>("/api/teacher/courses"),
  ]);
  const live = courses.find((x) => x.id === id);
  const link = `${location.origin}/join/${c.join_code}`;
  view.innerHTML = `${crumbs([t("t.overview"), "#/"], c.name)}
    <div class="section-head"><div class="course-heading"><h1 style="margin:0">${esc(c.name)}</h1>
      ${c.subject || c.class_name ? `<div class="muted" data-course-meta>${esc([c.subject, c.class_name && t("t.class_n", { name: c.class_name })].filter(Boolean).join(" · "))}</div>` : ""}</div>
      <span class="spacer"></span>
      ${startButton(live || c)}
      <button data-act="rename">${t("t.edit")}</button>
      <button class="danger" data-act="delete">${t("t.delete_course")}</button></div>

    <div class="tabs" id="courseTabs">
      <button data-tab="sets">${t("t.sets")}</button>
      <button data-tab="past">${t("t.past_lessons")}</button>
      <button data-tab="join">${t("t.join_devices")} (<span id="devCount">${c.devices.length}</span>)</button>
    </div>

    <section data-panel="sets" style="margin-top:1rem">
      <div class="section-head"><h2>${t("t.sets")}</h2><span class="spacer"></span><button class="primary" data-act="new-set">${t("t.add_set")}</button></div>
      <div class="list">${setRows(sets) || `<div class="empty">${t("t.no_sets_course")}</div>`}</div>
    </section>

    <section data-panel="past" style="margin-top:1rem">
      <div class="section-head"><h2>${t("t.past_lessons")}</h2></div>
      <div id="pastSessions"></div>
      <p class="muted small">${t("t.retention")}</p>
    </section>

    <section data-panel="join" class="card" style="margin-top:1rem">
      <div>
        <div><label>${t("t.course_code")}</label><div class="code join-code">${esc(c.join_code)}${copyJoinBtn(c.join_code)}</div></div>
        <div style="margin-top:1rem">
          <strong>${t("t.join_how")}</strong>
          <ol style="margin:.4rem 0 0;padding-left:1.2rem">
            <li>${t("t.join_1_html")}</li>
            <li>${t("t.join_2_html")}</li>
            <li>${t("t.join_3_html", { code: esc(c.join_code) })}</li>
          </ol>
          <p class="muted small" style="margin-top:.6rem">${t("t.join_other_html", { url: `${esc(location.host)}/join/${esc(c.join_code)}` })}</p>
          <button data-act="copy">${t("t.copy_link")}</button>
        </div>
        <div id="devTable" style="margin-top:1rem">${devicesHtml(c.devices)}</div>
      </div>
    </section>`;
  // Tabs: the chosen tab survives re-renders; a freshly created course starts on "join".
  const tabKey = `wissma.courseTab.${id}`;
  const showTab = (name: string) => {
    sessionStorage.setItem(tabKey, name);
    view.querySelectorAll<HTMLElement>("[data-tab]").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
    view.querySelectorAll<HTMLElement>("[data-panel]").forEach((p) => { p.hidden = p.dataset.panel !== name; });
  };
  const saved = sessionStorage.getItem(tabKey);
  showTab(saved === "past" || saved === "join" ? saved : "sets");
  $("#courseTabs").onclick = (e) => {
    const name = (e.target as HTMLElement).closest<HTMLElement>("[data-tab]")?.dataset.tab;
    if (name) showTab(name);
  };
  pagedSessions($("#pastSessions"), sessions);

  view.onclick = async (e) => {
    const target = e.target as HTMLElement;
    const act = target.closest<HTMLElement>("[data-act]")?.dataset.act;
    const reroll = target.closest<HTMLElement>("[data-reroll]");
    const remove = target.closest<HTMLElement>("[data-remove]");
    const start = target.closest<HTMLElement>("[data-start]");
    if (start) await startLesson(start.dataset.start as string);
    else if (act === "new-set") await newSetDialog(id);
    else if (act === "copy") copyText(link, t("t.link"));
    else if (act === "rename") {
      const body = await courseDialog(t("t.edit_course"), c);
      if (body) { await api(`/api/teacher/courses/${id}`, { method: "PUT", body }); app.route(); }
    } else if (act === "delete") {
      const choice = await confirmDeleteCourse(c.name);
      if (choice) {
        await api(`/api/teacher/courses/${id}?delete_sets=${choice.deleteSets}`, { method: "DELETE" });
        location.hash = "#/";
      }
    } else if (reroll) {
      // Update only this row – the section stays open, no scroll jump.
      const d = await api<CourseDevice>(`/api/teacher/courses/${id}/devices/${reroll.dataset.reroll}/reroll`, { method: "POST" });
      const row = reroll.closest("tr") as HTMLTableRowElement;
      $("[data-name-cell]", row).textContent = `${d.emoji} ${d.nickname}`;
      $("[data-remove]", row).dataset.name = d.nickname;
      toast(t("t.new_name_toast", { name: d.nickname }), "ok");
    } else if (remove) {
      if (await confirmDeleteStudent(remove.dataset.name as string)) {
        await api(`/api/teacher/courses/${id}/devices/${remove.dataset.remove}`, { method: "DELETE" });
        toast(t("t.student_deleted", { name: remove.dataset.name as string }), "ok");
        remove.closest("tr")?.remove();
        $("#devCount").textContent = String(view.querySelectorAll("tr[data-row]").length);
      }
    }
  };
  // New students show up on their own: refresh the device list every 2 seconds.
  let shown = JSON.stringify(c.devices);
  const poll = setInterval(async () => {
    if (document.hidden) return;
    try {
      const fresh = await api<CourseDetail>(`/api/teacher/courses/${id}`);
      const now = JSON.stringify(fresh.devices);
      if (now === shown) return;
      shown = now;
      $("#devTable").innerHTML = devicesHtml(fresh.devices);
      $("#devCount").textContent = String(fresh.devices.length);
    } catch { /* transient error: try again next tick */ }
  }, 2000);
  app.cleanup = () => { clearInterval(poll); view.onclick = null; };
}
