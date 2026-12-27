import { $, $$, ApiError, COPY_ICON, LANG, LANGUAGE_NAMES, api, applyLang, esc, formatDate, restoreLang, t, toast } from "./common";
import type { AdminSchool, AdminStatus, AdminStudent, AdminTeacher, SetupCode } from "./types";

// The language of this page is chosen on the page itself (and remembered in
// the browser); it has nothing to do with the languages of the schools.
const LANG_KEY = "wissma.lang.admin";
restoreLang(LANG_KEY);

const languageOptions = (selected: string): string => Object.entries(LANGUAGE_NAMES)
  .map(([code, name]) => `<option value="${code}" ${code === selected ? "selected" : ""}>${esc(name)}</option>`).join("");

$<HTMLSelectElement>("#pageLang").innerHTML = languageOptions(LANG);
$("#pageLang").onchange = (e) => {
  applyLang((e.target as HTMLSelectElement).value, LANG_KEY);
  location.reload(); // all texts of the page are rendered again in the new language
};
// the new-school form starts with the language of this page
$<HTMLSelectElement>("#newSchool select").innerHTML = languageOptions(LANG);

// static texts of this page
$$("[data-i18n]").forEach((el) => { el.textContent = t(el.dataset.i18n as string); });
$$("[data-i18n-html]").forEach((el) => { el.innerHTML = t(el.dataset.i18nHtml as string); });
$$("[data-i18n-title]").forEach((el) => { el.title = t(el.dataset.i18nTitle as string); });
$$<HTMLInputElement>("[data-i18n-placeholder]").forEach((el) => { el.placeholder = t(el.dataset.i18nPlaceholder as string); });

let token: string | null = sessionStorage.getItem("wissma.admin");
const call = <T = any>(path: string, opts: { method?: string; body?: unknown } = {}): Promise<T> =>
  api<T>(path, { ...opts, token });

/** In-page replacement for confirm()/prompt(): embedded browsers (e.g. the
 * VS Code preview) block those. Resolves to the typed text ("" without an
 * input) or null when cancelled. */
function ask(text: string, opts: { input?: string; danger?: boolean; ok?: string } = {}): Promise<string | null> {
  return new Promise((resolve) => {
    const wrap = document.createElement("div");
    wrap.style.cssText = "position:fixed;inset:0;background:rgba(20,25,40,.45);z-index:60;display:flex;align-items:center;justify-content:center;padding:1rem";
    wrap.innerHTML = `<form class="card stack" style="width:100%;max-width:520px">
      <p style="white-space:pre-line;margin:0">${esc(text)}</p>
      ${opts.input === undefined ? "" : `<input name="v" autocomplete="off" maxlength="100" value="${esc(opts.input)}">`}
      <div class="row" style="justify-content:flex-end"><button type="button" data-x>${t("cancel")}</button>
      <button class="${opts.danger ? "danger" : "primary"}">${esc(opts.ok || t("ok"))}</button></div></form>`;
    document.body.appendChild(wrap);
    const form = wrap.firstElementChild as HTMLFormElement;
    const input = form.elements.namedItem("v") as HTMLInputElement | null;
    const done = (v: string | null) => { wrap.remove(); resolve(v); };
    (input ?? form.querySelector("button:last-child") as HTMLElement).focus();
    input?.select();
    form.onsubmit = (e) => { e.preventDefault(); done(input ? input.value : ""); };
    form.querySelector("[data-x]")!.addEventListener("click", () => done(null));
    wrap.addEventListener("click", (e) => { if (e.target === wrap) done(null); });
    wrap.addEventListener("keydown", (e) => { if (e.key === "Escape") done(null); });
  });
}

function showSetup(name: string, s: SetupCode): void {
  const link = `${location.origin}${s.link}`;
  $("#setup").innerHTML = `<div class="card setup stack">
    <strong>${esc(t("a.setup_for", { name }))}</strong>
    <div>${t("a.code")} <span class="code" style="font-size:1.4rem">${esc(s.code)}</span></div>
    <div>${t("a.link")} <a href="${esc(link)}">${esc(link)}</a><button type="button" class="copy-join" data-copy="${esc(link)}"
      title="${esc(t("a.copy_link"))}" aria-label="${esc(t("a.copy_link"))}">${COPY_ICON}</button></div>
    <div class="muted small">${t("a.setup_hint")}</div></div>`;
}

