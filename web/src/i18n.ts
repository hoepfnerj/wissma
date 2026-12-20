// UI texts in all supported languages. Every school has its own language
// (set by the admin); the server tells it to the teacher and student pages,
// which switch with setLang(). The admin page chooses its language itself.
// Until the server has answered, the last known language is used (see
// restoreLang in common.ts), else the one in <html lang="..">.
//
// t("key", { name: "x" }) replaces {name} in the text. An entry can also be
// a function of the parameters (plurals etc.). Values are plain text unless
// the key ends in "_html" (then it may contain markup; parameters are
// escaped by the caller).
import { DE } from "./i18n/de";
import { EN } from "./i18n/en";
import type { Dict, Params } from "./i18n/types";

export type Lang = "de" | "en";

/** Selectable languages, in the order of the language dropdowns. */
export const LANGUAGE_NAMES: Record<Lang, string> = { de: "Deutsch", en: "English" };

const DICTS: Record<Lang, Dict> = { de: DE, en: EN };
const LOCALES: Record<Lang, string> = { de: "de-DE", en: "en-GB" };

export function isLang(value: unknown): value is Lang {
  return value === "de" || value === "en";
}

// `export let`: importers always see the current value after setLang().
export let LANG: Lang = isLang(document.documentElement.lang) ? document.documentElement.lang : "de";
/** BCP 47 locale for dates and numbers. */
export let LOCALE: string = LOCALES[LANG];

/** Switches the language; false if it is unknown or already active. */
export function setLang(lang: unknown): boolean {
  if (!isLang(lang) || lang === LANG) return false;
  LANG = lang;
  LOCALE = LOCALES[lang];
  return true;
}

export function t(key: string, params: Params = {}): string {
  const v = DICTS[LANG][key] ?? DE[key];
  if (v === undefined) return key;
  if (typeof v === "function") return v(params);
  return v.replace(/\{(\w+)\}/g, (m, k: string) => (k in params ? String(params[k]) : m));
}
