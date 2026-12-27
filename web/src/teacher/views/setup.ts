// First-run view: claim a teacher account with a setup code.
import {
  $, api as rawApi, esc, t, toast,
} from "../../common";
import type { Teacher } from "../../types";
import { TOKEN_KEY, app, view } from "../state";

export function viewSetup(): void {
  $("#who").textContent = "";
  $("#school").textContent = "";
  const code = new URLSearchParams(location.search).get("setup") || "";
  view.innerHTML = `<div class="card stack" style="max-width:460px;margin:3rem auto">
    <h1>${t("t.setup_title")}</h1>
    <p class="muted">${t("t.setup_hint")}</p>
    <form class="stack" id="setupForm">
      <div><label>${t("t.setup_code")}</label>
        <input name="code" class="code" value="${esc(code)}" placeholder="XXXX-XXXX" maxlength="9" autocapitalize="characters" autocomplete="off" autocorrect="off" spellcheck="false" required></div>
      <div><label>${t("t.device_label")}</label>
        <input name="label" placeholder="${esc(t("t.device_label_placeholder"))}"></div>
      <button class="primary big">${t("t.setup_btn")}</button>
    </form></div>`;
  // The hyphen after the 4th character is added automatically (and removed again when deleting).
  const codeInput = $<HTMLInputElement>("#setupForm input[name=code]");
  const format = () => {
    const raw = codeInput.value.toUpperCase().replace(/[^A-Z0-9]/g, "").slice(0, 8);
    codeInput.value = raw.length > 4 ? `${raw.slice(0, 4)}-${raw.slice(4)}` : raw;
  };
  codeInput.addEventListener("input", format);
  format(); // a code from the link (?setup=XXXXXXXX) is shown formatted too
  $<HTMLFormElement>("#setupForm").onsubmit = async (e) => {
    e.preventDefault();
    const f = e.target as HTMLFormElement & Record<"code" | "label", HTMLInputElement>;
    try {
      const res = await rawApi<{ token: string; teacher: Teacher }>("/api/teacher/claim", {
        method: "POST", body: { code: f.code.value, label: f.label.value },
      });
      app.token = res.token;
      localStorage.setItem(TOKEN_KEY, res.token);
      history.replaceState(null, "", "/teacher#/");
      toast(t("t.welcome", { name: res.teacher.name }), "ok");
      app.route();
    } catch (err) {
      toast((err as Error).message, "error");
    }
  };
}
