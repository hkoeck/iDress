/* The profile menu: profiles, language, style, push and own style. */

import { AVAILABLE_LANGS, lang, setLang, t } from "/static/i18n.js";
import {
  $, $$, PATTERNS, api, closeModal, escapeHtml, inDemo, openModal, renderSegmented, setDemo, state, toast
} from "/static/js/core.js";
import {
  relocalize, setTab
} from "/static/js/nav.js";
import {
  renderQueue
} from "/static/js/scan.js";
import {
  keyRow, openKeySetup
} from "/static/js/setup.js";
import {
  closeSheet
} from "/static/js/sheet.js";
import {
  loadSuggestions, loadToday
} from "/static/js/today.js";
import {
  loadGarments
} from "/static/js/wardrobe.js";

/* --------------------------------------------------------------- Language */

export function renderLangSwitch() {
  if (!$("#lang-switch")) return;
  renderSegmented(
    $("#lang-switch"),
    AVAILABLE_LANGS.map((code) => ({ value: code, label: code.toUpperCase() })),
    lang,
    (next) => {
      setLang(next);
      relocalize();
      // The morning notification follows the profile's language.
      if (state.person && state.person.lang !== next) {
        api(`/api/persons/${state.person.id}`, { method: "PATCH", body: JSON.stringify({ lang: next }) })
          .then((saved) => { state.person = saved; }).catch(() => {});
      }
    },
  );
}

/* ------------------------------------------------------------------- Push */

export const pushSupported = () =>
  "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
// iOS only offers Web Push to apps added to the home screen.
export const isIos = () => /iphone|ipad|ipod/i.test(navigator.userAgent);
export const standalone = () =>
  window.matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;

export function urlBase64ToUint8Array(base64) {
  const padded = (base64 + "=".repeat((4 - (base64.length % 4)) % 4))
    .replace(/-/g, "+").replace(/_/g, "/");
  return Uint8Array.from(atob(padded), (char) => char.charCodeAt(0));
}

export async function currentSubscription() {
  const registration = await navigator.serviceWorker.ready;
  return registration.pushManager.getSubscription();
}

export async function renderPush() {
  const actions = $("#push-actions");
  const hint = $("#push-hint");
  if (!actions || !hint) return;
  const morning = state.person?.morning_at;
  hint.textContent = morning ? t("push.at", { time: morning }) : t("push.no_time");

  if (inDemo()) {
    hint.textContent = t("push.demo");
    actions.innerHTML = "";
    return;
  }
  if (!pushSupported()) {
    hint.textContent = isIos() && !standalone() ? t("push.ios_home") : t("push.unsupported");
    actions.innerHTML = "";
    return;
  }
  if (Notification.permission === "denied") {
    hint.textContent = t("push.denied");
    actions.innerHTML = "";
    return;
  }
  const subscription = await currentSubscription().catch(() => null);
  let owner = null;
  if (subscription) {
    owner = (await api("/api/push/status", {
      method: "POST", body: JSON.stringify({ endpoint: subscription.endpoint }),
    }).catch(() => ({}))).person_id;
  }
  const mine = subscription && owner === state.person?.id;
  if (subscription && owner && !mine) {
    const other = state.persons.find((p) => p.id === owner);
    hint.textContent = t("push.other", { name: other?.name || "?" });
  }
  actions.innerHTML = mine
    ? `<button class="btn btn-tinted btn-compact" id="push-test">${t("push.test")}</button>
       <button class="btn btn-plain btn-compact" id="push-off">${t("push.off")}</button>`
    : `<button class="btn btn-filled btn-compact" id="push-on">${
        subscription ? t("push.take_over") : t("push.on")}</button>`;
  $("#push-on")?.addEventListener("click", enablePush);
  $("#push-off")?.addEventListener("click", disablePush);
  $("#push-test")?.addEventListener("click", testPush);
}

const sameBytes = (left, right) => left.length === right.length
  && left.every((byte, index) => byte === right[index]);

/* A subscription made with a replaced server key stays valid in the browser,
   but its pushes fail, so it has to be renewed. */
async function subscriptionFor(registration, serverKey) {
  const existing = await registration.pushManager.getSubscription();
  const existingKey = existing?.options?.applicationServerKey;
  if (existing && (!existingKey || sameBytes(new Uint8Array(existingKey), serverKey))) {
    return existing;
  }
  if (existing) {
    await api("/api/push/subscriptions", {
      method: "DELETE", body: JSON.stringify({ endpoint: existing.endpoint }),
    }).catch(() => {});
    await existing.unsubscribe();
  }
  return registration.pushManager.subscribe({
    userVisibleOnly: true, applicationServerKey: serverKey,
  });
}

