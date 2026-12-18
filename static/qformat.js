// Plain-text format for question sets – easy to type, dictate or paste
// from any chatbot:
//
//   ? Was ist die Einheit der Kraft?      (the "?" prefix is optional)
//   + Newton                             (correct answer, "*" also works)
//   - Joule                              (wrong answers)
//   - Watt
//   > 1 N = 1 kg·m/s²                    (optional explanation)
//
// Questions are separated by a blank line. In the editor model the correct
// answer is always options[0]. The prefixes are the same in every language.

import { LANG, t } from "/static/i18n.js";

const FORMAT_HELP_DE = `? Was ist die Einheit der Kraft?
+ Newton
- Joule
- Watt
- Pascal
> 1 N = 1 kg·m/s². Joule ist die Einheit der Energie.

? Nächste Frage …
+ richtige Antwort
- falsche Antwort`;

const AI_PROMPT_DE = `Erstelle 5 Multiple-Choice-Fragen für das Fach [FACH] zum Thema: [THEMA] für die Klassenstufe [STUFE].

Verwende exakt dieses Format, ohne Nummerierung, ohne Überschriften und ohne weitere Kommentare als Monofont Block zum kopieren:

? Fragetext
+ richtige Antwort
- falsche Antwort
- falsche Antwort
- falsche Antwort
> kurze Erklärung, warum die richtige Antwort stimmt

Lass zwischen den Fragen eine Leerzeile. Die falschen Antworten sollen plausibel sein und typische Denkfehler von Schülerinnen und Schülern aufgreifen. Halte alle Antworten etwa gleich lang.`;

const FORMAT_HELP_EN = `? What is the unit of force?
+ Newton
- Joule
- Watt
- Pascal
> 1 N = 1 kg·m/s². The joule is the unit of energy.

? Next question …
+ correct answer
- wrong answer`;

const AI_PROMPT_EN = `Create 5 multiple-choice questions for the subject [SUBJECT] on the topic: [TOPIC] for grade [GRADE].

Use exactly this format, without numbering, without headings and without any other comments, as a monospace block to copy:

? Question text
+ correct answer
- wrong answer
- wrong answer
- wrong answer
> short explanation of why the correct answer is right

Leave a blank line between the questions. The wrong answers should be plausible and reflect typical misconceptions of students. Keep all answers about the same length.`;

export const FORMAT_HELP = LANG === "en" ? FORMAT_HELP_EN : FORMAT_HELP_DE;
export const AI_PROMPT = LANG === "en" ? AI_PROMPT_EN : AI_PROMPT_DE;
// Placeholders in the prompt: subject, grade (filled in), topic (left for the teacher)
const SLOTS = LANG === "en" ? ["[SUBJECT]", "[GRADE]"] : ["[FACH]", "[STUFE]"];

/** AI prompt with subject and grade filled in from the course (if known);
 *  the topic is left for the teacher. Class "7c" -> grade "7". */
export function aiPrompt(course) {
  const subject = course?.subject?.trim();
  const klass = course?.class_name?.trim();
  const grade = klass ? (klass.match(/^\d+/)?.[0] || klass) : "";
  let p = AI_PROMPT;
  if (subject) p = p.replace(SLOTS[0], subject);
  if (grade) p = p.replace(SLOTS[1], grade);
  return p;
}

export function emptyQuestion() {
  return { text: "", options: ["", "", "", ""], explanation: "" };
}

/** Editor model -> plain text */
export function serialize(questions) {
  return questions.map((q) => {
    const lines = [`? ${q.text.trim()}`];
    q.options.forEach((o, i) => {
      if (o.trim() || i === 0) lines.push(`${i === 0 ? "+" : "-"} ${o.trim()}`);
    });
    if (q.explanation.trim()) lines.push(`> ${q.explanation.trim()}`);
    return lines.join("\n");
  }).join("\n\n");
}

/** Plain text -> { questions, errors } (editor model, correct answer first) */
export function parse(src) {
  const raw = [];
  const errors = [];
  let cur = null;
  let last = null; // "text" | "opt" | "expl" | null (after blank line)

  src.replace(/\r/g, "").split("\n").forEach((line, n) => {
    const ln = line.trim();
    if (!ln) { last = null; return; }
    const m = ln.match(/^([?+*\->])\s*(.*)$/);
    const prefix = m ? m[1] : null;
    const rest = m ? m[2] : ln;

    if (prefix === "?" || (!prefix && last === null)) {
      // New question. Without "?" a line after a blank line starts one, too.
      cur = { text: rest.replace(/^\d+[.)]\s*/, ""), correct: [], wrong: [], explanation: "" };
      raw.push(cur);
      last = "text";
    } else if (!prefix) {
      if (last === "text") cur.text += `\n${ln}`;
      else if (last === "expl") cur.explanation += `\n${ln}`;
      else if (last === "opt") {
        const list = cur.lastWasCorrect ? cur.correct : cur.wrong;
        list[list.length - 1] += ` ${ln}`;
      }
    } else if (!cur) {
      errors.push(t("f.need_question", { n: n + 1 }));
    } else if (prefix === "+" || prefix === "*") {
      cur.correct.push(rest);
      cur.lastWasCorrect = true;
      last = "opt";
    } else if (prefix === "-") {
      cur.wrong.push(rest);
      cur.lastWasCorrect = false;
      last = "opt";
    } else if (prefix === ">") {
      cur.explanation += (cur.explanation ? "\n" : "") + rest;
      last = "expl";
    }
  });

  const questions = raw.map((r, i) => {
    if (r.correct.length > 1) errors.push(t("f.multi_correct", { n: i + 1 }));
    if (r.correct.length === 0) errors.push(t("f.no_correct", { n: i + 1 }));
    if (r.correct.length + r.wrong.length > 6) errors.push(t("f.too_many", { n: i + 1 }));
    const wrong = [...r.wrong, ...r.correct.slice(1)];
    return {
      text: r.text.trim(),
      options: [r.correct[0] || "", ...wrong].slice(0, 6),
      explanation: r.explanation.trim(),
    };
  });
  return { questions, errors };
}

export function isComplete(q) {
  return Boolean(q.text.trim() && q.options[0]?.trim()
    && q.options.slice(1).some((o) => o.trim()));
}

/** Editor model -> API format (empty wrong answers dropped, correct = 0) */
export function toApi(q) {
  return {
    text: q.text.trim(),
    options: [q.options[0] || "", ...q.options.slice(1).filter((o) => o.trim())].map((o) => o.trim()),
    correct: 0,
    explanation: q.explanation.trim(),
  };
}

/** API format -> editor model (correct answer first, at least 3 wrong slots) */
export function fromApi(q) {
  const opts = q.options || [];
  const c = Number.isInteger(q.correct) && q.correct < opts.length ? q.correct : 0;
  const options = [opts[c] ?? "", ...opts.filter((_, i) => i !== c)];
  while (options.length < 4) options.push("");
  return { text: q.text || "", options, explanation: q.explanation || "" };
}
