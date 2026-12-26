/* Pieces without a photo: tights, scarf, hat and gloves, or any other item. */

import { lang, t } from "/static/i18n.js";
import {
  $, CATEGORIES, api, closeModal, colorLabel, escapeHtml, garmentName, openModal, toast
} from "/static/js/core.js";
import {
  COLOR_SWATCHES
} from "/static/js/settings.js";
import {
  openSheet
} from "/static/js/sheet.js";
import {
  loadGarments
} from "/static/js/wardrobe.js";

/* What the wearer can add without taking a picture; the server knows the attributes. */
export const BASICS = ["tights", "scarf", "hat", "gloves"];
const COLORS = ["black", "gray", "navy", "brown", "burgundy", "beige", "light_gray", "blue", "red",
  "pink", "violet", "green", "teal", "orange", "yellow", "white"];
// Not in the colour filter, but common for tights (COLOR_HEX in app/basics.py).
const MORE_SWATCHES = { burgundy: "#5e1f2d", beige: "#c9a98a" };
const THICKNESS = [2, 3, 4];

/* The dialog; without a `kind` the wearer picks one first. */
export async function openBasics(kind = null) {
  let known;
  try { known = await api("/api/basics"); } catch (error) { toast(error.message); return; }
  const host = openModal(`
    <h2 class="picker-title">${t("basics.title")}</h2>
    <div class="chips chips-wrap basics-kinds" id="basics-kinds">
      ${BASICS.map((key) => `<button class="chip" data-kind="${key}">${t(`basics.kind.${key}`)}</button>`).join("")}
      <button class="chip" data-kind="other">${t("basics.other")}</button>
    </div>
    <div class="basics-form" id="basics-form"></div>`);
  const choose = (key) => {
    host.querySelectorAll("[data-kind]").forEach((chip) => {
      chip.classList.toggle("is-active", chip.dataset.kind === key);
      chip.setAttribute("aria-pressed", chip.dataset.kind === key);
    });
    renderForm($("#basics-form"), key, known[key] || []);
  };
  host.querySelectorAll("[data-kind]").forEach((chip) => {
    chip.onclick = () => choose(chip.dataset.kind);
  });
  if (kind) choose(kind);
}

const colorNames = (garment) => (garment.colors || []).map((c) => colorLabel(c.name)).join(", ");

