/* iDress — PWA frontend.
   Vanilla JS: the app has three screens, a framework would only add weight.
   State lives in `state`; every render is a full render. */

import {
  AVAILABLE_LANGS, applyStaticStrings, lang, setLang, t, tOr, weatherLabel,
} from "/static/i18n.js";

const FILTERS = ["all", "unreviewed", "top", "bottom", "outer", "shoes", "laundry"];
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
      ...(state.person ? { "X-Person": String(state.person.id) } : {}),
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
  try {
    state.context = await api("/api/context");
    renderWeather();
    renderDresscode();
    loadSuggestions();
  } catch (error) {
    $("#weather-card").innerHTML =
      `<div class="weather-meta">${escapeHtml(t("today.context_error", { error: error.message }))}</div>`;
  }
}

function renderWeather() {
  const w = state.context.weather_json;
  $("#weather-card").innerHTML = `
    <svg class="weather-icon"><use href="#i-${w.icon}"/></svg>
    <div>
      <div class="weather-temps">${Math.round(w.temp_min)}° – ${Math.round(w.temp_max)}°</div>
      <div class="weather-meta">${escapeHtml(t("today.weather_meta", {
        label: weatherLabel(w.weather_code),
        rain: w.precip_probability,
        wind: Math.round(w.wind_max),
      }))}</div>
      <div class="weather-meta">${escapeHtml(t("today.weather_source", {
        season: t(`season.${state.context.season}`),
        source: w.source,
      }))}</div>
    </div>`;
}

function renderDresscode() {
  const ctx = state.context;
  // Short label in the control, long label in the reason below.
  const items = ctx.formality_levels.map((level) => ({
    value: String(level), label: t(`formality.short.${level}`),
  }));
  renderSegmented($("#dresscode"), items, String(ctx.chosen_formality),
    (value) => chooseFormality(Number(value)));

  const reason = t(ctx.derived_reason, ctx.derived_reason_args || {});
  const el = $("#dresscode-reason");
  if (ctx.overridden_at) {
    el.innerHTML = t("dresscode.overridden", {
      level: t(`formality.${ctx.derived_formality}`), reason,
    }) + ` <button class="btn btn-plain" id="reset-dresscode">${t("dresscode.reset")}</button>`;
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

async function loadSuggestions({ refresh = false } = {}) {
  const host = $("#outfits");
  // Tapping through the levels quickly: only the latest answer is shown.
  const request = ++suggestionRequest;
  host.innerHTML = `
    <div class="outfit is-loading">
      <div class="outfit-items">${'<div class="outfit-item"><div class="outfit-item-photo"></div></div>'.repeat(4)}</div>
      <div class="skeleton-line" style="width:70%"></div>
    </div>`;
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
      host.innerHTML = `<div class="card"><div class="weather-meta">${escapeHtml(error.message)}</div></div>`;
    }
    return;
  }
  if (request !== suggestionRequest) return;

  if (!result.outfits.length) {
    host.innerHTML = `<div class="card"><div class="weather-meta">${
      escapeHtml(result.wardrobe_size === 0
        ? t("outfit.empty_wardrobe")
        : t("outfit.no_match", { count: result.candidate_count }))
    }</div></div>`;
    return;
  }

  host.innerHTML = result.outfits.map((outfit, index) => `
    <div class="outfit">
      <div class="outfit-items">
        ${outfit.items.map((item) => `
          <button class="outfit-item" data-id="${item.id}">
            <div class="outfit-item-photo"
                 style="background-image:url('/api/garments/${item.id}/photo')"></div>
            <div class="outfit-item-role">${escapeHtml(garmentName(item))}</div>
          </button>`).join("")}
      </div>
      <div class="outfit-why">${escapeHtml(outfit.rationale || t(outfit.rationale_key))}</div>
      <div class="outfit-actions" data-index="${index}">${renderDecision(outfit)}</div>
    </div>`).join("")
    + `<div class="outfit-foot">
        <p class="footnote">${escapeHtml(t("outfit.candidates", {
          count: result.candidate_count, total: result.wardrobe_size,
        }))} ${escapeHtml(t(`outfit.source.${result.source}`))}</p>
        <button class="btn btn-tinted btn-compact" id="btn-refresh">
          <svg class="icon"><use href="#i-redo"/></svg> ${t("outfit.refresh")}
        </button>
      </div>`;
  host.querySelectorAll(".outfit-item[data-id]").forEach((el) => {
    el.onclick = () => openSheet(Number(el.dataset.id));
  });
  $("#btn-refresh").onclick = () => loadSuggestions({ refresh: true });
  host.querySelectorAll(".outfit-actions").forEach((el) => {
    wireDecision(el, result.outfits[Number(el.dataset.index)], result);
  });
}

const DECISIONS = ["worn", "accepted", "rejected"];

