import {
  $, $$, LANG, LETTERS, LOCALE, LiveSocket, api as rawApi, dayLabel, esc, formatDate, formatTime,
  isoDay, multiline, nextWorkdays, shortDayLabel, t, toast,
} from "/static/common.js";
import {
  FORMAT_HELP, aiPrompt, emptyQuestion, fromApi, isComplete, parse, serialize, toApi,
} from "/static/qformat.js";

const TOKEN_KEY = "wissma.teacher.token";
const view = $("#view");
const modal = $("#modal");
let token = localStorage.getItem(TOKEN_KEY);
let me = null;
let cleanup = null; // called when leaving the current view

const api = (path, opts = {}) => rawApi(path, { ...opts, token }).catch((e) => {
  if (e.status === 401) { logout(); }
  throw e;
});

function logout() {
  localStorage.removeItem(TOKEN_KEY);
  token = null;
  me = null;
  route();
}

// ================================================================== dialogs
function openModal(html) {
  modal.innerHTML = `<div class="card stack">${html}</div>`;
  modal.classList.remove("hidden");
  return modal.firstElementChild;
}
function closeModal() {
  modal.classList.add("hidden");
  modal.innerHTML = "";
}
modal.addEventListener("click", (e) => { if (e.target === modal) closeModal(); });

/** Create / edit a course: subject, class and an optional display name
 *  (defaults to "Fach Klasse"). Resolves to the body for the API or null. */
function courseDialog(title, c = {}, ok = t("save")) {
  return new Promise((resolve) => {
    const box = openModal(`<h2>${esc(title)}</h2>
      <form class="stack">
        <div class="row" style="gap:.8rem">
          <div style="flex:2"><label>${t("t.subject")}</label>
            <input name="subject" value="${esc(c.subject || "")}" placeholder="${esc(t("t.subject_placeholder"))}" maxlength="60"></div>
          <div style="flex:1"><label>${t("t.class")}</label>
            <input name="class_name" value="${esc(c.class_name || "")}" placeholder="${esc(t("t.class_placeholder"))}" maxlength="20"></div>
        </div>
        <div><label>${t("t.course_name")} <span class="muted small">${t("t.optional")}</span></label>
          <input name="name" value="${esc(c.name || "")}" maxlength="100"></div>
        <p class="muted small" style="margin:0">${t("t.course_prompt_hint")}</p>
        <div class="row end"><button type="button" data-x>${t("cancel")}</button>
          <button class="primary">${esc(ok)}</button></div></form>`);
    const f = box.querySelector("form");
    const auto = () => `${f.subject.value.trim()} ${f.class_name.value.trim()}`.trim();
    // The name follows subject + class until the teacher types an own name.
    let follow = !c.name || c.name === `${c.subject || ""} ${c.class_name || ""}`.trim();
    const sync = () => { f.name.placeholder = auto() || t("t.course_name_placeholder"); if (follow) f.name.value = auto(); };
    f.subject.oninput = f.class_name.oninput = sync;
    f.name.oninput = () => { follow = !f.name.value.trim(); };
    sync();
    f.subject.focus();
    box.querySelector("[data-x]").onclick = () => { closeModal(); resolve(null); };
    f.onsubmit = (e) => {
      e.preventDefault();
      const body = { subject: f.subject.value.trim(), class_name: f.class_name.value.trim(),
        name: f.name.value.trim() || auto() };
      if (!body.name) { toast(t("t.course_name_missing"), "error"); return; }
      closeModal();
      resolve(body);
    };
  });
}

function confirmBox(text, { ok = t("ok"), danger = false } = {}) {
  return new Promise((resolve) => {
    const box = openModal(`<p>${text}</p><div class="row end">
      <button data-x>${t("cancel")}</button>
      <button class="${danger ? "danger" : "primary"}" data-ok>${esc(ok)}</button></div>`);
    box.querySelector("[data-x]").onclick = () => { closeModal(); resolve(false); };
    box.querySelector("[data-ok]").onclick = () => { closeModal(); resolve(true); };
    box.querySelector("[data-ok]").focus();
  });
}

function confirmDeleteStudent(name) {
  return confirmBox(t("t.delete_student_html", { name: esc(name) }), { ok: t("delete"), danger: true });
}

/** Small action menu for a student chip in the live view. */
function studentMenu(name) {
  return new Promise((resolve) => {
    const box = openModal(`<h2>${esc(name)}</h2><div class="row end">
      <button data-x>${t("cancel")}</button>
      <button data-c="reroll">${t("t.new_name")}</button>
      <button class="danger" data-c="delete">${t("t.delete_more")}</button></div>`);
    box.querySelector("[data-x]").onclick = () => { closeModal(); resolve(null); };
    box.querySelectorAll("[data-c]").forEach((b) => {
      b.onclick = () => { closeModal(); resolve(b.dataset.c); };
    });
  });
}

async function copyText(text, what = t("t.text")) {
  try {
    await navigator.clipboard.writeText(text);
    toast(t("t.copied", { what }), "ok");
  } catch {
    openModal(`<h2>${esc(what)}</h2><textarea rows="10" readonly>${esc(text)}</textarea>
      <div class="row end"><button onclick="document.getElementById('modal').classList.add('hidden')">${t("close")}</button></div>`);
  }
}

const COPY_ICON = `<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/></svg>`;

/** Small icon button next to a course code: copies the join link. */
function copyJoinBtn(code) {
  const label = esc(t("t.copy_join_link"));
  return `<button type="button" class="copy-join" data-copy-join="${esc(code)}" title="${label}" aria-label="${label}">${COPY_ICON}</button>`;
}

// capture phase + preventDefault: also works inside <summary> without toggling it
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-copy-join]");
  if (!b) return;
  e.preventDefault();
  e.stopPropagation();
  copyText(`${location.origin}/j/${b.dataset.copyJoin}`, t("t.link"));
}, true);

