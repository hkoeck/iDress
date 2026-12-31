/* Shared state and helpers: API calls, toasts, escaping, modals. */

import { lang, t, tOr } from "/static/i18n.js";

export const FILTERS = ["all", "unreviewed", "top", "bottom", "skirt", "dress", "onepiece", "outer", "coat", "shoes", "legwear", "bag", "accessory", "stale", "laundry"];
export const CATEGORIES = ["top", "bottom", "skirt", "dress", "onepiece", "outer", "coat", "shoes", "legwear", "bag", "accessory"];
export const PATTERNS = ["solid", "striped", "checked", "printed"];

export const state = {
  tab: "today",
  context: null,
  garments: [],
  pending: 0,
  unreviewed: 0,
  filter: "all",
  color: null,
  query: "",
  queue: [],
  pollTimer: null,
  searchTimer: null,
  health: null,
  review: null,  // {ids, index} while walking the review queue
  persons: [],
  person: null,  // the chosen profile
  colors: [],    // profile colours the server offers
  showLook: null,  // garment ids of the look to scroll to on Today
};

export const $ = (sel) => document.querySelector(sel);
export const $$ = (sel) => Array.from(document.querySelectorAll(sel));

/* Display name of a garment: `subcategory` is a key when the fake extractor
   ran and free text when Gemini ran; `tOr()` covers both cases. */
export const subLabel = (value) => tOr("sub", value);
export const colorLabel = (name) => tOr("color", name);

export function garmentName(garment) {
  return subLabel(garment.subcategory)
    || t(`category.${garment.category}`)
    || t("detail.unknown");
}

/* An expired Authelia session answers API calls with a cross-origin redirect.
   A full page load lets Authelia show its login and return to the app. The
   guard stops a reload loop if the login does not fix it. */
const LOGIN_GUARD = "idress.login_redirect";
const LOGIN_GUARD_MS = 30000;

function goToLogin() {
  try {
    const last = Number(sessionStorage.getItem(LOGIN_GUARD));
    if (Date.now() - last < LOGIN_GUARD_MS) return false;
    sessionStorage.setItem(LOGIN_GUARD, String(Date.now()));
  } catch { return false; }
  location.replace("/");
  return true;
}

/* The server's messages are English; those a wearer can run into have a text here. */
const ERRORS = [
  [/^no complete outfit/, "error.no_outfit"],
  [/^not needed for today/, "error.not_needed"],
  [/^garment is not available/, "error.not_available"],
  [/^unknown garment|^outfit not among|^no suggestions stored/, "error.gone"],
  [/^a person named|already taken/, "error.person_exists"],
  [/^needs a Gemini key/, "error.no_gemini"],
  [/^invalid Gemini key/, "error.key_invalid"],
  [/^Gemini could not check/, "error.key_unchecked"],
  [/^no feedback yet/, "error.no_feedback"],
  [/^no suggestion:/, "error.gemini"],
  [/^image not readable|^empty upload/, "error.photo"],
  [/^photo larger/, "error.photo_size"],
  [/^push is not available/, "error.push_demo"],
  // Why an edited look is refused.
  [/needs exactly one|unexpected items|legwear without|mid layer|outer layer|same warmth/, "error.look"],
];

export function errorText(detail) {
  const known = ERRORS.find(([pattern]) => pattern.test(detail));
  return known ? t(known[1]) : String(detail);
}

export async function api(path, options = {}) {
  const response = await fetch(path, {
    redirect: "manual",
    headers: {
      ...(options.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
      // Every request is made for the chosen profile.
      ...(options.person || state.person
        ? { "X-Person": String(options.person || state.person.id) } : {}),
    },
    ...options,
  });
  if (response.type === "opaqueredirect") {
    if (goToLogin()) return new Promise(() => {});  // the page is about to unload
    throw new Error(t("session.expired"));
  }
  if (!response.ok) {
    let detail = response.statusText;
    let composeFailed = false;
    try {
      const body = await response.json();
      // Gemini gave no usable outfits; the server names why (e.g. "HTTP 503").
      composeFailed = Boolean(body.detail?.compose_error);
      // FastAPI validation errors (422) carry a list of {loc, msg}.
      detail = composeFailed ? t("compose.failed", { error: body.detail.compose_error })
        : Array.isArray(body.detail) ? t("error.invalid") : errorText(body.detail || detail);
    } catch { /* keep statusText */ }
    throw Object.assign(new Error(detail), { composeFailed });
  }
  return response.status === 204 ? null : response.json();
}

export let toastTimer;
export function toast(message, ms = 2200) {
  const el = $("#toast");
  el.textContent = message;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, ms);
}

export const escapeHtml = (value) => String(value ?? "").replace(/[&<>"']/g, (char) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[char]);

/* ------------------------------------------------------- Segmented Control */

export function renderSegmented(el, items, activeValue, onPick) {
  el.innerHTML =
    items.map((item) => `
      <button data-value="${item.value}"
              class="${item.value === activeValue ? "is-active" : ""}">${item.label}</button>
    `).join("");
  el.querySelectorAll("button").forEach((button) => {
    button.onclick = () => onPick(button.dataset.value);
  });
}


/* ------------------------------------------------------------------- Demo */

// Demo mode is a separate, ready-made data set; the server keeps the choice in
// a cookie (so photos follow it too). Switching reloads the app.
export const inDemo = () => document.cookie.split("; ").includes("idress_demo=1");

export async function setDemo(on) {
  // The server builds the demo world on first use, which takes a few seconds.
  if (on) toast(t("demo.preparing"), 30000);
  await api(`/api/demo/${on ? "on" : "off"}`, { method: "POST" });
  location.reload();
}

export function demoButton() {
  return inDemo() ? "" : `
    <div class="demo-offer">
      <p class="muted">${t("demo.offer")}</p>
      <button class="btn btn-quiet btn-compact" data-demo-on>${t("demo.try")}</button>
    </div>`;
}

export function wireDemoButton(host) {
  host.querySelector("[data-demo-on]")?.addEventListener("click", () => setDemo(true));
}

/* ------------------------------------------------------------------ Modal */

export function openModal(html, closeLabel = t("scan.cancel")) {
  const host = $("#modal");
  host.innerHTML = `<div class="picker">${html}
    <button class="btn btn-plain" id="modal-close">${closeLabel}</button></div>`;
  host.hidden = false;
  $("#modal-close").onclick = closeModal;
  host.onclick = (event) => { if (event.target === host) closeModal(); };
  return host;
}

export function closeModal() { $("#modal").hidden = true; }

// Photo URLs carry the file name as a version: a rotated or replaced photo gets
// a new name, so the long browser cache never shows the old one.
// Without a photo there is a drawing in the garment's colour.
export const photoUrl = (g, size = "thumb") =>
  `/api/garments/${g.id}/photo?size=${size}&v=${encodeURIComponent(g.thumb_path
    || `none-${g.category}-${g.subcategory}-${g.colors?.[0]?.hex}`)}`;

/* A practical hint about the weather; `pieces` are kinds like "scarf". */
export function tipText({ key, args }) {
  const pieces = args.pieces?.map((kind) => t(`tip.piece.${kind}`));
  return t(key, pieces
    ? { ...args, pieces: new Intl.ListFormat(lang).format(pieces) } : args);
}