function renderDecision(outfit) {
  return DECISIONS.map((decision) => `
    <button class="chip ${outfit.decision === decision ? "is-active" : ""}"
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
              style="background-image:url('/api/garments/${garment.id}/photo')"></span>
        ${garment.confirmed_at || pending ? "" : `<span class="tile-dot"></span>`}
        <div class="tile-name">${escapeHtml(name)}</div>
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

async function openSheet(id) {
  const garment = await api(`/api/garments/${id}`);
  $("#sheet-title").textContent = garmentName(garment) || t("sheet.details");
  $("#sheet-body").innerHTML = renderDetail(garment);
  wireDetail(garment);
  $("#sheet-delete").onclick = async () => {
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

  const choice = (field, values, current, prefix) => `
    <div class="chips chips-wrap" data-choice="${field}">
      ${values.map((value) => `<button class="chip ${value === current ? "is-active" : ""}"
        data-v="${value}">${t(`${prefix}.${value}`)}</button>`).join("")}
    </div>`;
  const review = state.review;

  return `
    <img class="detail-photo" src="/api/garments/${g.id}/photo?size=full" alt="">

    ${pending ? `<div class="card"><div class="weather-meta">${
      g.extract_state === "error" ? t("detail.failed") : t("detail.pending")
    }</div></div>` : ""}

    <h2 class="group-title">${t("detail.kind")}</h2>
    <div class="list-group">
      <div class="list-row list-row-stack"><span class="list-label">${t("detail.category")}</span>
        ${choice("category", CATEGORIES, g.category, "category")}</div>
      <div class="list-row"><span class="list-label">${t("detail.name")}</span>
        <input class="list-input" data-field="subcategory"
               value="${escapeHtml(subLabel(g.subcategory))}"></div>
      <div class="list-row list-row-stack"><span class="list-label">${t("detail.pattern")}</span>
        ${choice("pattern", PATTERNS, g.pattern, "pattern")}</div>
      <div class="list-row"><span class="list-label">${t("detail.material")}</span>
        <span class="list-value">${escapeHtml((g.materials || []).join(", ")) || "–"}</span></div>
      <div class="list-row"><span class="list-label">${t("detail.colors")}</span>
        <span class="list-value">${
          (g.colors || []).map((c) => escapeHtml(colorLabel(c.name))).join(", ") || "–"
        }</span></div>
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
      <div class="list-row"><span class="list-label">${t("detail.seasons")}</span>
        <span class="list-value">${
          (g.season_tags || []).map((s) => t(`season.${s}`)).join(", ") || t("detail.seasons_all")
        }</span></div>
    </div>

    <h2 class="group-title">${t("detail.state")}</h2>
    <div class="list-group">
      <div class="list-row"><span class="list-label">${t("detail.laundry")}</span>
        <button class="switch ${g.status === "laundry" ? "is-on" : ""}"
                data-field="laundry"></button></div>
      <div class="list-row"><span class="list-label">${t("detail.worn")}</span>
        <span class="list-value">${t("detail.worn_times", { count: g.wear_count })}</span></div>
      <div class="list-row"><span class="list-label">${t("detail.note")}</span>
        <input class="list-input" data-field="user_notes"
               value="${escapeHtml(g.user_notes || "")}"
               placeholder="${t("detail.note_placeholder")}"></div>
    </div>

    ${g.confirmed_at || review ? "" : `
      <h2 class="group-title">${t("detail.review")}</h2>
      <button class="btn btn-filled" id="btn-confirm">
        <svg class="icon"><use href="#i-check"/></svg> ${t("detail.confirm")}
      </button>
      <p class="footnote">${t("detail.confirm_hint")}</p>`}

    <h2 class="group-title">${t("detail.technical")}</h2>
    <button class="btn btn-tinted" id="btn-reprocess" style="width:100%">
      <svg class="icon"><use href="#i-redo"/></svg> ${t("detail.reprocess")}
    </button>
    <p class="footnote">${escapeHtml(t("detail.provider", {
      provider: g.gemini_raw?._provider || "–", date: g.created_at,
    }))}</p>
  `;
}

function wireDetail(garment) {
  const patch = async (body) => {
    await api(`/api/garments/${garment.id}`, { method: "PATCH", body: JSON.stringify(body) });
    loadGarments();
  };

  $("#sheet-body").querySelectorAll(".level-picker").forEach((picker) => {
    picker.querySelectorAll(".level-dot").forEach((dot) => {
      dot.onclick = () => {
        picker.querySelectorAll(".level-dot").forEach((d) => d.classList.remove("is-active"));
        dot.classList.add("is-active");
        patch({ [picker.dataset.field]: Number(dot.dataset.v) });
      };
    });
  });

  $("#sheet-body").querySelectorAll("[data-choice]").forEach((group) => {
    group.querySelectorAll(".chip").forEach((chip) => {
      chip.onclick = () => {
        group.querySelectorAll(".chip").forEach((c) => c.classList.remove("is-active"));
        chip.classList.add("is-active");
        patch({ [group.dataset.choice]: chip.dataset.v });
      };
    });
  });

  $("#sheet-body").querySelectorAll(".switch").forEach((sw) => {
    sw.onclick = () => {
      const on = !sw.classList.contains("is-on");
      sw.classList.toggle("is-on", on);
      if (sw.dataset.field === "laundry") patch({ status: on ? "laundry" : "active" });
      else patch({ [sw.dataset.field]: on });
    };
  });

  $("#sheet-body").querySelectorAll(".list-input").forEach((input) => {
    input.onchange = () => patch({ [input.dataset.field]: input.value });
  });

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
      const name = $("#sheet-body").querySelector('[data-field="subcategory"]');
      const body = { confirm: true };
      if (name && name.value !== subLabel(garment.subcategory)) body.subcategory = name.value;
      await api(`/api/garments/${garment.id}`, { method: "PATCH", body: JSON.stringify(body) });
      nextInReview();
    };
  }

  $("#btn-reprocess").onclick = async () => {
    await api(`/api/garments/${garment.id}/reprocess?lang=${lang}`, { method: "POST" });
    closeSheet();
    toast(t("toast.reprocessing"));
    loadGarments();
  };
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
  const { persons, suggested } = await api("/api/persons");
  state.persons = persons;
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