$("#setup").onclick = async (e) => {
  const btn = (e.target as HTMLElement).closest<HTMLElement>("[data-copy]");
  if (!btn) return;
  try {
    await navigator.clipboard.writeText(btn.dataset.copy as string);
    toast(t("a.link_copied"), "ok");
  } catch {
    // no clipboard access (e.g. plain http on another host): mark the link to copy it by hand
    const link = btn.parentElement?.querySelector("a");
    if (link) getSelection()?.selectAllChildren(link);
    toast(t("a.copy_failed"), "error");
  }
};

function renderSchools(schools: AdminSchool[]): void {
  $("#schools").innerHTML = schools.length ? `<tr><th>${t("a.col_name")}</th><th>${t("a.col_language")}</th><th>${t("a.col_year_end")}</th><th>${t("a.col_teachers")}</th><th>${t("a.col_since")}</th><th></th></tr>` +
    schools.map((s) => `<tr><td>${esc(s.name)}</td>
      <td><select data-school-lang="${s.id}" style="width:auto" title="${esc(t("a.school_language_title"))}">${languageOptions(s.language)}</select></td>
      <td><input type="date" data-school-year-end="${s.id}" value="${esc(s.year_end ?? "")}" style="width:auto" title="${esc(t("a.year_end_title"))}"></td>
      <td>${s.teachers}</td>
      <td class="small">${formatDate(s.created_at)}</td>
      <td style="text-align:right"><button class="icon" data-rename="${s.id}" data-name="${esc(s.name)}">${t("a.rename")}</button>
      <button class="icon danger" data-del-school="${s.id}" data-name="${esc(s.name)}" ${s.teachers ? `disabled title="${esc(t("a.school_has_teachers"))}"` : ""}>${t("delete")}</button></td></tr>`).join("")
    : `<tr><td class="muted">${t("a.no_schools")}</td></tr>`;

  // Teachers belong to a school: their section only appears once a school
  // exists. Keep the chosen school across reloads.
  $("#teacherSection").classList.toggle("hidden", !schools.length);
  const sel = $<HTMLSelectElement>("#newTeacher select");
  const prev = sel.value;
  sel.innerHTML = (schools.length > 1 ? `<option value="">${t("a.choose_school")}</option>` : "") +
    schools.map((s) => `<option value="${s.id}" ${String(s.id) === prev ? "selected" : ""}>${esc(s.name)}</option>`).join("");
}

let teachers: AdminTeacher[] = [];

/** Has the teacher set up a device with the setup code yet, and when? */
function joinedCell(x: AdminTeacher): string {
  if (!x.active) return "–";
  if (!x.joined_at) return `<span class="muted">${t("a.not_joined")}</span>`;
  return `✓ ${formatDate(x.joined_at)}${x.last_active ? `<br><span class="muted">${t("a.last_active", { date: formatDate(x.last_active) })}</span>` : ""}`;
}

/** Teacher table: only the teachers of the school chosen in the dropdown
 * (all of them while no school is chosen). */
function renderTeachers(): void {
  const school = $<HTMLSelectElement>("#newTeacher select").value;
  const rows = school ? teachers.filter((x) => String(x.school_id) === school) : teachers;
  $("#teachers").innerHTML = rows.length ? `<tr><th>${t("a.col_name")}</th><th>${t("a.col_school")}</th><th>${t("a.col_joined")}</th><th>${t("a.col_devices")}</th><th>${t("a.col_courses")}</th><th>${t("a.col_since")}</th><th></th></tr>` +
    rows.map((x) => `<tr style="${x.active ? "" : "opacity:.45"}"><td>${esc(x.name)}</td><td>${esc(x.school)}</td><td class="small">${joinedCell(x)}</td><td>${x.devices}</td>
      <td>${x.courses}</td><td class="small">${formatDate(x.created_at)}</td>
      <td style="text-align:right">${x.active ? `<button class="icon" data-code="${x.id}" data-name="${esc(x.name)}">${t("a.new_code")}</button>
      <button class="icon" data-off="${x.id}" data-name="${esc(x.name)}">${t("a.deactivate")}</button>` : `<span class="muted small">${t("a.deactivated")}</span>`}
      <button class="icon danger" data-del="${x.id}" data-name="${esc(x.name)}">${t("delete")}</button></td></tr>`).join("")
    : `<tr><td class="muted">${t("a.no_teachers")}</td></tr>`;
}

