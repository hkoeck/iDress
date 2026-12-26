/* The wardrobe grid, its filters and the review queue. */

import { t } from "/static/i18n.js";
import {
  openBasics
} from "/static/js/basics.js";
import {
  openCheck
} from "/static/js/check.js";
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
  loadGaps();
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
    <span>${escapeHtml(t(state.unreviewed === 1 ? "review.banner_one" : "review.banner",
      { count: state.unreviewed }))}</span>
    <button class="btn btn-filled btn-compact" id="btn-review">${t("review.start")}</button>`;
  $("#btn-review").onclick = startReview;
}

/* What the wardrobe lacks for the season: only on the unfiltered wardrobe. */
async function loadGaps() {
  const plain = () => state.filter === "all" && !state.query && !state.color && !state.pending;
  if (!plain()) { $("#gaps").hidden = true; return; }
  const person = state.person?.id;
  try {
    const result = await api("/api/gaps");
    // The profile or the filter may have changed while the answer was on its way.
    if (plain() && person === state.person?.id) renderGaps(result);
  } catch { $("#gaps").hidden = true; }  // a hint is never worth an error message
}

const dayText = (gap) => t(`gap.day.${gap.day}`);

function gapTitle(gap) {
  return t(`gap.${gap.kind}.${gap.role}`, gap.day ? { day: dayText(gap) } : {});
}

function gapReason(gap) {
  return t(gap.level ? "gap.missing.why_level" : `gap.${gap.kind}.why`, {
    day: gap.day ? dayText(gap) : "", count: gap.count,
    level: gap.level ? t(`formality.${gap.level}`) : "",
    piece: gap.piece ? garmentName(gap.piece) : "",
  });
}

function renderGaps({ season, gaps, hidden }) {
  const host = $("#gaps");
  host.hidden = !gaps.length && !hidden.length;
  if (host.hidden) return;
  const row = (gap, isHidden) => `
    <li class="gap ${isHidden ? "is-hidden" : ""}">
      <p class="gap-title">${escapeHtml(gapTitle(gap))}</p>
      <p class="muted">${escapeHtml(gapReason(gap))}</p>
      ${gap.kind === "legwear" && !isHidden
        ? `<button type="button" class="link" data-have>${t("gap.have")}</button>` : ""}
      <button type="button" class="link" data-gap="${escapeHtml(gap.key)}" data-hide="${!isHidden}">${
        t(isHidden ? "gap.show" : "gap.hide")}</button>
    </li>`;
  host.innerHTML = `
    <summary><span>${t("gap.title")}<span class="muted">${escapeHtml(gaps.length
      ? t("gap.summary", { season: t(`gap.season.${season}`), count: gaps.length })
      : t("gap.all_hidden"))}</span></span></summary>
    <ul>${gaps.map((gap) => row(gap, false)).join("")}</ul>
    ${gaps.length ? `<p class="footnote">${escapeHtml(t("gap.note"))}</p>
      <a class="btn btn-quiet btn-compact" href="#scan">${t("gap.scan")}</a>` : ""}
    ${hidden.length ? `<p class="group-title">${t("gap.hidden")}</p>
      <ul>${hidden.map((gap) => row(gap, true)).join("")}</ul>` : ""}`;
  host.querySelectorAll("[data-have]").forEach((button) => { button.onclick = () => openBasics("tights"); });
  host.querySelectorAll("[data-gap]").forEach((button) => {
    button.onclick = async () => {
      try {
        renderGaps(await api("/api/gaps/hidden", {
          method: "PUT",
          body: JSON.stringify({ key: button.dataset.gap, hidden: button.dataset.hide === "true" }),
        }));
      } catch (error) { toast(error.message); }
    };
  });
}

export function renderGrid() {
  const grid = $("#grid");
  const empty = state.garments.length === 0 && state.filter === "all" && !state.query && !state.color;
  $("#wardrobe-empty").hidden = !empty;
  // The second look is for the whole wardrobe, so it is offered only there.
  $("#btn-check").hidden = empty || state.filter !== "all" || Boolean(state.query || state.color);
  $("#btn-check").onclick = openCheck;
  // Where the pieces that nobody photographs would be.
  $("#btn-basics").hidden = empty || Boolean(state.query || state.color)
    || !["all", "legwear", "accessory"].includes(state.filter);
  $("#btn-basics").onclick = () => openBasics(state.filter === "legwear" ? "tights" : null);
  if (empty) {
    const host = $("#demo-offer");
    host.innerHTML = demoButton();
    wireDemoButton(host);
  }
  if (!state.garments.length && !empty) {
    grid.innerHTML = `<p class="muted grid-empty">${t("wardrobe.nothing")}</p>`;
    return;
  }
  grid.innerHTML = state.garments.map((garment) => {
    const pending = garment.extract_state === "pending";
    const failed = garment.extract_state === "error";
    const swatches = (garment.colors || []).map((color) =>
      `<span class="swatch" style="background:${escapeHtml(color.hex)}"></span>`).join("");
    const name = pending ? t("tile.pending") : failed ? t("tile.failed") : garmentName(garment);
    const meta = pending || failed
      ? "&nbsp;"
      : `${t(`category.${garment.category}`)} · ${garment.category === "legwear"
        ? t(`thickness.${Math.min(Math.max(garment.warmth, 2), 4)}`) : t(`warmth.${garment.warmth}`)}`;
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
    toast(t(review.skipped ? "review.done_skipped" : "review.done"));
    loadGarments();
    return;
  }
  openSheet(review.ids[review.index]);
}
