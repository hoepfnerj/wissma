// Modal dialogs and clipboard helpers.
import {
  $, $$, COPY_ICON, esc, t, toast,
} from "../common";
import { aiPrompt } from "../qformat";
import type { ApiQuestion } from "../types";
import { api, app, modal } from "./state";

export function openModal(html: string): HTMLElement {
  modal.innerHTML = `<div class="card stack">${html}</div>`;
  modal.classList.remove("hidden");
  return modal.firstElementChild as HTMLElement;
}
export function closeModal(): void {
  modal.classList.add("hidden");
  modal.innerHTML = "";
}
modal.addEventListener("click", (e) => { if (e.target === modal) closeModal(); });

const localIsoDay = (): string => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};

/** Body of a course create / edit request. */
export interface CourseBody { subject: string; class_name: string; name: string; end_date: string }

/** Create / edit a course: subject, class and an optional display name
 *  (defaults to "Fach Klasse"). Resolves to the body for the API or null. */
export function courseDialog(
  title: string,
  c: Partial<CourseBody> = {},
  ok: string = t("save"),
): Promise<CourseBody | null> {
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
        <div><label>${t("t.course_end")}</label>
          <input name="end_date" type="date" required min="${localIsoDay()}" value="${esc(c.end_date || app.me?.default_course_end || "")}">
          <p class="muted small" style="margin:.2rem 0 0">${t("t.course_end_hint")}</p></div>
        <div class="row end"><button type="button" data-x>${t("cancel")}</button>
          <button class="primary">${esc(ok)}</button></div></form>`);
    // named form controls (form.subject etc. are typed as `any` by the DOM lib)
    const f = $<HTMLFormElement>("form", box) as HTMLFormElement & Record<"subject" | "class_name" | "name" | "end_date", HTMLInputElement>;
    const auto = () => `${f.subject.value.trim()} ${f.class_name.value.trim()}`.trim();
    // The name follows subject + class until the teacher types an own name.
    let follow = !c.name || c.name === `${c.subject || ""} ${c.class_name || ""}`.trim();
    const sync = () => { f.name.placeholder = auto() || t("t.course_name_placeholder"); if (follow) f.name.value = auto(); };
    f.subject.oninput = f.class_name.oninput = sync;
    f.name.oninput = () => { follow = !f.name.value.trim(); };
    sync();
    f.subject.focus();
    $("[data-x]", box).onclick = () => { closeModal(); resolve(null); };
    f.onsubmit = (e) => {
      e.preventDefault();
      const body = { subject: f.subject.value.trim(), class_name: f.class_name.value.trim(),
        name: f.name.value.trim() || auto(), end_date: f.end_date.value };
      if (!body.name) { toast(t("t.course_name_missing"), "error"); return; }
      if (!body.end_date) { toast(t("t.course_end_missing"), "error"); return; }
      closeModal();
      resolve(body);
    };
  });
}

export function confirmBox(
  text: string,
  { ok = t("ok"), danger = false }: { ok?: string; danger?: boolean } = {},
): Promise<boolean> {
  return new Promise((resolve) => {
    const box = openModal(`<p>${text}</p><div class="row end">
      <button data-x>${t("cancel")}</button>
      <button class="${danger ? "danger" : "primary"}" data-ok>${esc(ok)}</button></div>`);
    $("[data-x]", box).onclick = () => { closeModal(); resolve(false); };
    $("[data-ok]", box).onclick = () => { closeModal(); resolve(true); };
    $("[data-ok]", box).focus();
  });
}

/** Delete-course dialog. Resolves to null (cancel) or whether the question sets should go too. */
export function confirmDeleteCourse(name: string): Promise<{ deleteSets: boolean } | null> {
  return new Promise((resolve) => {
    const box = openModal(`<p>${t("t.delete_course_confirm_html", { name: esc(name) })}</p>
      <label class="inline" style="display:flex;gap:.5rem;align-items:center;margin:.8rem 0">
        <input type="checkbox" data-sets style="width:auto"> ${t("t.delete_course_sets")}</label>
      <div class="row end">
      <button data-x>${t("cancel")}</button>
      <button class="danger" data-ok>${t("delete")}</button></div>`);
    $("[data-x]", box).onclick = () => { closeModal(); resolve(null); };
    $("[data-ok]", box).onclick = () => {
      const deleteSets = $<HTMLInputElement>("[data-sets]", box).checked;
      closeModal();
      resolve({ deleteSets });
    };
    $("[data-ok]", box).focus();
  });
}

export interface BusyStudent { nickname: string; emoji: string; course: string; teacher: string }

/** Students of the course that are still in another teacher's running lesson.
 *  Resolves to "with" (they move to the new lesson), "without" (they stay where
 *  they are) or null (cancel). */
export function busyStudentsDialog(students: BusyStudent[]): Promise<"with" | "without" | null> {
  return new Promise((resolve) => {
    const rows = students.map((s) => `<li>${esc(s.emoji)} <strong>${esc(s.nickname)}</strong>
      <span class="muted">– ${esc(s.course)} (${esc(s.teacher)})</span></li>`).join("");
    const box = openModal(`<p>${t("t.busy_html", { count: students.length })}</p>
      <ul class="busy-list">${rows}</ul>
      <div class="row end" style="flex-wrap:wrap">
        <button data-x>${t("cancel")}</button>
        <button data-without>${t("t.busy_without")}</button>
        <button class="primary" data-with>${t("t.busy_with")}</button></div>`);
    const done = (v: "with" | "without" | null) => () => { closeModal(); resolve(v); };
    $("[data-x]", box).onclick = done(null);
    $("[data-without]", box).onclick = done("without");
    $("[data-with]", box).onclick = done("with");
    $("[data-with]", box).focus();
  });
}

export function confirmRenameStudent(name: string): Promise<boolean> {
  return confirmBox(t("t.reroll_confirm_html", { name: esc(name) }), { ok: t("t.reroll_ok") });
}

export function confirmDeleteStudents(count: number): Promise<boolean> {
  return confirmBox(t("t.delete_students_html", { count }), { ok: t("remove"), danger: true });
}

export function confirmDeleteStudent(name: string): Promise<boolean> {
  return confirmBox(t("t.delete_student_html", { name: esc(name) }), { ok: t("remove"), danger: true });
}

/** Small action menu for a student chip in the live view. */
export function studentMenu(name: string): Promise<string | null> {
  return new Promise((resolve) => {
    const box = openModal(`<h2>${esc(name)}</h2><div class="row end">
      <button data-x>${t("cancel")}</button>
      <button data-c="reroll">${t("t.new_name")}</button>
      <button class="danger" data-c="delete">${t("t.delete_more")}</button></div>`);
    $("[data-x]", box).onclick = () => { closeModal(); resolve(null); };
    $$("[data-c]", box).forEach((b) => {
      b.onclick = () => { closeModal(); resolve(b.dataset.c ?? null); };
    });
  });
}

export async function copyText(text: string, what: string = t("t.text")): Promise<void> {
  try {
    await navigator.clipboard.writeText(text);
    toast(t("t.copied", { what }), "ok");
  } catch {
    // no inline onclick: the Content-Security-Policy in deploy/Caddyfile forbids inline scripts
    const box = openModal(`<h2>${esc(what)}</h2><textarea rows="10" readonly>${esc(text)}</textarea>
      <div class="row end"><button data-x>${t("close")}</button></div>`);
    $("[data-x]", box).onclick = () => closeModal();
  }
}

/** Small icon button next to a course code: copies just the code. */
export function copyJoinBtn(code: string): string {
  const label = esc(t("t.copy_join_link"));
  return `<button type="button" class="copy-join" data-copy-join="${esc(code)}" title="${label}" aria-label="${label}">${COPY_ICON}</button>`;
}

// capture phase + preventDefault: also works inside <summary> without toggling it
document.addEventListener("click", (e) => {
  const b = (e.target as HTMLElement).closest<HTMLElement>("[data-copy-join]");
  if (!b) return;
  e.preventDefault();
  e.stopPropagation();
  copyText(b.dataset.copyJoin ?? "", t("t.code"));
}, true);

/** "Generate with AI": asks topic, number of questions and extra wishes,
 *  then shows the finished prompt to copy into ChatGPT & co. */
/** `onGenerated` receives questions the server drafted with the AI (only offered if the server has it set up). */
export function aiDialog(
  course: { subject?: string; class_name?: string } | null | undefined,
  courseId: number | null,
  defaultTopic: string,
  onCreated: () => void,
  onGenerated: (questions: ApiQuestion[]) => void,
): void {
  const label = [course?.subject, course?.class_name].map((x) => x?.trim()).filter(Boolean).join(" ");
  const box = openModal(`<h2>${t("t.ai_title")}</h2>
    ${label ? `<p class="muted" style="margin:0"><strong>${esc(label)}</strong></p>` : ""}
    <form class="stack">
      <div><label>${t("t.ai_topic")}</label>
        <input name="topic" maxlength="200" value="${esc(defaultTopic)}" placeholder="${esc(t("t.ai_topic_placeholder"))}" autocomplete="off" required></div>
      <div><label>${t("t.ai_count")}</label>
        <input name="count" type="number" min="1" max="30" value="5" style="width:6rem"></div>
      <div><label>${t("t.ai_extra")} <span class="muted small">${t("t.optional")}</span></label>
        <textarea name="extra" rows="3" maxlength="1000" placeholder="${esc(t("t.ai_extra_placeholder"))}"></textarea></div>
      <p class="err small hidden" data-err></p>
      <div class="row end"><button type="button" data-x>${t("cancel")}</button>
        <button type="button" ${app.me?.ai ? "" : "hidden"} data-gen class="primary">${t("t.ai_generate")}</button>
        <button class="${app.me?.ai ? "" : "primary"}">${t("t.ai_create")}</button></div></form>`);
  const f = $<HTMLFormElement>("form", box) as HTMLFormElement & Record<"topic" | "count" | "extra", HTMLInputElement>;
  f.topic.focus();
  f.topic.select(); // pre-filled with the set's title: typing replaces it
  $("[data-x]", box).onclick = closeModal;
  const readCount = () => Math.min(30, Math.max(1, Math.round(Number(f.count.value)) || 5));
  $("[data-gen]", box).onclick = async (ev) => {
    if (!f.reportValidity()) return;
    const btn = ev.currentTarget as HTMLButtonElement;
    const err = $("[data-err]", box);
    err.classList.add("hidden");
    btn.disabled = true;
    btn.textContent = t("t.ai_generating");
    try {
      const res: { questions: ApiQuestion[] } = await api("/api/teacher/ai/questions", {
        method: "POST", body: { topic: f.topic.value, count: readCount(), extra: f.extra.value, course_id: courseId },
      });
      closeModal();
      onGenerated(res.questions);
      toast(t("t.ai_generated", { n: res.questions.length }), "ok");
    } catch (e) {
      err.textContent = e instanceof Error ? e.message : String(e);
      err.classList.remove("hidden");
      btn.disabled = false;
      btn.textContent = t("t.ai_generate");
    }
  };
  f.onsubmit = (e) => {
    e.preventDefault();
    const count = readCount();
    onCreated(); // the result is pasted into the text format next
    const prompt = aiPrompt(course, { topic: f.topic.value, count, extra: f.extra.value });
    const res = openModal(`<h2>${t("t.ai_result_title")}</h2>
      <p class="muted" style="margin:0">${t("t.ai_result_info")}</p>
      <textarea rows="12" readonly>${esc(prompt)}</textarea>
      <div class="row end"><button type="button" data-x>${t("close")}</button>
        <button class="primary" data-copy>${t("t.ai_copy")}</button></div>`);
    $("[data-x]", res).onclick = closeModal;
    const ta = $<HTMLTextAreaElement>("textarea", res);
    $("[data-copy]", res).onclick = async () => {
      try { await navigator.clipboard.writeText(prompt); toast(t("t.copied", { what: t("t.ai_prompt") }), "ok"); }
      catch { ta.focus(); ta.select(); } // no clipboard access: select it for Ctrl+C
    };
  };
}