async function load(): Promise<void> {
  if (!token) {
    $("#login").classList.remove("hidden");
    return;
  }
  try {
    const [schools, rows] = await Promise.all([
      call<AdminSchool[]>("/api/admin/schools"),
      call<AdminTeacher[]>("/api/admin/teachers"),
    ]);
    $("#login").classList.add("hidden");
    $("#main").classList.remove("hidden");
    renderSchools(schools);
    teachers = rows;
    renderTeachers();
    showTab(sessionStorage.getItem("wissma.admin.tab") || "main");
  } catch (err) {
    const e = err as ApiError;
    if (e.status === 401) {
      sessionStorage.removeItem("wissma.admin");
      $("#main").classList.add("hidden");
      $("#login").classList.remove("hidden");
      if (token) toast(t("a.token_invalid"), "error");
      token = null;
    } else toast(e.message, "error");
  }
}

$("#loginForm").onsubmit = (e) => {
  e.preventDefault();
  token = (e.target as HTMLFormElement).t.value.trim();
  sessionStorage.setItem("wissma.admin", token as string);
  load();
};
$("#resetLimits").onclick = async () => {
  try {
    await call("/api/admin/reset-limits", { method: "POST" });
    toast(t("a.limits_reset_done"), "ok");
  } catch (err) {
    toast((err as Error).message, "error");
  }
};
$("#logout").onclick = () => { sessionStorage.removeItem("wissma.admin"); location.reload(); };
$("#newTeacher").onsubmit = async (e) => {
  e.preventDefault();
  const form = e.target as HTMLFormElement;
  const name = (form.elements.namedItem("name") as HTMLInputElement).value.trim();
  const school_id = Number((form.elements.namedItem("school") as HTMLSelectElement).value);
  const res = await call<{ setup: SetupCode }>("/api/admin/teachers", { method: "POST", body: { name, school_id } });
  (form.elements.namedItem("name") as HTMLInputElement).value = "";
  showSetup(name, res.setup);
  load();
};
$("#newTeacher select").onchange = () => {
  $("#setup").innerHTML = ""; // the setup code belongs to a teacher of the previous choice
  renderTeachers();
};
$("#newSchool").onsubmit = async (e) => {
  e.preventDefault();
  const form = (e.target as HTMLFormElement).elements;
  const input = form.namedItem("name") as HTMLInputElement;
  const language = (form.namedItem("language") as HTMLSelectElement).value;
  const res = await call<{ id: number; name: string }>("/api/admin/schools", { method: "POST", body: { name: input.value.trim(), language } });
  input.value = "";
  $("#setup").innerHTML = ""; // the setup code of the last teacher is not needed any more
  (document.querySelector("#newTeacher input[name=name]") as HTMLInputElement).value = ""; // nor a half-typed teacher name
  toast(t("a.school_created", { name: res.name }), "ok");
  await load();
  $<HTMLSelectElement>("#newTeacher select").value = String(res.id); // ready to add its teachers
  renderTeachers();
};
$("#schools").onchange = async (e) => {
  const dateInput = (e.target as HTMLElement).closest<HTMLInputElement>("[data-school-year-end]");
  if (dateInput) {
    try {
      await call(`/api/admin/schools/${dateInput.dataset.schoolYearEnd}`, { method: "PUT", body: { year_end: dateInput.value || null } });
      toast(t(dateInput.value ? "a.year_end_saved" : "a.year_end_removed"), "ok");
    } catch (err) {
      toast((err as Error).message, "error");
      load(); // show the value that is really stored
    }
    return;
  }
  const sel = (e.target as HTMLElement).closest<HTMLSelectElement>("[data-school-lang]");
  if (!sel) return;
  try {
    await call(`/api/admin/schools/${sel.dataset.schoolLang}`, { method: "PUT", body: { language: sel.value } });
    toast(t("a.school_language_saved"), "ok");
  } catch (err) {
    toast((err as Error).message, "error");
    load(); // show the value that is really stored
  }
};
$("#schools").onclick = async (e) => {
  const target = e.target as HTMLElement;
  const ren = target.closest<HTMLElement>("[data-rename]");
  if (ren) {
    const name = await ask(t("a.rename_prompt"), { input: ren.dataset.name });
    if (name === null || !name.trim() || name.trim() === ren.dataset.name) return;
    await call(`/api/admin/schools/${ren.dataset.rename}`, { method: "PUT", body: { name: name.trim() } });
    load();
    return;
  }
  const del = target.closest<HTMLButtonElement>("[data-del-school]");
  if (del && !del.disabled && await ask(t("a.delete_school_confirm", { name: del.dataset.name as string }), { danger: true, ok: t("delete") }) !== null) {
    await call(`/api/admin/schools/${del.dataset.delSchool}`, { method: "DELETE" });
    toast(t("a.deleted", { name: del.dataset.name as string }), "ok");
    load();
  }
};
// ---------------------------------------------------------------- students tab
type SortKey = "nickname" | "schools" | "courses" | "points" | "created_at" | "last_active";
let students: AdminStudent[] = [];
let retentionDays = 365;
const selected = new Set<string>();
let sort: { key: SortKey; dir: 1 | -1 } = { key: "last_active", dir: 1 }; // longest inactive first: the ones to clean up
const DELETE_CHUNK = 2000; // the server accepts this many ids per request

