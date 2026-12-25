/* Scanning: uploads, the queue, the webcam and garments without a photo. */

import { lang, t } from "/static/i18n.js";
import {
  $, api, escapeHtml, garmentName, state, toast
} from "/static/js/core.js";
import {
  openSheet
} from "/static/js/sheet.js";
import {
  loadGarments, schedulePoll
} from "/static/js/wardrobe.js";

/* ------------------------------------------------------------------- Scan */

async function upload(entry, file, again = false) {
  entry.state = "uploading";
  renderQueue();
  try {
    const form = new FormData();
    form.append("photo", file, file.name || "capture.jpg");
    // Pass the language: Gemini phrases the name and colour names in it.
    const result = await api(`/api/garments?lang=${lang}${again ? "&again=true" : ""}`,
      { method: "POST", body: form });
    entry.id = result.id;
    entry.state = result.duplicate_of ? "duplicate" : "extracting";
    entry.garment = result.duplicate_of;
    entry.again = result.duplicate_of ? () => upload(entry, file, true).then(schedulePoll) : null;
  } catch (error) {
    entry.state = "error";
    entry.error = error.message;
  }
  renderQueue();
}

export async function uploadFiles(files) {
  for (const file of files) {
    const entry = {
      name: file.name || t("queue.capture"),
      state: "uploading",
      preview: URL.createObjectURL(file),
      id: null,
    };
    state.queue.unshift(entry);
    await upload(entry, file);
  }
  schedulePoll();
  if (state.tab !== "scan") loadGarments();
}

export async function refreshQueue() {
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

export function renderQueue() {
  $("#queue-title").hidden = state.queue.length === 0;
  $("#queue").innerHTML = state.queue.map((entry, index) => {
    const label = entry.garment?.category ? garmentName(entry.garment) : entry.name;
    const status = entry.state === "error"
      ? `<span class="queue-state queue-err">${escapeHtml(entry.error || t("queue.error"))}</span>`
      : entry.state === "done"
        ? `<span class="queue-state queue-ok">${t("queue.done")}</span>`
        : entry.state === "duplicate"
          ? `<span class="queue-state">${t("queue.duplicate")}</span>
             <button class="link" data-again="${index}">${t("queue.again")}</button>`
        : `<span class="queue-state">${t(`queue.${entry.state}`)}</span>`;
    const indicator = entry.state === "uploading" || entry.state === "extracting"
      ? `<div class="spinner"></div>`
      : entry.state === "done" || entry.state === "duplicate"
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
  $("#queue").querySelectorAll("[data-again]").forEach((button) => {
    button.onclick = () => state.queue[Number(button.dataset.again)].again();
  });
}

export let stream = null;
export async function startCamera() {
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

export function stopCamera() {
  stream?.getTracks().forEach((track) => track.stop());
  stream = null;
  $("#camera").hidden = true;
  $("#dropzone").style.display = "";
}

export function shoot() {
  const video = $("#video");
  const canvas = document.createElement("canvas");
  canvas.width = video.videoWidth;
  canvas.height = video.videoHeight;
  canvas.getContext("2d").drawImage(video, 0, 0);
  canvas.toBlob((blob) => {
    uploadFiles([new File([blob], `capture-${Date.now()}.jpg`, { type: "image/jpeg" })]);
  }, "image/jpeg", 0.92);
}