let enablingPush = false;

export async function enablePush() {
  if (enablingPush) return;
  enablingPush = true;
  const button = $("#push-on");
  if (button) button.disabled = true;
  try {
    // Must run directly from the tap: iOS rejects permission requests otherwise.
    const permission = await Notification.requestPermission();
    if (permission !== "granted") return;
    const { public_key: key } = await api("/api/push/key");
    const registration = await navigator.serviceWorker.ready;
    const subscription = await subscriptionFor(registration, urlBase64ToUint8Array(key));
    await api("/api/push/subscriptions", {
      method: "POST", body: JSON.stringify(subscription.toJSON()),
    });
    toast(t("push.enabled"));
  } catch (error) {
    toast(t("push.error", { error: error.message }));
  } finally {
    enablingPush = false;
    renderPush();
  }
}

export async function disablePush() {
  const subscription = await currentSubscription();
  if (subscription) {
    await api("/api/push/subscriptions", {
      method: "DELETE", body: JSON.stringify({ endpoint: subscription.endpoint }),
    }).catch(() => {});
    await subscription.unsubscribe();
  }
  renderPush();
}

export async function testPush() {
  try {
    const result = await api("/api/push/test", { method: "POST", body: "{}" });
    toast(t("push.test_sent", { count: result.sent }));
  } catch (error) {
    toast(t("push.error", { error: error.message }));
  }
}

/* ---------------------------------------------------------------- Profiles */

export const initial = (name) => (name || "?").trim().charAt(0).toUpperCase();

export function renderAvatar() {
  const person = state.person;
  $$(".avatar-button").forEach((button) => {
    button.hidden = !person;
    if (!person) return;
    button.innerHTML = `<span class="avatar" style="background:${escapeHtml(person.color)}">${
      escapeHtml(initial(person.name))}</span><span class="avatar-name">${escapeHtml(person.name)}</span>`;
  });
}

export function openPersonPicker({ firstStart = false } = {}) {
  const host = $("#person-picker");
  host.innerHTML = `
    <div class="picker">
      <h2 class="picker-title">${t(firstStart ? "persons.who" : "persons.switch")}</h2>
      <div class="picker-list">
        ${state.persons.map((p) => `
          <button class="picker-person ${p.id === state.person?.id ? "is-active" : ""}" data-id="${p.id}">
            <span class="avatar avatar-lg" style="background:${escapeHtml(p.color)}">${escapeHtml(initial(p.name))}</span>
            <span>${escapeHtml(p.name)}</span>
          </button>`).join("")}
      </div>
      <form class="picker-add" id="person-add">
        <input class="decision-comment" name="name" placeholder="${t("persons.add")}" maxlength="40">
        <button class="btn btn-tinted btn-compact">${t("persons.add_button")}</button>
      </form>
      ${firstStart || !state.person ? "" : `
        <button class="style-entry" id="open-style">
          <span><strong>${t("style_profile.title")}</strong><br>
            <span class="muted">${escapeHtml(styleSummary(state.person.style))}</span></span>
          <span aria-hidden="true">›</span>
        </button>` + renderAppSettings() + renderProfileSettings(state.person)}
      ${firstStart ? "" : `<button class="btn btn-plain" id="picker-close">${t("sheet.done")}</button>`}
    </div>`;
  host.hidden = false;
  host.querySelectorAll(".picker-person").forEach((button) => {
    button.onclick = () => {
      choosePerson(state.persons.find((p) => p.id === Number(button.dataset.id)));
      host.hidden = true;
    };
  });
  $("#person-add").onsubmit = async (event) => {
    event.preventDefault();
    const name = event.target.name.value.trim();
    const button = event.target.querySelector("button");
    if (!name || button.disabled) return;
    button.disabled = true;
    try {
      const created = await api("/api/persons", { method: "POST", body: JSON.stringify({ name }) });
      state.persons.push(created);
      openPersonPicker({ firstStart });
    } catch (error) { toast(error.message); button.disabled = false; }
  };
  $("#picker-close")?.addEventListener("click", () => { host.hidden = true; });
  $("#profile-form")?.addEventListener("submit", saveProfile);
  $("#demo-switch")?.addEventListener("click", () => setDemo(!inDemo()));
  $("#seed-request")?.addEventListener("click", requestSeed);
  $("#key-change")?.addEventListener("click", () => { host.hidden = true; openKeySetup(); });
  $("#open-style")?.addEventListener("click", () => { host.hidden = true; openStyleEditor(); });
  if (!firstStart && state.person) {
    renderLangSwitch();
    renderStyleSwitch();
    renderPush();
  }
}