function visibleStudents(): AdminStudent[] {
  const q = $<HTMLInputElement>("#studentSearch").value.trim().toLowerCase();
  const rows = q ? students.filter((s) => s.nickname.toLowerCase().includes(q) || s.schools.some((n) => n.toLowerCase().includes(q))) : [...students];
  const value = (s: AdminStudent): string | number => (sort.key === "schools" ? s.schools.join(", ").toLowerCase()
    : sort.key === "nickname" ? s.nickname.toLowerCase() : s[sort.key]);
  return rows.sort((x, y) => (value(x) < value(y) ? -sort.dir : value(x) > value(y) ? sort.dir : x.nickname.localeCompare(y.nickname)));
}

function renderStudents(): void {
  const rows = visibleStudents();
  const th = (key: SortKey, label: string): string =>
    `<th><a href="#" data-sort="${key}" style="color:inherit;text-decoration:none">${label}${sort.key === key ? (sort.dir === 1 ? " ▲" : " ▼") : ""}</a></th>`;
  const all = rows.length > 0 && rows.every((s) => selected.has(s.id));
  $("#studentCount").textContent = t("a.student_count", { shown: rows.length, total: students.length });
  $("#students").innerHTML = students.length ? `<tr><th style="width:2rem"><input type="checkbox" data-sel-all title="${esc(t("a.select_all"))}" ${all ? "checked" : ""}></th>
      ${th("nickname", t("a.col_nickname"))}${th("schools", t("a.col_schools"))}${th("courses", t("a.col_courses"))}${th("points", t("a.col_points"))}${th("created_at", t("a.col_created"))}${th("last_active", t("a.col_last_activity"))}</tr>` +
    (rows.length ? rows.map((s) => `<tr>
      <td><input type="checkbox" data-sel="${esc(s.id)}" ${selected.has(s.id) ? "checked" : ""}></td>
      <td>${esc(s.emoji)} ${esc(s.nickname)}${s.online ? ` <span title="${esc(t("a.online"))}" style="color:var(--ok)">●</span>` : ""}</td>
      <td class="small">${s.schools.length ? esc(s.schools.join(", ")) : "–"}</td><td>${s.courses}</td><td>${s.points}</td>
      <td class="small">${formatDate(s.created_at)}</td><td class="small">${formatDate(s.last_active)}</td></tr>`).join("")
      : `<tr><td colspan="7" class="muted">${t("a.no_match")}</td></tr>`)
    : `<tr><td class="muted">${t("a.no_students")}</td></tr>`;
  const btn = $("#deleteStudents");
  btn.classList.toggle("hidden", selected.size === 0);
  btn.textContent = t("a.delete_selected", { n: selected.size });
}

