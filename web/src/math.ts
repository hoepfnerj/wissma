// Formulas in question texts, answers and explanations: `$x^2$` (inline) and `$$...$$` (own line),
// rendered with KaTeX. Everything outside the formulas is HTML-escaped; KaTeX itself runs with
// trust=false, so teacher input can never inject markup or links.

import katex from "katex";

const HTML_ESCAPES: Record<string, string> = {
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
};

export function esc(value: unknown): string {
  return String(value ?? "").replace(/[&<>"']/g, (c) => HTML_ESCAPES[c]);
}

function text(raw: string): string {
  return esc(raw).replace(/\n/g, "<br>");
}

function render(tex: string, display: boolean): string {
  try {
    return katex.renderToString(tex, {
      displayMode: display, throwOnError: false, trust: false, strict: "ignore", maxExpand: 1000, output: "htmlAndMathml",
    });
  } catch {
    return esc(display ? `$$${tex}$$` : `$${tex}$`);
  }
}

/** End index of the formula that starts after `from` (the closing delimiter), or -1. */
function closing(s: string, from: number, display: boolean): number {
  for (let j = from; j < s.length; j++) {
    const c = s[j];
    if (c === "\\") { j++; continue; }
    if (display) {
      if (c === "$" && s[j + 1] === "$") return j;
    } else if (c === "$") {
      // pandoc rules, so "costs $5 and $6" stays text: no space before the closing $, no digit after it
      if (j > from && !/\s/.test(s[j - 1]) && !/\d/.test(s[j + 1] ?? "")) return j;
      return -1;
    }
  }
  return -1;
}

/** True if the text contains at least one formula. */
export function hasMath(s: string): boolean {
  return /\$/.test(s) && /\$\$[\s\S]*?\S[\s\S]*?\$\$|\$[^\s$][^$]*\$/.test(s);
}

/** Escaped text with line breaks and formulas rendered. `\$` is a literal dollar sign. */
export function rich(value: unknown): string {
  const s = String(value ?? "");
  if (!s.includes("$")) return text(s);
  let out = "";
  let plain = "";
  for (let i = 0; i < s.length; i++) {
    const c = s[i];
    if (c === "\\" && s[i + 1] === "$") { plain += "$"; i++; continue; }
    if (c === "$") {
      const display = s[i + 1] === "$";
      const start = i + (display ? 2 : 1);
      const ok = display ? start < s.length : !!s[start] && !/[\s$]/.test(s[start]);
      const end = ok ? closing(s, start, display) : -1;
      if (end > start && s.slice(start, end).trim()) {
        out += text(plain) + render(s.slice(start, end), display);
        plain = "";
        i = end + (display ? 1 : 0);
        continue;
      }
    }
    plain += c;
  }
  return out + text(plain);
}
