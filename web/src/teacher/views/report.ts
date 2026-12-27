// Report of a finished (or running) lesson.
import {
  $, LOCALE, esc, formatDate, multiline, t, toast,
} from "../../common";
import { bars } from "../bars";
import { api, app, view } from "../state";
import type { Report } from "../../types";
import { crumbs } from "../ui";

export async function viewReport(id: number): Promise<void> {
  const rep = await api<Report>(`/api/teacher/sessions/${id}/report`);
  const rounds = rep.rounds;
  const withCorrect = rounds.filter((r) => r.correct !== null && r.answered);
  const avg = withCorrect.length
    ? Math.round(withCorrect.reduce((a, r) => a + ((r.correct_count as number) * 100) / r.answered, 0) / withCorrect.length)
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
      const pc = r.correct !== null && r.answered ? Math.round(((r.correct_count as number) * 100) / r.answered) : null;
      return `<div class="card report-round">
        <div class="phase-label">${t("t.round_at", { n: r.idx, time: new Date(r.opened_at).toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" }) })}</div>
        <p class="q" style="font-weight:600">${r.text ? multiline(r.text) : `<span class="muted">${r.kind === "tf" ? t("letter_tf") : t("quick_abcd")}</span>`}</p>
        ${bars(r)}
        <p class="summary-line">${[pc === null ? "" : t("t.pct_correct_html", { pct: pc, cls: pc < 50 ? "pct-low" : "" }), t("t.answered_of", { n: r.answered, total: r.participants })].filter(Boolean).join(" · ")}</p>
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

  $("[data-act=print]", view).onclick = () => window.print();
  $("[data-act=csv]", view).onclick = async () => {
    try {
      const res = await fetch(`/api/teacher/sessions/${id}/csv`, { headers: { Authorization: `Bearer ${app.token}` } });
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
      toast((e as Error).message, "error");
    }
  };
}