async function loadStudents(): Promise<void> {
  try {
    const res = await call<{ retention_days: number; students: AdminStudent[] }>("/api/admin/students");
    students = res.students;
    retentionDays = res.retention_days;
    for (const id of [...selected]) if (!students.some((s) => s.id === id)) selected.delete(id);
    $("#studentsHint").textContent = t("a.students_hint", { days: retentionDays });
    renderStudents();
  } catch (err) {
    toast((err as Error).message, "error");
  }
}

// ---------------------------------------------------------------- status tab
const STATUS_REFRESH_MS = 10_000;
let statusTimer: ReturnType<typeof setInterval> | undefined;

function duration(seconds: number): string {
  return t("a.duration", { d: Math.floor(seconds / 86400), h: Math.floor(seconds % 86400 / 3600), m: Math.floor(seconds % 3600 / 60) });
}
const bytes = (n: number | null): string => (n === null ? "–" : n >= 2 ** 20 ? `${(n / 2 ** 20).toFixed(1)} MB` : `${Math.round(n / 1024)} KB`);
const when = (ms: number | null): string => (ms ? formatDate(ms) : "–");

function renderStatus(s: AdminStatus): void {
  const groups: [string, [string, string | number][]][] = [
    [t("a.m_server"), [
      [t("a.m_uptime"), duration(s.uptime_seconds)],
      [t("a.m_started"), formatDate(s.started_at * 1000)],
      [t("a.m_version"), s.version],
      [t("a.m_memory"), bytes(s.server.memory_bytes)],
      [t("a.m_cpu"), `${s.server.cpu_seconds} s`],
      [t("a.m_load"), s.server.load ? s.server.load.map((x) => x.toFixed(2)).join(" / ") : "–"],
      [t("a.m_db"), bytes(s.server.db_bytes)],
      [t("a.m_threads"), s.server.threads],
    ]],
    [t("a.m_users"), [
      [t("a.m_teachers"), s.counts.teachers], [t("a.m_schools"), s.counts.schools],
      [t("a.m_students"), s.counts.students], [t("a.m_courses"), s.counts.courses],
    ]],
    [t("a.m_live"), [
      [t("a.m_lessons_running"), s.live.lessons_running], [t("a.m_students_connected"), s.live.students_connected],
      [t("a.m_rounds_open"), s.live.rounds_open],
    ]],
    [t("a.m_activity"), [
      [t("a.m_last_teacher"), when(s.activity.last_teacher)], [t("a.m_last_student"), when(s.activity.last_student)],
      [t("a.m_last_lesson"), when(s.activity.last_lesson)],
      [t("a.m_teachers_active"), `${s.activity.teachers_24h} / ${s.activity.teachers_7d}`],
      [t("a.m_students_active"), `${s.activity.students_24h} / ${s.activity.students_7d}`],
    ]],
    [t("a.m_stored"), [
      [t("a.m_sets"), s.counts.question_sets], [t("a.m_lessons"), s.counts.lessons],
      [t("a.m_rounds"), s.counts.rounds], [t("a.m_answers"), s.counts.answers],
    ]],
    [t("a.m_services"), [
      [t("a.m_ai"), s.ai.enabled ? t("a.m_ai_value", { ok: s.ai.ok, error: s.ai.error + s.ai.rate_limited }) : t("a.m_ai_off")],
      [t("a.m_prometheus"), s.prometheus ? t("a.m_on") : t("a.m_off")],
    ]],
  ];
  $("#statusGrid").innerHTML = groups.map(([title, rows]) => `<div class="card stack" style="box-shadow:none;border:1px solid var(--line)">
      <h3 style="margin:0">${esc(title)}</h3>
      <table>${rows.map(([label, value]) => `<tr><td class="muted">${esc(label)}</td><td style="text-align:right">${esc(String(value))}</td></tr>`).join("")}</table></div>`).join("");
  $("#statusUpdated").textContent = t("a.status_updated", { time: new Date().toLocaleTimeString(), s: STATUS_REFRESH_MS / 1000 });
}