export const STYLES = ["atelier", "studio", "material", "ios"];
// Swatches of the Material accents; the full palettes are in app.css.
export const ACCENTS = {
  blue: "#0b57d0", teal: "#006a6a", green: "#146c2e",
  purple: "#6750a4", pink: "#984061", orange: "#8f4c00",
};

/* The browser bar follows the page. Canvas resolves color-mix() to plain RGB. */
export function syncThemeColor() {
  const context = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
  context.fillStyle = getComputedStyle(document.body).backgroundColor;
  context.fillRect(0, 0, 1, 1);
  const [red, green, blue] = context.getImageData(0, 0, 1, 1).data;
  $$('meta[name="theme-color"]').forEach((meta) => {
    meta.content = `rgb(${red}, ${green}, ${blue})`;
  });
}

/* ------------------------------------------------------------- Own style */

export const STYLE_KEYS = ["classic", "minimal", "casual", "sporty", "elegant", "scandinavian",
  "preppy", "streetwear", "boho", "romantic"];
// Display swatches for the colour keys; the garments keep their real colours.
export const COLOR_SWATCHES = {
  white: "#f4f3ef", light_gray: "#cfcdc8", gray: "#85837e", black: "#1e1d1c", navy: "#22304a",
  blue: "#46709f", teal: "#3b7c78", green: "#56784f", yellow: "#d9bd55", orange: "#cf8a4a",
  red: "#a9443a", pink: "#dc9ab8", violet: "#77619a", brown: "#73553c",
  multi: "conic-gradient(#a9443a, #d9bd55, #56784f, #46709f, #77619a, #a9443a)",
};

export function styleSummary(style) {
  const parts = (style?.styles || []).map((key) => t(`stylekey.${key}`));
  if (style?.notes) parts.push(`„${style.notes}“`);
  return parts.length ? parts.join(" · ") : t("style_profile.empty");
}

export function openStyleEditor(draft) {
  const style = structuredClone(draft || state.person.style || {});
  for (const key of ["styles", "colors_like", "colors_avoid", "patterns_avoid"]) style[key] ||= [];
  style.notes ||= "";
  const chipGroup = (field, values, label) => `
    <div class="chips chips-wrap" data-style-field="${field}">
      ${values.map((v) => `<button class="chip ${style[field].includes(v) ? "is-active" : ""}"
        data-v="${v}">${label(v)}</button>`).join("")}</div>`;
  const colorGroup = (field) => `
    <div class="color-chips" data-style-field="${field}">
      ${Object.keys(COLOR_SWATCHES).map((v) => `<button class="color-chip ${style[field].includes(v) ? "is-active" : ""}"
        data-v="${v}" title="${t(`color.${v}`)}" aria-label="${t(`color.${v}`)}"
        style="background:${COLOR_SWATCHES[v]}"></button>`).join("")}</div>`;

  const host = openModal(`
    <h2 class="picker-title">${t("style_profile.title")}</h2>
    <p class="muted">${t("style_profile.intro")}</p>
    <div class="style-form">
      <h3 class="group-title">${t("style_profile.styles")}</h3>
      ${chipGroup("styles", STYLE_KEYS, (v) => t(`stylekey.${v}`))}
      <h3 class="group-title">${t("style_profile.colors_like")}</h3>
      ${colorGroup("colors_like")}
      <h3 class="group-title">${t("style_profile.colors_avoid")}</h3>
      ${colorGroup("colors_avoid")}
      <h3 class="group-title">${t("style_profile.patterns_avoid")}</h3>
      ${chipGroup("patterns_avoid", PATTERNS, (v) => t(`pattern.${v}`))}
      <h3 class="group-title">${t("style_profile.notes")}</h3>
      <textarea class="style-notes" id="style-notes" maxlength="500"
                placeholder="${t("style_profile.notes_placeholder")}">${escapeHtml(style.notes)}</textarea>
    </div>
    <button class="btn btn-quiet" id="style-suggest">${t("style_profile.suggest")}</button>
    <button class="btn btn-filled" id="style-save">${t("profile.save")}</button>`);

  host.querySelectorAll("[data-style-field]").forEach((group) => {
    const field = group.dataset.styleField;
    group.querySelectorAll("[data-v]").forEach((button) => {
      button.onclick = () => {
        const value = button.dataset.v;
        const list = style[field];
        if (list.includes(value)) list.splice(list.indexOf(value), 1);
        else if (field !== "styles" || list.length < 4) list.push(value);
        else { toast(t("style_profile.max_styles")); return; }
        button.classList.toggle("is-active", list.includes(value));
        // A colour is either liked or avoided, not both.
        const other = { colors_like: "colors_avoid", colors_avoid: "colors_like" }[field];
        if (other && list.includes(value)) {
          style[other] = style[other].filter((v) => v !== value);
          host.querySelector(`[data-style-field="${other}"] [data-v="${value}"]`)
            ?.classList.remove("is-active");
        }
      };
    });
  });
  $("#style-suggest").onclick = async (event) => {
    event.target.disabled = true;
    event.target.textContent = t("style_profile.thinking");
    try {
      const proposal = await api(`/api/persons/${state.person.id}/style/suggest`, { method: "POST" });
      toast(t("style_profile.proposed"));
      openStyleEditor(proposal);
    } catch (error) {
      toast(error.message);
      event.target.disabled = false;
      event.target.textContent = t("style_profile.suggest");
    }
  };
  $("#style-save").onclick = async () => {
    style.notes = $("#style-notes").value.trim();
    try {
      const saved = await api(`/api/persons/${state.person.id}`, {
        method: "PATCH", body: JSON.stringify({ style }),
      });
      state.person = saved;
      state.persons = state.persons.map((p) => (p.id === saved.id ? saved : p));
      closeModal();
      toast(t("profile.saved"));
      if (state.tab === "today") loadSuggestions({ refresh: true });
    } catch (error) { toast(error.message); }
  };
}

