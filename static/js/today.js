/* The Today screen: greeting, weather, dress code, looks and their editing. */

import { lang, t, weatherLabel } from "/static/i18n.js";
import {
  collageBoxStyle, collageLayout, collageStyle
} from "/static/js/collage.js";
import {
  $, api, closeModal, demoButton, escapeHtml, garmentName, openModal, photoUrl, state, tipText, toast, wireDemoButton
} from "/static/js/core.js";
import {
  openSheet
} from "/static/js/sheet.js";

/* ------------------------------------------------------------------ Today */

const dayOffset = () => state.dayOffset || 0;

function dayFromNow(offset) {
  const day = new Date();
  day.setDate(day.getDate() + offset);
  return day;
}

function isoDate(day) {
  const pad = (value) => String(value).padStart(2, "0");
  return `${day.getFullYear()}-${pad(day.getMonth() + 1)}-${pad(day.getDate())}`;
}

// Opening the tab, for example from a morning notification, always shows today.
export async function loadToday() {
  state.dayOffset = 0;
  await loadDay();
}

async function loadDay() {
  const offset = dayOffset();
  renderGreeting();
  renderDayControls();
  try {
    await contextQueue;  // a motto or level still being saved belongs in the answer
    const context = await api(`/api/context?date=${isoDate(dayFromNow(offset))}`);
    if (offset !== dayOffset()) return;  // another day was chosen in the meantime
    state.context = context;
    renderWeather();
    renderDresscode();
    loadSuggestions();
  } catch (error) {
    $("#weather-line").innerHTML =
      `<span class="muted">${escapeHtml(t("today.context_error", { error: error.message }))}</span>`;
  }
}

function switchDay(offset) {
  if (offset === dayOffset()) return;
  state.dayOffset = offset;
  contextVersion++;  // an answer for the previous day must not replace this one
  loadDay();
}

export function renderGreeting() {
  const now = new Date();
  const hour = now.getHours();
  const part = hour < 11 ? "morning" : hour < 17 ? "day" : "evening";
  $("#greeting").textContent = t(`greeting.${part}`, { name: state.person?.name || "" });
  $("#today-date").textContent = dayFromNow(dayOffset()).toLocaleDateString(lang, {
    weekday: "long", day: "numeric", month: "long",
  });
}

function renderDayControls() {
  const host = $("#day-switch");
  host.innerHTML = ["today", "tomorrow"].map((day, offset) => `
    <button type="button" role="tab" data-offset="${offset}"
            class="${offset === dayOffset() ? "is-active" : ""}">${t(`day.${day}`)}</button>`).join("");
  host.querySelectorAll("button").forEach((button) => {
    button.onclick = () => switchDay(Number(button.dataset.offset));
  });

  const input = $("#motto-input");
  const clear = $("#motto-clear");
  const shownDay = state.context?.date === isoDate(dayFromNow(dayOffset()));
  const motto = shownDay ? state.context.motto || "" : "";
  input.placeholder = t("motto.placeholder");
  input.setAttribute("aria-label", t("motto.placeholder"));
  clear.setAttribute("aria-label", t("motto.clear"));
  // Never overwrite what is being typed.
  if (document.activeElement !== input) input.value = motto;
  clear.hidden = !input.value;
  input.oninput = () => { clear.hidden = !input.value; };
  input.onchange = () => saveMotto(input.value.trim());
  $("#motto-form").onsubmit = (event) => { event.preventDefault(); input.blur(); };
  clear.onclick = () => { input.value = ""; clear.hidden = true; saveMotto(""); };
}

function saveMotto(motto) {
  const ctx = state.context;
  if (!ctx || motto === (ctx.motto || "")) return;
  const version = ++contextVersion;
  state.context = { ...ctx, motto };
  contextQueue = contextQueue
    .then(() => api("/api/context", {
      method: "PATCH",
      body: JSON.stringify({ date: ctx.date, motto }),
    }))
    .then((saved) => {
      if (version !== contextVersion) return;
      state.context = saved;
      renderDresscode();
      loadSuggestions();
    })
    .catch((error) => {
      toast(error.message);
      if (version !== contextVersion) return;
      state.context = { ...state.context, motto: ctx.motto };
      renderDayControls();
    });
}

