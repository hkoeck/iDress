/* "Back" closes an open window instead of leaving the page behind it. */

import {
  $, closeModal
} from "/static/js/core.js";
import {
  closeSheet
} from "/static/js/sheet.js";

/* While a window is open the history has one extra entry, the guard. Going back takes the
   guard away and closes the window; closing it by a button removes the guard. The windows
   are watched, so whoever opens or closes one need not know about this. */
const WINDOWS = {
  "#modal": closeModal,
  "#person-picker": () => {
    // Without a close button a profile must be chosen first.
    if ($("#picker-close")) $("#person-picker").hidden = true;
  },
  "#sheet-backdrop": closeSheet,
};
// Long enough for one window to open another without touching the history.
const SETTLE_MS = 300;
let leaving = false;

const openWindows = () => Object.keys(WINDOWS).filter((selector) => !$(selector).hidden);
const guarded = () => Boolean(history.state?.overlay);
const guard = () => { if (!guarded()) history.pushState({ overlay: true }, ""); };

function dropGuard() {
  if (leaving || !guarded() || openWindows().length) return;
  leaving = true;
  history.back();
}

export function closeTopWindow() {
  const top = openWindows()[0];
  if (top) WINDOWS[top]();
  return Boolean(top);
}

export function initOverlays() {
  const observer = new MutationObserver(() => {
    if (openWindows().length) guard();
    else setTimeout(dropGuard, SETTLE_MS);
  });
  Object.keys(WINDOWS).forEach((selector) =>
    observer.observe($(selector), { attributes: true, attributeFilter: ["hidden"] }));
  window.addEventListener("popstate", () => {
    const byUs = leaving;
    leaving = false;
    if (!byUs && !guarded()) closeTopWindow();
    if (openWindows().length) guard();
    else dropGuard();  // an old guard left behind by a change of tabs
  });
  dropGuard();  // after a reload no window is open any more
}