// ================================================================== router
const routes = [
  [/^#?\/?$/, viewDashboard],
  [/^#\/course\/(\d+)$/, viewCourse],
  [/^#\/set\/(\d+)$/, viewSet],
  [/^#\/live\/(\d+)$/, viewLive],
  [/^#\/report\/(\d+)$/, viewReport],
];

async function route() {
  if (cleanup) { const c = cleanup; cleanup = null; await c(); }
  closeModal();
  $("#offline").classList.add("hidden");
  if (!token) { viewSetup(); return; }
  if (!me) {
    try {
      me = await api("/api/teacher/me");
    } catch (e) {
      if (e.status !== 401) view.innerHTML = `<p>${t("t.server_down")} <a href="">${t("t.reload")}</a></p>`;
      return;
    }
    $("#who").innerHTML = `${esc(me.name)} · <a href="#" id="logout">${t("t.logout")}</a>`;
    $("#logout").onclick = async (e) => {
      e.preventDefault();
      if (await confirmBox(t("t.logout_confirm"), { ok: t("t.logout"), danger: true })) logout();
    };
  }
  const hash = location.hash || "#/";
  for (const [re, fn] of routes) {
    const m = hash.match(re);
    if (m) {
      window.scrollTo(0, 0);
      try { await fn(...m.slice(1).map(Number)); } catch (e) { view.innerHTML = `<p class="muted">${esc(e.message)}</p>`; }
      return;
    }
  }
  location.hash = "#/";
}
window.addEventListener("hashchange", route);

// ================================================================== setup
function viewSetup() {
  $("#who").textContent = "";
  const code = new URLSearchParams(location.search).get("setup") || "";
  view.innerHTML = `<div class="card stack" style="max-width:460px;margin:3rem auto">
    <h1>${t("t.setup_title")}</h1>
    <p class="muted">${t("t.setup_hint")}</p>
    <form class="stack" id="setupForm">
      <div><label>${t("t.setup_code")}</label>
        <input name="code" class="code" value="${esc(code)}" placeholder="XXXX-XXXX" autocapitalize="characters" autocomplete="off" required></div>
      <div><label>${t("t.device_label")}</label>
        <input name="label" placeholder="${esc(t("t.device_label_placeholder"))}"></div>
      <button class="primary big">${t("t.setup_btn")}</button>
    </form></div>`;
  $("#setupForm").onsubmit = async (e) => {
    e.preventDefault();
    const f = e.target;
    try {
      const res = await rawApi("/api/teacher/claim", {
        method: "POST", body: { code: f.code.value, label: f.label.value },
      });
      token = res.token;
      localStorage.setItem(TOKEN_KEY, token);
      history.replaceState(null, "", "/t#/");
      toast(t("t.welcome", { name: res.teacher.name }), "ok");
      route();
    } catch (err) {
      toast(err.message, "error");
    }
  };
}

// ================================================================== shared pieces
/** Breadcrumb navigation, e.g. crumbs(["Übersicht", "#/"], ["English 9a", "#/course/3"], "Vokabeln").
 *  Entries with a link are clickable, a plain string is the current page. */
function crumbs(...items) {
  return `<nav class="crumbs no-print">${items.map((it) => (Array.isArray(it)
    ? `<a href="${it[1]}">${esc(it[0])}</a>` : `<span>${esc(it)}</span>`)).join('<span class="sep">›</span>')}</nav>`;
}

const today = () => isoDay(0);

function setRows(sets, { showCourse = false } = {}) {
  if (!sets.length) return "";
  return sets.map((s) => `
    <a class="list-item ${s.lesson_date === today() ? "today" : ""}" href="#/set/${s.id}">
      <span class="date-badge ${s.lesson_date ? "" : "none"}">${s.lesson_date ? esc(dayLabel(s.lesson_date)) : t("t.no_date")}</span>
      <strong>${esc(s.title)}</strong>
      <span class="muted small">${t("t.n_questions", { n: s.count })}</span>
      ${showCourse && s.course ? `<span class="muted small">· ${esc(s.course)}</span>` : ""}
    </a>`).join("");
}

function sessionRows(sessions, { showCourse = false } = {}) {
  return sessions.map((s) => `
    <a class="list-item" href="#/report/${s.id}"><strong>${formatDate(s.started_at)}</strong>
      ${showCourse ? `<span>${esc(s.course)}</span>` : ""}
      <span class="muted small">${t("t.n_rounds", { n: s.rounds })}</span>
      <span class="spacer"></span><span class="muted small">${t("t.report_link")}</span></a>`).join("");
}

/** Past lessons, 5 per page. Renders into `el` and wires its own buttons. */
const SESSIONS_PER_PAGE = 5;
function pagedSessions(el, sessions, opts = {}) {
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
    const b = e.target.closest("[data-page]");
    if (!b) return;
    e.stopPropagation();
    page = Math.min(pages - 1, Math.max(0, page + Number(b.dataset.page)));
    draw();
  };
  draw();
}

/** Quick-pick buttons for the next 5 working days. */
function dayButtons(selected) {
  return `<div class="day-picks">${nextWorkdays(5).map((d) => `<button type="button"
    class="icon ${d === selected ? "active" : ""}" data-pick-day="${d}">${shortDayLabel(d)}</button>`).join("")}</div>`;
}

/** Wire day buttons inside `root` to a date input; `onPick(iso)` optional. */
function wireDayButtons(root, input, onPick) {
  const mark = () => root.querySelectorAll("[data-pick-day]").forEach((b) => {
    b.classList.toggle("active", b.dataset.pickDay === input.value);
  });
  root.querySelectorAll("[data-pick-day]").forEach((b) => {
    b.onclick = () => { input.value = b.dataset.pickDay; mark(); onPick?.(input.value); };
  });
  input.addEventListener("change", mark);
}

/** Dialog: new question set with optional course and date. */
async function newSetDialog(courseId = null) {
  const courses = await api("/api/teacher/courses");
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
  const form = box.querySelector("form");
  form.title.focus();
  wireDayButtons(box, form.date);
  box.querySelector("[data-x]").onclick = closeModal;
  form.onsubmit = async (e) => {
    e.preventDefault();
    const res = await api("/api/teacher/sets", {
      method: "POST",
      body: {
        title: form.title.value.trim(), questions: [],
        course_id: Number(form.course.value) || null, lesson_date: form.date.value || null,
      },
    });
    closeModal();
    location.hash = `#/set/${res.id}`;
  };
}

async function startLesson(courseId) {
  const res = await api(`/api/teacher/courses/${courseId}/session`, { method: "POST" });
  location.hash = `#/live/${res.session_id}`;
}

function startButton(c) {
  return c.session_id
    ? `<a class="btn ok" href="#/live/${c.session_id}" data-open-course="${c.id}">${t("t.lesson_running")}</a>`
    : `<button class="primary" data-start="${c.id}">${t("t.start_lesson")}</button>`;
}

// ================================================================== dashboard
async function viewDashboard() {
  const [courses, sets, archived] = await Promise.all([
    api("/api/teacher/courses"), api("/api/teacher/sets"),
    api("/api/teacher/sessions?archived=true"),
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

  ${archived.length ? `<section><details><summary>${t("t.archived_lessons", { n: archived.length })}</summary>
    <div id="archivedSessions" style="margin-top:.6rem"></div></details></section>` : ""}

  <section class="muted small">
    <button class="ghost small" data-act="device">${t("t.add_device")}</button>
  </section>`;
  if (archived.length) pagedSessions($("#archivedSessions"), archived, { showCourse: true });

  view.onclick = async (e) => {
    const start = e.target.closest("[data-start]");
    if (start) {
      // Hand the chosen set (possibly none) over to the live view.
      const pick = view.querySelector(`[data-setpick="${start.dataset.start}"]`);
      sessionStorage.setItem(`wissma.startSet.${start.dataset.start}`, pick?.value ?? "");
      await startLesson(start.dataset.start);
      return;
    }
    const open = e.target.closest("[data-open-course]");
    if (open) {
      const pick = view.querySelector(`[data-setpick="${open.dataset.openCourse}"]`);
      if (pick?.dataset.changed) sessionStorage.setItem(`wissma.startSet.${open.dataset.openCourse}`, pick.value);
      return; // the link navigates
    }
    const ns = e.target.closest("[data-new-set]");
    if (ns) { await newSetDialog(Number(ns.dataset.newSet)); return; }
    const act = e.target.closest("[data-act]")?.dataset.act;
    if (act === "new-course") {
      const body = await courseDialog(t("t.new_course"), {}, t("create"));
      if (body) {
        const c = await api("/api/teacher/courses", { method: "POST", body });
        location.hash = `#/course/${c.id}`;
      }
    } else if (act === "device") {
      const s = await api("/api/teacher/setup-code", { method: "POST" });
      const link = `${location.origin}${s.link}`;
      const box = openModal(`<h2>${t("t.add_device_title")}</h2>
        <p>${t("t.add_device_html", { host: esc(location.host) })}</p>
        <p class="code join-code" style="font-size:2rem">${esc(s.code)}</p>
        <p class="muted small">${t("t.add_device_link")} <br><a href="${esc(link)}">${esc(link)}</a><br>
        ${t("t.add_device_valid")}</p>
        <div class="row end"><button data-copy>${t("t.copy_link")}</button><button class="primary" data-x>${t("t.done")}</button></div>`);
      box.querySelector("[data-x]").onclick = closeModal;
      box.querySelector("[data-copy]").onclick = () => copyText(link, t("t.link"));
    }
  };
  view.onchange = (e) => {
    const pick = e.target.closest("[data-setpick]");
    if (!pick) return;
    pick.dataset.changed = "1";
    pick.classList.toggle("has-today", pick.selectedOptions[0]?.dataset.today === "1");
    const edit = view.querySelector(`[data-edit-set="${pick.dataset.setpick}"]`);
    edit.classList.toggle("hidden", !pick.value);
    edit.href = pick.value ? `#/set/${pick.value}` : "#/";
  };
  cleanup = () => { view.onclick = null; view.onchange = null; };
}

// ================================================================== course
async function viewCourse(id) {
  const [c, sets, sessions, courses] = await Promise.all([
    api(`/api/teacher/courses/${id}`), api(`/api/teacher/sets?course_id=${id}`),
    api(`/api/teacher/sessions?course_id=${id}`), api("/api/teacher/courses"),
  ]);
  const live = courses.find((x) => x.id === id);
  const link = `${location.origin}/j/${c.join_code}`;
  view.innerHTML = `${crumbs([t("t.overview"), "#/"], c.name)}
    <div class="section-head"><div class="course-heading"><h1 style="margin:0">${esc(c.name)}</h1>
      ${c.subject || c.class_name ? `<div class="muted" data-course-meta>${esc([c.subject, c.class_name && t("t.class_n", { name: c.class_name })].filter(Boolean).join(" · "))}</div>` : ""}</div>
      <span class="spacer"></span>
      ${startButton(live || c)}
      <button data-act="rename">${t("t.edit")}</button>
      <button class="danger" data-act="delete">${t("t.delete_course")}</button></div>

    <section>
      <div class="section-head"><h2>${t("t.sets")}</h2><span class="spacer"></span><button class="primary" data-act="new-set">${t("t.add_set")}</button></div>
      <div class="list">${setRows(sets) || `<div class="empty">${t("t.no_sets_course")}</div>`}</div>
    </section>

    <section>
      <div class="section-head"><h2>${t("t.past_lessons")}</h2></div>
      <div id="pastSessions"></div>
      <p class="muted small">${t("t.retention")}</p>
    </section>

    <section class="card">
      <details id="devDetails" ${!c.devices.length || sessionStorage.getItem(`wissma.devOpen.${id}`) === "1" ? "open" : ""}>
        <summary>${t("t.join_devices")} (<span id="devCount">${c.devices.length}</span>) · ${t("t.code")} <span class="code">${esc(c.join_code)}</span>${copyJoinBtn(c.join_code)}</summary>
        <div class="row" style="align-items:flex-start;gap:2rem;margin-top:1rem">
          <div><label>${t("t.course_code")}</label><div class="code join-code">${esc(c.join_code)}${copyJoinBtn(c.join_code)}</div></div>
          <div style="flex:1;min-width:260px">
            <strong>${t("t.join_how")}</strong>
            <ol style="margin:.4rem 0 0;padding-left:1.2rem">
              <li>${t("t.join_1_html", { url: `${esc(location.host)}/j/${esc(c.join_code)}` })}</li>
              <li>${t("t.join_2_html")}</li>
              <li>${t("t.join_3")}</li>
            </ol>
            <p class="muted small" style="margin-top:.6rem">${t("t.join_other")}</p>
            <button data-act="copy">${t("t.copy_link")}</button>
          </div>
        </div>
        <div style="margin-top:1rem">${c.devices.length ? `<table>
          <tr><th>${t("t.col_name")}</th><th>${t("t.col_joined")}</th><th>${t("t.col_last_seen")}</th><th></th></tr>
          ${c.devices.map((d) => `<tr data-row="${esc(d.id)}"><td data-name-cell>${esc(d.emoji)} ${esc(d.nickname)}</td>
            <td class="small muted">${formatDate(d.joined_at)}</td>
            <td class="small muted">${d.last_seen ? formatDate(d.last_seen) : "–"}</td>
            <td style="text-align:right"><button class="icon" data-reroll="${esc(d.id)}" title="${esc(t("t.new_name_title"))}">${t("t.new_name")}</button>
            <button class="icon danger" data-remove="${esc(d.id)}" data-name="${esc(d.nickname)}">${t("delete")}</button></td></tr>`).join("")}
          </table>` : `<p class="muted">${t("t.no_devices_joined")}</p>`}</div>
      </details>
    </section>`;
  pagedSessions($("#pastSessions"), sessions);

  view.onclick = async (e) => {
    const act = e.target.closest("[data-act]")?.dataset.act;
    const reroll = e.target.closest("[data-reroll]");
    const remove = e.target.closest("[data-remove]");
    const start = e.target.closest("[data-start]");
    if (start) await startLesson(start.dataset.start);
    else if (act === "new-set") await newSetDialog(id);
    else if (act === "copy") copyText(link, t("t.link"));
    else if (act === "rename") {
      const body = await courseDialog(t("t.edit_course"), c);
      if (body) { await api(`/api/teacher/courses/${id}`, { method: "PUT", body }); route(); }
    } else if (act === "delete") {
      if (await confirmBox(t("t.delete_course_confirm_html", { name: esc(c.name) }),
        { ok: t("delete"), danger: true })) {
        await api(`/api/teacher/courses/${id}`, { method: "DELETE" });
        location.hash = "#/";
      }
    } else if (reroll) {
      // Update only this row – the section stays open, no scroll jump.
      const d = await api(`/api/teacher/courses/${id}/devices/${reroll.dataset.reroll}/reroll`, { method: "POST" });
      const row = reroll.closest("tr");
      row.querySelector("[data-name-cell]").textContent = `${d.emoji} ${d.nickname}`;
      row.querySelector("[data-remove]").dataset.name = d.nickname;
      toast(t("t.new_name_toast", { name: d.nickname }), "ok");
    } else if (remove) {
      if (await confirmDeleteStudent(remove.dataset.name)) {
        await api(`/api/teacher/courses/${id}/devices/${remove.dataset.remove}`, { method: "DELETE" });
        toast(t("t.student_deleted", { name: remove.dataset.name }), "ok");
        remove.closest("tr").remove();
        $("#devCount").textContent = view.querySelectorAll("tr[data-row]").length;
      }
    }
  };
  $("#devDetails").ontoggle = (e) => sessionStorage.setItem(`wissma.devOpen.${id}`, e.target.open ? "1" : "0");
  cleanup = () => { view.onclick = null; };
}

// ================================================================== question set editor
async function viewSet(id) {
  const [set, courses] = await Promise.all([api(`/api/teacher/sets/${id}`), api("/api/teacher/courses")]);
  let title = set.title;
  let courseId = set.course_id;
  let lessonDate = set.lesson_date;
  let questions = set.questions.map(fromApi);
  if (!questions.length) questions.push(emptyQuestion());
  let mode = localStorage.getItem("wissma.editorMode") || "form";
  let dirty = false;
  let saveTimer = null;

  const backHref = courseId ? `#/course/${courseId}` : "#/";
  const backName = courses.find((c) => c.id === courseId)?.name || t("t.overview");
  view.innerHTML = `${courseId ? crumbs([t("t.overview"), "#/"], [backName, backHref], set.title) : crumbs([t("t.overview"), "#/"], set.title)}
    <div class="editor-top">
      <input class="title-input" id="title" value="${esc(title)}" style="flex:1;min-width:240px">
      <span class="save-state" id="saveState">${t("t.saved")}</span>
    </div>
    <div class="editor-top meta">
      <label class="inline">${t("t.course")} <select id="course" style="width:auto">
        ${courses.map((c) => `<option value="${c.id}" ${c.id === courseId ? "selected" : ""}>${esc(c.name)}</option>`).join("")}
        <option value="" ${courseId ? "" : "selected"}>${t("t.no_course_opt")}</option></select></label>
      <label class="inline">${t("t.date")} <input id="date" type="date" value="${esc(lessonDate || "")}" style="width:auto"></label>
      ${dayButtons(lessonDate)}
    </div>
    <div class="editor-top">
      <div class="tabs"><button data-mode="form">${t("t.mode_form")}</button><button data-mode="text">${t("t.mode_text")}</button></div>
      <span class="spacer"></span>
      <button data-act="prompt" title="${esc(t("t.prompt_title"))}">${t("t.prompt_btn")}</button>
      <button data-act="copy" title="${esc(t("t.copy_title"))}">${t("t.copy_btn")}</button>
      <button class="danger" data-act="delete">${t("delete")}</button>
    </div>
    <div id="editor"></div>`;

  const editor = $("#editor");
  const saveState = $("#saveState");

  async function save() {
    clearTimeout(saveTimer);
    if (!dirty) return;
    dirty = false;
    saveState.textContent = t("t.saving");
    saveState.classList.remove("err");
    try {
      const body = { title: title.trim() || t("t.untitled"), course_id: courseId, lesson_date: lessonDate || null, questions: questions.filter((q) => q.text.trim() || q.options.some((o) => o.trim())).map(toApi) };
      await api(`/api/teacher/sets/${id}`, { method: "PUT", body });
      if (!dirty) saveState.textContent = t("t.saved");
    } catch (e) {
      dirty = true;
      saveState.textContent = t("t.save_failed");
      saveState.classList.add("err");
      saveTimer = setTimeout(save, 4000);
    }
  }
  function changed() {
    dirty = true;
    saveState.textContent = t("t.changes");
    clearTimeout(saveTimer);
    saveTimer = setTimeout(save, 800);
  }

  $("#title").oninput = (e) => { title = e.target.value; changed(); };
  $("#course").onchange = (e) => { courseId = Number(e.target.value) || null; changed(); };
  $("#date").onchange = (e) => { lessonDate = e.target.value || null; changed(); };
  wireDayButtons(view.querySelector(".editor-top.meta"), $("#date"), (d) => { lessonDate = d; changed(); });

  // ---------------------------------------------------------- form mode
  function qcard(q, i) {
    const wrongSlots = q.options.slice(1);
    return `<div class="card qcard ${isComplete(q) ? "" : "incomplete"}" data-i="${i}">
      <div class="qhead"><span class="qnum">${i + 1}</span>
        <span class="small muted" data-status>${isComplete(q) ? "" : t("t.incomplete")}</span>
        <span class="spacer"></span>
        <button class="icon ghost" data-q="up" title="${esc(t("t.move_up"))}" ${i === 0 ? "disabled" : ""}>↑</button>
        <button class="icon ghost" data-q="down" title="${esc(t("t.move_down"))}" ${i === questions.length - 1 ? "disabled" : ""}>↓</button>
        <button class="icon ghost" data-q="del" title="${esc(t("t.delete_question"))}">🗑</button>
      </div>
      <textarea data-f="text" rows="2" placeholder="${esc(t("t.q_placeholder"))}" lang="${LANG}">${esc(q.text)}</textarea>
      <div class="ans ok"><span>✓</span><input data-f="opt" data-k="0" placeholder="${esc(t("t.correct_placeholder"))}" value="${esc(q.options[0])}" lang="${LANG}"></div>
      ${wrongSlots.map((o, k) => `<div class="ans"><span>✗</span>
        <input data-f="opt" data-k="${k + 1}" placeholder="${esc(t("t.wrong_placeholder"))}" value="${esc(o)}" lang="${LANG}"></div>`).join("")}
      ${q.options.length < 6 ? `<button class="ghost add-wrong" data-q="addwrong">${t("t.add_wrong")}</button>` : ""}
      <textarea data-f="expl" rows="1" placeholder="${esc(t("t.expl_placeholder"))}" lang="${LANG}">${esc(q.explanation)}</textarea>
    </div>`;
  }

  function renderForm(focus) {
    editor.className = "";
    editor.innerHTML = `${questions.map(qcard).join("")}
      <div class="row"><button class="primary" data-q="add">${t("t.add_question")}</button>
      <span class="kbd-hint">${t("t.kbd_hint_html")}</span></div>`;
    $$("textarea", editor).forEach(autoGrow);
    if (focus) {
      const card = editor.querySelector(`.qcard[data-i="${focus.i}"]`);
      const el = card?.querySelector(focus.sel);
      if (el) { el.focus(); el.scrollIntoView({ block: "center", behavior: "smooth" }); }
    }
  }

  function autoGrow(t) {
    t.style.height = "auto";
    t.style.height = `${t.scrollHeight + 3}px`;
  }

  function updateStatus(card, q) {
    const ok = isComplete(q);
    card.classList.toggle("incomplete", !ok);
    card.querySelector("[data-status]").textContent = ok ? "" : t("t.incomplete");
  }

  editor.addEventListener("input", (e) => {
    if (mode !== "form") return;
    const f = e.target.dataset.f;
    const card = e.target.closest(".qcard");
    if (!f || !card) return;
    const q = questions[Number(card.dataset.i)];
    if (f === "text") q.text = e.target.value;
    else if (f === "expl") q.explanation = e.target.value;
    else if (f === "opt") q.options[Number(e.target.dataset.k)] = e.target.value;
    if (e.target.tagName === "TEXTAREA") autoGrow(e.target);
    updateStatus(card, q);
    changed();
  });

  editor.addEventListener("keydown", (e) => {
    if (mode !== "form" || e.key !== "Enter" || e.shiftKey || e.isComposing) return;
    const fields = $$("[data-f]", editor);
    const idx = fields.indexOf(e.target);
    if (idx < 0) return;
    e.preventDefault();
    if (idx < fields.length - 1) {
      fields[idx + 1].focus();
    } else {
      questions.push(emptyQuestion());
      changed();
      renderForm({ i: questions.length - 1, sel: "[data-f=text]" });
    }
  });

  editor.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-q]");
    if (!btn || mode !== "form") return;
    const card = btn.closest(".qcard");
    const i = card ? Number(card.dataset.i) : -1;
    const a = btn.dataset.q;
    if (a === "add") {
      questions.push(emptyQuestion());
      renderForm({ i: questions.length - 1, sel: "[data-f=text]" });
    } else if (a === "addwrong") {
      questions[i].options.push("");
      renderForm({ i, sel: `[data-k="${questions[i].options.length - 1}"]` });
    } else if (a === "del") {
      questions.splice(i, 1);
      if (!questions.length) questions.push(emptyQuestion());
      renderForm();
    } else if (a === "up" || a === "down") {
      const j = a === "up" ? i - 1 : i + 1;
      [questions[i], questions[j]] = [questions[j], questions[i]];
      renderForm();
    }
    changed();
  });

  // ---------------------------------------------------------- text mode
  function renderText() {
    editor.className = "textmode";
    const text = questions.some((q) => q.text.trim() || q.options.some((o) => o.trim())) ? serialize(questions) : "";
    editor.innerHTML = `<div class="live-grid">
      <div><textarea id="src" spellcheck="true" lang="${LANG}" placeholder="${esc(t("t.src_placeholder"))}">${esc(text)}</textarea>
        <div class="parse-info" id="parseInfo"></div></div>
      <div class="card help small"><h3>${t("t.format")}</h3>
        <p>${t("t.format_intro")}</p>
        <pre>${esc(FORMAT_HELP)}</pre>
        <p>${t("t.format_keys_html")}</p>
        <p>${t("t.format_ai")}</p>
      </div></div>`;
    const src = $("#src");
    const info = $("#parseInfo");
    const apply = () => {
      const { questions: parsed, errors } = parse(src.value);
      questions = parsed.length ? parsed : [emptyQuestion()];
      const incomplete = parsed.filter((q) => !isComplete(q)).length;
      info.innerHTML = `<span class="${errors.length ? "err" : "muted"}">${t("t.recognized", { n: parsed.length, incomplete })}</span>
        ${errors.length ? `<ul class="err small">${errors.slice(0, 8).map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}`;
    };
    src.addEventListener("input", () => { apply(); changed(); });
    apply();
  }

  function setMode(m) {
    mode = m;
    localStorage.setItem("wissma.editorMode", m);
    $$("[data-mode]").forEach((b) => b.classList.toggle("active", b.dataset.mode === m));
    if (m === "form") renderForm(); else renderText();
  }

  view.querySelector(".tabs").onclick = (e) => {
    const m = e.target.closest("[data-mode]")?.dataset.mode;
    if (m && m !== mode) setMode(m);
  };

  // [FACH] and [STUFE] come from the set's course; [THEMA] is up to the teacher.
  view.querySelector("[data-act=prompt]").onclick = () =>
    copyText(aiPrompt(courses.find((c) => c.id === courseId)), t("t.ai_prompt"));
  view.querySelector("[data-act=copy]").onclick = async () => {
    await save();
    // Default target: another course (typical: 9a -> 9b), else the same one.
    const target = courses.find((c) => c.id !== courseId)?.id ?? courseId;
    const box = openModal(`<h2>${t("t.copy_set")}</h2>
      <form class="stack">
        <p class="muted" style="margin:0">${esc(t("t.copy_set_info", { title, n: questions.filter((q) => q.text.trim() || q.options.some((o) => o.trim())).length }))}</p>
        <div><label>${t("t.to_course")}</label><select name="course">
          ${courses.map((c) => `<option value="${c.id}" ${c.id === target ? "selected" : ""}>${esc(c.name)}${c.id === courseId ? t("t.this_course") : ""}</option>`).join("")}
          <option value="" ${target ? "" : "selected"}>${t("t.no_course_opt")}</option></select></div>
        <div><label>${t("t.lesson_date_opt")}</label>
          <input name="date" type="date" style="width:auto">${dayButtons(null)}</div>
        <div class="row end"><button type="button" data-x>${t("cancel")}</button>
          <button class="primary">${t("t.copy")}</button></div>
      </form>`);
    const form = box.querySelector("form");
    wireDayButtons(box, form.date);
    box.querySelector("[data-x]").onclick = closeModal;
    form.onsubmit = async (e) => {
      e.preventDefault();
      const to = Number(form.course.value) || null;
      const res = await api(`/api/teacher/sets/${id}/copy`, {
        method: "POST", body: { course_id: to, lesson_date: form.date.value || null },
      });
      closeModal();
      const name = courses.find((c) => c.id === to)?.name;
      toast(name ? t("t.copied_to", { name }) : t("t.copy_created"), "ok");
      location.hash = `#/set/${res.id}`;
    };
  };
  view.querySelector("[data-act=delete]").onclick = async () => {
    if (await confirmBox(t("t.delete_set_confirm_html", { title: esc(title) }), { ok: t("delete"), danger: true })) {
      dirty = false;
      await api(`/api/teacher/sets/${id}`, { method: "DELETE" });
      location.hash = courseId ? `#/course/${courseId}` : "#/";
    }
  };

  const beforeUnload = (e) => { if (dirty) { save(); e.preventDefault(); } };
  window.addEventListener("beforeunload", beforeUnload);
  cleanup = async () => {
    window.removeEventListener("beforeunload", beforeUnload);
    await save();
  };

  setMode(mode);
  if (questions.length === 1 && !questions[0].text && mode === "form") {
    editor.querySelector("[data-f=text]")?.focus();
  }
}

