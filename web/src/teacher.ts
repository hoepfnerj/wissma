// Teacher app entry point: hash router.
import { $, applyLang, esc, restoreLang, t } from "./common";
import type { ApiError } from "./common";
import type { Teacher } from "./types";
import { confirmBox, closeModal, openModal } from "./teacher/dialogs";
import { installReady, onInstallChange, triggerInstall } from "./install";
import { api, app, logout, view } from "./teacher/state";
import { viewCourse } from "./teacher/views/course";
import { viewDashboard } from "./teacher/views/dashboard";
import { viewLive } from "./teacher/views/live/index";
import { viewReport } from "./teacher/views/report";
import { viewSet } from "./teacher/views/set";
import { viewSetup } from "./teacher/views/setup";

const LANG_KEY = "wissma.lang.teacher";
restoreLang(LANG_KEY);

// Views take the numeric ids captured from the hash; `any` keeps the table independent of each view's id type.
type RouteView = (...ids: any[]) => unknown;

const routes: [RegExp, RouteView][] = [
  [/^#?\/?$/, viewDashboard],
  [/^#\/course\/(\d+)$/, viewCourse],
  [/^#\/set\/(\d+)$/, viewSet],
  [/^#\/live\/(\d+)$/, viewLive],
  [/^#\/report\/(\d+)$/, viewReport],
];

async function route(): Promise<void> {
  if (app.cleanup) { const c = app.cleanup; app.cleanup = null; await c(); }
  closeModal();
  $("#offline").classList.add("hidden");
  if (!app.token) { viewSetup(); return; }
  if (!app.me) {
    try {
      app.me = await api<Teacher>("/api/teacher/me");
    } catch (e) {
      if ((e as ApiError).status !== 401) view.innerHTML = `<p>${t("t.server_down")} <a href="">${t("t.reload")}</a></p>`;
      return;
    }
    applyLang(app.me.lang, LANG_KEY); // the language of the teacher's school
    updateInstallBtn(); // label in the school's language
    $("#school").textContent = app.me.school;
    $("#who").innerHTML = `${esc(app.me.name)} · <a href="#" id="logout">${t("t.logout")}</a>`;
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
      try { await fn(...m.slice(1).map(Number)); } catch (e) { view.innerHTML = `<p class="muted">${esc((e as Error).message)}</p>`; }
      return;
    }
  }
  location.hash = "#/";
}
window.addEventListener("hashchange", route);

// "Install as app" in the app bar (Chrome: browser prompt, iOS: the steps in a dialog).
const installBtn = $<HTMLButtonElement>("#installBtn");
function updateInstallBtn(): void {
  installBtn.textContent = t("s.install_btn");
  installBtn.classList.toggle("hidden", !installReady());
}
installBtn.onclick = async () => {
  if (await triggerInstall()) return;
  const box = openModal(`<h2>${t("s.install_title")}</h2>
    <ol class="stack"><li>${t("s.install_1_html")}</li><li>${t("s.install_2_html")}</li></ol>
    <p class="muted">${t("s.install_already")}</p>
    <div class="row end"><button class="primary" data-x>${t("ok")}</button></div>`);
  $("[data-x]", box).onclick = closeModal;
};
onInstallChange(updateInstallBtn);
updateInstallBtn();

app.route = route;
route();
