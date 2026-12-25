/* The second look: duplicates and doubtful warmth values, started by the wearer. */

import { lang, t } from "/static/i18n.js";
import {
  $, api, escapeHtml, garmentName, openModal, photoUrl, state, toast
} from "/static/js/core.js";
import {
  loadGarments
} from "/static/js/wardrobe.js";

/* ------------------------------------------------------------ Second look */

const photo = (garment) =>
  `<span class="queue-thumb" style="background-image:url('${photoUrl(garment)}')"></span>`;

export function openCheck() {
  const host = openModal(`
    <h2 class="picker-title">${t("check.title")}</h2>
    <p class="muted" id="check-status">${t("check.intro")}</p>
    <div class="queue check-list" id="check-list"></div>
    <button class="btn btn-filled" id="check-start">${t("check.start")}</button>`, t("sheet.done"));
  host.querySelector("#check-start").onclick = (event) => {
    event.target.remove();
    runCheck(host).catch((error) => { status(host, error.message); });
  };
}

const status = (host, text) => {
  const line = host.querySelector("#check-status");
  if (line) line.textContent = text;
};

async function runCheck(host) {
  status(host, t("check.running", { done: 0, total: "…" }));
  const list = host.querySelector("#check-list");
  const { duplicates, parts } = await api("/api/check");
  duplicates.forEach((group) => addDuplicate(list, group));
  const failed = await askParts(host, list, parts.map((_, index) => index));
  finish(host, list, failed);
}

// One after the other: Gemini allows only a few questions per minute.
async function askParts(host, list, indexes) {
  const failed = [];
  for (const [done, part] of indexes.entries()) {
    if (!list.isConnected || $("#modal").hidden) return [];  // closed in the meantime
    status(host, t("check.running", { done, total: indexes.length }));
    try {
      const { proposals } = await api(`/api/check/warmth?part=${part}&lang=${lang}`, { method: "POST" });
      proposals.forEach((proposal) => addProposal(list, proposal));
    } catch { failed.push(part); }
  }
  return failed;
}

function finish(host, list, failed) {
  if (!list.isConnected) return;
  const open = list.children.length;
  status(host, failed.length ? t("check.failed", { count: failed.length })
    : open ? t("check.found", { count: open }) : t("check.nothing"));
  if (!failed.length) return;
  const retry = document.createElement("button");
  retry.className = "btn btn-tinted";
  retry.textContent = t("outfit.retry");
  list.after(retry);
  retry.onclick = async () => {
    retry.remove();
    finish(host, list, await askParts(host, list, failed));
  };
}

/* One finding with two answers; `yes` and `no` do the work, then the row says so. */
function addRow(list, { photos, title, text, yes, no }) {
  const row = document.createElement("div");
  row.className = "queue-row check-row";
  row.innerHTML = `
    <div class="check-photos">${photos}</div>
    <div class="queue-text">
      <div class="queue-name">${escapeHtml(title)}</div>
      <div class="queue-state">${escapeHtml(text)}</div>
      <div class="check-actions">
        <button class="btn btn-tinted btn-compact">${yes.label}</button>
        <button class="btn btn-plain btn-compact">${no.label}</button>
      </div>
    </div>`;
  const actions = row.querySelector(".check-actions");
  [yes, no].forEach((answer, index) => {
    actions.children[index].onclick = async () => {
      actions.querySelectorAll("button").forEach((button) => { button.disabled = true; });
      try {
        await answer.run();
        actions.innerHTML = `<span class="queue-state queue-ok">${escapeHtml(answer.done)}</span>`;
        if (index === 0) loadGarments();
      } catch (error) {
        toast(error.message);
        actions.querySelectorAll("button").forEach((button) => { button.disabled = false; });
      }
    };
  });
  list.append(row);
}

const keep = (change) => api("/api/check/kept", { method: "PUT", body: JSON.stringify(change) });

function addDuplicate(list, group) {
  const [first, ...others] = group;
  addRow(list, {
    photos: group.slice(0, 2).map(photo).join(""),
    title: garmentName(first),
    text: t("check.duplicate", { count: group.length }),
    yes: {
      label: t("check.delete_one"), done: t("toast.deleted"),
      run: async () => {
        for (const garment of others) await api(`/api/garments/${garment.id}`, { method: "DELETE" });
      },
    },
    no: {
      label: t("check.own_both"), done: t("check.kept"),
      run: () => keep({ garment_ids: group.map((garment) => garment.id), duplicate: true }),
    },
  });
}

function addProposal(list, proposal) {
  const level = (warmth) => `${warmth} (${t(`warmth.${warmth}`)})`;
  addRow(list, {
    photos: photo(proposal),
    title: garmentName(proposal),
    text: t("check.warmth", { from: level(proposal.warmth), to: level(proposal.proposed) })
      + ` ${proposal.reason}`,
    yes: {
      label: t("check.accept", { warmth: proposal.proposed }), done: t("check.changed"),
      run: () => api(`/api/garments/${proposal.id}`, {
        method: "PATCH", body: JSON.stringify({ warmth: proposal.proposed }),
      }),
    },
    no: {
      label: t("check.keep", { warmth: proposal.warmth }), done: t("check.kept"),
      run: () => keep({ garment_ids: [proposal.id], warmth: proposal.proposed }),
    },
  });
}
