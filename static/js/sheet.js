/* The garment sheet: every attribute, photo tools and wear history. */

import { lang, t } from "/static/i18n.js";
import {
  $, CATEGORIES, PATTERNS, api, colorLabel, escapeHtml, garmentName, photoUrl, state, subLabel, toast
} from "/static/js/core.js";
import {
  setTab
} from "/static/js/nav.js";
import {
  loadSuggestions
} from "/static/js/today.js";
import {
  loadGarments, nextInReview
} from "/static/js/wardrobe.js";

/* ------------------------------------------------------------------- Sheet */

export const STATUSES = ["active", "laundry", "retired"];
export const SEASONS = ["spring", "summer", "autumn", "winter"];

export const fullHex = (hex) => (/^#[0-9a-f]{3}$/i.test(hex)
  ? `#${hex.slice(1).split("").map((c) => c + c).join("")}` : hex || "#888888");

export let sheetGarment = null;
// Something was saved, so the looks behind the sheet may be out of date.
let changed = false;

export async function openSheet(id, { keepScroll = false } = {}) {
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
    changed = true;
    toast(t("toast.deleted"));
    if (state.review) { nextInReview(); return; }
    closeSheet();
    loadGarments();
  };
  $("#sheet-backdrop").hidden = false;
}

export function closeSheet() {
  $("#sheet-backdrop").hidden = true;
  sheetGarment = null;
  if (state.review) {
    state.review = null;
    loadGarments();
  }
  if (changed && state.tab === "today") loadSuggestions();
  changed = false;
}

export function renderDetail(g) {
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

    ${!pending && g.status === "active" ? `
      <button class="btn btn-filled" id="btn-around" style="width:100%">${t("detail.around")}</button>` : ""}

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

export async function loadHistory(garment) {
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

export function contentRect(img) {
  // The photo uses object-fit: contain; this is the box the pixels fill.
  const box = img.getBoundingClientRect();
  const scale = Math.min(box.width / img.naturalWidth, box.height / img.naturalHeight);
  const width = img.naturalWidth * scale;
  const height = img.naturalHeight * scale;
  return { left: box.left + (box.width - width) / 2, top: box.top + (box.height - height) / 2,
           width, height };
}

export function startCrop(garment) {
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

export function wireDetail(garment) {
  const body = $("#sheet-body");
  const patch = async (changes, { rerender = false } = {}) => {
    try {
      const saved = await api(`/api/garments/${garment.id}`, {
        method: "PATCH", body: JSON.stringify(changes),
      });
      Object.assign(garment, saved);
      changed = true;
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
    const picker = input.type === "color";
    input.onchange = () => {
      // The old name does not fit another colour; the server names it anew.
      if (picker) input.closest(".color-row").querySelector(".color-name").value = "";
      patch({ colors: colors() }, { rerender: picker });
    };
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

  body.querySelector("#btn-around")?.addEventListener("click", async (event) => {
    event.currentTarget.disabled = true;
    try {
      const look = await api("/api/suggestions/around", {
        method: "POST", body: JSON.stringify({ garment_id: garment.id, lang }),
      });
      state.showLook = look.items.map((item) => item.id);
    } catch (error) {
      toast(error.message);
      $("#btn-around").disabled = false;
      return;
    }
    changed = false;  // the tab loads the looks anyway
    closeSheet();
    setTab("today");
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
    $("#btn-skip").onclick = () => { state.review.skipped = true; nextInReview(); };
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
