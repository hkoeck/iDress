/* iDress — PWA entry point. Vanilla ES modules, no build step. */

import { applyStaticStrings, lang, setLang, t } from "/static/i18n.js";
import {
  $, $$, api, escapeHtml, inDemo, openModal, setDemo, state, toast
} from "/static/js/core.js";
import {
  setTab, tabFromHash, updateNavbar
} from "/static/js/nav.js";
import {
  shoot, startCamera, stopCamera, uploadFiles
} from "/static/js/scan.js";
import {
  loadPersons, openPersonPicker, renderLangSwitch, renderPush, syncThemeColor
} from "/static/js/settings.js";
import {
  closeSheet, openSheet
} from "/static/js/sheet.js";
import {
  loadGarments
} from "/static/js/wardrobe.js";

/* ------------------------------------------------------------------- Setup */

export function init() {
  // Read before loadPersons() runs: it may pick a profile on a fresh device.
  const knownDevice = hasChosenProfile();
  setLang(lang);
  applyStaticStrings();
  renderLangSwitch();
  syncThemeColor();
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", syncThemeColor);

  $$("[data-tab]").forEach((el) => {
    el.addEventListener("click", (event) => {
      event.preventDefault();
      setTab(el.dataset.tab);
    });
  });

  window.addEventListener("hashchange", () => setTab(tabFromHash(), { pushHash: false }));

  $("#scroll").addEventListener("scroll", updateNavbar, { passive: true });

  ["#file-input", "#library-input"].forEach((input) => {
    $(input).onchange = (event) => {
      uploadFiles(Array.from(event.target.files));
      event.target.value = "";
    };
  });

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
      extractor: health.extractor, count: health.garments, version: health.version,
    });
    showWhatsNew(health.version, knownDevice);
  }).catch(() => {});

  $$(".avatar-button").forEach((button) => {
    button.onclick = () => openPersonPicker();
  });
  if (inDemo()) {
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
  state.tab = tabFromHash();
  loadPersons().catch((error) => toast(error.message));

  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }
}

/* What's new, once per device after an update. A device that had no chosen
 * profile when the app started is a fresh install: nothing is new to it, even
 * if a profile is picked for it automatically while the app loads. A version
 * without notes in i18n.js shows nothing. */
export function showWhatsNew(version, knownDevice) {
  const notes = `whatsnew.${version}`;
  let seen;
  try {
    seen = localStorage.getItem("idress.seen_version");
    localStorage.setItem("idress.seen_version", version);
  } catch { return; /* private mode */ }
  if (seen === version || (seen === null && !knownDevice) || t(notes) === notes) return;
  const items = t(notes).split("\n").map((line) => `<li>${escapeHtml(line)}</li>`).join("");
  openModal(`<h2 class="picker-title">${t("whatsnew.title", { version: escapeHtml(version) })}</h2>
    <ul class="whatsnew">${items}</ul>`, t("whatsnew.ok"));
}

function hasChosenProfile() {
  try { return localStorage.getItem("idress.person") !== null; } catch { return false; }
}

document.addEventListener("DOMContentLoaded", init);