function renderForm(form, kind, pieces) {
  const retired = pieces.filter((g) => g.status === "retired");
  const present = pieces.filter((g) => g.status !== "retired");
  form.innerHTML = `
    ${present.length ? `<p class="muted">${escapeHtml(t("basics.present", {
      pieces: present.map((g) => `${garmentName(g)} (${colorNames(g)})`).join(", ") }))}</p>` : ""}
    ${retired.length ? `
      <h3 class="group-title">${t("basics.retired")}</h3>
      ${retired.map((g) => `
        <div class="setting-row"><span>${escapeHtml(garmentName(g))} (${escapeHtml(colorNames(g))})</span>
          <button class="btn btn-tinted btn-compact" data-reuse="${g.id}">${t("basics.reuse")}</button></div>`).join("")}
      <h3 class="group-title">${t("basics.new")}</h3>` : ""}
    ${kind === "other" ? `
      <p class="basics-label">${t("detail.category")}</p>
      <div class="chips chips-wrap">
        ${CATEGORIES.map((key) => `<button class="chip" data-category="${key}">${t(`category.${key}`)}</button>`).join("")}
      </div>
      <p class="basics-label">${t("detail.name")}</p>
      <input class="list-input" id="basics-name" maxlength="60" placeholder="${t("basics.name_hint")}">` : ""}
    <p class="basics-label">${t(kind === "other" ? "detail.colors" : "basics.color")}</p>
    <div class="basics-colors">
      ${COLORS.map((key) => `
        <button class="chip basics-color" data-color="${key}">
          <span class="swatch" style="background:${MORE_SWATCHES[key] || COLOR_SWATCHES[key]}"></span>${t(`color.${key}`)}</button>`).join("")}
    </div>
    ${kind === "tights" ? `
      <p class="basics-label">${t("basics.thickness")}</p>
      <div class="chips chips-wrap">
        ${THICKNESS.map((n) => `<button class="chip" data-warmth="${n}">${t(`thickness.${n}`)}</button>`).join("")}
      </div>
      <p class="muted" id="basics-thin" hidden>${t("basics.thin")}</p>` : ""}
    <label class="btn btn-quiet btn-compact basics-photo">
      <input type="file" accept="image/*" id="basics-photo" hidden>
      <span id="basics-photo-label">${t("basics.photo")}</span></label>
    <button class="btn btn-filled" id="basics-add"></button>`;

  const chosen = new Set(["black"]);
  let warmth = 3;
  let photo = null;
  let category = null;
  const other = kind === "other";
  const refresh = () => {
    form.querySelectorAll("[data-color]").forEach((chip) => {
      chip.classList.toggle("is-active", chosen.has(chip.dataset.color));
      chip.setAttribute("aria-pressed", chosen.has(chip.dataset.color));
    });
    form.querySelectorAll("[data-warmth]").forEach((chip) => {
      chip.classList.toggle("is-active", Number(chip.dataset.warmth) === warmth);
      chip.setAttribute("aria-pressed", Number(chip.dataset.warmth) === warmth);
    });
    form.querySelectorAll("[data-category]").forEach((chip) => {
      chip.classList.toggle("is-active", chip.dataset.category === category);
      chip.setAttribute("aria-pressed", chip.dataset.category === category);
    });
    if ($("#basics-thin")) $("#basics-thin").hidden = warmth !== 2;
    // One photo cannot show several pieces.
    form.querySelector(".basics-photo").hidden = !other && chosen.size !== 1;
    $("#basics-photo-label").textContent = photo ? t("basics.photo_chosen") : t("basics.photo");
    $("#basics-add").disabled = !chosen.size || (other && !category);
    $("#basics-add").textContent = chosen.size > 1 && !other
      ? t("basics.add_many", { count: chosen.size }) : t("basics.add");
  };
  form.querySelectorAll("[data-color]").forEach((chip) => {
    chip.onclick = () => {
      if (!chosen.delete(chip.dataset.color)) {
        // The colours of one piece, at most three; of the basics, one piece each.
        if (other && chosen.size === 3) { toast(t("basics.max_colors")); return; }
        chosen.add(chip.dataset.color);
      }
      refresh();
    };
  });
  form.querySelectorAll("[data-category]").forEach((chip) => {
    chip.onclick = () => { category = chip.dataset.category; refresh(); };
  });
  form.querySelectorAll("[data-warmth]").forEach((chip) => {
    chip.onclick = () => { warmth = Number(chip.dataset.warmth); refresh(); };
  });
  $("#basics-photo").onchange = (event) => { photo = event.target.files[0] || null; refresh(); };
  form.querySelectorAll("[data-reuse]").forEach((button) => {
    button.onclick = async () => {
      button.disabled = true;
      const piece = retired.find((g) => g.id === Number(button.dataset.reuse));
      try {
        await api(`/api/garments/${piece.id}`, {
          method: "PATCH", body: JSON.stringify({ status: "active" }) });
      } catch (error) { toast(error.message); button.disabled = false; return; }
      finish(kind, piece.warmth);
    };
  });
  $("#basics-add").onclick = async (event) => {
    event.currentTarget.disabled = true;
    if (other) {
      try {
        const created = await addOther(category, $("#basics-name").value.trim(), [...chosen]);
        if (photo) await addPhoto(created.id, photo);
        closeModal();
        toast(t("basics.done_other"), 4000);
        openSheet(created.id);
        loadGarments();
      } catch (error) { toast(error.message); refresh(); }
      return;
    }
    try {
      const { ids } = await api("/api/basics", {
        method: "POST", body: JSON.stringify({ kind, colors: [...chosen], warmth, lang }) });
      if (photo && ids.length === 1) await addPhoto(ids[0], photo);
    } catch (error) { toast(error.message); refresh(); return; }
    finish(kind, warmth);
  };
  refresh();
}

/* The piece is saved already, so a photo that fails is only worth a message. */
async function addPhoto(id, photo) {
  const form = new FormData();
  form.append("photo", photo, photo.name || "photo.jpg");
  try { await api(`/api/garments/${id}/photo`, { method: "PUT", body: form }); }
  catch (error) { toast(error.message); }
}

function finish(kind, warmth) {
  closeModal();
  toast(t(kind === "tights" && warmth > 2 ? "basics.done_tights" : "basics.done"), 4000);
  loadGarments();
}

/* Warmth and dress code start in the middle; the sheet that opens next has them all. */
const addOther = (category, name, colors) => api("/api/garments/manual", {
  method: "POST",
  body: JSON.stringify({
    category, subcategory: name || t(`category.${category}`), pattern: "solid",
    colors: colors.map((key) => ({ name: key, hex: MORE_SWATCHES[key] || COLOR_SWATCHES[key] })),
    warmth: 3, formality: 3,
  }),
});
