/* Tabs, the navbar, and re-rendering after a language switch. */

import { applyStaticStrings, t } from "/static/i18n.js";
import {
  $, $$, api, inDemo, setDemo, state
} from "/static/js/core.js";
import {
  renderQueue
} from "/static/js/scan.js";
import {
  openPersonPicker, renderLangSwitch, renderPush
} from "/static/js/settings.js";
import {
  renderKeyBanner
} from "/static/js/setup.js";
import {
  closeSheet
} from "/static/js/sheet.js";
import {
  loadSuggestions, loadToday, renderDresscode, renderGreeting, renderWeather
} from "/static/js/today.js";
import {
  loadGarments, renderFilters, renderGrid
} from "/static/js/wardrobe.js";

/* ------------------------------------------------------------- Navigation */

export const TABS = ["today", "wardrobe", "scan"];

export function tabFromHash() {
  const candidate = location.hash.replace("#", "");
  return TABS.includes(candidate) ? candidate : "today";
}

export function setTab(tab, { pushHash = true } = {}) {
  state.tab = tab;
  if (pushHash && tabFromHash() !== tab) location.hash = tab;
  $$(".tab-item, .side-item").forEach((el) =>
    el.classList.toggle("is-active", el.dataset.tab === tab));
  $$(".tab-panel").forEach((el) =>
    el.classList.toggle("is-active", el.id === `tab-${tab}`));
  renderTitles();
  // Today has its own header with the greeting.
  $(".title-row").hidden = tab === "today";
  $("#scroll").scrollTop = 0;
  updateNavbar();
  if (tab === "wardrobe") loadGarments();
  if (tab === "today") loadToday();
}

export function renderTitles() {
  $("#nav-title").textContent = t(`tab.${state.tab}`);
  $("#large-title").textContent = t(`tab.${state.tab}`);
}

export function updateNavbar() {
  $(".navbar").classList.toggle("is-visible", $("#scroll").scrollTop > 36);
}

/* The bar on top while the browser shows the demo world. */
export function renderDemoBanner() {
  if (!inDemo()) return;
  const banner = $("#demo-banner");
  banner.hidden = false;
  banner.innerHTML = `
    <span>${t("demo.banner")}</span>
    <button class="link" id="demo-reset">${t("demo.reset")}</button>
    <button class="link" id="demo-exit">${t("demo.exit")}</button>`;
  $("#demo-exit").onclick = () => setDemo(false);
  $("#demo-reset").onclick = async () => {
    if (!confirm(t("demo.reset_confirm"))) return;
    await api("/api/demo/reset", { method: "POST" });
    location.reload();
  };
}

/** After a language switch: reapply static strings and re-render everything
 *  that contains translated content. */
export function relocalize() {
  applyStaticStrings();
  renderTitles();
  renderDemoBanner();
  renderKeyBanner();
  // The language is switched in the profile window, which stays open.
  if (!$("#person-picker").hidden) openPersonPicker();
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
      version: state.health.version,
    });
  }
  closeSheet();
}