export function renderAppSettings() {
  return `
    <div class="settings-list">
      <div class="setting-row"><span>${t("settings.language")}</span>
        <div class="segmented segmented-inline" id="lang-switch"></div></div>
      <div class="setting-row"><span>${t("settings.style")}</span>
        <div class="segmented segmented-inline" id="style-switch"></div></div>
      <div class="setting-row" id="accent-row" hidden><span>${t("settings.accent")}</span>
        <div class="accent-pick" id="accent-pick"></div></div>
      <div class="setting-row"><span>${t("demo.mode")}<br>
          <span class="muted">${t("demo.mode_hint")}</span></span>
        <button class="switch ${inDemo() ? "is-on" : ""}" id="demo-switch"
                aria-label="${t("demo.mode")}"></button></div>
      ${keyRow()}
      <div class="setting-row" id="push-row">
        <span>${t("settings.push")}<br><span class="muted" id="push-hint"></span></span>
        <div class="push-actions" id="push-actions"></div></div>
      ${state.health?.seed_request ? `
      <div class="setting-row"><span>${t("seed.title")}<br>
          <span class="muted">${t("seed.hint")}</span></span>
        <button class="btn btn-plain btn-compact" id="seed-request">${t("seed.button")}</button></div>` : ""}
      <div class="setting-row"><span>${t("settings.version")}</span>
        <span class="muted" id="app-version">${escapeHtml(state.health?.version ?? "")}</span></div>
    </div>`;
}

/* Preview only: replace this instance's data with a fresh copy of production. */
export async function requestSeed() {
  if (!confirm(t("seed.confirm"))) return;
  try {
    await api("/api/seed-request", { method: "POST", body: "{}" });
    toast(t("seed.requested"), 8000);
  } catch (error) {
    toast(error.message);
  }
}

export function renderStyleSwitch() {
  const host = $("#style-switch");
  if (!host) return;
  renderSegmented(host, STYLES.map((style) => ({ value: style, label: t(`style.${style}`) })),
    document.documentElement.dataset.style, (style) => {
      document.documentElement.dataset.style = style;
      try { localStorage.setItem("idress.style", style); } catch { /* private mode */ }
      renderStyleSwitch();
      syncThemeColor();
    });
  renderAccentPick();
}

function renderAccentPick() {
  const row = $("#accent-row");
  const host = $("#accent-pick");
  if (!row || !host) return;
  row.hidden = document.documentElement.dataset.style !== "material";
  const active = document.documentElement.dataset.accent;
  host.innerHTML = Object.entries(ACCENTS).map(([name, color]) => `
    <button type="button" class="accent-swatch ${name === active ? "is-active" : ""}" data-accent="${name}"
            style="background:${color}" aria-label="${t(`accent.${name}`)}"
            aria-pressed="${name === active}"></button>`).join("");
  host.querySelectorAll("[data-accent]").forEach((button) => {
    button.onclick = () => {
      document.documentElement.dataset.accent = button.dataset.accent;
      try { localStorage.setItem("idress.accent", button.dataset.accent); } catch { /* private mode */ }
      renderAccentPick();
      syncThemeColor();
    };
  });
}

