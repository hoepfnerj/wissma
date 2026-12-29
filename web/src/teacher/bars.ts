// Answer distribution bars and percentages (live view and report).
import {
  LETTERS, rich, t,
} from "../common";

/** The fields of a live round or a report round that `bars` reads. */
export interface BarsRound {
  kind: string;
  options: string[];
  counts?: number[] | null;
  correct?: number | null;
}

export function bars(
  r: BarsRound,
  { selectable = false, selected = null }: { selectable?: boolean; selected?: number | null } = {},
): string {
  const counts: number[] = r.counts || r.options.map(() => 0);
  const total = counts.reduce((a, b) => a + b, 0);
  const correct = r.correct ?? selected;
  return r.options.map((o, i) => {
    const n = counts[i];
    const pct = total ? Math.round((n * 100) / total) : 0;
    const isC = i === correct;
    const label = r.kind === "abcd" ? "" : rich(o);
    return `<div class="bar ${isC ? "correct" : ""} ${selectable ? "selectable" : ""} ${selected === i ? "selected" : ""}" data-mark="${i}">
      <span class="letter c${i}">${LETTERS[i]}</span>
      <div class="bar-body"><div class="bar-label">${label} ${isC ? `<span class="ok-mark">${t("t.correct_mark")}</span>` : ""}</div>
      <div class="bar-track"><div class="bar-fill c${i}" style="width:${pct}%"></div></div></div>
      <div class="bar-num">${n}<small>${pct} %</small></div></div>`;
  }).join("");
}

export function pctCorrect(h: { correct_count?: number | null; answered: number }): number | null {
  if (h.correct_count === null || h.correct_count === undefined || !h.answered) return null;
  return Math.round((h.correct_count * 100) / h.answered);
}