export function renderWeather() {
  const w = state.context.weather_json;
  const rain = w.precip_probability >= 40 || w.precipitation >= 1;
  $("#weather-line").innerHTML = `
    <svg class="weather-icon"><use href="#i-${w.icon}"/></svg>
    <span class="weather-temps">${Math.round(w.temp_min)}–${Math.round(w.temp_max)}°</span>
    ${w.feels_min !== undefined && Math.abs((w.feels_min + w.feels_max) - (w.temp_min + w.temp_max)) >= 2
      ? `<span class="weather-chip">${t("today.feels", { min: Math.round(w.feels_min), max: Math.round(w.feels_max) })}</span>` : ""}
    <span class="weather-chip">${escapeHtml(weatherLabel(w.weather_code))}</span>
    <span class="weather-chip ${rain ? "is-wet" : ""}">${t("today.rain", { rain: w.precip_probability })}</span>
    <span class="weather-chip">${t("today.wind", { wind: Math.round(w.wind_max) })}</span>
    ${w.source === "mock" ? `<span class="weather-chip">${t("today.offline")}</span>` : ""}`;
}

export function renderDresscode() {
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
  renderDayControls();
}

// Level changes are sent one after another: parallel requests could reach the
// server, or come back, in a different order than they were tapped.
export let contextQueue = Promise.resolve();
export let contextVersion = 0;

