/* The wardrobe grid, its filters and the review queue. */

import { t } from "/static/i18n.js";
import {
  $, FILTERS, api, demoButton, escapeHtml, garmentName, photoUrl, state, toast, wireDemoButton
} from "/static/js/core.js";
import {
  refreshQueue
} from "/static/js/scan.js";
import {
  COLOR_SWATCHES
} from "/static/js/settings.js";
import {
  closeSheet, openSheet
} from "/static/js/sheet.js";

/* --------------------------------------------------------------- Wardrobe */

export async function loadGarments() {
  const params = new URLSearchParams();
  if (state.filter === "unreviewed") params.set("unconfirmed", "true");
  else if (state.filter === "laundry") params.set("status", "laundry");
  else if (state.filter === "stale") params.set("stale", "true");
  else if (state.filter !== "all") params.set("category", state.filter);
  if (state.color) params.set("color", state.color);
  if (state.query) params.set("q", state.query);

  const result = await api(`/api/garments?${params}`);
  state.garments = result.items;
  state.pending = result.pending;
  state.unreviewed = result.unreviewed;
  renderFilters();
  renderColorFilter();
  renderReviewBanner();
  renderGrid();
  renderBadges();
  schedulePoll();
}

export function renderBadges() {
  [$("#tab-badge"), $("#side-badge")].forEach((badge) => {
    badge.hidden = state.unreviewed === 0;
    badge.textContent = state.unreviewed;
  });
}

export function renderFilters() {
  $("#filters").innerHTML = FILTERS.map((key) => {
    const count = key === "unreviewed" && state.unreviewed ? ` (${state.unreviewed})` : "";
    return `<button class="chip ${state.filter === key ? "is-active" : ""}"
            data-filter="${key}">${t(`filter.${key}`)}${count}</button>`;
  }).join("");
  $("#filters").querySelectorAll(".chip").forEach((chip) => {
    chip.onclick = () => { state.filter = chip.dataset.filter; loadGarments(); };
  });
}

export function renderColorFilter() {
  const host = $("#color-filters");
  host.innerHTML = Object.entries(COLOR_SWATCHES).map(([key, value]) => `
    <button type="button" class="color-chip ${state.color === key ? "is-active" : ""}"
            data-color="${key}" aria-label="${t(`color.${key}`)}" title="${t(`color.${key}`)}"
            aria-pressed="${state.color === key}" style="background:${value}"></button>`).join("");
  host.querySelectorAll("[data-color]").forEach((chip) => {
    chip.onclick = () => {
      state.color = state.color === chip.dataset.color ? null : chip.dataset.color;
      loadGarments();
    };
  });
}

export function renderReviewBanner() {
  const banner = $("#review-banner");
  banner.hidden = state.unreviewed === 0;
  banner.innerHTML = `
    <span>${escapeHtml(t("review.banner", { count: state.unreviewed }))}</span>
    <button class="btn btn-filled btn-compact" id="btn-review">${t("review.start")}</button>`;
  $("#btn-review").onclick = startReview;
}

export function renderGrid() {
  const grid = $("#grid");
  const empty = state.garments.length === 0 && state.filter === "all" && !state.query && !state.color;
  $("#wardrobe-empty").hidden = !empty;
  if (empty) {
    const host = $("#demo-offer");
    host.innerHTML = demoButton();
    wireDemoButton(host);
  }
  grid.innerHTML = state.garments.map((garment) => {
    const pending = garment.extract_state === "pending";
    const failed = garment.extract_state === "error";
    const swatches = (garment.colors || []).map((color) =>
      `<span class="swatch" style="background:${escapeHtml(color.hex)}"></span>`).join("");
    const name = pending ? t("tile.pending") : failed ? t("tile.failed") : garmentName(garment);
    const meta = pending || failed
      ? "&nbsp;"
      : `${t(`category.${garment.category}`)} · ${t(`warmth.${garment.warmth}`)}`;
    return `
      <button class="tile ${pending ? "is-pending" : ""}" data-id="${garment.id}">
        <span class="tile-photo"
              style="background-image:url('${photoUrl(garment)}')">
          ${!pending && !failed && !garment.wear_count ? `<span class="tile-new">${t("tile.never_worn")}</span>` : ""}</span>
        ${garment.confirmed_at || pending ? "" : `<span class="tile-dot"></span>`}
        ${garment.status !== "active" ? `<span class="tile-flag">${t(`status.${garment.status}`)}</span>` : ""}
        <div class="tile-name">${garment.favorite ? '<span class="fav">★</span> ' : ""}${escapeHtml(name)}</div>
        <div class="tile-meta">${meta}</div>
        ${swatches ? `<div class="swatches">${swatches}</div>` : ""}
      </button>`;
  }).join("");

  grid.querySelectorAll(".tile").forEach((tile) => {
    tile.onclick = () => openSheet(Number(tile.dataset.id));
  });
}

export function schedulePoll() {
  clearTimeout(state.pollTimer);
  const busy = state.pending > 0 || state.queue.some((entry) => entry.state === "extracting");
  if (!busy) return;
  state.pollTimer = setTimeout(() => {
    if (state.tab === "wardrobe") loadGarments();
    if (state.tab === "scan") refreshQueue();
  }, 1500);
}

/* ------------------------------------------------------------------ Review */

export async function startReview() {
  const result = await api("/api/garments?unconfirmed=true");
  // Oldest first: the order in which the items were scanned.
  const ids = result.items.map((item) => item.id).reverse();
  if (!ids.length) return;
  state.review = { ids, index: 0 };
  openSheet(ids[0]);
}

export function nextInReview() {
  const review = state.review;
  review.index += 1;
  if (review.index >= review.ids.length) {
    state.review = null;
    closeSheet();
    toast(t("review.done"));
    loadGarments();
    return;
  }
  openSheet(review.ids[review.index]);
}
