// Course page: join code, students, sets, lessons.
import {
  $, esc, formatDate, t, toast,
} from "../../common";
import { closeModal, confirmDeleteCourse, confirmDeleteStudent, confirmDeleteStudents, confirmRenameStudent, copyJoinBtn, copyText, courseDialog, openModal } from "../dialogs";
import { api, app, view } from "../state";
import type { Course, CourseDetail, CourseDevice, SessionRow, SetSummary } from "../../types";
import { crumbs, endingSoonHtml, newSetDialog, pagedSessions, setRows, startButton, startLesson } from "../ui";

function devicesHtml(devices: CourseDevice[], selected: Set<string>): string {
  if (!devices.length) return `<p class="muted">${t("t.no_devices_joined")}</p>`;
  const all = devices.every((d) => selected.has(d.id));
  return `<div class="row" style="margin-bottom:.5rem">
      <button class="danger" data-bulk-delete ${selected.size ? "" : "hidden"}>${t("t.delete_selected", { count: selected.size })}</button></div>
    <table>
    <tr><th style="width:2rem"><input type="checkbox" data-sel-all title="${esc(t("t.select_all"))}" ${all ? "checked" : ""}></th><th>${t("t.col_name")}</th><th>${t("t.col_joined")}</th><th>${t("t.col_last_seen")}</th><th>${t("t.col_points")}</th><th></th></tr>
    ${devices.map((d) => `<tr data-row="${esc(d.id)}"><td><input type="checkbox" data-sel="${esc(d.id)}" ${selected.has(d.id) ? "checked" : ""}></td><td data-name-cell>${esc(d.emoji)} ${esc(d.nickname)}</td>
      <td class="small muted">${formatDate(d.joined_at)}</td>
      <td class="small muted">${d.last_seen ? formatDate(d.last_seen) : "–"}</td>
      <td>${d.points}</td>
      <td style="text-align:right"><button class="icon" data-recovery="${esc(d.id)}" title="${esc(t("t.recovery_title_btn"))}">${t("t.recovery_btn")}</button>
      <button class="icon" data-reroll="${esc(d.id)}" title="${esc(t("t.new_name_title"))}">${t("t.new_name")}</button>
      <button class="icon danger" data-remove="${esc(d.id)}" data-name="${esc(d.nickname)}">${t("remove")}</button></td></tr>`).join("")}
    </table>`;
}

export async function viewCourse(id: number): Promise<void> {
  const selected = new Set<string>(); // students ticked for bulk delete; survives the 2 s refresh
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

    ${endingSoonHtml(c.end_date)}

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
        <div id="devTable" style="margin-top:1rem">${devicesHtml(c.devices, selected)}</div>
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

  const renderDevices = (devices: CourseDevice[]) => {
    for (const x of [...selected]) if (!devices.some((d) => d.id === x)) selected.delete(x);
    $("#devTable").innerHTML = devicesHtml(devices, selected);
    $("#devCount").textContent = String(devices.length);
  };
  view.onchange = (e) => {
    const el = e.target as HTMLInputElement;
    const rows = [...view.querySelectorAll<HTMLInputElement>("[data-sel]")];
    if (el.matches("[data-sel-all]")) rows.forEach((r) => { r.checked = el.checked; });
    else if (!el.matches("[data-sel]")) return;
    selected.clear();
    rows.filter((r) => r.checked).forEach((r) => selected.add(r.dataset.sel as string));
    const all = view.querySelector<HTMLInputElement>("[data-sel-all]");
    if (all) all.checked = rows.length > 0 && selected.size === rows.length;
    const btn = view.querySelector<HTMLElement>("[data-bulk-delete]");
    if (btn) {
      btn.hidden = selected.size === 0;
      btn.textContent = t("t.delete_selected", { count: selected.size });
    }
  };
  let shown = JSON.stringify(c.devices);
  view.onclick = async (e) => {
    const target = e.target as HTMLElement;
    const act = target.closest<HTMLElement>("[data-act]")?.dataset.act;
    const reroll = target.closest<HTMLElement>("[data-reroll]");
    const recovery = target.closest<HTMLElement>("[data-recovery]");
    const remove = target.closest<HTMLElement>("[data-remove]");
    const start = target.closest<HTMLElement>("[data-start]");
    const bulk = target.closest<HTMLElement>("[data-bulk-delete]");
    if (bulk) {
      const ids = [...selected];
      if (ids.length && await confirmDeleteStudents(ids.length)) {
        await api(`/api/teacher/courses/${id}/devices/delete`, { method: "POST", body: { ids } });
        toast(t("t.students_deleted", { count: ids.length }), "ok");
        const fresh = await api<CourseDetail>(`/api/teacher/courses/${id}`);
        shown = JSON.stringify(fresh.devices);
        renderDevices(fresh.devices);
      }
    } else if (start) await startLesson(start.dataset.start as string);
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
    } else if (recovery) {
      const name = $("[data-remove]", recovery.closest("tr") as HTMLElement).dataset.name as string;
      const res = await api<{ code: string }>(`/api/teacher/courses/${id}/devices/${recovery.dataset.recovery}/recovery-code`, { method: "POST" });
      const box = openModal(`<h2>${esc(t("t.recovery_title", { name }))}</h2>
        <div class="code" style="font-size:2.2rem;text-align:center">${esc(res.code)}</div>
        <p class="muted">${esc(t("t.recovery_info", { name }))}</p>
        <div class="row end"><button type="button" data-copy>${t("t.recovery_copy")}</button>
          <button type="button" class="primary" data-x>${t("close")}</button></div>`);
      $("[data-x]", box).onclick = closeModal;
      $("[data-copy]", box).onclick = () => copyText(res.code, t("t.recovery_code"));
    } else if (reroll) {
      const oldName = $("[data-remove]", reroll.closest("tr") as HTMLElement).dataset.name as string;
      if (!(await confirmRenameStudent(oldName))) return;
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
        selected.delete(remove.dataset.remove as string);
        const fresh = await api<CourseDetail>(`/api/teacher/courses/${id}`);
        shown = JSON.stringify(fresh.devices);
        renderDevices(fresh.devices);
      }
    }
  };
  // New students show up on their own: refresh the device list every 2 seconds.
  const poll = setInterval(async () => {
    if (document.hidden) return;
    try {
      const fresh = await api<CourseDetail>(`/api/teacher/courses/${id}`);
      const now = JSON.stringify(fresh.devices);
      if (now === shown) return;
      shown = now;
      renderDevices(fresh.devices);
    } catch { /* transient error: try again next tick */ }
  }, 2000);
  app.cleanup = () => { clearInterval(poll); view.onclick = null; view.onchange = null; };
}