export function chooseFormality(level) {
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

export let suggestionRequest = 0;

// Main pieces get more room in the collage than shoes and accessories.
export const BIG_ROLES = ["top", "onepiece"];
export const TALL_ROLES = ["bottom", "mid", "outer"];

const pieceSize = (item) => (BIG_ROLES.includes(item.role) ? { w: 2, h: 2 }
  : TALL_ROLES.includes(item.role) ? { w: 1, h: 2 } : { w: 1, h: 1 });

export function lookItem(item, index, place) {
  return `
    <button class="look-item outfit-item" style="${collageStyle(place)}" data-outfit="${index}" data-id="${item.id}">
      <span class="look-photo" style="background-image:url('${photoUrl(item)}')"></span>
      <span class="look-label">${escapeHtml(garmentName(item))}</span>
    </button>`;
}

export // Pieces that only fill a gap because nothing in that role suits the day.
function stopgapNote(outfit) {
  const roles = [...new Set(outfit.items.filter((i) => i.stopgap).map((i) => i.role))];
  if (!roles.length) return "";
  return `<p class="look-gap">${escapeHtml(t("outfit.stopgap", {
    roles: roles.map((role) => t(`category.${role}`)).join(", ") }))}</p>`;
}

function renderLook(outfit, index, result) {
  // A worn look stays whatever level is chosen now, so the level is not its title.
  const headline = outfit.headline || (outfit.decision === "worn" ? t("outfit.worn_title")
    : t(dayOffset() ? "outfit.headline_tomorrow" : "outfit.headline",
      { level: t(`formality.${result.chosen_formality}`) }));
  const order = ["onepiece", "top", "mid", "bottom", "outer", "shoes", "legwear", "bag", "accessory"];
  const items = [...outfit.items].sort((a, b) => order.indexOf(a.role) - order.indexOf(b.role));
  const canAdd = outfit.decision !== "worn";
  const places = collageLayout([...items.map(pieceSize), ...(canAdd ? [{ w: 1, h: 1, grow: false }] : [])]);
  return `
    <article class="look outfit ${outfit.decision === "worn" ? "is-worn" : ""}">
      <div class="look-collage" style="${collageBoxStyle(places)}">
        ${items.map((item, position) => lookItem(item, index, places[position])).join("")}
        ${!canAdd ? "" : `
          <button class="look-add outfit-add" style="${collageStyle(places[items.length])}" data-outfit="${index}" aria-label="${t("outfit.add_piece")}">
            <span>+</span></button>`}
      </div>
      <div class="look-text">
        ${outfit.decision === "worn" ? `<span class="badge">${t("outfit.worn_badge")}</span>` : ""}
        <h3 class="look-title">${escapeHtml(headline)}</h3>
        ${(outfit.tips || []).map((tip) => `<p class="look-tip">${escapeHtml(tipText(tip))}</p>`).join("")}
        <p class="look-why">${escapeHtml(outfit.rationale || t(outfit.rationale_key))}</p>
        ${stopgapNote(outfit)}
      </div>
      <div class="outfit-actions" data-index="${index}">${renderDecision(outfit)}</div>
    </article>`;
}

export function renderLookDots(count) {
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

export async function loadSuggestions({ refresh = false } = {}) {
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
  $("#day-tips").innerHTML = "";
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
    if (request !== suggestionRequest) return;
    if (refresh && error.composeFailed) {
      // "New" failed: the stored set is still there and is shown again.
      toast(error.message);
      loadSuggestions();
      return;
    }
    host.innerHTML = `<div class="notice">${escapeHtml(error.message)}${error.composeFailed
      ? `<div><button class="btn btn-quiet btn-compact" id="btn-retry">
          <svg class="icon"><use href="#i-redo"/></svg> ${t("outfit.retry")}</button></div>` : ""}</div>`;
    $("#btn-retry")?.addEventListener("click", () => loadSuggestions());
    return;
  }
  if (request !== suggestionRequest) return;

  if (!result.outfits.length) {
    host.innerHTML = `<div class="notice">${
      escapeHtml(result.wardrobe_size === 0
        ? t("outfit.empty_wardrobe")
        : t("outfit.no_match", { count: result.candidate_count }))
    }<div class="demo-offer" id="today-demo"></div></div>`;
    if (result.wardrobe_size === 0) {
      const offer = $("#today-demo");
      offer.innerHTML = demoButton();
      wireDemoButton(offer);
    }
    return;
  }

  // True of the whole day, so said once and not with every look.
  $("#day-tips").innerHTML = (result.tips || []).map((tip) =>
    `<p class="look-tip">${escapeHtml(tipText(tip))}</p>`).join("");
  host.innerHTML = result.outfits.map((outfit, index) => renderLook(outfit, index, result)).join("");
  // The look just made around a piece may stand behind the ones worn today.
  const wanted = state.showLook;
  state.showLook = null;
  const position = wanted ? result.outfits.findIndex((outfit) =>
    outfit.items.length === wanted.length && outfit.items.every((i) => wanted.includes(i.id))) : 0;
  host.scrollLeft = position > 0 ? host.children[position].offsetLeft - host.firstElementChild.offsetLeft : 0;
  renderLookDots(result.outfits.length);
  $("#looks-foot").innerHTML = `
    <p class="muted">${escapeHtml(t("outfit.candidates", {
      count: result.candidate_count, total: result.wardrobe_size,
    }))}</p>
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

export const DECISIONS = ["worn", "accepted", "rejected"];

export const REASONS = ["too_cold", "too_warm", "colors", "occasion", "style", "piece"];

/* Optional chips under "No"; "one piece" opens a second row with the look's pieces. */
function renderReasons(outfit) {
  const reasons = outfit.reasons || [];
  const chip = (attribute, active, label) => `
    <button class="chip ${active ? "is-active" : ""}" ${attribute} aria-pressed="${active}">${escapeHtml(label)}</button>`;
  return `<div class="chips chips-wrap look-reasons">${REASONS.map((reason) =>
    chip(`data-reason="${reason}"`, reasons.includes(reason), t(`reason.${reason}`))).join("")}</div>`
    + (reasons.includes("piece")
      ? `<div class="chips chips-wrap look-reasons" aria-label="${t("reason.which")}">${outfit.items.map((item) =>
        chip(`data-piece="${item.id}"`, outfit.piece_id === item.id, garmentName(item))).join("")}</div>`
      : "");
}

export function renderDecision(outfit) {
  // Tomorrow is a preview: nothing can have been worn yet.
  const decisions = dayOffset() > 0 ? DECISIONS.filter((d) => d !== "worn") : DECISIONS;
  return decisions.map((decision) => `
    <button class="action action-${decision} ${outfit.decision === decision ? "is-active" : ""}"
            data-decision="${decision}">${t(`decision.${decision}`)}</button>`).join("")
    + (outfit.decision === "rejected"
      ? `${renderReasons(outfit)}<input class="decision-comment" placeholder="${t("decision.why")}"
                value="${escapeHtml(outfit.comment || "")}">`
      : "");
}

export function wireDecision(el, outfit, result) {
  const send = async (decision, { comment, reasons, piece_id } = {}) => {
    const { hint } = await api("/api/suggestions/feedback", {
      method: "POST",
      body: JSON.stringify({
        date: result.date,
        garment_ids: outfit.items.map((item) => item.id),
        decision,
        comment: comment || null,
        reasons: reasons || [],
        piece_id: piece_id ?? null,
        rationale: outfit.rationale || null,
        source: result.source,
      }),
    });
    if (hint) toast(t(`toast.hint_${hint}`));
    return hint;
  };
  const redraw = () => {
    el.innerHTML = renderDecision(outfit);
    wireDecision(el, outfit, result);
  };
  // The reasons are saved with every tap; there is no button to send them.
  const saveReasons = async (change) => {
    // Shown at once, so a second quick tap builds on the first.
    const before = { reasons: outfit.reasons || [], piece_id: outfit.piece_id };
    Object.assign(outfit, change);
    redraw();
    try { await send("rejected", outfit); } catch (error) {
      Object.assign(outfit, before);
      redraw();
      toast(error.message);
    }
  };
  el.querySelectorAll("[data-reason]").forEach((chip) => {
    chip.onclick = () => {
      const reason = chip.dataset.reason;
      const reasons = outfit.reasons || [];
      const active = reasons.includes(reason);
      saveReasons({
        reasons: active ? reasons.filter((r) => r !== reason) : [...reasons, reason],
        ...(reason === "piece" && active ? { piece_id: null } : {}),
      });
    };
  });
  el.querySelectorAll("[data-piece]").forEach((chip) => {
    const id = Number(chip.dataset.piece);
    chip.onclick = () => saveReasons({ piece_id: outfit.piece_id === id ? null : id });
  });
  el.querySelectorAll("[data-decision]").forEach((button) => {
    button.onclick = async () => {
      const decision = button.dataset.decision;
      const wasWorn = outfit.decision === "worn";
      try {
        // Tapping "No" again keeps the reason that was already given.
        await send(decision, decision === "rejected" ? outfit : {});
      } catch (error) { toast(error.message); return; }
      if (decision !== "rejected") Object.assign(outfit, { comment: null, reasons: [], piece_id: null });
      outfit.decision = decision;
      redraw();
      if (decision === "worn") toast(t("toast.worn"));
      else if (wasWorn) {
        const look = el.closest(".look");
        look.classList.remove("is-worn");
        look.querySelector(".badge")?.remove();
        if (outfit.rationale_key === "outfit.worn_rationale") look.querySelector(".look-why").remove();
      }
    };
  });
  const comment = el.querySelector(".decision-comment");
  if (comment) {
    comment.onchange = async () => {
      outfit.comment = comment.value.trim();
      try { if (!await send("rejected", outfit)) toast(t("toast.noted")); }
      catch (error) { toast(error.message); }
    };
  }
}

/* ---------------------------------------------------------- Outfit editing */

export const OPTIONAL_ROLES = ["mid", "bag", "accessory", "legwear"];

export async function saveOutfit(result, outfit, garmentIds) {
  try {
    await api("/api/suggestions/outfit", {
      method: "PUT",
      body: JSON.stringify({
        date: result.date, chosen_formality: result.chosen_formality,
        old_ids: outfit.items.map((item) => item.id), garment_ids: garmentIds,
      }),
    });
  } catch (error) { toast(error.message); return; }
  closeModal();
  loadSuggestions();
}

export function alternativesGrid(items, currentIds) {
  if (!items.length) return `<p class="queue-state">${t("outfit.no_alternatives")}</p>`;
  return `<div class="alt-grid">${items.map((item) => `
    <button class="alt-item ${currentIds.includes(item.id) ? "is-current" : ""}" data-pick="${item.id}">
      <span class="outfit-item-photo" style="background-image:url('${photoUrl(item)}')"></span>
      <span class="outfit-item-role">${escapeHtml(garmentName(item))}</span>
    </button>`).join("")}</div>`;
}

export async function fetchAlternatives(result, role) {
  const params = new URLSearchParams({ role, date: result.date,
    chosen_formality: result.chosen_formality });
  return (await api(`/api/suggestions/alternatives?${params}`)).items;
}

export async function openItemMenu(result, index, garmentId) {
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
      <button class="btn btn-tinted btn-destructive" data-act="retire">${t("outfit.retire")}</button>
    </div>
    <div id="alt-host"></div>`);
  host.querySelector('[data-act="details"]').onclick = () => { closeModal(); openSheet(garmentId); };
  host.querySelector('[data-act="remove"]')?.addEventListener("click", () =>
    saveOutfit(result, outfit, outfit.items.filter((i) => i.id !== garmentId).map((i) => i.id)));
  host.querySelector('[data-act="retire"]').onclick = async () => {
    try {
      await api(`/api/garments/${garmentId}`, {
        method: "PATCH", body: JSON.stringify({ status: "retired" }) });
    } catch (error) { toast(error.message); return; }
    closeModal();
    toast(t("toast.retired", { name: garmentName(item) }), 4000);
    // The stored looks contain a piece that is gone, so the server puts new ones together.
    loadSuggestions();
  };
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

export async function openAddMenu(result, index) {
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