// ================================================================== live lesson
function bars(r, { selectable = false, selected = null } = {}) {
  const counts = r.counts || r.options.map(() => 0);
  const total = counts.reduce((a, b) => a + b, 0);
  const correct = r.correct ?? selected;
  return r.options.map((o, i) => {
    const n = counts[i];
    const pct = total ? Math.round((n * 100) / total) : 0;
    const isC = i === correct;
    const label = r.kind === "abcd" ? "" : esc(o);
    return `<div class="bar ${isC ? "correct" : ""} ${selectable ? "selectable" : ""} ${selected === i ? "selected" : ""}" data-mark="${i}">
      <span class="letter c${i}">${LETTERS[i]}</span>
      <div class="bar-body"><div class="bar-label">${label} ${isC ? `<span class="ok-mark">${t("t.correct_mark")}</span>` : ""}</div>
      <div class="bar-track"><div class="bar-fill c${i}" style="width:${pct}%"></div></div></div>
      <div class="bar-num">${n}<small>${pct} %</small></div></div>`;
  }).join("");
}

function pctCorrect(h) {
  if (h.correct_count === null || h.correct_count === undefined || !h.answered) return null;
  return Math.round((h.correct_count * 100) / h.answered);
}

async function viewLive(sessionId) {
  const sets = await api("/api/teacher/sets");
  const setCache = new Map();
  let st = null;
  let socket = null;
  let deadline = 0;
  let ticker = null;
  let quickCorrect = null;
  let justClosed = false; // animate the "round over" banner only once
  let picked = null; // question index clicked in the list (preview, not started yet)
  let duration = Number(localStorage.getItem("wissma.duration") || 60);
  let setId = null; // chosen when the first state (with course_id) arrives
  let courseId = null;

  /** Set chosen on the dashboard (may be "none"); otherwise today's set of
   *  this course, else the last used one, else the newest. */
  function chooseSet() {
    const handed = sessionStorage.getItem(`wissma.startSet.${courseId}`);
    if (handed !== null) {
      sessionStorage.removeItem(`wissma.startSet.${courseId}`);
      setId = sets.some((s) => s.id === Number(handed)) ? Number(handed) : null;
      return;
    }
    const own = sets.filter((s) => s.course_id === courseId);
    const last = Number(localStorage.getItem(`wissma.lastSet.${courseId}`));
    setId = (own.find((s) => s.lesson_date === isoDay(0))
      || own.find((s) => s.id === last) || own[0])?.id ?? null;
  }

  function setOption(s) {
    const date = s.lesson_date ? `${dayLabel(s.lesson_date)} · ` : "";
    return `<option value="${s.id}" ${s.id === setId ? "selected" : ""}>${esc(date + s.title)} (${s.count})</option>`;
  }

  function renderSetSelect() {
    const own = sets.filter((s) => s.course_id === courseId);
    const other = sets.filter((s) => s.course_id !== courseId);
    $("#setSel").innerHTML = `<option value="" ${setId ? "" : "selected"}>${t("t.choose_set")}</option>
      ${own.length ? `<optgroup label="${esc(st?.course || t("t.this_course_group"))}">${own.map(setOption).join("")}</optgroup>` : ""}
      ${other.length ? `<optgroup label="${esc(t("t.other_courses"))}">${other.map(setOption).join("")}</optgroup>` : ""}`;
  }

  view.innerHTML = `
    <div class="live-top">
      <a href="#/" class="btn ghost" title="${esc(t("t.back_title"))}">←</a>
      <h1 id="courseName">…</h1>
      <span class="conn" id="conn"></span>
      <span class="spacer"></span>
      <button data-cmd="board" id="boardBtn" title="${esc(t("t.board_title"))}">${t("t.board_show")}</button>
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
              ${[20, 30, 45, 60, 90, 120, 180, 300].map((s) => `<option value="${s}" ${s === duration ? "selected" : ""}>⏱ ${formatTime(s * 1000)}</option>`).join("")}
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

  // -------------------------------------------------------- data helpers
  async function loadSet(id) {
    if (!id) return null;
    if (!setCache.has(id)) setCache.set(id, await api(`/api/teacher/sets/${id}`));
    return setCache.get(id);
  }

  function askedIndexes() {
    const asked = new Set();
    let lastIdx = -1;
    for (const h of st?.history || []) {
      if (h.source?.set_id === setId) { asked.add(h.source.index); lastIdx = h.source.index; }
    }
    return { asked, lastIdx };
  }

  function validQ(q) {
    return q.text?.trim() && q.options?.length >= 2 && q.options[q.correct]?.trim();
  }

  /** Next question: the one after the last asked from this set, skipping asked/invalid ones. */
  function nextQuestionIndex() {
    const set = setCache.get(setId);
    if (!set) return null;
    const { asked, lastIdx } = askedIndexes();
    const n = set.questions.length;
    for (let k = 1; k <= n; k++) {
      const i = (lastIdx + k) % n;
      if (!asked.has(i) && validQ(set.questions[i])) return i;
    }
    return null;
  }

  /** Question that "Frage starten" / "Nächste Frage" will start. */
  function upcoming() {
    const set = setCache.get(setId);
    if (picked !== null && set && validQ(set.questions[picked] || {})) return picked;
    return nextQuestionIndex();
  }

  function previewHtml(i) {
    const all = setCache.get(setId).questions;
    const q = all[i];
    const asked = askedIndexes().asked.has(i);
    return `<p class="q">${multiline(q.text)} <span class="q-num">${t("t.q_of", { i: i + 1, n: all.length })}</span></p>
      <div class="opts-plain">${q.options.map((o, k) => `<div class="${k === q.correct ? "is-correct" : ""}">
        <span class="letter c${k}">${LETTERS[k]}</span>${esc(o)}</div>`).join("")}</div>
      ${q.explanation ? `<p class="small muted"><strong>${t("explanation")}:</strong> ${multiline(q.explanation)}</p>` : ""}
      ${asked ? `<p class="small muted">${t("t.already_asked")}</p>` : ""}`;
  }

  function renderPreview() {
    const box = $("#preview");
    // Separate card only while a round is running (timer must stay visible);
    // otherwise the preview replaces the main panel.
    if (!st || st.phase !== "open" || picked === null || upcoming() !== picked) {
      box.classList.add("hidden");
      box.innerHTML = "";
      return;
    }
    box.classList.remove("hidden");
    box.innerHTML = `<div class="row" style="flex-wrap:nowrap"><div class="not-started" style="flex:1">${t("t.not_started")}</div>
        <button class="icon ghost" data-unpick title="${esc(t("t.close_preview"))}">✕</button></div>
      <div class="phase-label">${t("t.preview")}</div>
      ${previewHtml(picked)}
      <div class="actions"><button class="primary big" data-next
        title="${esc(t(st.phase === "open" ? "t.start_q_title_running" : "t.start_q_title"))}">${t("t.start_q")}</button></div>`;
  }

  function startQuestion(i) {
    const set = setCache.get(setId);
    const q = set?.questions[i];
    if (!q || !validQ(q)) return;
    picked = null;
    // Last open question of the set -> its reveal shows the final leaderboard.
    const { asked } = askedIndexes();
    const last = set.questions.every((x, k) => k === i || asked.has(k) || !validQ(x));
    send({ cmd: "start", question: q, duration, source: { set_id: setId, index: i }, last });
    // The server dates a used set "today"; mirror that in the selector.
    const meta = sets.find((s) => s.id === setId);
    if (meta && meta.lesson_date !== isoDay(0)) { meta.lesson_date = isoDay(0); renderSetSelect(); }
  }

  function send(msg) {
    if (!socket || !socket.send(msg)) toast(t("t.no_connection"), "error");
  }

  // -------------------------------------------------------- rendering
  function renderQList() {
    const box = $("#qlist");
    const set = setCache.get(setId);
    if (!set) {
      box.innerHTML = `<p class="muted small" style="padding:0 .4rem">${!sets.length ? t("t.no_sets_yet_html") : setId ? t("t.loading") : t("t.pick_set")}</p>`;
      return;
    }
    const { asked } = askedIndexes();
    const next = upcoming();
    box.innerHTML = set.questions.length ? set.questions.map((q, i) => {
      const valid = validQ(q);
      return `<button class="qrow ${asked.has(i) ? "asked" : ""} ${valid ? "" : "invalid"} ${i === next ? "next" : ""} ${i === picked ? "picked" : ""}"
        data-qi="${i}" ${valid ? "" : `disabled title="${esc(t("t.incomplete"))}"`}>
        <span class="n">${asked.has(i) ? "✓" : i + 1}</span><span class="t">${esc(q.text || t("t.no_text"))}</span></button>`;
    }).join("") : `<p class="muted small">${t("t.set_empty")}</p>`;
  }

  function nextButton(primary) {
    const i = upcoming();
    if (i === null || (picked !== null && i === picked)) return "";
    return `<button class="${primary ? "primary big" : ""}" data-show-next title="${esc(t("t.next_title"))}">${t("t.next")}</button>`;
  }

  function renderCurrent() {
    const box = $("#current");
    const r = st.round;
    clearInterval(ticker);
    if (st.phase === "lobby" || !r) {
      const i = upcoming();
      renderPreview();
      box.classList.toggle("not-started-card", i !== null);
      box.innerHTML = `${i !== null ? `<div class="not-started">${t("t.not_started")}</div>` : ""}

        ${i !== null ? `${previewHtml(i)}
          <div class="actions"><button class="primary big" data-next>${t("t.start_q")}</button></div>`
          : `<p class="q muted">${t("t.pick_question")}</p>`}
        <p class="muted" style="margin-top:1.5rem">${t(st.history.length ? "t.ipads_wait_next" : "t.ipads_wait_first")}</p>`;
      return;
    }
    renderPreview();
    if (st.phase !== "open" && picked !== null && upcoming() === picked) {
      box.classList.add("not-started-card");
      box.innerHTML = `<div class="not-started">${t("t.not_started")}</div>
        ${previewHtml(picked)}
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
        ${r.kind === "set" ? `<div class="opts-plain">${r.options.map((o, i) => `<div class="${i === r.correct ? "is-correct" : ""}"><span class="letter c${i}">${LETTERS[i]}</span>${esc(o)}</div>`).join("")}</div>` : ""}
        <div class="row"><strong style="font-size:1.3rem">${r.answered} / ${r.expected}</strong><span class="muted">${t("t.answers")}</span></div>
        <div class="progress"><div style="width:${pct}%"></div></div>
        <div class="actions">
          <button data-cmd="extend">+30 s</button>
          <button data-cmd="close">${t("t.close_round")}</button>
          <span class="spacer"></span>${nextButton(false)}
        </div>`;
      tick();
      ticker = setInterval(tick, 250);
      return;
    }

    // closed or revealed
    const quick = r.kind !== "set";
    const selectable = quick && st.phase === "closed";
    const revealed = st.phase === "revealed";
    const pc = pctCorrect({ correct_count: r.correct === null ? null : r.counts[r.correct], answered: r.answered });
    const summary = r.correct !== null
      ? t("t.summary_correct_html", { ok: r.counts[r.correct], n: r.answered, pct: pc ?? 0 })
      : t("t.summary_answered", { n: r.answered, total: r.participants });
    const noAnswer = r.no_answer.length
      ? `<p class="muted small">${t("t.no_answer_list", { n: r.no_answer.length, names: r.no_answer.map(esc).join(", ") })}</p>` : "";
    let actions;
    if (st.phase === "closed") {
      actions = `<button class="primary big" data-reveal>${t("t.reveal")}</button>
        <span class="spacer"></span>${nextButton(false)}`;
    } else {
      actions = `<span class="status-done">${t("t.revealed_status")}</span>
        <span class="spacer"></span>${nextButton(true)}`;
    }
    let banner = "";
    if (st.phase === "closed") {
      const [cls, title] = {
        all: ["all", t("t.all_answered")],
        time: ["time", t("t.time_up")],
      }[r.close_reason] || ["teacher", t("t.round_over")];
      banner = `<div class="round-over ${cls} ${justClosed ? "pop" : ""}">
        <div class="title">${title}</div>
        <div class="sub">${t("t.round_over_sub", { n: r.answered, total: r.participants })}</div></div>`;
      justClosed = false;
    }
    box.innerHTML = `${banner}<div class="phase-label">${t(st.phase === "closed" ? "t.round_closed" : "t.round_revealed", { n: r.idx })}</div>
      <p class="q">${qtext}</p>
      ${selectable ? `<p class="muted small">${t("t.mark_correct_hint")}</p>` : ""}
      <div>${bars(r, { selectable, selected: selectable ? quickCorrect : null })}</div>
      ${r.correct !== null ? `<p class="summary-line">${summary}</p>` : ""}${noAnswer}
      ${r.explanation ? `<div class="card" style="background:#f6f8ff"><strong>${t("explanation")}${revealed ? "" : t("t.expl_on_reveal")}:</strong> ${multiline(r.explanation)}</div>` : ""}
      <div class="actions">${actions}</div>`;
  }

  function tick() {
    const el = $("#bigTimer");
    if (!el) return;
    const left = st.paused ? st.remaining_ms : deadline - Date.now();
    el.textContent = formatTime(left);
    el.classList.toggle("low", left < 10000);
    el.classList.toggle("paused", !!st.paused);
  }

  function renderSide() {
    $("#courseName").innerHTML = `${esc(st.course)}${st.join_code
      ? ` <span class="course-code" title="${esc(t("t.join_code_title"))}">${t("t.code_n_html", { code: esc(st.join_code) })}</span>${copyJoinBtn(st.join_code)}` : ""}`;
    const pauseBtn = $("#pauseBtn");
    const paused = st.phase === "open" && st.paused;
    pauseBtn.disabled = st.phase !== "open";
    pauseBtn.textContent = paused ? t("t.resume") : t("t.pause");
    pauseBtn.classList.toggle("active", paused);
    const boardBtn = $("#boardBtn");
    boardBtn.textContent = st.show_board ? t("t.board_hide") : t("t.board_show");
    boardBtn.classList.toggle("active", !!st.show_board);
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

  function onState(msg) {
    const prevRound = st?.round?.id;
    if (st?.phase === "open" && msg.phase === "closed") justClosed = true;
    const prevHistLen = st?.history.length;
    const first = st === null;
    st = msg;
    if (first) {
      courseId = st.course_id;
      chooseSet();
      renderSetSelect();
      loadSet(setId).then(() => { renderQList(); renderCurrent(); }).catch(() => null);
    }
    if (st.round?.id !== prevRound) quickCorrect = null;
    if (st.phase === "open") deadline = Date.now() + st.remaining_ms;
    renderSide();
    renderCurrent();
    if (prevHistLen !== st.history.length) renderQList();
  }

  // -------------------------------------------------------- events
  view.onclick = async (e) => {
    const el = e.target;
    const cmd = el.closest("[data-cmd]")?.dataset.cmd;
    if (cmd === "extend") send({ cmd: "extend", seconds: 30 });
    else if (cmd) send({ cmd });

    const quick = el.closest("[data-quick]");
    if (quick) send({ cmd: "start", quick: quick.dataset.quick, duration });

    if (el.closest("[data-show-next]")) {
      // Only preview the upcoming question; "Frage starten" sends it.
      picked = upcoming();
      renderQList();
      renderCurrent();
      $(st?.phase === "open" ? "#preview" : "#current").scrollIntoView({ block: "nearest", behavior: "smooth" });
    }
    if (el.closest("[data-next]")) {
      const i = upcoming();
      if (i !== null) startQuestion(i);
    }
    const qi = el.closest("[data-qi]");
    if (qi && !qi.disabled) {
      // Only select + preview; starting needs "Frage starten".
      picked = Number(qi.dataset.qi);
      renderQList();
      renderCurrent();
      $(st?.phase === "open" ? "#preview" : "#current").scrollIntoView({ block: "nearest", behavior: "smooth" });
    }
    if (el.closest("[data-unpick]")) {
      picked = null;
      renderQList();
      renderCurrent();
    }

    const reveal = el.closest("[data-reveal]");
    if (reveal) {
      send({ cmd: "reveal", explanation: true, correct: quickCorrect });
    }
    const mark = el.closest("[data-mark]");
    if (mark && st?.phase === "closed" && st.round.kind !== "set") {
      const i = Number(mark.dataset.mark);
      quickCorrect = quickCorrect === i ? null : i;
      renderCurrent();
    }
    const dev = el.closest("[data-dev]");
    if (dev) {
      const choice = await studentMenu(dev.dataset.name);
      if (choice === "reroll") send({ cmd: "reroll", device_id: dev.dataset.dev });
      else if (choice === "delete" && await confirmDeleteStudent(dev.dataset.name)) {
        await api(`/api/teacher/courses/${st.course_id}/devices/${dev.dataset.dev}`, { method: "DELETE" });
        toast(t("t.student_deleted", { name: dev.dataset.name }), "ok");
      }
    }
    if (el.closest("[data-act=end]")
      && await confirmBox(t("t.end_confirm"), { ok: t("t.end"), danger: true })) {
      send({ cmd: "end" });
    }
  };

  $("#duration").onchange = (e) => {
    duration = Number(e.target.value);
    localStorage.setItem("wissma.duration", duration);
  };
  $("#setSel").onchange = async (e) => {
    setId = Number(e.target.value) || null;
    picked = null;
    if (courseId) localStorage.setItem(`wissma.lastSet.${courseId}`, setId);
    renderQList();
    await loadSet(setId);
    renderQList();
    if (st) renderCurrent();
  };
  $("#devDetails").open = localStorage.getItem("wissma.devOpen") === "1";
  $("#devDetails").ontoggle = (e) => localStorage.setItem("wissma.devOpen", e.target.open ? "1" : "0");

  // -------------------------------------------------------- connect
  renderQList();
  let offlineTimer;
  socket = new LiveSocket(`/ws/teacher/${sessionId}`, token, {
    onMessage: (msg) => {
      if (msg.type === "state") onState(msg);
      else if (msg.type === "ended" || (msg.type === "error" && msg.code === "ended")) {
        socket.stop();
        toast(t("t.lesson_ended"), "ok");
        location.hash = `#/report/${sessionId}`;
      } else if (msg.type === "error" && msg.code === "auth") {
        socket.stop();
        logout();
      } else if (msg.type === "error") {
        toast(msg.message || t("err.generic"), "error");
      }
    },
    onStatus: (online) => {
      clearTimeout(offlineTimer);
      if (online) $("#offline").classList.add("hidden");
      else offlineTimer = setTimeout(() => $("#offline").classList.remove("hidden"), 1500);
    },
  });

  cleanup = () => {
    socket.stop();
    clearInterval(ticker);
    clearTimeout(offlineTimer);
    view.onclick = null;
  };
}

