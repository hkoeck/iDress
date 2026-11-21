/* iDress — PWA frontend.
   Vanilla JS: the app has three screens, a framework would only add weight.
   State lives in `state`; every render is a full render. */

import {
  AVAILABLE_LANGS, applyStaticStrings, lang, setLang, t, tOr, weatherLabel,
} from "/static/i18n.js";

const FILTERS = ["all", "unreviewed", "top", "bottom", "onepiece", "outer", "shoes", "accessory", "laundry"];
const CATEGORIES = ["top", "bottom", "onepiece", "outer", "shoes", "legwear", "accessory"];
const PATTERNS = ["solid", "striped", "checked", "printed"];

const state = {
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

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

/* Display name of a garment: `subcategory` is a key when the fake extractor
   ran and free text when Gemini ran; `tOr()` covers both cases. */
const subLabel = (value) => tOr("sub", value);
const colorLabel = (name) => tOr("color", name);

function garmentName(garment) {
  return subLabel(garment.subcategory)
    || t(`category.${garment.category}`)
    || t("detail.unknown");
}

async function api(path, options = {}) {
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

let toastTimer;
function toast(message) {
  const el = $("#toast");
  el.textContent = message;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, 2200);
}

const escapeHtml = (value) => String(value ?? "").replace(/[&<>"']/g, (char) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[char]);

/* ------------------------------------------------------- Segmented Control */

function renderSegmented(el, items, activeValue, onPick) {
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

/* ------------------------------------------------------------- Navigation */

const TABS = ["today", "wardrobe", "scan"];

function tabFromHash() {
  const candidate = location.hash.replace("#", "");
  return TABS.includes(candidate) ? candidate : "today";
}

function setTab(tab, { pushHash = true } = {}) {
  state.tab = tab;
  if (pushHash && tabFromHash() !== tab) location.hash = tab;
  $$(".tab-item, .side-item").forEach((el) =>
    el.classList.toggle("is-active", el.dataset.tab === tab));
  $$(".tab-panel").forEach((el) =>
    el.classList.toggle("is-active", el.id === `tab-${tab}`));
  $("#nav-title").textContent = t(`tab.${tab}`);
  $("#large-title").textContent = t(`tab.${tab}`);
  // Today has its own header with the greeting.
  $(".title-row").hidden = tab === "today";
  $("#scroll").scrollTop = 0;
  updateNavbar();
  if (tab === "wardrobe") loadGarments();
  if (tab === "today") loadToday();
}

function updateNavbar() {
  $(".navbar").classList.toggle("is-visible", $("#scroll").scrollTop > 36);
}

/* ------------------------------------------------------------------ Today */

async function loadToday() {
  renderGreeting();
  try {
    state.context = await api("/api/context");
    renderWeather();
    renderDresscode();
    loadSuggestions();
  } catch (error) {
    $("#weather-line").innerHTML =
      `<span class="muted">${escapeHtml(t("today.context_error", { error: error.message }))}</span>`;
  }
}

function renderGreeting() {
  const now = new Date();
  const hour = now.getHours();
  const part = hour < 11 ? "morning" : hour < 17 ? "day" : "evening";
  $("#greeting").textContent = t(`greeting.${part}`, { name: state.person?.name || "" });
  $("#today-date").textContent = now.toLocaleDateString(lang, {
    weekday: "long", day: "numeric", month: "long",
  });
}

function renderWeather() {
  const w = state.context.weather_json;
  const rain = w.precip_probability >= 40 || w.precipitation >= 1;
  $("#weather-line").innerHTML = `
    <svg class="weather-icon"><use href="#i-${w.icon}"/></svg>
    <span class="weather-temps">${Math.round(w.temp_min)}–${Math.round(w.temp_max)}°</span>
    <span class="weather-chip">${escapeHtml(weatherLabel(w.weather_code))}</span>
    <span class="weather-chip ${rain ? "is-wet" : ""}">${t("today.rain", { rain: w.precip_probability })}</span>
    <span class="weather-chip">${t("today.wind", { wind: Math.round(w.wind_max) })}</span>
    ${w.source === "mock" ? `<span class="weather-chip">${t("today.offline")}</span>` : ""}`;
}

function renderDresscode() {
  const ctx = state.context;
  const host = $("#dresscode");
  host.innerHTML = ctx.formality_levels.map((level) => `
    <button class="pill ${level === ctx.chosen_formality ? "is-active" : ""}
                   ${level === ctx.derived_formality ? "is-suggested" : ""}"
            data-level="${level}" role="tab">${t(`formality.short.${level}`)}</button>`).join("");
  host.querySelectorAll(".pill").forEach((pill) => {
    pill.onclick = () => chooseFormality(Number(pill.dataset.level));
  });

  const reason = t(ctx.derived_reason, ctx.derived_reason_args || {});
  const el = $("#dresscode-reason");
  if (ctx.overridden_at) {
    // The reason can carry text from outside (a calendar name later): escape it.
    el.innerHTML = t("dresscode.overridden", {
      level: escapeHtml(t(`formality.${ctx.derived_formality}`)), reason: escapeHtml(reason),
    }) + ` <button class="link" id="reset-dresscode">${t("dresscode.reset")}</button>`;
    $("#reset-dresscode").onclick = () => chooseFormality(ctx.derived_formality);
  } else {
    el.textContent = t("dresscode.suggested", { reason });
  }
}

// Level changes are sent one after another: parallel requests could reach the
// server, or come back, in a different order than they were tapped.
let contextQueue = Promise.resolve();
let contextVersion = 0;

function chooseFormality(level) {
  const version = ++contextVersion;
  const ctx = state.context;
  // Show the choice at once; the server answer only fills in the details.
  state.context = {
    ...ctx,
    chosen_formality: level,
    overridden_at: level === ctx.derived_formality ? null : "pending",
  };
  renderDresscode();
  loadSuggestions();
  contextQueue = contextQueue
    .then(() => api("/api/context", {
      method: "PATCH",
      body: JSON.stringify({ date: ctx.date, chosen_formality: level }),
    }))
    .then((saved) => {
      if (version === contextVersion) { state.context = saved; renderDresscode(); }
    })
    .catch((error) => toast(error.message));
}

let suggestionRequest = 0;

// Main pieces get more room in the collage than shoes and accessories.
const BIG_ROLES = ["top", "onepiece"];
const TALL_ROLES = ["bottom", "outer"];

function lookItem(item, index) {
  const size = BIG_ROLES.includes(item.role) ? "is-big" : TALL_ROLES.includes(item.role) ? "is-tall" : "";
  return `
    <button class="look-item outfit-item ${size}" data-outfit="${index}" data-id="${item.id}">
      <span class="look-photo" style="background-image:url('${photoUrl(item)}')"></span>
      <span class="look-label">${escapeHtml(garmentName(item))}</span>
    </button>`;
}

function renderLook(outfit, index, result) {
  const headline = outfit.headline
    || t("outfit.headline", { level: t(`formality.${result.chosen_formality}`) });
  const order = ["onepiece", "top", "bottom", "outer", "shoes", "legwear", "accessory"];
  const items = [...outfit.items].sort((a, b) => order.indexOf(a.role) - order.indexOf(b.role));
  return `
    <article class="look outfit ${outfit.decision === "worn" ? "is-worn" : ""}">
      <div class="look-collage">
        ${items.map((item) => lookItem(item, index)).join("")}
        ${outfit.decision === "worn" ? "" : `
          <button class="look-add outfit-add" data-outfit="${index}" aria-label="${t("outfit.add_piece")}">
            <span>+</span></button>`}
      </div>
      <div class="look-text">
        ${outfit.decision === "worn" ? `<span class="badge">${t("outfit.worn_badge")}</span>` : ""}
        <h3 class="look-title">${escapeHtml(headline)}</h3>
        <p class="look-why">${escapeHtml(outfit.rationale || t(outfit.rationale_key))}</p>
      </div>
      <div class="outfit-actions" data-index="${index}">${renderDecision(outfit)}</div>
    </article>`;
}

function renderLookDots(count) {
  const dots = $("#look-dots");
  dots.innerHTML = count > 1
    ? Array.from({ length: count }, (_, i) => `<span class="${i === 0 ? "is-active" : ""}"></span>`).join("")
    : "";
  const host = $("#outfits");
  host.onscroll = () => {
    const index = Math.round(host.scrollLeft / (host.firstElementChild?.offsetWidth || 1));
    dots.querySelectorAll("span").forEach((dot, i) => dot.classList.toggle("is-active", i === index));
  };
}

async function loadSuggestions({ refresh = false } = {}) {
  const host = $("#outfits");
  // Tapping through the levels quickly: only the latest answer is shown.
  const request = ++suggestionRequest;
  host.innerHTML = `
    <article class="look is-loading">
      <div class="look-collage">${'<span class="look-item"><span class="look-photo"></span></span>'.repeat(4)}</div>
      <div class="look-text"><div class="skeleton-line" style="width:55%"></div>
        <div class="skeleton-line" style="width:85%"></div></div>
    </article>`;
  $("#look-dots").innerHTML = "";
  $("#looks-foot").innerHTML = "";
  let result;
  try {
    result = await api("/api/suggestions", {
      method: "POST",
      body: JSON.stringify({
        lang, refresh, date: state.context?.date,
        chosen_formality: state.context?.chosen_formality,
      }),
    });
  } catch (error) {
    if (request === suggestionRequest) {
      host.innerHTML = `<div class="notice">${escapeHtml(error.message)}</div>`;
    }
    return;
  }
  if (request !== suggestionRequest) return;

  if (!result.outfits.length) {
    host.innerHTML = `<div class="notice">${
      escapeHtml(result.wardrobe_size === 0
        ? t("outfit.empty_wardrobe")
        : t("outfit.no_match", { count: result.candidate_count }))
    }</div>`;
    return;
  }

  host.innerHTML = result.outfits.map((outfit, index) => renderLook(outfit, index, result)).join("");
  host.scrollLeft = 0;
  renderLookDots(result.outfits.length);
  $("#looks-foot").innerHTML = `
    <p class="muted">${escapeHtml(t("outfit.candidates", {
      count: result.candidate_count, total: result.wardrobe_size,
    }))} ${escapeHtml(t(`outfit.source.${result.source}`))}</p>
    <button class="btn btn-quiet btn-compact" id="btn-refresh">
      <svg class="icon"><use href="#i-redo"/></svg> ${t("outfit.refresh")}
    </button>`;
  host.querySelectorAll(".outfit-item[data-id]").forEach((el) => {
    el.onclick = () => openItemMenu(result, Number(el.dataset.outfit), Number(el.dataset.id));
  });
  host.querySelectorAll(".outfit-add").forEach((el) => {
    el.onclick = () => openAddMenu(result, Number(el.dataset.outfit));
  });
  $("#btn-refresh").onclick = () => loadSuggestions({ refresh: true });
  host.querySelectorAll(".outfit-actions").forEach((el) => {
    wireDecision(el, result.outfits[Number(el.dataset.index)], result);
  });
}

const DECISIONS = ["worn", "accepted", "rejected"];

function renderDecision(outfit) {
  return DECISIONS.map((decision) => `
    <button class="action action-${decision} ${outfit.decision === decision ? "is-active" : ""}"
            data-decision="${decision}">${t(`decision.${decision}`)}</button>`).join("")
    + (outfit.decision === "rejected"
      ? `<input class="decision-comment" placeholder="${t("decision.why")}"
                value="${escapeHtml(outfit.comment || "")}">`
      : "");
}

function wireDecision(el, outfit, result) {
  const send = async (decision, comment) => {
    await api("/api/suggestions/feedback", {
      method: "POST",
      body: JSON.stringify({
        date: result.date,
        garment_ids: outfit.items.map((item) => item.id),
        decision,
        comment: comment || null,
        rationale: outfit.rationale || null,
        source: result.source,
      }),
    });
  };
  el.querySelectorAll("[data-decision]").forEach((button) => {
    button.onclick = async () => {
      const decision = button.dataset.decision;
      try {
        await send(decision);
      } catch (error) { toast(error.message); return; }
      outfit.decision = decision;
      el.innerHTML = renderDecision(outfit);
      wireDecision(el, outfit, result);
      if (decision === "worn") toast(t("toast.worn"));
      if (decision === "rejected") el.querySelector(".decision-comment").focus();
    };
  });
  const comment = el.querySelector(".decision-comment");
  if (comment) {
    comment.onchange = async () => {
      outfit.comment = comment.value.trim();
      try { await send("rejected", outfit.comment); toast(t("toast.noted")); }
      catch (error) { toast(error.message); }
    };
  }
}

/* ---------------------------------------------------------- Outfit editing */

function openModal(html) {
  const host = $("#modal");
  host.innerHTML = `<div class="picker">${html}
    <button class="btn btn-plain" id="modal-close">${t("scan.cancel")}</button></div>`;
  host.hidden = false;
  $("#modal-close").onclick = closeModal;
  host.onclick = (event) => { if (event.target === host) closeModal(); };
  return host;
}

function closeModal() { $("#modal").hidden = true; }

const OPTIONAL_ROLES = ["accessory", "legwear"];

async function saveOutfit(result, outfit, garmentIds) {
  try {
    await api("/api/suggestions/outfit", {
      method: "PUT",
      body: JSON.stringify({
        date: result.date, lang, chosen_formality: result.chosen_formality,
        old_ids: outfit.items.map((item) => item.id), garment_ids: garmentIds,
      }),
    });
  } catch (error) { toast(error.message); return; }
  closeModal();
  loadSuggestions();
}

function alternativesGrid(items, currentIds) {
  if (!items.length) return `<p class="queue-state">${t("outfit.no_alternatives")}</p>`;
  return `<div class="alt-grid">${items.map((item) => `
    <button class="alt-item ${currentIds.includes(item.id) ? "is-current" : ""}" data-pick="${item.id}">
      <span class="outfit-item-photo" style="background-image:url('${photoUrl(item)}')"></span>
      <span class="outfit-item-role">${escapeHtml(garmentName(item))}</span>
    </button>`).join("")}</div>`;
}

async function fetchAlternatives(result, role) {
  const params = new URLSearchParams({ role, date: result.date,
    chosen_formality: result.chosen_formality });
  return (await api(`/api/suggestions/alternatives?${params}`)).items;
}

async function openItemMenu(result, index, garmentId) {
  const outfit = result.outfits[index];
  const item = outfit.items.find((i) => i.id === garmentId);
  const editable = outfit.decision !== "worn";
  const host = openModal(`
    <h2 class="picker-title">${escapeHtml(garmentName(item))}</h2>
    <div class="menu-actions">
      <button class="btn btn-tinted" data-act="details">${t("outfit.details")}</button>
      ${editable ? `<button class="btn btn-tinted" data-act="swap">${t("outfit.swap")}</button>` : ""}
      ${editable && OPTIONAL_ROLES.includes(item.role)
        ? `<button class="btn btn-tinted btn-destructive" data-act="remove">${t("outfit.remove")}</button>` : ""}
    </div>
    <div id="alt-host"></div>`);
  host.querySelector('[data-act="details"]').onclick = () => { closeModal(); openSheet(garmentId); };
  host.querySelector('[data-act="remove"]')?.addEventListener("click", () =>
    saveOutfit(result, outfit, outfit.items.filter((i) => i.id !== garmentId).map((i) => i.id)));
  host.querySelector('[data-act="swap"]')?.addEventListener("click", async () => {
    const items = (await fetchAlternatives(result, item.role)).filter((i) => i.id !== garmentId);
    const altHost = $("#alt-host");
    altHost.innerHTML = alternativesGrid(items, []);
    altHost.querySelectorAll("[data-pick]").forEach((button) => {
      button.onclick = () => saveOutfit(result, outfit, outfit.items.map((i) =>
        (i.id === garmentId ? Number(button.dataset.pick) : i.id)));
    });
  });
}

async function openAddMenu(result, index) {
  const outfit = result.outfits[index];
  const host = openModal(`
    <h2 class="picker-title">${t("outfit.add_piece")}</h2>
    <div class="chips chips-wrap" id="add-roles">
      ${OPTIONAL_ROLES.map((role) => `<button class="chip" data-role="${role}">${t(`category.${role}`)}</button>`).join("")}
    </div>
    <div id="alt-host"></div>`);
  host.querySelectorAll("[data-role]").forEach((chip) => {
    chip.onclick = async () => {
      host.querySelectorAll("[data-role]").forEach((c) => c.classList.toggle("is-active", c === chip));
      const current = outfit.items.map((i) => i.id);
      const items = (await fetchAlternatives(result, chip.dataset.role))
        .filter((i) => !current.includes(i.id));
      const altHost = $("#alt-host");
      altHost.innerHTML = alternativesGrid(items, []);
      altHost.querySelectorAll("[data-pick]").forEach((button) => {
        button.onclick = () => saveOutfit(result, outfit, [...current, Number(button.dataset.pick)]);
      });
    };
  });
}

/* --------------------------------------------------------------- Wardrobe */

async function loadGarments() {
  const params = new URLSearchParams();
  if (state.filter === "unreviewed") params.set("unconfirmed", "true");
  else if (state.filter === "laundry") params.set("status", "laundry");
  else if (state.filter !== "all") params.set("category", state.filter);
  if (state.query) params.set("q", state.query);

  const result = await api(`/api/garments?${params}`);
  state.garments = result.items;
  state.pending = result.pending;
  state.unreviewed = result.unreviewed;
  renderFilters();
  renderReviewBanner();
  renderGrid();
  renderBadges();
  schedulePoll();
}

function renderBadges() {
  [$("#tab-badge"), $("#side-badge")].forEach((badge) => {
    badge.hidden = state.unreviewed === 0;
    badge.textContent = state.unreviewed;
  });
}

function renderFilters() {
  $("#filters").innerHTML = FILTERS.map((key) => {
    const count = key === "unreviewed" && state.unreviewed ? ` (${state.unreviewed})` : "";
    return `<button class="chip ${state.filter === key ? "is-active" : ""}"
            data-filter="${key}">${t(`filter.${key}`)}${count}</button>`;
  }).join("");
  $("#filters").querySelectorAll(".chip").forEach((chip) => {
    chip.onclick = () => { state.filter = chip.dataset.filter; loadGarments(); };
  });
}

function renderReviewBanner() {
  const banner = $("#review-banner");
  banner.hidden = state.unreviewed === 0;
  banner.innerHTML = `
    <span>${escapeHtml(t("review.banner", { count: state.unreviewed }))}</span>
    <button class="btn btn-filled btn-compact" id="btn-review">${t("review.start")}</button>`;
  $("#btn-review").onclick = startReview;
}

function renderGrid() {
  const grid = $("#grid");
  $("#wardrobe-empty").hidden = state.garments.length > 0;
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
              style="background-image:url('${photoUrl(garment)}')"></span>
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

function schedulePoll() {
  clearTimeout(state.pollTimer);
  const busy = state.pending > 0 || state.queue.some((entry) => entry.state === "extracting");
  if (!busy) return;
  state.pollTimer = setTimeout(() => {
    if (state.tab === "wardrobe") loadGarments();
    if (state.tab === "scan") refreshQueue();
  }, 1500);
}

/* ------------------------------------------------------------------ Review */

async function startReview() {
  const result = await api("/api/garments?unconfirmed=true");
  // Oldest first: the order in which the items were scanned.
  const ids = result.items.map((item) => item.id).reverse();
  if (!ids.length) return;
  state.review = { ids, index: 0 };
  openSheet(ids[0]);
}

function nextInReview() {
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

/* ------------------------------------------------------------------- Sheet */

const STATUSES = ["active", "laundry", "retired"];
const SEASONS = ["spring", "summer", "autumn", "winter"];

// Photo URLs carry the file name as a version: a rotated or replaced photo gets
// a new name, so the long browser cache never shows the old one.
const photoUrl = (g, size = "thumb") =>
  `/api/garments/${g.id}/photo?size=${size}&v=${encodeURIComponent(g.thumb_path || "none")}`;

const fullHex = (hex) => (/^#[0-9a-f]{3}$/i.test(hex)
  ? `#${hex.slice(1).split("").map((c) => c + c).join("")}` : hex || "#888888");

let sheetGarment = null;

async function openSheet(id, { keepScroll = false } = {}) {
  const scroll = keepScroll ? $("#sheet-body").scrollTop : 0;
  const garment = await api(`/api/garments/${id}`);
  sheetGarment = garment;
  $("#sheet-title").textContent = garmentName(garment) || t("sheet.details");
  $("#sheet-body").innerHTML = renderDetail(garment);
  wireDetail(garment);
  loadHistory(garment);
  $("#sheet-body").scrollTop = scroll;
  $("#sheet-delete").onclick = async () => {
    if (!confirm(t("detail.delete_confirm"))) return;
    await api(`/api/garments/${id}`, { method: "DELETE" });
    toast(t("toast.deleted"));
    if (state.review) { nextInReview(); return; }
    closeSheet();
    loadGarments();
  };
  $("#sheet-backdrop").hidden = false;
}

function closeSheet() {
  $("#sheet-backdrop").hidden = true;
  sheetGarment = null;
  if (state.review) {
    state.review = null;
    loadGarments();
  }
}

function renderDetail(g) {
  const pending = g.extract_state !== "done";
  const levelPicker = (field, value) => `
    <div class="level-picker" data-field="${field}">
      ${[1, 2, 3, 4, 5].map((n) =>
        `<button class="level-dot ${n === value ? "is-active" : ""}" data-v="${n}">${n}</button>`
      ).join("")}
    </div>`;
  const choice = (field, values, current, label) => `
    <div class="chips chips-wrap" data-choice="${field}">
      ${values.map((value) => `<button class="chip ${String(value) === String(current) ? "is-active" : ""}"
        data-v="${value}">${escapeHtml(label(value))}</button>`).join("")}
    </div>`;
  const review = state.review;
  const seasons = g.season_tags || [];

  return `
    <div class="photo-wrap" id="photo-wrap">
      <img class="detail-photo" id="detail-photo" src="${photoUrl(g, "full")}" alt="">
      <div class="crop-box" id="crop-box" hidden></div>
    </div>
    <div class="photo-tools" id="photo-tools">
      <button class="btn btn-tinted btn-compact fav-toggle ${g.favorite ? "is-on" : ""}" data-tool="favorite">
        ${g.favorite ? "★" : "☆"} ${t("detail.favorite")}</button>
      ${g.photo_path ? `
        <button class="btn btn-tinted btn-compact" data-tool="rotate">↻ ${t("photo.rotate")}</button>
        <button class="btn btn-tinted btn-compact" data-tool="crop">✂ ${t("photo.crop")}</button>` : ""}
      <label class="btn btn-tinted btn-compact">
        <input type="file" accept="image/*" id="photo-replace" hidden>
        ${t(g.photo_path ? "photo.replace" : "photo.add")}
      </label>
    </div>
    <div class="photo-tools" id="crop-tools" hidden>
      <span class="queue-state">${t("photo.crop_hint")}</span>
      <button class="btn btn-plain btn-compact" data-tool="crop-cancel">${t("scan.cancel")}</button>
      <button class="btn btn-filled btn-compact" data-tool="crop-apply">${t("photo.crop_apply")}</button>
    </div>

    ${pending ? `<div class="card"><div class="weather-meta">${
      g.extract_state === "error" ? t("detail.failed") : t("detail.pending")
    }</div></div>` : ""}

    <h2 class="group-title">${t("detail.kind")}</h2>
    <div class="list-group">
      <div class="list-row list-row-stack"><span class="list-label">${t("detail.category")}</span>
        ${choice("category", CATEGORIES, g.category, (v) => t(`category.${v}`))}</div>
      <div class="list-row"><span class="list-label">${t("detail.name")}</span>
        <input class="list-input" data-field="subcategory"
               value="${escapeHtml(subLabel(g.subcategory))}"></div>
      <div class="list-row list-row-stack"><span class="list-label">${t("detail.pattern")}</span>
        ${choice("pattern", PATTERNS, g.pattern, (v) => t(`pattern.${v}`))}</div>
      <div class="list-row list-row-stack"><span class="list-label">${t("detail.colors")}</span>
        <div class="color-list" id="color-list">
          ${(g.colors || []).map((c, i) => `
            <div class="color-row" data-index="${i}">
              <input type="color" value="${escapeHtml(fullHex(c.hex))}">
              <input class="list-input color-name" value="${escapeHtml(colorLabel(c.name))}">
              <button class="chip-x" data-remove-color="${i}" aria-label="×">×</button>
            </div>`).join("")}
          ${(g.colors || []).length < 3
            ? `<button class="btn btn-plain btn-compact" id="color-add">+ ${t("detail.add_color")}</button>` : ""}
        </div></div>
      <div class="list-row list-row-stack"><span class="list-label">${t("detail.material")}</span>
        <div class="chips chips-wrap" id="material-list">
          ${(g.materials || []).map((m, i) => `
            <span class="chip chip-removable">${escapeHtml(m)}
              <button class="chip-x" data-remove-material="${i}">×</button></span>`).join("")}
          <input class="chip-input" id="material-add" placeholder="+ ${t("detail.add_material")}">
        </div></div>
    </div>

    <h2 class="group-title">${t("detail.classification")}</h2>
    <div class="list-group">
      <div class="list-row">
        <span class="list-label">${t("detail.warmth")}<br>
          <span class="queue-state">${t("detail.warmth_hint")}</span></span>
        ${levelPicker("warmth", g.warmth)}
      </div>
      <div class="list-row">
        <span class="list-label">${t("detail.formality")}<br>
          <span class="queue-state">${t("detail.formality_hint")}</span></span>
        ${levelPicker("formality", g.formality)}
      </div>
      <div class="list-row"><span class="list-label">${t("detail.water_resistant")}</span>
        <button class="switch ${g.water_resistant ? "is-on" : ""}"
                data-field="water_resistant"></button></div>
      <div class="list-row"><span class="list-label">${t("detail.layerable")}</span>
        <button class="switch ${g.layerable ? "is-on" : ""}" data-field="layerable"></button></div>
      <div class="list-row list-row-stack"><span class="list-label">${t("detail.seasons")}
          <span class="queue-state">${seasons.length ? "" : t("detail.seasons_all")}</span></span>
        <div class="chips chips-wrap" id="season-list">
          ${SEASONS.map((v) => `<button class="chip ${seasons.includes(v) ? "is-active" : ""}"
            data-season="${v}">${t(`season.${v}`)}</button>`).join("")}
        </div></div>
    </div>

    <h2 class="group-title">${t("detail.state")}</h2>
    <div class="list-group">
      <div class="list-row list-row-stack"><span class="list-label">${t("detail.status")}</span>
        ${choice("status", STATUSES, g.status, (v) => t(`status.${v}`))}</div>
      ${state.persons.length > 1 ? `
        <div class="list-row list-row-stack"><span class="list-label">${t("detail.owner")}</span>
          ${choice("owner_id", state.persons.map((p) => p.id), g.owner_id,
            (id) => state.persons.find((p) => p.id === id)?.name || "?")}</div>` : ""}
      <div class="list-row"><span class="list-label">${t("detail.note")}</span>
        <input class="list-input" data-field="user_notes"
               value="${escapeHtml(g.user_notes || "")}"
               placeholder="${t("detail.note_placeholder")}"></div>
    </div>

    <h2 class="group-title">${t("detail.worn")} · ${t("detail.worn_times", { count: g.wear_count })}</h2>
    <div class="list-group" id="history"><div class="list-row"><span class="queue-state">…</span></div></div>

    ${g.confirmed_at || review ? "" : `
      <h2 class="group-title">${t("detail.review")}</h2>
      <button class="btn btn-filled" id="btn-confirm">
        <svg class="icon"><use href="#i-check"/></svg> ${t("detail.confirm")}
      </button>
      <p class="footnote">${t("detail.confirm_hint")}</p>`}

    <h2 class="group-title">${t("detail.technical")}</h2>
    ${g.photo_path ? `
      <button class="btn btn-tinted" id="btn-reprocess" style="width:100%">
        <svg class="icon"><use href="#i-redo"/></svg> ${t("detail.reprocess")}
      </button>` : ""}
    <p class="footnote">${escapeHtml(t("detail.provider", {
      provider: g.gemini_raw?._provider || t("detail.manual"), date: g.created_at,
    }))}</p>
  `;
}

async function loadHistory(garment) {
  const host = $("#history");
  if (!host) return;
  const { worn } = await api(`/api/garments/${garment.id}/history`).catch(() => ({ worn: [] }));
  if (sheetGarment?.id !== garment.id) return;
  host.innerHTML = worn.length
    ? worn.map((entry, i) => `
        <div class="list-row">
          <span class="list-label">${escapeHtml(new Date(`${entry.date}T12:00`).toLocaleDateString(lang, {
            weekday: "short", day: "numeric", month: "short", year: "numeric" }))}</span>
          <button class="btn btn-plain btn-compact" data-undo="${i}">${t("detail.undo_worn")}</button>
        </div>`).join("")
    : `<div class="list-row"><span class="queue-state">${t("detail.never_worn")}</span></div>`;
  host.querySelectorAll("[data-undo]").forEach((button) => {
    button.onclick = async () => {
      const entry = worn[Number(button.dataset.undo)];
      await api("/api/suggestions/feedback", {
        method: "DELETE",
        body: JSON.stringify({ date: entry.date, garment_ids: entry.garment_ids }),
        person: entry.person_id,
      });
      toast(t("toast.undone"));
      openSheet(garment.id, { keepScroll: true });
      if (state.tab === "today") loadSuggestions();
    };
  });
}

function contentRect(img) {
  // The photo uses object-fit: contain; this is the box the pixels fill.
  const box = img.getBoundingClientRect();
  const scale = Math.min(box.width / img.naturalWidth, box.height / img.naturalHeight);
  const width = img.naturalWidth * scale;
  const height = img.naturalHeight * scale;
  return { left: box.left + (box.width - width) / 2, top: box.top + (box.height - height) / 2,
           width, height };
}

function startCrop(garment) {
  const img = $("#detail-photo");
  const box = $("#crop-box");
  const wrap = $("#photo-wrap");
  let rect = null;
  let start = null;
  $("#photo-tools").hidden = true;
  $("#crop-tools").hidden = false;
  wrap.classList.add("is-cropping");

  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  const draw = () => {
    const content = contentRect(img);
    const wrapBox = wrap.getBoundingClientRect();
    box.hidden = !rect;
    if (!rect) return;
    Object.assign(box.style, {
      left: `${content.left - wrapBox.left + rect.x * content.width}px`,
      top: `${content.top - wrapBox.top + rect.y * content.height}px`,
      width: `${rect.w * content.width}px`, height: `${rect.h * content.height}px`,
    });
  };
  const point = (event) => {
    const content = contentRect(img);
    return { x: clamp((event.clientX - content.left) / content.width, 0, 1),
             y: clamp((event.clientY - content.top) / content.height, 0, 1) };
  };
  wrap.onpointerdown = (event) => {
    event.preventDefault();
    wrap.setPointerCapture(event.pointerId);
    start = point(event);
    rect = null;
  };
  wrap.onpointermove = (event) => {
    if (!start) return;
    const p = point(event);
    rect = { x: Math.min(start.x, p.x), y: Math.min(start.y, p.y),
             w: Math.abs(p.x - start.x), h: Math.abs(p.y - start.y) };
    draw();
  };
  wrap.onpointerup = () => { start = null; };

  const stop = () => {
    wrap.onpointerdown = wrap.onpointermove = wrap.onpointerup = null;
    wrap.classList.remove("is-cropping");
    box.hidden = true;
    $("#photo-tools").hidden = false;
    $("#crop-tools").hidden = true;
  };
  $('[data-tool="crop-cancel"]').onclick = stop;
  $('[data-tool="crop-apply"]').onclick = async () => {
    if (!rect || rect.w < 0.05 || rect.h < 0.05) { toast(t("photo.crop_hint")); return; }
    try {
      await api(`/api/garments/${garment.id}/photo/edit`, {
        method: "POST", body: JSON.stringify({ crop: [rect.x, rect.y, rect.w, rect.h] }),
      });
    } catch (error) { toast(error.message); return; }
    stop();
    openSheet(garment.id, { keepScroll: true });
    loadGarments();
  };
}

function wireDetail(garment) {
  const body = $("#sheet-body");
  const patch = async (changes, { rerender = false } = {}) => {
    try {
      const saved = await api(`/api/garments/${garment.id}`, {
        method: "PATCH", body: JSON.stringify(changes),
      });
      Object.assign(garment, saved);
    } catch (error) { toast(error.message); }
    if (rerender) openSheet(garment.id, { keepScroll: true });
    loadGarments();
  };

  body.querySelectorAll(".level-picker").forEach((picker) => {
    picker.querySelectorAll(".level-dot").forEach((dot) => {
      dot.onclick = () => {
        picker.querySelectorAll(".level-dot").forEach((d) => d.classList.remove("is-active"));
        dot.classList.add("is-active");
        patch({ [picker.dataset.field]: Number(dot.dataset.v) });
      };
    });
  });

  body.querySelectorAll("[data-choice]").forEach((group) => {
    group.querySelectorAll(".chip").forEach((chip) => {
      chip.onclick = async () => {
        group.querySelectorAll(".chip").forEach((c) => c.classList.remove("is-active"));
        chip.classList.add("is-active");
        const field = group.dataset.choice;
        const value = field === "owner_id" ? Number(chip.dataset.v) : chip.dataset.v;
        await patch({ [field]: value });
        if (field === "owner_id" && value !== state.person.id) {
          const owner = state.persons.find((p) => p.id === value);
          toast(t("toast.moved", { name: owner?.name || "" }));
          if (!state.review) closeSheet();
        }
      };
    });
  });

  body.querySelectorAll(".switch").forEach((sw) => {
    sw.onclick = () => {
      const on = !sw.classList.contains("is-on");
      sw.classList.toggle("is-on", on);
      patch({ [sw.dataset.field]: on });
    };
  });

  body.querySelectorAll(".list-input[data-field]").forEach((input) => {
    input.onchange = () => patch({ [input.dataset.field]: input.value });
  });

  // Colours: any change saves the whole list.
  const colors = () => Array.from(body.querySelectorAll(".color-row")).map((row) => ({
    hex: row.querySelector('input[type="color"]').value,
    name: row.querySelector(".color-name").value.trim(),
  }));
  body.querySelectorAll(".color-row input").forEach((input) => {
    input.onchange = () => patch({ colors: colors() }, { rerender: input.type === "color" });
  });
  body.querySelectorAll("[data-remove-color]").forEach((button) => {
    button.onclick = () => {
      const list = colors();
      if (list.length <= 1) { toast(t("detail.one_color")); return; }
      list.splice(Number(button.dataset.removeColor), 1);
      patch({ colors: list }, { rerender: true });
    };
  });
  $("#color-add")?.addEventListener("click", () =>
    patch({ colors: [...colors(), { hex: "#888888", name: "" }] }, { rerender: true }));

  body.querySelectorAll("[data-remove-material]").forEach((button) => {
    button.onclick = () => {
      const list = [...(garment.materials || [])];
      list.splice(Number(button.dataset.removeMaterial), 1);
      patch({ materials: list }, { rerender: true });
    };
  });
  $("#material-add").onkeydown = (event) => {
    if (event.key !== "Enter") return;
    event.preventDefault();
    const value = event.target.value.trim();
    const known = (garment.materials || []).some((m) => m.toLowerCase() === value.toLowerCase());
    if (value && !known) patch({ materials: [...(garment.materials || []), value] }, { rerender: true });
    else event.target.value = "";
  };

  body.querySelectorAll("[data-season]").forEach((chip) => {
    chip.onclick = () => {
      chip.classList.toggle("is-active");
      const list = Array.from(body.querySelectorAll("[data-season].is-active"))
        .map((c) => c.dataset.season);
      patch({ season_tags: list });
    };
  });

  body.querySelector('[data-tool="rotate"]')?.addEventListener("click", async () => {
    await api(`/api/garments/${garment.id}/photo/edit`, {
      method: "POST", body: JSON.stringify({ rotate: 90 }),
    }).catch((error) => toast(error.message));
    openSheet(garment.id, { keepScroll: true });
    loadGarments();
  });
  body.querySelector('[data-tool="crop"]')?.addEventListener("click", () => startCrop(garment));
  body.querySelector('[data-tool="favorite"]').addEventListener("click", () =>
    patch({ favorite: !garment.favorite }, { rerender: true }));
  $("#photo-replace").onchange = async (event) => {
    const file = event.target.files[0];
    if (!file) return;
    const form = new FormData();
    form.append("photo", file, file.name || "photo.jpg");
    try {
      await api(`/api/garments/${garment.id}/photo`, { method: "PUT", body: form });
      toast(t("toast.photo_replaced"));
    } catch (error) { toast(error.message); }
    openSheet(garment.id, { keepScroll: true });
    loadGarments();
  };

  const confirmButton = $("#btn-confirm");
  if (confirmButton) {
    confirmButton.onclick = async () => {
      await patch({ confirm: true });
      closeSheet();
      toast(t("toast.confirmed"));
    };
  }

  const bar = $("#review-bar");
  bar.hidden = !state.review;
  if (state.review) {
    bar.innerHTML = `
      <span class="review-progress">${state.review.index + 1}/${state.review.ids.length}</span>
      <button class="btn btn-tinted" id="btn-skip">${t("review.skip")}</button>
      <button class="btn btn-filled" id="btn-confirm-next">${t("review.confirm_next")}</button>`;
    $("#btn-skip").onclick = nextInReview;
    $("#btn-confirm-next").onclick = async () => {
      // A name typed but not yet blurred still counts.
      const name = body.querySelector('[data-field="subcategory"]');
      const changes = { confirm: true };
      if (name && name.value !== subLabel(garment.subcategory)) changes.subcategory = name.value;
      await api(`/api/garments/${garment.id}`, { method: "PATCH", body: JSON.stringify(changes) });
      nextInReview();
    };
  }

  $("#btn-reprocess")?.addEventListener("click", async () => {
    await api(`/api/garments/${garment.id}/reprocess?lang=${lang}`, { method: "POST" });
    closeSheet();
    toast(t("toast.reprocessing"));
    loadGarments();
  });
}

/* ------------------------------------------------------------------- Scan */

async function uploadFiles(files) {
  for (const file of files) {
    const entry = {
      name: file.name || t("queue.capture"),
      state: "uploading",
      preview: URL.createObjectURL(file),
      id: null,
    };
    state.queue.unshift(entry);
    renderQueue();

    try {
      const form = new FormData();
      form.append("photo", file, file.name || "capture.jpg");
      // Pass the language: Gemini phrases the name and colour names in it.
      const result = await api(`/api/garments?lang=${lang}`, { method: "POST", body: form });
      entry.id = result.id;
      entry.state = "extracting";
    } catch (error) {
      entry.state = "error";
      entry.error = error.message;
    }
    renderQueue();
  }
  schedulePoll();
  if (state.tab !== "scan") loadGarments();
}

async function refreshQueue() {
  const open = state.queue.filter((entry) => entry.state === "extracting" && entry.id);
  await Promise.all(open.map(async (entry) => {
    try {
      const garment = await api(`/api/garments/${entry.id}`);
      if (garment.extract_state === "done") {
        entry.state = "done";
        entry.garment = garment;
      } else if (garment.extract_state === "error") {
        entry.state = "error";
        entry.error = t("tile.failed");
      }
    } catch { /* stays open */ }
  }));
  renderQueue();
  schedulePoll();
}

function renderQueue() {
  $("#queue-title").hidden = state.queue.length === 0;
  $("#queue").innerHTML = state.queue.map((entry) => {
    const label = entry.garment ? garmentName(entry.garment) : entry.name;
    const status = entry.state === "error"
      ? `<span class="queue-state queue-err">${escapeHtml(entry.error || t("queue.error"))}</span>`
      : entry.state === "done"
        ? `<span class="queue-state queue-ok">${t("queue.done")}</span>`
        : `<span class="queue-state">${t(`queue.${entry.state}`)}</span>`;
    const indicator = entry.state === "uploading" || entry.state === "extracting"
      ? `<div class="spinner"></div>`
      : entry.state === "done"
        ? `<svg class="icon queue-ok" style="width:20px;height:20px"><use href="#i-check"/></svg>`
        : `<svg class="icon queue-err" style="width:20px;height:20px"><use href="#i-close"/></svg>`;
    return `
      <div class="queue-row" ${entry.id ? `data-id="${entry.id}"` : ""}>
        <div class="queue-thumb" style="background-image:url('${entry.preview}')"></div>
        <div class="queue-text">
          <div class="queue-name">${escapeHtml(label)}</div>${status}
        </div>
        ${indicator}
      </div>`;
  }).join("");

  $("#queue").querySelectorAll(".queue-row[data-id]").forEach((row) => {
    row.onclick = () => openSheet(Number(row.dataset.id));
  });
}

let stream = null;
async function startCamera() {
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      video: { facingMode: "environment", width: { ideal: 1600 } },
    });
    $("#video").srcObject = stream;
    $("#camera").hidden = false;
    $("#dropzone").style.display = "none";
  } catch (error) {
    toast(t("scan.camera_error", { name: error.name }));
  }
}

function stopCamera() {
  stream?.getTracks().forEach((track) => track.stop());
  stream = null;
  $("#camera").hidden = true;
  $("#dropzone").style.display = "";
}

function shoot() {
  const video = $("#video");
  const canvas = document.createElement("canvas");
  canvas.width = video.videoWidth;
  canvas.height = video.videoHeight;
  canvas.getContext("2d").drawImage(video, 0, 0);
  canvas.toBlob((blob) => {
    uploadFiles([new File([blob], `capture-${Date.now()}.jpg`, { type: "image/jpeg" })]);
  }, "image/jpeg", 0.92);
}

/* --------------------------------------------------------------- Language */

function renderLangSwitch() {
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

/** After a language switch: reapply static strings and re-render everything
 *  that contains translated content. */
function relocalize() {
  applyStaticStrings();
  $("#nav-title").textContent = t(`tab.${state.tab}`);
  $("#large-title").textContent = t(`tab.${state.tab}`);
  renderLangSwitch();
  renderPush();
  renderFilters();
  renderGrid();
  renderQueue();
  renderGreeting();
  if (state.context) { renderWeather(); renderDresscode(); loadSuggestions(); }
  if (state.health) {
    $("#sidebar-foot").textContent = t("foot.status", {
      extractor: state.health.extractor, count: state.health.garments,
    });
  }
  closeSheet();
}

/* ------------------------------------------------------------------- Push */

const pushSupported = () =>
  "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
// iOS only offers Web Push to apps added to the home screen.
const isIos = () => /iphone|ipad|ipod/i.test(navigator.userAgent);
const standalone = () =>
  window.matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;

function urlBase64ToUint8Array(base64) {
  const padded = (base64 + "=".repeat((4 - (base64.length % 4)) % 4))
    .replace(/-/g, "+").replace(/_/g, "/");
  return Uint8Array.from(atob(padded), (char) => char.charCodeAt(0));
}

async function currentSubscription() {
  const registration = await navigator.serviceWorker.ready;
  return registration.pushManager.getSubscription();
}

async function renderPush() {
  const actions = $("#push-actions");
  const hint = $("#push-hint");
  if (!actions || !hint) return;
  const morning = state.person?.morning_at;
  hint.textContent = morning ? t("push.at", { time: morning }) : t("push.no_time");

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

async function enablePush() {
  try {
    // Must run directly from the tap: iOS rejects permission requests otherwise.
    const permission = await Notification.requestPermission();
    if (permission !== "granted") { renderPush(); return; }
    const { public_key: key } = await api("/api/push/key");
    const registration = await navigator.serviceWorker.ready;
    const subscription = await registration.pushManager.getSubscription()
      || await registration.pushManager.subscribe({
        userVisibleOnly: true, applicationServerKey: urlBase64ToUint8Array(key),
      });
    await api("/api/push/subscriptions", {
      method: "POST", body: JSON.stringify(subscription.toJSON()),
    });
    toast(t("push.enabled"));
  } catch (error) {
    toast(t("push.error", { error: error.message }));
  }
  renderPush();
}

async function disablePush() {
  const subscription = await currentSubscription();
  if (subscription) {
    await api("/api/push/subscriptions", {
      method: "DELETE", body: JSON.stringify({ endpoint: subscription.endpoint }),
    }).catch(() => {});
    await subscription.unsubscribe();
  }
  renderPush();
}

async function testPush() {
  try {
    const result = await api("/api/push/test", { method: "POST", body: "{}" });
    toast(t("push.test_sent", { count: result.sent }));
  } catch (error) {
    toast(t("push.error", { error: error.message }));
  }
}

/* ---------------------------------------------------------------- Profiles */

const initial = (name) => (name || "?").trim().charAt(0).toUpperCase();

function renderAvatar() {
  const person = state.person;
  $$(".avatar-button").forEach((button) => {
    button.hidden = !person;
    if (!person) return;
    button.innerHTML = `<span class="avatar" style="background:${escapeHtml(person.color)}">${
      escapeHtml(initial(person.name))}</span><span class="avatar-name">${escapeHtml(person.name)}</span>`;
  });
}

function openPersonPicker({ firstStart = false } = {}) {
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
    if (!name) return;
    try {
      const created = await api("/api/persons", { method: "POST", body: JSON.stringify({ name }) });
      state.persons.push(created);
      openPersonPicker({ firstStart });
    } catch (error) { toast(error.message); }
  };
  $("#picker-close")?.addEventListener("click", () => { host.hidden = true; });
  $("#profile-form")?.addEventListener("submit", saveProfile);
  $("#open-style")?.addEventListener("click", () => { host.hidden = true; openStyleEditor(); });
  if (!firstStart && state.person) {
    renderLangSwitch();
    renderStyleSwitch();
    renderPush();
  }
}

const STYLES = ["atelier", "studio"];

/* ------------------------------------------------------------- Own style */

const STYLE_KEYS = ["classic", "minimal", "casual", "sporty", "elegant", "scandinavian",
  "preppy", "streetwear", "boho", "romantic"];
// Display swatches for the colour keys; the garments keep their real colours.
const COLOR_SWATCHES = {
  white: "#f4f3ef", light_gray: "#cfcdc8", gray: "#8d8b86", black: "#1e1d1c", navy: "#22304a",
  blue: "#46709f", teal: "#3b7c78", green: "#56784f", yellow: "#d9bd55", orange: "#cf8a4a",
  red: "#a9443a", pink: "#d9a0b0", violet: "#77619a", brown: "#73553c",
  multi: "conic-gradient(#a9443a, #d9bd55, #56784f, #46709f, #77619a, #a9443a)",
};

function styleSummary(style) {
  const parts = (style?.styles || []).map((key) => t(`stylekey.${key}`));
  if (style?.notes) parts.push(`„${style.notes}“`);
  return parts.length ? parts.join(" · ") : t("style_profile.empty");
}

function openStyleEditor(draft) {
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

function renderAppSettings() {
  return `
    <div class="settings-list">
      <div class="setting-row"><span>${t("settings.language")}</span>
        <div class="segmented segmented-inline" id="lang-switch"></div></div>
      <div class="setting-row"><span>${t("settings.style")}</span>
        <div class="segmented segmented-inline" id="style-switch"></div></div>
      <div class="setting-row" id="push-row">
        <span>${t("settings.push")}<br><span class="muted" id="push-hint"></span></span>
        <div class="push-actions" id="push-actions"></div></div>
    </div>`;
}

function renderStyleSwitch() {
  const host = $("#style-switch");
  if (!host) return;
  renderSegmented(host, STYLES.map((style) => ({ value: style, label: t(`style.${style}`) })),
    document.documentElement.dataset.style, (style) => {
      document.documentElement.dataset.style = style;
      try { localStorage.setItem("idress.style", style); } catch { /* private mode */ }
      renderStyleSwitch();
    });
}

const OFFSETS = [-3, -2, -1, 0, 1, 2, 3];

function renderProfileSettings(person) {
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

async function saveProfile(event) {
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

function choosePerson(person) {
  if (!person) return;
  const changed = state.person?.id !== person.id;
  state.person = person;
  try { localStorage.setItem("idress.person", String(person.id)); } catch { /* private mode */ }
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

async function loadPersons() {
  const { persons, suggested, colors } = await api("/api/persons");
  state.persons = persons;
  state.colors = colors;
  let stored = null;
  try { stored = Number(localStorage.getItem("idress.person")); } catch { /* private mode */ }
  const pick = persons.find((p) => p.id === stored)
    || persons.find((p) => p.id === suggested)
    || (persons.length === 1 ? persons[0] : null);
  if (pick) choosePerson(pick);
  else openPersonPicker({ firstStart: true });
  return pick;
}

/* ------------------------------------------------------------------- Setup */

function init() {
  setLang(lang);
  applyStaticStrings();
  renderLangSwitch();

  $$("[data-tab]").forEach((el) => {
    el.addEventListener("click", (event) => {
      event.preventDefault();
      setTab(el.dataset.tab);
    });
  });

  window.addEventListener("hashchange", () => setTab(tabFromHash(), { pushHash: false }));

  $("#scroll").addEventListener("scroll", updateNavbar, { passive: true });

  $("#file-input").onchange = (event) => {
    uploadFiles(Array.from(event.target.files));
    event.target.value = "";
  };

  const dropzone = $("#dropzone");
  ["dragenter", "dragover"].forEach((type) =>
    dropzone.addEventListener(type, (event) => {
      event.preventDefault();
      dropzone.classList.add("is-over");
    }));
  ["dragleave", "drop"].forEach((type) =>
    dropzone.addEventListener(type, () => dropzone.classList.remove("is-over")));
  dropzone.addEventListener("drop", (event) => {
    event.preventDefault();
    const images = Array.from(event.dataTransfer.files)
      .filter((file) => file.type.startsWith("image/"));
    if (images.length) uploadFiles(images);
  });

  $("#btn-manual").onclick = async () => {
    try {
      const created = await api("/api/garments/manual", {
        method: "POST",
        body: JSON.stringify({
          category: "top", subcategory: t("manual.name"), pattern: "solid",
          colors: [{ name: "", hex: "#888888" }], warmth: 3, formality: 3,
        }),
      });
      openSheet(created.id);
      loadGarments();
    } catch (error) { toast(error.message); }
  };
  $("#btn-camera").onclick = startCamera;
  $("#btn-camera-cancel").onclick = stopCamera;
  $("#btn-shutter").onclick = shoot;

  $("#sheet-close").onclick = closeSheet;
  $("#sheet-backdrop").addEventListener("click", (event) => {
    if (event.target.id === "sheet-backdrop") closeSheet();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeSheet();
  });

  $("#search").addEventListener("input", (event) => {
    state.query = event.target.value.trim();
    clearTimeout(state.searchTimer);
    state.searchTimer = setTimeout(loadGarments, 220);
  });

  api("/api/health").then((health) => {
    state.health = health;
    renderPush();
    $("#sidebar-foot").textContent = t("foot.status", {
      extractor: health.extractor, count: health.garments,
    });
  }).catch(() => {});

  $$(".avatar-button").forEach((button) => {
    button.onclick = () => openPersonPicker();
  });
  state.tab = tabFromHash();
  loadPersons().catch((error) => toast(error.message));

  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }
}

document.addEventListener("DOMContentLoaded", init);