async function loadStatus(): Promise<void> {
  try {
    renderStatus(await call<AdminStatus>("/api/admin/metrics"));
  } catch (err) {
    toast((err as Error).message, "error");
  }
}

const TABS: Record<string, string> = { main: "#tabMain", students: "#tabStudents", status: "#tabStatus" };

function showTab(tab: string): void {
  if (!(tab in TABS)) tab = "main";
  $$("#adminTabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  for (const [name, sel] of Object.entries(TABS)) $(sel).classList.toggle("hidden", name !== tab);
  sessionStorage.setItem("wissma.admin.tab", tab);
  clearInterval(statusTimer);
  if (tab === "students") loadStudents();
  if (tab === "status") {
    loadStatus();
    statusTimer = setInterval(loadStatus, STATUS_REFRESH_MS); // only while the tab is open
  }
}
$("#adminTabs").onclick = (e) => {
  const tab = (e.target as HTMLElement).closest<HTMLElement>("[data-tab]")?.dataset.tab;
  if (tab) showTab(tab);
};
$("#studentSearch").oninput = renderStudents;
$("#students").onclick = (e) => {
  const link = (e.target as HTMLElement).closest<HTMLElement>("[data-sort]");
  if (!link) return;
  e.preventDefault();
  const key = link.dataset.sort as SortKey;
  sort = { key, dir: sort.key === key ? (-sort.dir as 1 | -1) : 1 };
  renderStudents();
};
$("#students").onchange = (e) => {
  const box = e.target as HTMLInputElement;
  if (box.dataset.selAll !== undefined) {
    for (const s of visibleStudents()) box.checked ? selected.add(s.id) : selected.delete(s.id);
  } else if (box.dataset.sel) {
    box.checked ? selected.add(box.dataset.sel) : selected.delete(box.dataset.sel);
  } else return;
  renderStudents();
};
$("#deleteStudents").onclick = async () => {
  const ids = [...selected];
  if (!ids.length || await ask(t("a.delete_students_confirm", { n: ids.length }), { danger: true, ok: t("delete") }) === null) return;
  try {
    let deleted = 0;
    for (let i = 0; i < ids.length; i += DELETE_CHUNK) {
      const res = await call<{ deleted: number }>("/api/admin/students/delete", { method: "POST", body: { ids: ids.slice(i, i + DELETE_CHUNK) } });
      deleted += res.deleted;
    }
    selected.clear();
    toast(t("a.students_deleted", { n: deleted }), "ok");
  } catch (err) {
    toast((err as Error).message, "error");
  }
  loadStudents();
};

$("#teachers").onclick = async (e) => {
  const target = e.target as HTMLElement;
  const c = target.closest<HTMLElement>("[data-code]");
  const off = target.closest<HTMLElement>("[data-off]");
  if (c) showSetup(c.dataset.name as string, await call<SetupCode>(`/api/admin/teachers/${c.dataset.code}/setup-code`, { method: "POST" }));
  const del = target.closest<HTMLElement>("[data-del]");
  if (del) {
    const name = del.dataset.name as string;
    const typed = await ask(t("a.delete_prompt", { name }), { input: "", danger: true, ok: t("delete") });
    if (typed === null) return;
    if (typed.trim() !== name) { toast(t("a.name_mismatch"), "error"); return; }
    await call(`/api/admin/teachers/${del.dataset.del}`, { method: "DELETE" });
    toast(t("a.deleted", { name }), "ok");
    $("#setup").innerHTML = "";
    load();
  }
  if (off && await ask(t("a.deactivate_confirm", { name: off.dataset.name as string })) !== null) {
    await call(`/api/admin/teachers/${off.dataset.off}/deactivate`, { method: "POST" });
    load();
  }
};
load();