// ================================================================== report
async function viewReport(id) {
  const rep = await api(`/api/teacher/sessions/${id}/report`);
  const rounds = rep.rounds;
  const withCorrect = rounds.filter((r) => r.correct !== null && r.answered);
  const avg = withCorrect.length
    ? Math.round(withCorrect.reduce((a, r) => a + (r.correct_count * 100) / r.answered, 0) / withCorrect.length)
    : null;

  view.innerHTML = `${rep.course_id
    ? crumbs([t("t.overview"), "#/"], [rep.course, `#/course/${rep.course_id}`], t("t.lesson_of", { date: formatDate(rep.started_at) }))
    : crumbs([t("t.overview"), "#/"], `${rep.course} · ${t("t.lesson_of", { date: formatDate(rep.started_at) })}`)}
    <div class="section-head"><div><h1 style="margin:0">${esc(rep.course)}</h1>
      <div class="muted">${formatDate(rep.started_at)} · ${esc(rep.teacher)}${rep.ended_at ? "" : ` · <span class="badge live">${t("t.still_running")}</span>`}</div></div>
      <span class="spacer"></span>
      <div class="row no-print">
        ${rep.ended_at ? "" : `<a class="btn ok" href="#/live/${rep.id}">${t("t.to_running")}</a>`}
        <button data-act="csv">⬇ CSV</button>
        <button data-act="print">${t("t.print")}</button></div></div>
    <p>${t("t.n_rounds", { n: rounds.length })} · ${t("t.n_devices", { n: rep.devices.length })}
      ${avg === null ? "" : t("t.average_html", { pct: avg })}</p>

    ${rounds.map((r) => {
      const pc = r.correct !== null && r.answered ? Math.round((r.correct_count * 100) / r.answered) : null;
      return `<div class="card report-round">
        <div class="phase-label">${t("t.round_at", { n: r.idx, time: new Date(r.opened_at).toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" }) })}</div>
        <p class="q" style="font-weight:600">${r.text ? multiline(r.text) : `<span class="muted">${r.kind === "tf" ? t("letter_tf") : t("quick_abcd")}</span>`}</p>
        ${bars(r)}
        <p class="summary-line">${t("t.answered_of", { n: r.answered, total: r.participants })}${pc === null ? "" : t("t.pct_correct_html", { pct: pc })}</p>
        ${r.no_answer.length ? `<p class="muted small">${t("t.no_answer_names", { names: r.no_answer.map(esc).join(", ") })}</p>` : ""}
        ${r.explanation ? `<p class="small"><strong>${t("explanation")}:</strong> ${multiline(r.explanation)}</p>` : ""}
      </div>`;
    }).join("") || `<div class="card empty">${t("t.no_questions_asked")}</div>`}

    ${rep.devices.length && rounds.length ? `<section class="card" style="margin-top:1rem"><h2>${t("t.answers_per_device")}</h2>
      <div class="table-wrap"><table class="matrix">
        <tr><th>${t("t.device")}</th>${rounds.map((r) => `<th>${t("t.round_short", { n: r.idx })}</th>`).join("")}<th>${t("t.correct_col")}</th></tr>
        ${rep.devices.map((d) => {
          let ok = 0; let graded = 0;
          const cells = d.cells.map((c) => {
            if (!c) return `<td class="muted"></td>`;
            if (!c.answer) return `<td class="muted">–</td>`;
            if (c.ok === null) return `<td>${c.answer}</td>`;
            graded++; if (c.ok) ok++;
            return `<td class="${c.ok ? "cell-ok" : "cell-bad"}">${c.ok ? "✓" : "✗"} ${c.answer}</td>`;
          }).join("");
          return `<tr><td>${esc(d.emoji)} ${esc(d.nickname)}</td>${cells}<td><strong>${graded ? `${ok}/${graded}` : ""}</strong></td></tr>`;
        }).join("")}
      </table></div>
      <p class="muted small">${t("t.matrix_legend")}</p></section>` : ""}`;

  view.querySelector("[data-act=print]").onclick = () => window.print();
  view.querySelector("[data-act=csv]").onclick = async () => {
    try {
      const res = await fetch(`/api/teacher/sessions/${id}/csv`, { headers: { Authorization: `Bearer ${token}` } });
      if (!res.ok) throw new Error(t("err.status", { status: res.status }));
      const blob = await res.blob();
      const name = decodeURIComponent((res.headers.get("Content-Disposition") || "").split("''")[1] || "wissma.csv");
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = name;
      document.body.appendChild(a);
      a.click();
      setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
    } catch (e) {
      toast(e.message, "error");
    }
  };
}

route();