export const OFFSETS = [-3, -2, -1, 0, 1, 2, 3];

export function renderProfileSettings(person) {
  return `
    <form class="profile-form" id="profile-form">
      <h3 class="group-title">${t("profile.settings", { name: escapeHtml(person.name) })}</h3>
      <label class="form-row"><span>${t("profile.name")}</span>
        <input class="list-input" name="name" value="${escapeHtml(person.name)}" maxlength="40" required></label>
      <div class="form-row"><span>${t("profile.color")}</span>
        <div class="swatch-pick">${state.colors.map((c, i) => `
          <input type="radio" name="color" id="pc-${i}" value="${c}" ${c === person.color ? "checked" : ""}>
          <label for="pc-${i}" style="background:${c}"></label>`).join("")}</div></div>
      <label class="form-row"><span>${t("profile.temp")}</span>
        <select name="temp_offset">${OFFSETS.map((v) => `<option value="${v}"
          ${Number(person.temp_offset) === v ? "selected" : ""}>${t(`profile.temp.${v}`)}</option>`).join("")}
        </select></label>
      <label class="form-row"><span>${t("profile.weekday_level")}</span>
        <select name="weekday_level">${[1, 2, 3, 4, 5].map((v) => `<option value="${v}"
          ${person.weekday_level === v ? "selected" : ""}>${t(`formality.${v}`)}</option>`).join("")}
        </select></label>
      <label class="form-row"><span>${t("profile.weekend_level")}</span>
        <select name="weekend_level">${[1, 2, 3, 4, 5].map((v) => `<option value="${v}"
          ${person.weekend_level === v ? "selected" : ""}>${t(`formality.${v}`)}</option>`).join("")}
        </select></label>
      <label class="form-row"><span>${t("profile.morning")}</span>
        <input type="time" name="morning_at" value="${escapeHtml(person.morning_at || "")}"></label>
      <label class="form-row"><span>${t("profile.rest_days")}</span>
        <input type="number" name="rest_days" min="0" max="14" value="${person.rest_days}"></label>
      <p class="queue-state">${t("profile.morning_hint")}</p>
      <button class="btn btn-filled">${t("profile.save")}</button>
    </form>`;
}

export async function saveProfile(event) {
  event.preventDefault();
  const form = new FormData(event.target);
  const body = {
    name: form.get("name").trim(),
    color: form.get("color") || state.person.color,
    temp_offset: Number(form.get("temp_offset")),
    morning_at: form.get("morning_at") || null,
    rest_days: Number(form.get("rest_days")),
    weekday_level: Number(form.get("weekday_level")),
    weekend_level: Number(form.get("weekend_level")),
  };
  try {
    const saved = await api(`/api/persons/${state.person.id}`, {
      method: "PATCH", body: JSON.stringify(body),
    });
    state.person = saved;
    state.persons = state.persons.map((p) => (p.id === saved.id ? saved : p));
    renderAvatar();
    renderPush();
    $("#person-picker").hidden = true;
    toast(t("profile.saved"));
    if (state.tab === "today") loadToday();
  } catch (error) { toast(error.message); }
}

export function choosePerson(person) {
  if (!person) return;
  const changed = state.person?.id !== person.id;
  state.person = person;
  try { localStorage.setItem(personKey(), String(person.id)); } catch { /* private mode */ }
  renderAvatar();
  renderPush();
  if (!changed) return;
  // Another wardrobe: forget everything that belonged to the previous profile.
  Object.assign(state, { context: null, garments: [], queue: [], review: null, filter: "all" });
  closeSheet();
  renderQueue();
  setTab(state.tab, { pushHash: false });
  loadGarments();
}

export // The chosen profile is remembered separately for the real data and the demo.
const personKey = () => (inDemo() ? "idress.person.demo" : "idress.person");

export async function loadPersons() {
  const { persons, suggested, colors } = await api("/api/persons");
  state.persons = persons;
  state.colors = colors;
  let stored = null;
  try { stored = Number(localStorage.getItem(personKey())); } catch { /* private mode */ }
  const pick = persons.find((p) => p.id === stored)
    || persons.find((p) => p.id === suggested)
    || (persons.length === 1 ? persons[0] : null);
  if (pick) choosePerson(pick);
  else openPersonPicker({ firstStart: true });
  return pick;
}
