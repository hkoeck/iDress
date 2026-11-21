/* Shared state and helpers: API calls, toasts, escaping, modals. */

import { t, tOr } from "/static/i18n.js";

export const FILTERS = ["all", "unreviewed", "top", "bottom", "onepiece", "outer", "shoes", "accessory", "laundry"];
export const CATEGORIES = ["top", "bottom", "onepiece", "outer", "shoes", "legwear", "accessory"];
export const PATTERNS = ["solid", "striped", "checked", "printed"];

export const state = {
  tab: "today",
  context: null,
  garments: [],
  pending: 0,
  unreviewed: 0,
  filter: "all",
  query: "",
  queue: [],
  pollTimer: null,
  searchTimer: null,
  health: null,
  review: null,  // {ids, index} while walking the review queue
  persons: [],
  person: null,  // the chosen profile
  colors: [],    // profile colours the server offers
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

export async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: {
      ...(options.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
      // Every request is made for the chosen profile.
      ...(options.person || state.person
        ? { "X-Person": String(options.person || state.person.id) } : {}),
    },
    ...options,
  });
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = await response.json();
      // FastAPI validation errors (422) carry a list of {loc, msg}.
      detail = Array.isArray(body.detail)
        ? body.detail.map((err) => `${err.loc.slice(1).join(".")}: ${err.msg}`).join("; ")
        : body.detail || detail;
    } catch { /* keep statusText */ }
    throw new Error(detail);
  }
  return response.status === 204 ? null : response.json();
}

export let toastTimer;
export function toast(message) {
  const el = $("#toast");
  el.textContent = message;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, 2200);
}

export const escapeHtml = (value) => String(value ?? "").replace(/[&<>"']/g, (char) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[char]);

/* ------------------------------------------------------- Segmented Control */

export function renderSegmented(el, items, activeValue, onPick) {
  const index = items.findIndex((item) => item.value === activeValue);
  const width = 100 / items.length;
  el.innerHTML =
    `<div class="seg-thumb" style="width:calc(${width}% - 4px);
      transform:translateX(calc(${Math.max(index, 0) * 100}% + ${Math.max(index, 0) * 4}px))"></div>` +
    items.map((item) => `
      <button data-value="${item.value}"
              class="${item.value === activeValue ? "is-active" : ""}">${item.label}</button>
    `).join("");
  el.querySelectorAll("button").forEach((button) => {
    button.onclick = () => onPick(button.dataset.value);
  });
}


/* ------------------------------------------------------------------- Demo */

// An empty profile can load an example wardrobe; the server marks it as demo.
export async function demoOffer() {
  const { sets, loaded } = await api("/api/demo");
  if (loaded || !sets.length) return "";
  return `
    <p class="muted">${t("demo.offer")}</p>
    <div class="demo-buttons">${sets.map((set) => `
      <button class="btn btn-quiet btn-compact" data-demo="${set.key}">
        ${t(`demo.set.${set.key}`)} (${set.count})</button>`).join("")}</div>`;
}

export function wireDemoButtons(host, onLoaded) {
  host.querySelectorAll("[data-demo]").forEach((button) => {
    button.onclick = async () => {
      button.disabled = true;
      button.textContent = t("demo.loading");
      try {
        const { loaded } = await api(`/api/demo/${button.dataset.demo}`, { method: "POST" });
        toast(t("demo.loaded", { count: loaded }));
        onLoaded();
      } catch (error) { toast(error.message); button.disabled = false; }
    };
  });
}

/* ------------------------------------------------------------------ Modal */

export function openModal(html) {
  const host = $("#modal");
  host.innerHTML = `<div class="picker">${html}
    <button class="btn btn-plain" id="modal-close">${t("scan.cancel")}</button></div>`;
  host.hidden = false;
  $("#modal-close").onclick = closeModal;
  host.onclick = (event) => { if (event.target === host) closeModal(); };
  return host;
}

export function closeModal() { $("#modal").hidden = true; }

// Photo URLs carry the file name as a version: a rotated or replaced photo gets
// a new name, so the long browser cache never shows the old one.
export const photoUrl = (g, size = "thumb") =>
  `/api/garments/${g.id}/photo?size=${size}&v=${encodeURIComponent(g.thumb_path || "none")}`;
