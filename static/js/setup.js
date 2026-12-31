/* The Gemini key: asked for on first opening, changed later in the settings. */

import { t } from "/static/i18n.js";
import {
  $, api, closeModal, inDemo, openModal, setDemo, state, toast
} from "/static/js/core.js";
import {
  loadSuggestions
} from "/static/js/today.js";

/* --------------------------------------------------------------- Gemini key */

const AI_STUDIO = "https://aistudio.google.com/apikey";
const LATER = "idress.key_later";

const keyMissing = () => state.health?.gemini_key === "missing" && !inDemo();

/* The bar on top while there is no key: photos wait and there are no looks. */
export function renderKeyBanner() {
  const banner = $("#key-banner");
  banner.hidden = !keyMissing();
  if (banner.hidden) return;
  banner.innerHTML = `
    <span>${t("key.banner")}</span>
    <button class="link" id="key-setup">${t("key.setup")}</button>`;
  $("#key-setup").onclick = () => openKeySetup();
}

/* The window opens by itself until it was closed once on this device. */
export function offerKeySetup() {
  let later = null;
  try { later = localStorage.getItem(LATER); } catch { /* private mode */ }
  if (keyMissing() && !later && $("#modal").hidden) openKeySetup();
}

/* The row in the settings; none in the demo or where Gemini is not in use. */
export function keyRow() {
  const source = state.health?.gemini_key;
  if (inDemo() || !source || source === "unused") return "";
  return `
      <div class="setting-row"><span>${t("key.title")}<br>
          <span class="muted">${t(`key.source_${source}`)}</span></span>
        ${source === "env" ? "" : `<button class="btn btn-plain btn-compact" id="key-change">${
          t(source === "app" ? "key.change" : "key.setup")}</button>`}</div>`;
}

function keyChanged(result, message) {
  state.health.gemini_key = result.gemini_key;
  closeModal();
  renderKeyBanner();
  toast(t(message), 4000);
  if (state.tab === "today") loadSuggestions();
}

export function openKeySetup() {
  const missing = keyMissing();
  const host = openModal(`
    <h2 class="picker-title">${t(missing ? "key.welcome" : "key.title")}</h2>
    <p class="muted">${t("key.intro")}</p>
    <ol class="key-steps">
      <li><a href="${AI_STUDIO}" target="_blank" rel="noopener">${t("key.step_get")}</a></li>
      <li>${t("key.step_paste")}</li>
    </ol>
    <form class="key-form" id="key-form">
      <input class="decision-comment" name="key" type="password" autocomplete="off"
             autocapitalize="off" spellcheck="false" maxlength="200" required
             aria-label="${t("key.title")}" placeholder="${t("key.title")}">
      <p class="key-error" id="key-error" role="alert" hidden></p>
      <button class="btn btn-filled">${t("key.save")}</button>
    </form>
    ${missing ? `<button class="btn btn-quiet" id="key-demo">${t("key.demo")}</button>`
      : `<button class="btn btn-plain btn-destructive" id="key-remove">${t("key.remove")}</button>`}
  `, t(missing ? "key.later" : "scan.cancel"));
  if (missing) {
    try { localStorage.setItem(LATER, "1"); } catch { /* private mode */ }
  }
  host.querySelector("#key-demo")?.addEventListener("click", () => setDemo(true));
  host.querySelector("#key-remove")?.addEventListener("click", async () => {
    if (!confirm(t("key.remove_confirm"))) return;
    try {
      keyChanged(await api("/api/gemini-key", { method: "DELETE" }), "key.removed");
    } catch (error) { toast(error.message); }
  });
  $("#key-form").onsubmit = async (event) => {
    event.preventDefault();
    const form = event.target;
    const button = form.querySelector("button");
    if (button.disabled) return;
    button.disabled = true;
    button.textContent = t("key.checking");
    $("#key-error").hidden = true;
    try {
      keyChanged(await api("/api/gemini-key", {
        method: "PUT", body: JSON.stringify({ key: form.key.value }),
      }), "key.saved");
    } catch (error) {
      $("#key-error").textContent = error.message;
      $("#key-error").hidden = false;
      button.disabled = false;
      button.textContent = t("key.save");
    }
  };
}
