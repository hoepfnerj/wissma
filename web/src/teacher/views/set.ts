// Question set editor (form and text mode).
import {
  $, $$, LANG, esc, hasMath, rich, t, toast,
} from "../../common";
import { formatHelp, emptyQuestion, fromApi, isComplete, parse, serialize, toApi } from "../../qformat";
import type { EditorQuestion } from "../../qformat";
import type { Course, QuestionSet } from "../../types";
import { closeModal, aiDialog, confirmBox, openModal } from "../dialogs";
import { api, app, view } from "../state";
import { crumbs, dayButtons, wireDayButtons } from "../ui";

/** Where to focus after re-rendering the form: question index and a selector within its card. */
interface FocusTarget { i: number; sel: string }

export async function viewSet(id: string | number): Promise<void> {
  const [set, courses]: [QuestionSet, Course[]] = await Promise.all([api(`/api/teacher/sets/${id}`), api("/api/teacher/courses")]);
  let title: string = set.title;
  let courseId: number | null = set.course_id;
  let lessonDate: string | null = set.lesson_date;
  let questions: EditorQuestion[] = set.questions.map(fromApi);
  if (!questions.length) questions.push(emptyQuestion());
  // A new (empty) set always opens in the form; otherwise the last manually chosen mode.
  let mode = set.questions.length ? localStorage.getItem("wissma.editorMode") || "form" : "form";
  let dirty = false;
  let saveTimer: ReturnType<typeof setTimeout> | undefined;

  const backHref = courseId ? `#/course/${courseId}` : "#/";
  const backName = courses.find((c: Course) => c.id === courseId)?.name || t("t.overview");
  view.innerHTML = `${courseId ? crumbs([t("t.overview"), "#/"], [backName, backHref], set.title) : crumbs([t("t.overview"), "#/"], set.title)}
    <div class="editor-top">
      <input class="title-input" id="title" value="${esc(title)}" style="flex:1;min-width:240px">
      <span class="save-state" id="saveState">${t("t.saved")}</span>
    </div>
    <div class="editor-top meta">
      <label class="inline">${t("t.course")} <select id="course" style="width:auto">
        ${courses.map((c: Course) => `<option value="${c.id}" ${c.id === courseId ? "selected" : ""}>${esc(c.name)}</option>`).join("")}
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

  let inFlight: Promise<void> | null = null; // the PUT currently being sent

  /** Saves pending changes. Resolves only when everything up to now is on
   * the server (also waits for a save that is already running), so callers
   * like "copy" never work on an outdated version. Saves never overlap. */
  async function save(): Promise<void> {
    clearTimeout(saveTimer);
    while (inFlight) await inFlight;
    if (!dirty) return;
    dirty = false;
    saveState.textContent = t("t.saving");
    saveState.classList.remove("err");
    const body = { title: title.trim() || t("t.untitled"), course_id: courseId, lesson_date: lessonDate || null, questions: questions.filter((q) => q.text.trim() || q.options.some((o) => o.trim())).map(toApi) };
    inFlight = api(`/api/teacher/sets/${id}`, { method: "PUT", body }).then(
      () => { if (!dirty) saveState.textContent = t("t.saved"); },
      () => {
        dirty = true;
        saveState.textContent = t("t.save_failed");
        saveState.classList.add("err");
        clearTimeout(saveTimer);
        saveTimer = setTimeout(save, 4000);
      },
    ).finally(() => { inFlight = null; });
    await inFlight;
  }
  function changed() {
    dirty = true;
    saveState.textContent = t("t.changes");
    clearTimeout(saveTimer);
    saveTimer = setTimeout(save, 800);
  }

  $<HTMLInputElement>("#title").oninput = (e) => { title = (e.target as HTMLInputElement).value; changed(); };
  $<HTMLSelectElement>("#course").onchange = (e) => { courseId = Number((e.target as HTMLSelectElement).value) || null; changed(); };
  $<HTMLInputElement>("#date").onchange = (e) => { lessonDate = (e.target as HTMLInputElement).value || null; changed(); };
  wireDayButtons($(".editor-top.meta", view), $<HTMLInputElement>("#date"), (d: string) => { lessonDate = d; changed(); });

  // ---------------------------------------------------------- form mode
  /** Rendered view of a question, shown only while it contains a formula. */
  function previewHtml(q: EditorQuestion): string {
    const fields = [q.text, q.explanation, ...q.options];
    if (!fields.some(hasMath)) return "";
    const opts = q.options.map((o, k) => (o.trim() ? `<div class="${k === 0 ? "is-correct" : ""}"><span>${k === 0 ? "✓" : "✗"}</span>${rich(o)}</div>` : "")).join("");
    return `<div class="small muted">${t("t.preview")}</div><p class="q">${rich(q.text)}</p><div class="opts-plain">${opts}</div>${q.explanation.trim() ? `<p class="small">${rich(q.explanation)}</p>` : ""}`;
  }

  function qcard(q: EditorQuestion, i: number): string {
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
      ${wrongSlots.map((o: string, k: number) => `<div class="ans"><span>✗</span>
        <input data-f="opt" data-k="${k + 1}" placeholder="${esc(t("t.wrong_placeholder"))}" value="${esc(o)}" lang="${LANG}"></div>`).join("")}
      ${q.options.length < 6 ? `<button class="ghost add-wrong" data-q="addwrong">${t("t.add_wrong")}</button>` : ""}
      <textarea data-f="expl" rows="1" placeholder="${esc(t("t.expl_placeholder"))}" lang="${LANG}">${esc(q.explanation)}</textarea>
      <div class="math-preview" data-preview ${previewHtml(q) ? "" : "hidden"}>${previewHtml(q)}</div>
    </div>`;
  }

  function renderForm(focus?: FocusTarget): void {
    editor.className = "";
    editor.innerHTML = `${questions.map(qcard).join("")}
      <div class="row"><button class="primary" data-q="add">${t("t.add_question")}</button></div>
      <p class="kbd-hint">${t("t.kbd_hint_html")}<br>${esc(t("t.math_hint"))}</p>`;
    $$<HTMLTextAreaElement>("textarea", editor).forEach(autoGrow);
    if (focus) {
      const card = editor.querySelector(`.qcard[data-i="${focus.i}"]`);
      const el = card?.querySelector<HTMLElement>(focus.sel);
      if (el) { el.focus(); el.scrollIntoView({ block: "center", behavior: "smooth" }); }
    }
  }

  function autoGrow(t: HTMLTextAreaElement): void {
    t.style.height = "auto";
    t.style.height = `${t.scrollHeight + 3}px`;
  }

  function updateStatus(card: HTMLElement, q: EditorQuestion): void {
    const ok = isComplete(q);
    card.classList.toggle("incomplete", !ok);
    card.querySelector("[data-status]")!.textContent = ok ? "" : t("t.incomplete");
  }

  editor.addEventListener("input", (e) => {
    if (mode !== "form") return;
    const target = e.target as HTMLInputElement | HTMLTextAreaElement;
    const f = target.dataset.f;
    const card = target.closest<HTMLElement>(".qcard");
    if (!f || !card) return;
    const q = questions[Number(card.dataset.i)];
    if (f === "text") q.text = target.value;
    else if (f === "expl") q.explanation = target.value;
    else if (f === "opt") q.options[Number(target.dataset.k)] = target.value;
    if (target.tagName === "TEXTAREA") autoGrow(target as HTMLTextAreaElement);
    updateStatus(card, q);
    const pv = card.querySelector<HTMLElement>("[data-preview]")!;
    const html = previewHtml(q);
    pv.hidden = !html;
    pv.innerHTML = html;
    changed();
  });

  editor.addEventListener("keydown", (e) => {
    if (mode !== "form" || e.key !== "Enter" || e.shiftKey || e.isComposing) return;
    const fields = $$("[data-f]", editor);
    const idx = fields.indexOf(e.target as HTMLElement);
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
    const btn = (e.target as HTMLElement).closest<HTMLElement>("[data-q]");
    if (!btn || mode !== "form") return;
    const card = btn.closest<HTMLElement>(".qcard");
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
        <pre>${esc(formatHelp())}</pre>
        <p>${t("t.format_keys_html")}</p>
        <p>${t("t.format_ai")}</p>
        <p>${esc(t("t.math_hint"))}</p>
      </div></div>`;
    const src = $<HTMLTextAreaElement>("#src");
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

  function setMode(m: string, persist = true): void {
    mode = m;
    if (persist) localStorage.setItem("wissma.editorMode", m);
    $$("[data-mode]").forEach((b) => b.classList.toggle("active", b.dataset.mode === m));
    if (m === "form") renderForm(); else renderText();
  }

  $(".tabs", view).onclick = (e) => {
    const m = (e.target as HTMLElement).closest<HTMLElement>("[data-mode]")?.dataset.mode;
    if (m && m !== mode) setMode(m);
  };

  // Subject and grade come from the set's course; topic, count and extras are asked.
  $("[data-act=prompt]", view).onclick = () => aiDialog(
    courses.find((c: Course) => c.id === courseId), courseId,
    title.trim() === t("t.untitled") ? "" : title.trim(), // the set's title is the default topic
    () => { if (mode !== "text") setMode("text", false); },
    (generated) => {
      // Drafts from the server's AI: append to the set (replacing the empty placeholder question).
      if (questions.length === 1 && !questions[0].text.trim() && !questions[0].options.some((o) => o.trim())) questions = [];
      questions.push(...generated.map(fromApi));
      changed();
      setMode("form", false);
      editor.querySelector<HTMLElement>(`.qcard[data-i="${questions.length - generated.length}"]`)?.scrollIntoView({ block: "start", behavior: "smooth" });
    },
  );
  $("[data-act=copy]", view).onclick = async () => {
    await save();
    if (dirty) { toast(t("t.save_failed"), "error"); return; } // the copy would miss the latest edits
    // Default target: another course (typical: 9a -> 9b), else the same one.
    const target = courses.find((c: Course) => c.id !== courseId)?.id ?? courseId;
    const box = openModal(`<h2>${t("t.copy_set")}</h2>
      <form class="stack">
        <p class="muted" style="margin:0">${esc(t("t.copy_set_info", { title, n: questions.filter((q) => q.text.trim() || q.options.some((o) => o.trim())).length }))}</p>
        <div><label>${t("t.to_course")}</label><select name="course">
          ${courses.map((c: Course) => `<option value="${c.id}" ${c.id === target ? "selected" : ""}>${esc(c.name)}${c.id === courseId ? t("t.this_course") : ""}</option>`).join("")}
          <option value="" ${target ? "" : "selected"}>${t("t.no_course_opt")}</option></select></div>
        <div><label>${t("t.lesson_date_opt")}</label>
          <input name="date" type="date" style="width:auto">${dayButtons(null)}</div>
        <div class="row end"><button type="button" data-x>${t("cancel")}</button>
          <button class="primary">${t("t.copy")}</button></div>
      </form>`) as HTMLElement;
    const form = $<HTMLFormElement>("form", box);
    wireDayButtons(box, form.date as HTMLInputElement);
    $("[data-x]", box).onclick = () => closeModal();
    form.onsubmit = async (e) => {
      e.preventDefault();
      const to = Number(form.course.value) || null;
      const res: { id: number } = await api(`/api/teacher/sets/${id}/copy`, {
        method: "POST", body: { course_id: to, lesson_date: form.date.value || null },
      });
      closeModal();
      const name = courses.find((c: Course) => c.id === to)?.name;
      toast(name ? t("t.copied_to", { name }) : t("t.copy_created"), "ok");
      location.hash = `#/set/${res.id}`;
    };
  };
  $("[data-act=delete]", view).onclick = async () => {
    if (await confirmBox(t("t.delete_set_confirm_html", { title: esc(title) }), { ok: t("delete"), danger: true })) {
      dirty = false;
      await api(`/api/teacher/sets/${id}`, { method: "DELETE" });
      location.hash = courseId ? `#/course/${courseId}` : "#/";
    }
  };

  const beforeUnload = (e: BeforeUnloadEvent) => { if (dirty) { save(); e.preventDefault(); } };
  window.addEventListener("beforeunload", beforeUnload);
  app.cleanup = async () => {
    window.removeEventListener("beforeunload", beforeUnload);
    await save();
  };

  setMode(mode, false);
  if (questions.length === 1 && !questions[0].text && mode === "form") {
    editor.querySelector<HTMLElement>("[data-f=text]")?.focus();
  }
}
