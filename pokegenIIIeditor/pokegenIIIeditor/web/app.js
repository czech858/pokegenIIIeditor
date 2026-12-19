/* pokegenIIIeditor frontend - no framework, no build step. */
"use strict";

/* ------------------------------------------------------------------ state */
const state = {
  boot: null,
  species: [],
  selected: null,
  detail: null,
  movesDetail: null,
  evoDetail: null,
  enc: { groups: [], group: 0, map: 0, detail: null },
  trainers: [],
  trainerSelected: null,
  trainerDetail: null,
  abilities: { list: [], selected: null, detail: null, scripts: {}, scriptSelected: null },
  scripts: { symbols: null, lists: [], listId: null, detail: null,
             suggestions: [], suggestIndex: 0, tokenStart: 0 },
  maps: { list: [], routes: [], selected: null, detail: null, routesOnly: false },
};

/* ---------------------------------------------------------------- helpers */
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
const esc = (s) => String(s ?? "").replace(/[&<>"']/g,
  (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

function toast(msg, kind = "") {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast show " + kind;
  clearTimeout(toast._t);
  toast._t = setTimeout(() => { t.className = "toast"; }, 4200);
}

async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...opts,
  });
  let data = null;
  const text = await res.text();
  try { data = text ? JSON.parse(text) : null; } catch (e) { /* non-json */ }
  if (!res.ok) throw new Error((data && data.error) || text || `HTTP ${res.status}`);
  return data;
}

const post = (path, body) => api(path, { method: "POST", body: JSON.stringify(body || {}) });

function constGroup(id) {
  return (state.boot.constants.find((g) => g.id === id) || { items: [] });
}

function selectableSpecies() {
  return constGroup("species").items.filter((i) =>
    i.value !== null && i.name !== "SPECIES_NONE" && i.name !== "SPECIES_EGG" &&
    !i.name.startsWith("SPECIES_OLD_UNOWN"));
}

function options(items, selected, blank = null) {
  let html = "";
  if (blank !== null) html += `<option value="">${esc(blank)}</option>`;
  for (const it of items) {
    const sel = it.name === selected ? " selected" : "";
    html += `<option value="${esc(it.name)}"${sel}>${esc(it.name)}</option>`;
  }
  return html;
}

function datalist(id, items) {
  return `<datalist id="${id}">${items.map((i) => `<option value="${esc(i.name)}">`).join("")}</datalist>`;
}

function listValue(value) {
  if (!value) return [];
  let v = String(value).trim();
  if (v.startsWith("{") && v.endsWith("}")) v = v.slice(1, -1);
  return v.split(",").map((s) => s.trim()).filter(Boolean);
}

function spriteUrl(constName, asset) {
  return `/api/sprite/${encodeURIComponent(constName)}/${encodeURIComponent(asset)}`;
}

function readFileBase64(file) {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => {
      const bytes = new Uint8Array(r.result);
      let bin = "";
      const chunk = 0x8000;
      for (let i = 0; i < bytes.length; i += chunk) {
        bin += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
      }
      resolve(btoa(bin));
    };
    r.onerror = () => reject(new Error("could not read file"));
    r.readAsArrayBuffer(file);
  });
}

/* ------------------------------------------------------------------ modal */
function openModal(html) {
  $("#modal-root").innerHTML =
    `<div class="modal-backdrop"><div class="modal">${html}</div></div>`;
}
function closeModal() { $("#modal-root").innerHTML = ""; }
document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeModal(); });
document.addEventListener("click", (e) => {
  if (e.target.classList.contains("modal-backdrop")) closeModal();
});

/* ------------------------------------------------------------------- tabs */
function showTab(name) {
  $$("nav button").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  $$(".tab").forEach((t) => t.classList.toggle("active", t.id === `tab-${name}`));
  if (name === "maps" && !state.maps.list.length) initMaps().catch((e) => toast(e.message, "error"));
  if (name === "abilities" && !state.abilities.list.length) initAbilities().catch((e) => toast(e.message, "error"));
  if (name === "scripts" && !state.scripts.lists.length) initScripts().catch((e) => toast(e.message, "error"));
}
$$("nav button").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));

/* ============================================================== POKÉMON */
function renderSpeciesList() {
  const q = ($("#species-search").value || "").toLowerCase();
  const list = state.species.filter((s) =>
    !q || s.name.toLowerCase().includes(q) || s.const.toLowerCase().includes(q));
  $("#species-list").innerHTML = list.map((s) => `
    <li data-const="${esc(s.const)}" class="${s.const === state.selected ? "active" : ""}">
      <span class="dexno">#${s.id ?? "?"}</span>
      <span>${esc(s.name)}</span>
      <span class="tiny-types">${esc(listValue(s.types).join("/").replaceAll("TYPE_", ""))}</span>
    </li>`).join("") || `<li class="muted">No matches</li>`;
  $$("#species-list li[data-const]").forEach((li) =>
    li.addEventListener("click", () => selectSpecies(li.dataset.const)));
}

async function selectSpecies(constName) {
  state.selected = constName;
  renderSpeciesList();
  $("#species-detail").innerHTML = `<p class="muted">Loading ${esc(constName)}…</p>`;
  try {
    const [detail, moves, evos] = await Promise.all([
      api(`/api/species/${encodeURIComponent(constName)}`),
      api(`/api/species/${encodeURIComponent(constName)}/moves`),
      api(`/api/species/${encodeURIComponent(constName)}/evolutions`),
    ]);
    state.detail = detail;
    state.movesDetail = moves;
    state.evoDetail = evos;
    renderSpeciesDetail();
  } catch (e) {
    toast(e.message, "error");
  }
}

function field(label, input, hint = "") {
  return `<label class="field">${esc(label)}${input}${hint ? `<span class="muted">${esc(hint)}</span>` : ""}</label>`;
}

function numField(name, label, value, min = 0, max = 255) {
  const raw = value ?? "";
  if (/^-?\d+$/.test(String(raw))) {
    return field(label, `<input type="number" min="${min}" max="${max}" value="${esc(raw)}" data-field="${name}">`);
  }
  return field(label, `<input class="mono" value="${esc(raw)}" data-field="${name}" placeholder="(unset)">`);
}

function statRow(name, label, value) {
  const v = parseInt(value, 10) || 0;
  const input = /^-?\d+$/.test(String(value ?? ""))
    ? `<input type="number" min="1" max="255" value="${esc(value)}" data-field="${name}" style="width:82px">`
    : `<input class="mono" value="${esc(value ?? "")}" data-field="${name}" style="width:82px">`;
  return `<div class="row" style="gap:8px">
    <span style="width:64px" class="muted">${label}</span>
    ${input}
    <div class="statbar" style="flex:1"><span style="width:${Math.min(100, (v / 255) * 100)}%"></span></div>
  </div>`;
}

function createBtn(group, target) {
  const spec = state.boot && state.boot.creators && state.boot.creators[group];
  if (!spec) return "";
  return ` <button type="button" class="small create-const" data-create-group="${group}"
    data-create-target="${esc(target)}" title="Create a new ${esc(group.replaceAll("_", " "))} entry">＋</button>`;
}

function speciesOptions(selected, blank = null) {
  return options(selectableSpecies(), selected, blank);
}

function optionValues(group, selected) {
  return options(constGroup(group).items, selected);
}

function renderSpeciesDetail() {
  const d = state.detail;
  if (!d) return;
  const types = listValue(d.fields.types);
  const abilities = listValue(d.fields.abilities);
  const eggGroups = listValue(d.fields.eggGroups);
  const bst = ["baseHP", "baseAttack", "baseDefense", "baseSpeed", "baseSpAttack", "baseSpDefense"]
    .reduce((a, k) => a + (parseInt(d.fields[k], 10) || 0), 0);
  const typeOpts = (sel) => options(constGroup("types").items, sel);
  const spriteCards = [
    ["front", "Front"], ["anim_front", "Anim front"], ["back", "Back"],
    ["icon", "Icon", "icon"], ["footprint", "Footprint", "small"],
  ].map(([asset, label, cls]) => `
    <div class="sprite-card">
      <img class="${cls || ""}" src="${spriteUrl(d.const, asset)}" alt="${label}"
           onerror="this.style.visibility='hidden'">
      <div class="name">${label}</div>
    </div>`).join("");

  const detail = d.assets || {};
  const assets = ["front", "anim_front", "back", "icon", "footprint", "normal_pal", "shiny_pal"];
  const specText = (a) => {
    const s = { front: "64×64", anim_front: "64×128", back: "64×64", icon: "32×64", footprint: "16×16" }[a] || "JASC-PAL 16 colours";
    return s;
  };
  const uploadRows = assets.map((a) => {
    const info = (detail && detail[a]) || {};
    const isPal = a.endsWith("_pal");
    const preview = isPal
      ? `<div class="pal-preview" data-pal="${spriteUrl(d.const, a)}"></div>`
      : `<img width="32" height="32" src="${spriteUrl(d.const, a)}" onerror="this.style.visibility='hidden'">`;
    return `<div class="upload-row" data-asset="${a}">
      ${preview}
      <span class="asset-name">${esc(a.replaceAll("_", " "))}</span>
      <span class="asset-path">${esc(info.path || "not linked")} <span class="badge">${specText(a)}</span>${info.writable === false ? ' <span class="badge warn">generated</span>' : ""}</span>
      <input type="file" data-file="${a}" accept="${isPal ? ".pal,text/plain" : ".png,image/png"}" ${info.writable === false ? "disabled" : ""}>
      <button class="small" data-upload="${a}" ${info.writable === false ? "disabled" : ""}>Upload</button>
    </div>`;
  }).join("");

  const genderPresets = ["PERCENT_FEMALE(12.5)", "PERCENT_FEMALE(25)", "PERCENT_FEMALE(50)",
    "PERCENT_FEMALE(75)", "PERCENT_FEMALE(87.5)", "MON_MALE", "MON_FEMALE", "MON_GENDERLESS"];
  const gender = d.fields.genderRatio || "";
  const genderOpts = genderPresets.map((g) =>
    `<option value="${esc(g)}"${g === gender ? " selected" : ""}>${esc(g)}</option>`).join("") +
    (!genderPresets.includes(gender) ? `<option value="${esc(gender)}" selected>${esc(gender)} (custom)</option>` : "") +
    `<option value="__custom">custom…</option>`;

  $("#species-detail").innerHTML = `
  <div class="detail-head">
    <h2>${esc(d.display_name)}</h2>
    <span class="const">${esc(d.const)} · id ${d.dex_id ?? "?"}</span>
    <span class="badge ok">BST ${bst}</span>
    <div class="spacer"></div>
    <button id="save-species" class="primary">Save changes</button>
  </div>

  <div class="sprites">${spriteCards}</div>

  <div class="panel">
    <h2>Identity & Pokédex</h2>
    <div class="grid">
      ${field("Display name (max 10)", `<input id="sp-name" maxlength="10" value="${esc(d.display_name)}">`)}
      ${field("National Dex mapping", `<div class="row"><select id="sp-national">${options(constGroup("national_dex").items.filter((i) => i.name !== "NATIONAL_DEX_NONE"), d.table_values.national_dex)}</select>${createBtn("national_dex", "sp-national")}</div>`)}
      ${field("Hoenn Dex mapping", `<div class="row"><select id="sp-hoenn"><option value="HOENN_DEX_NONE"${!d.table_values.hoenn_dex || d.table_values.hoenn_dex === "HOENN_DEX_NONE" ? " selected" : ""}>HOENN_DEX_NONE</option>${options(constGroup("hoenn_dex").items.filter((i) => i.name !== "HOENN_DEX_NONE"), d.table_values.hoenn_dex)}</select>${createBtn("hoenn_dex", "sp-hoenn")}</div>`)}
      ${field("Cry id", `<input id="sp-cry" type="number" min="0" max="999" value="${esc(d.table_values.cry)}">`)}
      ${field("Level-up learnset", `<input value="${esc(d.learnset || "")}" readonly class="mono">`, "shared with the template species")}
    </div>
  </div>

  <div class="panel">
    <h2>Stats</h2>
    <div class="grid-2">
      ${statRow("baseHP", "HP", d.fields.baseHP)}
      ${statRow("baseAttack", "Attack", d.fields.baseAttack)}
      ${statRow("baseDefense", "Defense", d.fields.baseDefense)}
      ${statRow("baseSpeed", "Speed", d.fields.baseSpeed)}
      ${statRow("baseSpAttack", "Sp. Atk", d.fields.baseSpAttack)}
      ${statRow("baseSpDefense", "Sp. Def", d.fields.baseSpDefense)}
    </div>
  </div>

  <div class="panel">
    <h2>Types, abilities, items</h2>
    <div class="grid">
      ${field("Type 1", `<div class="row"><select data-field="type1">${typeOpts(types[0])}</select>${createBtn("types", "type1")}</div>`)}
      ${field("Type 2", `<div class="row"><select data-field="type2">${typeOpts(types[1])}</select>${createBtn("types", "type2")}</div>`)}
      ${field("Ability 1", `<div class="row"><select data-field="ability1">${options(constGroup("abilities").items, abilities[0])}</select>${createBtn("abilities", "ability1")}</div>`)}
      ${field("Ability 2", `<div class="row"><select data-field="ability2">${options(constGroup("abilities").items, abilities[1])}</select>${createBtn("abilities", "ability2")}</div>`)}
      ${field("Common item", `<div class="row"><input list="dl-items" value="${esc(d.fields.itemCommon)}" data-field="itemCommon">${createBtn("items", "itemCommon")}</div>`)}
      ${field("Rare item", `<div class="row"><input list="dl-items" value="${esc(d.fields.itemRare)}" data-field="itemRare">${createBtn("items", "itemRare")}</div>`)}
    </div>
    ${datalist("dl-items", constGroup("items").items)}
  </div>

  <div class="panel">
    <h2>Breeding & misc</h2>
    <div class="grid">
      ${numField("catchRate", "Catch rate", d.fields.catchRate)}
      ${numField("expYield", "Exp yield", d.fields.expYield)}
      ${numField("eggCycles", "Egg cycles", d.fields.eggCycles)}
      ${numField("friendship", "Friendship", d.fields.friendship)}
      ${numField("safariZoneFleeRate", "Safari flee rate", d.fields.safariZoneFleeRate, 0, 255)}
      ${field("Gender ratio", `<select data-field="genderRatio">${genderOpts}</select>`)}
      ${field("Growth rate", `<div class="row"><select data-field="growthRate">${options(constGroup("growth_rates").items, d.fields.growthRate)}</select>${createBtn("growth_rates", "growthRate")}</div>`)}
      ${field("Egg group 1", `<div class="row"><select data-field="egg1">${options(constGroup("egg_groups").items, eggGroups[0])}</select>${createBtn("egg_groups", "egg1")}</div>`)}
      ${field("Egg group 2", `<div class="row"><select data-field="egg2">${options(constGroup("egg_groups").items, eggGroups[1])}</select>${createBtn("egg_groups", "egg2")}</div>`)}
      ${field("Body color", `<div class="row"><select data-field="bodyColor">${options(constGroup("body_colors").items, d.fields.bodyColor)}</select>${createBtn("body_colors", "bodyColor")}</div>`)}
      ${field("No flip", `<select data-field="noFlip"><option${d.fields.noFlip === "FALSE" ? " selected" : ""}>FALSE</option><option${d.fields.noFlip === "TRUE" ? " selected" : ""}>TRUE</option></select>`)}
    </div>
    <h3>EV yields</h3>
    <div class="grid">
      ${["HP", "Attack", "Defense", "Speed", "SpAttack", "SpDefense"].map((k) => {
        const raw = d.fields[`evYield_${k}`] ?? "";
        const v = parseInt(raw, 10) || 0;
        const input = /^\d+$/.test(String(raw))
          ? `<select data-field="evYield_${k}">${[0,1,2,3].map((n) => `<option${n === v ? " selected" : ""}>${n}</option>`).join("")}</select>`
          : `<input class="mono" data-field="evYield_${k}" value="${esc(raw)}" placeholder="(unset)">`;
        return field(k, input);
      }).join("")}
    </div>
  </div>

  ${renderEvolutionPanel()}
  ${renderMovePoolPanel()}

  <div class="panel">
    <h2>Sprites</h2>
    <p class="muted">PNGs must be indexed/≤16 colours with GBA dimensions (they are converted automatically when possible). Palettes are JASC-PAL with 16 colours.</p>
    ${uploadRows}
    <div class="row" style="margin-top:12px">
      <label class="field" style="flex:1">Copy all sprites from
        <select id="copy-source">${options(state.species, null, "choose species…")}</select>
      </label>
      <button id="copy-sprites">Copy sprites</button>
    </div>
  </div>`;

  $$("#species-detail [data-upload]").forEach((btn) =>
    btn.addEventListener("click", () => uploadSprite(btn.dataset.upload)));
  $("#copy-sprites").addEventListener("click", copySprites);
  $("#save-species").addEventListener("click", saveSpecies);
  $$("#species-detail .create-const").forEach((btn) =>
    btn.addEventListener("click", () => openCreator(btn.dataset.createGroup, btn.dataset.createTarget)));
  bindEvolutionHandlers();
  bindMovePoolHandlers();
  loadPalettePreviews();
}

async function loadPalettePreviews() {
  for (const el of $$(".pal-preview[data-pal]")) {
    try {
      const res = await fetch(el.dataset.pal);
      const text = await res.text();
      const lines = text.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
      const colors = lines.slice(3).map((l) => l.split(/\s+/).slice(0, 3).map(Number));
      el.innerHTML = colors.map(([r, g, b]) =>
        `<span style="background:rgb(${r},${g},${b})" title="${r} ${g} ${b}"></span>`).join("");
    } catch (e) { /* ignore */ }
  }
}

/* ------------------------------------------------------- evolutions */
function renderEvolutionPanel() {
  const e = state.evoDetail;
  if (!e) return "";
  const kindOf = (m) => (e.methods.find((x) => x.name === m) || {}).param || "none";
  const methodItems = [{ name: "EVO_NONE" }, ...e.methods];
  const rows = e.slots.map((s, i) => {
    const kind = kindOf(s.method);
    return `<tr data-evo-slot="${i}">
      <td>${i + 1}</td>
      <td><select data-evo-method>${options(methodItems, s.method)}</select></td>
      <td><input data-evo-param value="${esc(s.param)}" ${kind === "none" ? "disabled" : ""}
            placeholder="${esc(kind)}" ${kind === "item" ? 'list="dl-items"' : ""}
            ${kind === "level" || kind === "beauty" ? 'type="number"' : ""} style="width:130px"></td>
      <td><select data-evo-target>${speciesOptions(s.target, "(none)")}</select></td>
      <td><button class="small" data-save-evo>Save</button></td>
    </tr>`;
  }).join("");
  return `<div class="panel">
    <h2>Evolutions <span class="badge">${e.max_slots} slots</span></h2>
    <p class="muted">Empty slots use method EVO_NONE. Item methods use ITEM_ constants; level methods use a level.</p>
    <table><thead><tr><th>#</th><th>Method</th><th>Param</th><th>Target</th><th></th></tr></thead>
      <tbody>${rows}</tbody></table>
  </div>`;
}

function bindEvolutionHandlers() {
  $$("#species-detail [data-evo-slot]").forEach((tr) => {
    const sel = $("[data-evo-method]", tr);
    sel.addEventListener("change", () => {
      const e = state.evoDetail;
      const kind = (e.methods.find((x) => x.name === sel.value) || {}).param || "none";
      const inp = $("[data-evo-param]", tr);
      inp.disabled = kind === "none";
      inp.placeholder = kind;
      inp.type = (kind === "level" || kind === "beauty") ? "number" : "text";
      if (kind === "item") inp.setAttribute("list", "dl-items");
      else inp.removeAttribute("list");
    });
    $("[data-save-evo]", tr).addEventListener("click", () => saveEvolutionSlot(Number(tr.dataset.evoSlot), tr));
  });
}

async function saveEvolutionSlot(slot, tr) {
  const body = {
    slot,
    method: $("[data-evo-method]", tr).value,
    param: $("[data-evo-param]", tr).value || "0",
    target: $("[data-evo-target]", tr).value || "SPECIES_NONE",
  };
  try {
    state.evoDetail = await post(`/api/species/${encodeURIComponent(state.selected)}/evolutions`, body);
    renderSpeciesDetail();
    toast("Evolution saved", "ok");
  } catch (e) { toast(e.message, "error"); }
}

/* ------------------------------------------------------- move pool */
function moveOptions(selected) {
  return options(constGroup("moves").items, selected, "(none)");
}

function levelRowHtml(r = { level: 1, move: "MOVE_NONE" }) {
  return `<tr data-lvl-row>
    <td><input type="number" min="1" max="100" value="${esc(r.level)}" data-lvl-level style="width:80px"></td>
    <td><select data-lvl-move>${moveOptions(r.move)}</select></td>
    <td><button class="small danger" data-remove-lvl>Remove</button></td>
  </tr>`;
}

function eggRowHtml(move = "MOVE_NONE") {
  return `<div class="row" data-egg-row style="margin-bottom:6px">
    <select data-egg-move style="flex:1">${moveOptions(move)}</select>
    <button class="small danger" data-remove-egg>Remove</button>
  </div>`;
}

function renderMovePoolPanel() {
  const m = state.movesDetail;
  if (!m) return "";
  const lvlRows = m.level_up.rows.map(levelRowHtml).join("");
  const tmhm = m.tmhm_options.map((mv) => `
    <label class="check"><input type="checkbox" data-tmhm="${mv}" ${m.tmhm.includes(mv) ? "checked" : ""}>
      ${esc(mv.replace("MOVE_", ""))}</label>`).join("");
  const tutor = m.tutor_options.map((mv) => `
    <label class="check"><input type="checkbox" data-tutor="${mv}" ${m.tutor.includes(mv) ? "checked" : ""}>
      ${esc(mv.replace("MOVE_", ""))}</label>`).join("");
  const eggRows = m.egg.map((mv) => eggRowHtml(mv)).join("");
  return `<div class="panel">
    <div class="row"><h2 style="margin:0">Move pool</h2><div class="spacer"></div>
      <button class="small create-const" data-create-group="moves" data-create-target="">＋ New move</button>
    </div>
    <details open>
      <summary><strong>Level-up</strong>
        <span class="muted">${esc(m.level_up.symbol || "")}${m.level_up.shared_by > 1 ? ` · shared by ${m.level_up.shared_by} species (editing forks it)` : ""}</span>
      </summary>
      <table><thead><tr><th>Level</th><th>Move</th><th></th></tr></thead><tbody id="lvl-rows">${lvlRows}</tbody></table>
      <div class="row" style="margin-top:8px">
        <button id="add-lvl-row">＋ Move</button><div class="spacer"></div>
        <button id="save-lvl" class="primary">Save level-up moves</button>
      </div>
    </details>
    <details>
      <summary><strong>TM/HM</strong> <span class="muted">${m.tmhm.length}/${m.tmhm_options.length}</span></summary>
      <div class="check-grid">${tmhm}</div>
      <button id="save-tmhm" class="primary" style="margin-top:8px">Save TM/HM moves</button>
    </details>
    <details>
      <summary><strong>Tutor</strong> <span class="muted">${m.tutor.length}/${m.tutor_options.length}</span></summary>
      <div class="check-grid">${tutor}</div>
      <button id="save-tutor" class="primary" style="margin-top:8px">Save tutor moves</button>
    </details>
    <details>
      <summary><strong>Egg moves</strong> <span class="muted">${m.egg.length}</span></summary>
      <div id="egg-rows">${eggRows}</div>
      <div class="row" style="margin-top:8px">
        <button id="add-egg-row">＋ Move</button><div class="spacer"></div>
        <button id="save-egg" class="primary">Save egg moves</button>
      </div>
    </details>
  </div>`;
}

function bindRemoveHandlers(root = document) {
  $$("[data-remove-lvl]", root).forEach((b) => b.onclick = () => b.closest("tr").remove());
  $$("[data-remove-egg]", root).forEach((b) => b.onclick = () => b.closest("[data-egg-row]").remove());
}

function bindMovePoolHandlers() {
  bindRemoveHandlers($("#species-detail"));
  $("#add-lvl-row")?.addEventListener("click", () => {
    $("#lvl-rows").insertAdjacentHTML("beforeend", levelRowHtml());
    bindRemoveHandlers($("#lvl-rows"));
  });
  $("#add-egg-row")?.addEventListener("click", () => {
    $("#egg-rows").insertAdjacentHTML("beforeend", eggRowHtml());
    bindRemoveHandlers($("#egg-rows"));
  });
  $("#save-lvl")?.addEventListener("click", () => {
    const rows = $$("#lvl-rows tr").map((tr) => ({
      level: Number($("[data-lvl-level]", tr).value),
      move: $("[data-lvl-move]", tr).value,
    }));
    saveMovePool("level_up", { rows });
  });
  $("#save-tmhm")?.addEventListener("click", () => {
    saveMovePool("tmhm", { moves: $$("[data-tmhm]:checked").map((c) => c.dataset.tmhm) });
  });
  $("#save-tutor")?.addEventListener("click", () => {
    saveMovePool("tutor", { moves: $$("[data-tutor]:checked").map((c) => c.dataset.tutor) });
  });
  $("#save-egg")?.addEventListener("click", () => {
    saveMovePool("egg", { moves: $$("#egg-rows [data-egg-move]").map((s) => s.value) });
  });
}

async function saveMovePool(kind, payload) {
  try {
    state.movesDetail = await post(`/api/species/${encodeURIComponent(state.selected)}/moves`,
      { kind, ...payload });
    renderSpeciesDetail();
    toast("Move pool saved", "ok");
  } catch (e) { toast(e.message, "error"); }
}

/* ------------------------------------------------- create new constants */
function openCreator(group, target) {
  const spec = state.boot.creators && state.boot.creators[group];
  if (!spec) return;
  const fields = spec.fields.map((f) => {
    let input;
    if (f.type === "select") {
      input = `<select data-create-field="${f.name}">${options(constGroup(f.options).items, f.default, f.required ? null : "(keep template)")}</select>`;
    } else if (f.type === "species") {
      input = `<select data-create-field="${f.name}"><option value="">(none)</option>${speciesOptions(state.selected)}</select>`;
    } else if (f.type === "int") {
      input = `<input type="number" min="${f.min ?? 0}" max="${f.max ?? 255}" value="${f.default ?? ""}" data-create-field="${f.name}">`;
    } else if (f.type === "bool") {
      input = `<input type="checkbox" data-create-field="${f.name}" ${f.default ? "checked" : ""}>`;
    } else {
      input = `<input value="${esc(f.default ?? "")}" data-create-field="${f.name}">`;
    }
    return field(f.label, input, f.help);
  }).join("");
  openModal(`<h2>${esc(spec.label)}</h2>
    <p class="muted">${esc(spec.notes || "")}</p>
    <div class="grid">${fields}</div>
    <div class="row" style="margin-top:16px;justify-content:flex-end">
      <button id="create-cancel">Cancel</button>
      <button id="create-submit" class="primary">Create</button>
    </div>`);
  $("#create-cancel").onclick = closeModal;
  $("#create-submit").onclick = () => submitCreator(group, target);
  if (group === "moves") prefillMoveCreator();
  if (group === "items") prefillItemCreator();
}

async function prefillMoveCreator() {
  const tpl = document.querySelector('[data-create-field="template"]');
  if (!tpl) return;
  const fill = async () => {
    try {
      const d = await api(`/api/moves/${encodeURIComponent(tpl.value)}`);
      const set = (name, val) => {
        const el = document.querySelector(`[data-create-field="${name}"]`);
        if (el && val !== undefined && val !== null) el.value = val;
      };
      const b = d.battle || {};
      set("effect", b.effect); set("power", b.power); set("type", b.type);
      set("accuracy", b.accuracy); set("pp", b.pp);
      set("secondaryEffectChance", b.secondaryEffectChance);
      set("target", b.target); set("priority", b.priority); set("flags", b.flags);
      const c = d.contest || {};
      set("contest_effect", c.effect); set("contest_category", c.contestCategory);
      const desc = document.querySelector('[data-create-field="description"]');
      if (desc && (desc.dataset.auto === "1" || !desc.value)) {
        desc.value = `${d.name || tpl.value.replace("MOVE_", "")} attack.`;
        desc.dataset.auto = "1";
      }
    } catch (e) { /* leave blanks (template values are kept) */ }
  };
  const descEl = document.querySelector('[data-create-field="description"]');
  if (descEl) descEl.addEventListener("input", () => { descEl.dataset.auto = "0"; });
  tpl.addEventListener("change", fill);
  await fill();
}

async function prefillItemCreator() {
  const tpl = document.querySelector('[data-create-field="template"]');
  if (!tpl) return;
  const fill = async () => {
    try {
      const d = await api(`/api/items/${encodeURIComponent(tpl.value)}`);
      const set = (name, val) => {
        const el = document.querySelector(`[data-create-field="${name}"]`);
        if (!el || val === undefined || val === null || val === "") return;
        if (el.tagName === "SELECT" && ![...el.options].some((o) => o.value === String(val))) return;
        el.value = val;
      };
      const f = d.fields || {};
      for (const k of ["price", "pocket", "type", "holdEffect", "holdEffectParam",
                       "battleUsage", "secondaryId", "fieldUseFunc", "battleUseFunc"]) {
        set(k, f[k]);
      }
      const imp = document.querySelector('[data-create-field="importance"]');
      if (imp) imp.checked = String(f.importance || "0") !== "0";
      const desc = document.querySelector('[data-create-field="description"]');
      if (desc && (desc.dataset.auto === "1" || !desc.value)) {
        desc.value = d.description_text || "";
        desc.dataset.auto = "1";
      }
    } catch (e) { /* leave the template defaults */ }
  };
  const descEl = document.querySelector('[data-create-field="description"]');
  if (descEl) descEl.addEventListener("input", () => { descEl.dataset.auto = "0"; });
  tpl.addEventListener("change", fill);
  await fill();
}

async function submitCreator(group, target) {
  const payload = {};
  $$("[data-create-field]").forEach((el) => {
    payload[el.dataset.createField] = el.type === "checkbox" ? el.checked : el.value;
  });
  try {
    $("#create-submit").disabled = true;
    const res = await post(`/api/constants/${group}`, payload);
    closeModal();
    toast(res.message, "ok");
    state.boot = await api("/api/bootstrap");
    state.species = state.boot.species;
    if (state.selected) {
      state.detail = await api(`/api/species/${encodeURIComponent(state.selected)}`);
      state.movesDetail = await api(`/api/species/${encodeURIComponent(state.selected)}/moves`);
      state.evoDetail = await api(`/api/species/${encodeURIComponent(state.selected)}/evolutions`);
      renderSpeciesList();
      renderSpeciesDetail();
      const el = document.querySelector(`[data-field="${target}"]`) || document.getElementById(target);
      if (el) el.value = res.const;
    }
  } catch (e) {
    toast(e.message, "error");
    const b = $("#create-submit");
    if (b) b.disabled = false;
  }
}

function collectSpeciesFields() {
  const fields = {};
  const special = new Set(["type1", "type2", "ability1", "ability2", "egg1", "egg2"]);
  $$("#species-detail [data-field]").forEach((el) => {
    const k = el.dataset.field;
    if (special.has(k)) return;
    if (k === "genderRatio" && el.value === "__custom") return;
    fields[k] = el.value;
  });
  fields.types = `{ ${$('[data-field="type1"]').value}, ${$('[data-field="type2"]').value} }`;
  fields.abilities = `{${$('[data-field="ability1"]').value}, ${$('[data-field="ability2"]').value}}`;
  fields.eggGroups = `{ ${$('[data-field="egg1"]').value}, ${$('[data-field="egg2"]').value} }`;
  if ($('[data-field="genderRatio"]').value === "__custom") {
    const raw = prompt("Enter a gender ratio expression (e.g. PERCENT_FEMALE(33.3), MON_MALE, 128):",
      state.detail.fields.genderRatio);
    if (raw) fields.genderRatio = raw;
  }
  return fields;
}

async function saveSpecies() {
  const d = state.detail;
  const payload = {
    fields: collectSpeciesFields(),
    display_name: $("#sp-name").value.trim(),
    national_dex: $("#sp-national").value,
    hoenn_dex: $("#sp-hoenn").value,
    cry: $("#sp-cry").value,
  };
  try {
    await post(`/api/species/${encodeURIComponent(d.const)}`, payload);
    toast("Saved", "ok");
    state.detail = await api(`/api/species/${encodeURIComponent(d.const)}`);
    renderSpeciesDetail();
    const idx = state.species.findIndex((s) => s.const === d.const);
    if (idx >= 0) state.species[idx] = { ...state.species[idx], name: state.detail.display_name };
    renderSpeciesList();
  } catch (e) { toast(e.message, "error"); }
}

async function uploadSprite(asset) {
  const input = $(`#species-detail [data-file="${asset}"]`);
  if (!input || !input.files.length) { toast("Choose a file first", "error"); return; }
  try {
    const data = await readFileBase64(input.files[0]);
    const res = await post(`/api/sprite/${encodeURIComponent(state.selected)}/${asset}`, { data });
    toast(`Uploaded ${asset}: ${res.message}`, "ok");
    state.detail = await api(`/api/species/${encodeURIComponent(state.selected)}`);
    renderSpeciesDetail();
  } catch (e) { toast(e.message, "error"); }
}

async function copySprites() {
  const from = $("#copy-source").value;
  if (!from) { toast("Choose a source species", "error"); return; }
  try {
    const res = await post(`/api/sprite/${encodeURIComponent(state.selected)}/copy`, { from });
    toast(`Copied ${res.written.length} sprite file(s)`, "ok");
    state.detail = await api(`/api/species/${encodeURIComponent(state.selected)}`);
    renderSpeciesDetail();
  } catch (e) { toast(e.message, "error"); }
}

/* ------------------------------------------------------------- add modal */
function openAddSpecies() {
  const templates = state.species.filter((s) => s.has_sprites);
  openModal(`
    <h2>Add a Pokémon</h2>
    <p class="muted">The new species is inserted before the Egg entry. Its data and sprites are cloned from a template, then can be edited.</p>
    <div class="grid-2">
      ${field("Display name (max 10)", `<input id="add-name" maxlength="10" placeholder="MYMON">`)}
      ${field("Constant suffix", `<input id="add-const" placeholder="auto (MY_MON)">`, "SPECIES_ is added automatically")}
      ${field("Template species", `<select id="add-template">${options(templates, "SPECIES_BULBASAUR")}</select>`)}
      ${field("National Dex mapping", `<select id="add-national">${options(constGroup("national_dex").items, "NATIONAL_DEX_BULBASAUR")}</select>`)}
      ${field("Hoenn Dex mapping", `<select id="add-hoenn"><option value="HOENN_DEX_NONE">HOENN_DEX_NONE</option>${options(constGroup("hoenn_dex").items.filter((i) => i.name !== "HOENN_DEX_NONE"), "HOENN_DEX_BULBASAUR")}</select>`)}
    </div>
    <div class="row" style="margin-top:18px;justify-content:flex-end">
      <button id="add-cancel">Cancel</button>
      <button id="add-submit" class="primary">Create Pokémon</button>
    </div>`);
  $("#add-cancel").addEventListener("click", closeModal);
  $("#add-submit").addEventListener("click", submitAddSpecies);
}

async function submitAddSpecies() {
  const payload = {
    display_name: $("#add-name").value.trim(),
    const_suffix: $("#add-const").value.trim(),
    template: $("#add-template").value,
    national_dex: $("#add-national").value,
    hoenn_dex: $("#add-hoenn").value,
  };
  try {
    $("#add-submit").disabled = true;
    const created = await post("/api/species", payload);
    closeModal();
    toast(`Created ${created.const}`, "ok");
    state.species = (await api("/api/bootstrap")).species;
    renderSpeciesList();
    await selectSpecies(created.const);
  } catch (e) {
    toast(e.message, "error");
  } finally {
    const b = $("#add-submit");
    if (b) b.disabled = false;
  }
}

/* ============================================================ ENCOUNTERS */
async function initEncounters() {
  const data = await api("/api/encounters");
  state.enc.groups = data.groups;
  const groupSel = $("#enc-group");
  groupSel.innerHTML = data.groups.map((g) =>
    `<option value="${g.index}">${esc(g.label)} (${g.encounters.length})</option>`).join("");
  groupSel.onchange = () => {
    state.enc.group = Number(groupSel.value);
    fillEncounterMaps();
  };
  $("#enc-map").onchange = () => {
    state.enc.map = Number($("#enc-map").value);
    loadEncounter();
  };
  fillEncounterMaps();
}

function fillEncounterMaps() {
  const grp = state.enc.groups[state.enc.group];
  const sel = $("#enc-map");
  sel.innerHTML = (grp?.encounters || []).map((e) =>
    `<option value="${e.index}">${esc(e.map)}</option>`).join("");
  state.enc.map = 0;
  if (grp && grp.encounters.length) loadEncounter();
  else $("#enc-detail").innerHTML = `<p class="muted">No encounters in this group.</p>`;
}

async function loadEncounter() {
  $("#enc-detail").innerHTML = `<p class="muted">Loading…</p>`;
  try {
    state.enc.detail = await api(`/api/encounters/${state.enc.group}/${state.enc.map}`);
    renderEncounter();
  } catch (e) { toast(e.message, "error"); }
}

function renderEncounter() {
  const d = state.enc.detail;
  const speciesOpts = (sel) => options(selectableSpecies(), sel);
  const sections = d.sections.map((sec) => {
    const rows = sec.mons.map((mon, i) => `
      <tr data-type="${sec.type}" data-slot="${i}">
        <td>${i + 1}</td>
        <td><select data-role="species">${speciesOpts(mon.species)}</select></td>
        <td><input type="number" min="1" max="100" value="${mon.min_level}" data-role="min" style="width:76px"></td>
        <td><input type="number" min="1" max="100" value="${mon.max_level}" data-role="max" style="width:76px"></td>
        <td><button class="small" data-save-slot>Save</button></td>
      </tr>`).join("");
    return `
      <div class="panel" data-section="${sec.type}">
        <div class="row">
          <h2>${esc(sec.type.replaceAll("_", " "))}</h2>
          <span class="badge">${sec.mons.length}/${sec.max_slots} slots</span>
          <div class="spacer"></div>
          <label class="row" style="gap:6px">Encounter rate
            <input type="number" min="0" max="100" value="${sec.encounter_rate}" data-role="rate" style="width:76px">
            <button class="small" data-save-rate>Save</button>
          </label>
        </div>
        <table>
          <thead><tr><th>#</th><th>Species</th><th>Min lvl</th><th>Max lvl</th><th></th></tr></thead>
          <tbody>${rows}</tbody>
        </table>
      </div>`;
  }).join("");
  $("#enc-detail").innerHTML = `
    <div class="row" style="margin-bottom:10px">
      <h2 style="margin:0">${esc(d.map || d.base_label)}</h2>
      <span class="mono">${esc(d.base_label)}</span>
    </div>
    ${sections}
    <div class="panel">
      <h2>Add species to this area</h2>
      <div class="row">
        <label class="field">Section
          <select id="enc-add-type">${d.sections.map((s) => `<option>${s.type}</option>`).join("")}</select>
        </label>
        <label class="field">Species
          <select id="enc-add-species">${speciesOpts("SPECIES_BULBASAUR")}</select>
        </label>
        <label class="field">Min level <input id="enc-add-min" type="number" min="1" max="100" value="5" style="width:80px"></label>
        <label class="field">Max level <input id="enc-add-max" type="number" min="1" max="100" value="5" style="width:80px"></label>
        <label class="field">Slot <select id="enc-add-slot"><option value="">append / first free</option></select></label>
        <button id="enc-add-submit" class="primary">Add</button>
      </div>
    </div>`;
  const syncSlots = () => {
    const type = $("#enc-add-type").value;
    const sec = d.sections.find((s) => s.type === type);
    $("#enc-add-slot").innerHTML = `<option value="">append / first free</option>` +
      (sec ? sec.mons.map((_m, i) => `<option value="${i}">replace slot ${i + 1}</option>`).join("") : "");
  };
  $("#enc-add-type").addEventListener("change", syncSlots);
  syncSlots();
  $$("#enc-detail [data-save-slot]").forEach((btn) => btn.addEventListener("click", () => saveEncounterSlot(btn.closest("tr"))));
  $$("#enc-detail [data-save-rate]").forEach((btn) => btn.addEventListener("click", () => saveEncounterRate(btn.closest(".panel"))));
  $("#enc-add-submit").addEventListener("click", addEncounterSpecies);
}

async function saveEncounterSlot(tr) {
  const type = tr.dataset.type;
  const slot = Number(tr.dataset.slot);
  const body = {
    action: "slot", type, slot,
    species: $('[data-role="species"]', tr).value,
    min_level: Number($('[data-role="min"]', tr).value),
    max_level: Number($('[data-role="max"]', tr).value),
  };
  try {
    state.enc.detail = await post(`/api/encounters/${state.enc.group}/${state.enc.map}`, body);
    renderEncounter();
    toast("Encounter slot saved", "ok");
  } catch (e) { toast(e.message, "error"); }
}

async function saveEncounterRate(panel) {
  const type = panel.dataset.section;
  try {
    state.enc.detail = await post(`/api/encounters/${state.enc.group}/${state.enc.map}`,
      { action: "rate", type, rate: Number($('[data-role="rate"]', panel).value) });
    renderEncounter();
    toast("Encounter rate saved", "ok");
  } catch (e) { toast(e.message, "error"); }
}

async function addEncounterSpecies() {
  const body = {
    action: "add",
    type: $("#enc-add-type").value,
    species: $("#enc-add-species").value,
    min_level: Number($("#enc-add-min").value),
    max_level: Number($("#enc-add-max").value),
  };
  if ($("#enc-add-slot").value !== "") body.slot = Number($("#enc-add-slot").value);
  try {
    state.enc.detail = await post(`/api/encounters/${state.enc.group}/${state.enc.map}`, body);
    renderEncounter();
    toast("Species added to area", "ok");
  } catch (e) { toast(e.message, "error"); }
}

/* =============================================================== TRAINERS */
async function initTrainers() {
  const data = await api("/api/trainers");
  state.trainers = data.trainers;
  renderTrainerList();
}

function renderTrainerList() {
  const q = ($("#trainer-search").value || "").toLowerCase();
  const list = state.trainers.filter((t) =>
    !q || t.const.toLowerCase().includes(q) || (t.name || "").toLowerCase().includes(q) ||
    (t.class || "").toLowerCase().includes(q));
  $("#trainer-list").innerHTML = list.slice(0, 500).map((t) => `
    <li data-const="${esc(t.const)}" class="${t.const === state.trainerSelected ? "active" : ""}">
      <span class="dexno">${t.id ?? "?"}</span>
      <span>${esc(t.name || t.const)}</span>
      <span class="tiny-types">${esc((t.class || "").replace("TRAINER_CLASS_", ""))} · ${t.party_size}</span>
    </li>`).join("") || `<li class="muted">No matches</li>`;
  $$("#trainer-list li[data-const]").forEach((li) =>
    li.addEventListener("click", () => selectTrainer(li.dataset.const)));
}

async function selectTrainer(constName) {
  state.trainerSelected = constName;
  renderTrainerList();
  $("#trainer-detail").innerHTML = `<p class="muted">Loading…</p>`;
  try {
    state.trainerDetail = await api(`/api/trainers/${encodeURIComponent(constName)}`);
    renderTrainerDetail();
  } catch (e) { toast(e.message, "error"); }
}

function renderTrainerDetail() {
  const d = state.trainerDetail;
  const speciesOpts = (sel) => options(selectableSpecies(), sel);
  const moveOpts = (sel) => options(constGroup("moves").items, sel, "(none)");
  const monFields = (mon, prefix, allowed) => {
    const f = mon || {};
    let html = field("Species", `<select data-mon="${prefix}species">${speciesOpts(f.species)}</select>`);
    html += field("Level", `<input type="number" min="1" max="100" value="${f.lvl ?? 5}" data-mon="${prefix}lvl">`);
    html += field("IV", `<input type="number" min="0" max="255" value="${f.iv ?? 0}" data-mon="${prefix}iv">`);
    if (allowed.includes("heldItem")) {
      html += field("Held item", `<input list="dl-trainer-items" value="${esc(f.heldItem ?? "ITEM_NONE")}" data-mon="${prefix}heldItem">`);
    }
    if (allowed.includes("moves")) {
      const moves = listValue(f.moves || "{}");
      for (let i = 0; i < 4; i++) {
        html += field(`Move ${i + 1}`, `<select data-mon="${prefix}move${i}">${moveOpts(moves[i] || "MOVE_NONE")}</select>`);
      }
    }
    return html;
  };

  const mons = d.mons.map((mon, i) => `
    <div class="panel" data-mon-index="${i}">
      <div class="row"><h3 style="margin:0">Slot ${i + 1}</h3><div class="spacer"></div>
        <button class="small" data-save-mon>Save</button>
        <button class="small danger" data-remove-mon>Remove</button>
      </div>
      <div class="grid-2">${monFields(mon, "m", d.party_fields)}</div>
    </div>`).join("");

  $("#trainer-detail").innerHTML = `
    <div class="detail-head"><h2>${esc(d.name || d.const)}</h2>
      <span class="const">${esc(d.const)} · id ${d.id ?? "?"}</span>
      <div class="spacer"></div>
      <button id="save-trainer" class="primary">Save trainer</button>
    </div>
    <div class="panel">
      <h2>Trainer data</h2>
      <div class="grid">
        ${field("Name", `<input id="tr-name" maxlength="10" value="${esc(d.name)}">`)}
        ${field("Class", `<select id="tr-class">${options(constGroup("trainer_classes").items, d.fields.trainerClass)}</select>`)}
        ${field("Picture", `<select id="tr-pic">${options(constGroup("trainer_pics").items, d.fields.trainerPic)}</select>`)}
        ${field("Encounter music", `<select id="tr-music">${options(constGroup("encounter_music").items, d.fields.encounterMusic_gender)}</select>`)}
        ${field("AI flags (raw C)", `<input id="tr-ai" value="${esc(d.fields.aiFlags)}">`)}
        ${field("Items (raw C)", `<input id="tr-items" value="${esc(d.fields.items)}">`)}
        ${field("Double battle", `<select id="tr-double"><option${d.fields.doubleBattle === "FALSE" ? " selected" : ""}>FALSE</option><option${d.fields.doubleBattle === "TRUE" ? " selected" : ""}>TRUE</option></select>`)}
      </div>
    </div>
    <div class="panel">
      <h2>Party <span class="badge">${d.mons.length}/${d.max_party}</span></h2>
      <p class="muted">Party type: <span class="mono">${esc(d.party_type || "none")}</span>
        ${d.party_symbol ? `· <span class="mono">${esc(d.party_symbol)}</span>` : ""}</p>
      ${mons || `<p class="muted">This trainer has no party yet.</p>`}
      <h3>Add a Pokémon</h3>
      <div class="grid-2">${monFields(null, "a", d.party_fields.length ? d.party_fields : ["iv", "lvl", "species"])}</div>
      <div class="row" style="margin-top:8px"><button id="add-mon" class="primary">Add to party</button></div>
      ${datalist("dl-trainer-items", constGroup("items").items)}
    </div>`;
  $("#save-trainer").addEventListener("click", saveTrainer);
  $("#add-mon").addEventListener("click", addTrainerMon);
  $$("#trainer-detail [data-save-mon]").forEach((b) => b.addEventListener("click", () => saveTrainerMon(b.closest(".panel"))));
  $$("#trainer-detail [data-remove-mon]").forEach((b) => b.addEventListener("click", () => removeTrainerMon(b.closest(".panel"))));
}

async function saveTrainer() {
  const d = state.trainerDetail;
  const fields = {
    trainerName: $("#tr-name").value,
    trainerClass: $("#tr-class").value,
    trainerPic: $("#tr-pic").value,
    encounterMusic_gender: $("#tr-music").value,
    aiFlags: $("#tr-ai").value,
    items: $("#tr-items").value,
    doubleBattle: $("#tr-double").value,
  };
  try {
    state.trainerDetail = await post(`/api/trainers/${encodeURIComponent(d.const)}`, { action: "update", fields });
    renderTrainerDetail();
    toast("Trainer saved", "ok");
  } catch (e) { toast(e.message, "error"); }
}

function collectMon(prefix, allowed) {
  const mon = {};
  mon.species = $(`[data-mon="${prefix}species"]`).value;
  mon.lvl = $(`[data-mon="${prefix}lvl"]`).value;
  mon.iv = $(`[data-mon="${prefix}iv"]`).value;
  if (allowed.includes("heldItem")) mon.heldItem = $(`[data-mon="${prefix}heldItem"]`).value;
  if (allowed.includes("moves")) {
    mon.moves = "{" + [0, 1, 2, 3].map((i) => $(`[data-mon="${prefix}move${i}"]`).value).join(", ") + "}";
  }
  return mon;
}

async function saveTrainerMon(panel) {
  const d = state.trainerDetail;
  const i = Number(panel.dataset.monIndex);
  try {
    state.trainerDetail = await post(`/api/trainers/${encodeURIComponent(d.const)}`, {
      action: "update_mon", index: i, fields: collectMon("m", d.party_fields),
    });
    renderTrainerDetail();
    toast("Party slot saved", "ok");
  } catch (e) { toast(e.message, "error"); }
}

async function addTrainerMon() {
  const d = state.trainerDetail;
  try {
    state.trainerDetail = await post(`/api/trainers/${encodeURIComponent(d.const)}`, {
      action: "add_mon", mon: collectMon("a", d.party_fields.length ? d.party_fields : ["iv", "lvl", "species"]),
    });
    renderTrainerDetail();
    toast("Pokémon added to party", "ok");
  } catch (e) { toast(e.message, "error"); }
}

async function removeTrainerMon(panel) {
  const d = state.trainerDetail;
  const i = Number(panel.dataset.monIndex);
  if (!confirm("Remove this Pokémon from the party?")) return;
  try {
    state.trainerDetail = await post(`/api/trainers/${encodeURIComponent(d.const)}`, {
      action: "remove_mon", index: i,
    });
    renderTrainerDetail();
    toast("Pokémon removed", "ok");
  } catch (e) { toast(e.message, "error"); }
}

/* ============================================================== VALIDATION */
async function runValidation() {
  const btn = $("#run-validation");
  btn.disabled = true;
  $("#validation-results").innerHTML = `<p class="muted">Running checks… this can take a moment.</p>`;
  try {
    const res = await post("/api/validate", {
      syntax: $("#val-syntax").checked,
      build: $("#val-build").checked,
    });
    renderValidation(res);
  } catch (e) {
    $("#validation-results").innerHTML = `<p class="badge err">${esc(e.message)}</p>`;
  } finally { btn.disabled = false; }
}

function renderValidation(res) {
  const order = { error: 0, warning: 1, info: 2 };
  const issues = [...res.issues].sort((a, b) => (order[a.severity] ?? 3) - (order[b.severity] ?? 3));
  $("#validation-results").innerHTML = `
    <div class="row" style="margin:12px 0">
      <span class="badge ${res.ok ? "ok" : "err"}">${res.ok ? "All checks passed" : `${res.errors} error(s)`}</span>
      <span class="badge warn">${res.warnings} warning(s)</span>
    </div>
    <ul class="issue-list">${issues.map((i) => `
      <li class="${esc(i.severity)}">${esc(i.message)}
        ${i.file ? `<span class="loc">${esc(i.file)}${i.line ? ":" + i.line : ""}</span>` : ""}
      </li>`).join("")}</ul>`;
}

function renderEmulatorInfo() {
  const info = (state.boot && state.boot.emulator) || {};
  const bits = [];
  bits.push(info.rom ? `ROM: ${info.rom.split("/").pop()}` : "ROM: not built");
  bits.push(info.emulator ? `mGBA: ${info.emulator}` : "mGBA: not found");
  bits.push(info.toolchain ? "toolchain: available" : "toolchain: missing");
  if (!info.display) bits.push("no graphical display");
  const el = $("#emulator-info");
  if (el) el.textContent = bits.join(" · ");
  const launch = $("#launch-emu");
  if (launch) launch.disabled = !(info.rom && info.emulator && info.display);
  const launch2 = $("#launch-emu-toolbar");
  if (launch2) launch2.disabled = !(info.rom && info.emulator && info.display);
}

function compileOptions() {
  return {
    modern: !!($("#compile-modern") && $("#compile-modern").checked),
    clean: !!($("#compile-clean") && $("#compile-clean").checked),
    jobs: $("#compile-jobs") ? Number($("#compile-jobs").value) || undefined : undefined,
  };
}

async function buildRom() {
  const btn = $("#build-rom");
  const log = $("#build-log");
  const status = $("#toolbar-status");
  if (btn) btn.disabled = true;
  if (log) log.textContent = "Building… this can take several minutes.";
  if (status) status.textContent = "Building…";
  try {
    const res = await post("/api/build", compileOptions());
    if (log) log.textContent = res.log || (res.ok ? "Build succeeded." : "Build failed.");
    if (status) status.textContent = res.ok ? `ROM built: ${(res.rom || "").split("/").pop()}` : "Build failed";
    toast(res.ok ? `Build succeeded${res.rom ? ": " + res.rom.split("/").pop() : ""}` : "Build failed",
      res.ok ? "ok" : "error");
    state.boot.emulator = await api("/api/emulator");
    renderEmulatorInfo();
  } catch (e) {
    if (log) log.textContent = e.message;
    if (status) status.textContent = "Build failed";
    toast(e.message, "error");
  } finally { if (btn) btn.disabled = false; }
}

async function openBpsModal() {
  let status = {};
  try { status = await api("/api/bps"); } catch (e) { /* ignore */ }
  openModal(`<h2>Build a .bps patch</h2>
    <p class="muted">A BPS patch stores only the difference between a base ROM and the
      currently built ROM. The base ROM is remembered after the first upload.</p>
    <p>Base ROM:
      <span class="badge ${status.baseline ? "ok" : "warn"}">${status.baseline
        ? `stored (${status.baseline_size} bytes)` : "not stored yet"}</span>
    </p>
    <label class="field">Base ROM (.gba)
      <input type="file" id="bps-base" accept=".gba,.bin">
    </label>
    <label class="field">Patch metadata (optional)
      <input id="bps-meta" maxlength="80">
    </label>
    <p class="muted">Current ROM: ${esc(status.rom || "not built")}</p>
    <div class="row" style="justify-content:flex-end;margin-top:12px">
      <button id="bps-cancel">Cancel</button>
      <button id="bps-create" class="primary" ${status.rom ? "" : "disabled"}>Create .bps</button>
    </div>`);
  $("#bps-cancel").onclick = closeModal;
  $("#bps-create").onclick = createBps;
}

async function createBps() {
  const payload = { metadata: $("#bps-meta").value };
  const file = $("#bps-base").files[0];
  try {
    $("#bps-create").disabled = true;
    if (file) payload.base_rom = await readFileBase64(file);
    const res = await post("/api/bps", payload);
    closeModal();
    toast(`Patch written: ${res.patch.split("/").pop()} (${res.size} bytes)`, "ok");
  } catch (e) {
    toast(e.message, "error");
    const b = $("#bps-create");
    if (b) b.disabled = false;
  }
}

async function launchEmulator() {
  try {
    const res = await post("/api/emulator/launch", {});
    toast(`mGBA launched (pid ${res.pid})`, "ok");
  } catch (e) { toast(e.message, "error"); }
}

async function loadBackups() {
  try {
    const data = await api("/api/backups");
    $("#backup-list").innerHTML = (data.backups || []).slice(0, 30).map((b) => `
      <div class="row" style="border-bottom:1px solid var(--line);padding:8px 0">
        <div style="flex:1">
          <div><strong>${esc(b.label || b.id)}</strong></div>
          <div class="muted mono">${esc(b.id)} · ${(b.files || []).length} file(s)</div>
        </div>
        <button class="small" data-restore="${esc(b.id)}">Restore</button>
      </div>`).join("") || `<p class="muted">No backups yet.</p>`;
    $$("#backup-list [data-restore]").forEach((b) => b.addEventListener("click", async () => {
      if (!confirm("Restore this backup? Current files are backed up first.")) return;
      try {
        const r = await post(`/api/backups/${b.dataset.restore}/restore`, {});
        toast(`Restored ${r.restored.length} file(s)`, "ok");
        await refreshAll();
      } catch (e) { toast(e.message, "error"); }
    }));
  } catch (e) { toast(e.message, "error"); }
}

/* ================================================================ SCRIPTS */
function scriptSymbolPool() {
  const s = state.scripts.symbols || {};
  const out = [];
  const seen = new Set();
  for (const key of ["commands", "battle_commands", "movement_commands", "macros",
                     "variables", "constants", "labels"]) {
    for (const name of s[key] || []) {
      if (!seen.has(name)) { seen.add(name); out.push(name); }
    }
  }
  return out;
}

async function initScripts() {
  const data = await api("/api/scripts");
  state.scripts.symbols = data.symbols;
  state.scripts.lists = data.lists;
  state.scripts.pool = scriptSymbolPool();
  const groups = {};
  for (const l of data.lists) (groups[l.group] ||= []).push(l);
  $("#script-list").innerHTML = Object.entries(groups).map(([g, ls]) =>
    `<optgroup label="${esc(g)}">${ls.map((l) =>
      `<option value="${esc(l.id)}">${esc(l.label)} (${l.count})</option>`).join("")}</optgroup>`).join("");
  $("#script-list").onchange = () => loadScriptList($("#script-list").value);
  if (data.lists.length) await loadScriptList(data.lists[0].id);
}

async function loadScriptList(id) {
  state.scripts.listId = id;
  const d = await api(`/api/scripts/detail?list=${encodeURIComponent(id)}`);
  state.scripts.detail = d;
  const slot = $("#script-slot");
  slot.innerHTML = d.entries.map((e) =>
    `<option value="${e.index}">${e.index}: ${esc(e.value)}</option>`).join("")
    + (d.kind === "asm" ? '<option value="">(append)</option>' : "");
  slot.onchange = () => {
    const e = d.entries.find((x) => String(x.index) === slot.value);
    if (e && e.body !== undefined && e.body !== null) {
      $("#script-editor").value = e.body.replace(/^\n/, "").replace(/\n$/, "");
    }
  };
  $("#script-status").textContent =
    `${d.group} · ${d.kind} · ${d.file} · ${d.entries.length} entries`;
}

function hideSuggestions() {
  $("#script-suggest").classList.add("hidden");
  state.scripts.suggestions = [];
}

function updateSuggestions(force = false) {
  const ed = $("#script-editor");
  const caret = ed.selectionStart;
  const token = (ed.value.slice(0, caret).match(/[A-Za-z0-9_]*$/) || [""])[0];
  if (!force && token.length < 2) { hideSuggestions(); return; }
  const starts = [];
  const contains = [];
  const pool = state.scripts.pool || scriptSymbolPool();
  for (const name of pool) {
    if (token && name.startsWith(token)) starts.push(name);
    else if (token && name.toLowerCase().includes(token.toLowerCase())) contains.push(name);
    if (starts.length >= 15) break;
  }
  const items = [...new Set([...starts, ...contains])].slice(0, 15);
  if (!items.length) { hideSuggestions(); return; }
  state.scripts.suggestions = items;
  state.scripts.suggestIndex = 0;
  state.scripts.tokenStart = caret - token.length;
  const box = $("#script-suggest");
  box.innerHTML = items.map((name, i) =>
    `<div class="suggest-item ${i === 0 ? "active" : ""}" data-i="${i}">${esc(name)}</div>`).join("");
  box.classList.remove("hidden");
  box.querySelectorAll(".suggest-item").forEach((el) => {
    el.addEventListener("mousedown", (ev) => {
      ev.preventDefault();
      acceptSuggestion(Number(el.dataset.i));
    });
  });
}

function acceptSuggestion(i) {
  const ed = $("#script-editor");
  const name = state.scripts.suggestions[i];
  if (!name) return;
  const caret = ed.selectionStart;
  const start = state.scripts.tokenStart;
  ed.value = ed.value.slice(0, start) + name + ed.value.slice(caret);
  const pos = start + name.length;
  ed.selectionStart = pos;
  ed.selectionEnd = pos;
  ed.focus();
  hideSuggestions();
}

function scriptEditorKeydown(ev) {
  const open = !$("#script-suggest").classList.contains("hidden")
    && state.scripts.suggestions.length > 0;
  if (ev.ctrlKey && ev.key === " ") {
    ev.preventDefault();
    updateSuggestions(true);
    return;
  }
  if (!open) return;
  if (ev.key === "ArrowDown" || ev.key === "ArrowUp") {
    ev.preventDefault();
    const n = state.scripts.suggestions.length;
    state.scripts.suggestIndex =
      (state.scripts.suggestIndex + (ev.key === "ArrowDown" ? 1 : n - 1)) % n;
    $$("#script-suggest .suggest-item").forEach((el, i) =>
      el.classList.toggle("active", i === state.scripts.suggestIndex));
  } else if (ev.key === "Enter" || ev.key === "Tab") {
    ev.preventDefault();
    acceptSuggestion(state.scripts.suggestIndex);
  } else if (ev.key === "Escape") {
    hideSuggestions();
  }
}

async function insertScript() {
  const list = state.scripts.listId;
  if (!list) { toast("Select a script list first", "error"); return; }
  const raw = $("#script-slot").value;
  const payload = {
    list,
    index: raw === "" ? null : Number(raw),
    text: $("#script-editor").value,
    label: $("#script-label").value.trim(),
  };
  try {
    state.scripts.detail = await post("/api/scripts/insert", payload);
    toast("Script inserted", "ok");
    await loadScriptList(list);
  } catch (e) { toast(e.message, "error"); }
}

/* =============================================================== ABILITIES */
async function initAbilities() {
  const data = await api("/api/abilities");
  state.abilities.list = data.abilities;
  renderAbilityList();
  const target = state.abilities.selected || (state.abilities.list[0] && state.abilities.list[0].const);
  if (target) await selectAbility(target);
}

function renderAbilityList() {
  const q = ($("#ability-search").value || "").toLowerCase();
  const list = state.abilities.list.filter((a) =>
    !q || a.name.toLowerCase().includes(q) || a.const.toLowerCase().includes(q));
  $("#ability-list").innerHTML = list.map((a) => `
    <li class="${a.const === state.abilities.selected ? "active" : ""}" data-ability="${esc(a.const)}">
      <span class="mon-name">${esc(a.name || a.const)}</span>
      <span class="mon-id">${esc(a.const.replace("ABILITY_", ""))}</span>
    </li>`).join("") || '<li class="muted">No abilities.</li>';
  $$("#ability-list li[data-ability]").forEach((li) =>
    li.addEventListener("click", () => selectAbility(li.dataset.ability)));
}

async function selectAbility(constName) {
  state.abilities.selected = constName;
  renderAbilityList();
  state.abilities.detail = await api(`/api/abilities/${encodeURIComponent(constName)}`);
  renderAbilityDetail();
}

function renderAbilityDetail() {
  const d = state.abilities.detail;
  if (!d) return;
  const fieldRows = Object.entries(d.fields || {}).map(([k, v]) => {
    const input = /^(TRUE|FALSE)$/.test(String(v))
      ? `<select data-ability-field="${esc(k)}"><option${v === "FALSE" ? " selected" : ""}>FALSE</option><option${v === "TRUE" ? " selected" : ""}>TRUE</option></select>`
      : `<input class="mono" data-ability-field="${esc(k)}" value="${esc(v)}">`;
    return field(k, input);
  }).join("");
  $("#ability-detail").innerHTML = `
    <div class="detail-head">
      <h2>${esc(d.name || d.const)}</h2>
      <span class="const">${esc(d.const)}</span>
      <span class="badge">${esc(d.profile)}</span>
      <div class="spacer"></div>
      <button id="save-ability" class="primary">Save changes</button>
    </div>
    <div class="panel">
      <h2>Ability data</h2>
      <div class="grid">
        ${field(`Name (max ${d.max_name_length})`, `<input id="ab-name" maxlength="${d.max_name_length}" value="${esc(d.name)}">`)}
        ${field("Description", `<textarea id="ab-description" rows="3">${esc(d.description)}</textarea>`)}
      </div>
      ${fieldRows ? `<h3>Extra fields</h3><div class="grid">${fieldRows}</div>` : ""}
      <p class="muted">${d.fields && Object.keys(d.fields).length
        ? "Fields are stored in gAbilitiesInfo; enter C values exactly as they should be written."
        : "This codebase stores ability names and descriptions in the ability text tables."}</p>
    </div>
    <div class="panel" id="ability-script-panel">
      <p class="muted">Loading related scripts…</p>
    </div>`;
  $("#save-ability").onclick = saveAbility;
  loadAbilityScripts(d.const);
}

function openNewAbility() {
  const templates = state.abilities.list.filter((a) => a.const !== "ABILITY_NONE");
  const maxLen = (state.abilities.detail && state.abilities.detail.max_name_length) || 12;
  openModal(`
    <h2>New ability</h2>
    <div class="grid">
      ${field("Constant suffix", '<input id="na-suffix" placeholder="MY_ABILITY">')}
      ${field("Display name", `<input id="na-name" maxlength="${maxLen}">`)}
      ${field("Description", '<textarea id="na-desc" rows="3"></textarea>')}
      ${field("Template ability", `<select id="na-template">${templates.map((a) =>
        `<option value="${esc(a.const)}">${esc(a.name)} (${esc(a.const)})</option>`).join("")}</select>`)}
      <label class="check"><input type="checkbox" id="na-share" checked>
        Share the template's effect code</label>
    </div>
    <div class="modal-actions">
      <button id="na-cancel">Cancel</button>
      <button id="na-create" class="primary">Create ability</button>
    </div>`);
  $("#na-cancel").onclick = closeModal;
  $("#na-create").onclick = createAbility;
}

async function createAbility() {
  const payload = {
    suffix: $("#na-suffix").value.trim().toUpperCase(),
    display_name: $("#na-name").value.trim(),
    description: $("#na-desc").value,
    template: $("#na-template").value,
    share_effect: $("#na-share").checked,
  };
  try {
    const created = await post("/api/abilities", payload);
    closeModal();
    state.abilities.list = (await api("/api/abilities")).abilities;
    state.abilities.scripts = {};
    renderAbilityList();
    await selectAbility(created.const);
    toast("Ability created", "ok");
  } catch (e) { toast(e.message, "error"); }
}

async function saveAbility() {
  const d = state.abilities.detail;
  const fields = {};
  $$("#ability-detail [data-ability-field]").forEach((el) => {
    fields[el.dataset.abilityField] = el.value;
  });
  try {
    state.abilities.detail = await post(`/api/abilities/${encodeURIComponent(d.const)}`, {
      name: $("#ab-name").value.trim(),
      description: $("#ab-description").value,
      fields,
    });
    renderAbilityDetail();
    const idx = state.abilities.list.findIndex((a) => a.const === d.const);
    if (idx >= 0) state.abilities.list[idx] = { ...state.abilities.list[idx],
      name: state.abilities.detail.name, description: state.abilities.detail.description };
    renderAbilityList();
    toast("Ability saved", "ok");
  } catch (e) { toast(e.message, "error"); }
}

async function loadAbilityScripts(constName) {
  const panel = $("#ability-script-panel");
  if (!panel) return;
  let data = state.abilities.scripts[constName];
  if (!data) {
    try {
      data = await api(`/api/abilities/${encodeURIComponent(constName)}/scripts`);
    } catch (e) {
      panel.innerHTML = `<p class="muted">Could not load scripts: ${esc(e.message)}</p>`;
      return;
    }
    state.abilities.scripts[constName] = data;
  }
  if (state.abilities.selected === constName) renderAbilityScriptPanel(constName);
}

function renderAbilityScriptPanel(constName) {
  const panel = $("#ability-script-panel");
  if (!panel) return;
  const data = state.abilities.scripts[constName] || { scripts: [] };
  const scripts = data.scripts || [];
  if (!scripts.length) {
    panel.innerHTML = `<h2>Ability script</h2>
      <p class="muted">No script label is associated with ${esc(constName)} in this checkout.
      Create one in the Scripts tab and assign it to a list.</p>`;
    return;
  }
  if (!scripts.some((s) => s.label === state.abilities.scriptSelected)) {
    state.abilities.scriptSelected = scripts[0].label;
  }
  const current = scripts.find((s) => s.label === state.abilities.scriptSelected) || scripts[0];
  const allLists = data.lists || [];
  const groups = {};
  for (const l of allLists) (groups[l.group] ||= []).push(l);
  panel.innerHTML = `
    <h2>Ability script</h2>
    <div class="row">
      <select id="ab-script-select">${scripts.map((s) =>
        `<option value="${esc(s.label)}"${s.label === current.label ? " selected" : ""}>${esc(s.label)}</option>`).join("")}</select>
      <span class="badge">${scripts.length} related</span>
      <span class="muted mono">${esc(current.file)}</span>
    </div>
    <textarea id="ab-script-body" rows="14" class="mono-editor" spellcheck="false">${esc(current.body)}</textarea>
    <div class="row" style="margin-top:8px">
      <button id="ab-script-save" class="primary">Save script</button>
      <button id="ab-script-dup" class="small">Duplicate…</button>
      <button id="ab-script-ren" class="small">Rename…</button>
      <button id="ab-script-del" class="small danger">Delete</button>
    </div>
    <div class="row" style="margin-top:8px">
      <select id="ab-script-target">
        ${Object.entries(groups).map(([g, ls]) =>
          `<optgroup label="${esc(g)}">${ls.map((l) =>
            `<option value="${esc(l.id)}">${esc(l.label)} (${l.count})</option>`).join("")}</optgroup>`).join("")}
      </select>
      <select id="ab-script-slot" disabled><option>(select a list)</option></select>
      <button id="ab-script-assign" class="small" disabled>Insert into list</button>
    </div>
    ${(current.c_references || []).length ? `
    <div class="row" style="margin-top:8px">
      <select id="ab-c-ref">${current.c_references.map((r, i) =>
        `<option value="${i}">${esc(r.file)}:${r.line}</option>`).join("")}</select>
      <input id="ab-c-new" value="${esc(current.label)}">
      <button id="ab-c-replace" class="small">Replace C reference</button>
    </div>` : ""}`;
  $("#ab-script-select").onchange = () => {
    state.abilities.scriptSelected = $("#ab-script-select").value;
    renderAbilityScriptPanel(constName);
  };
  $("#ab-script-save").onclick = () => abilityScriptOp("save", constName, {
    label: current.label, body: $("#ab-script-body").value });
  $("#ab-script-dup").onclick = () => {
    const nl = prompt("New label for the copy:", current.label + "_Copy");
    if (nl) abilityScriptOp("duplicate", constName, {
      label: current.label, new_label: nl,
      list: $("#ab-script-target").value || null,
      index: $("#ab-script-slot").value === "" ? null : Number($("#ab-script-slot").value) });
  };
  $("#ab-script-ren").onclick = () => {
    const nl = prompt("Rename script to:", current.label);
    if (nl && nl !== current.label) abilityScriptOp("rename", constName, {
      label: current.label, new_label: nl });
  };
  $("#ab-script-del").onclick = () => {
    if (confirm(`Delete ${current.label}? References in script lists will be replaced with a safe fallback.`))
      abilityScriptOp("delete", constName, { label: current.label });
  };
  const target = $("#ab-script-target");
  if (target) {
    target.onchange = async () => {
      try {
        const d = await api(`/api/scripts/detail?list=${encodeURIComponent(target.value)}`);
        const slot = $("#ab-script-slot");
        slot.disabled = false;
        slot.innerHTML = d.entries.map((e) =>
          `<option value="${e.index}">${e.index}: ${esc(e.value)}</option>`).join("")
          + (d.kind === "asm" ? '<option value="">(append)</option>' : "");
        $("#ab-script-assign").disabled = false;
      } catch (e) { toast(e.message, "error"); }
    };
    $("#ab-script-assign").onclick = () => abilityScriptOp("assign", constName, {
      label: current.label, list: target.value,
      index: $("#ab-script-slot").value === "" ? null : Number($("#ab-script-slot").value) });
  }
  const crefBtn = $("#ab-c-replace");
  if (crefBtn) {
    crefBtn.onclick = async () => {
      const ref = current.c_references[Number($("#ab-c-ref").value)];
      const nv = $("#ab-c-new").value.trim();
      if (!ref || !nv) return;
      try {
        await post("/api/scripts/replace_ref", {
          file: ref.file, start: ref.start, end: ref.end,
          old: current.label, new: nv,
        });
        current.c_references = current.c_references.filter((r) => r !== ref);
        const tgt = scripts.find((s) => s.label === nv);
        if (tgt) (tgt.c_references ||= []).push({ ...ref });
        toast("C reference replaced", "ok");
        renderAbilityScriptPanel(constName);
      } catch (e) { toast(e.message, "error"); }
    };
  }
}

async function abilityScriptOp(kind, constName, payload) {
  try {
    const res = await post(`/api/scripts/${kind}`, payload);
    const cache = state.abilities.scripts[constName];
    if (cache) {
      if (kind === "save") {
        const s = cache.scripts.find((x) => x.label === payload.label);
        if (s) { s.body = res.body; s.references = res.references; }
      } else if (kind === "duplicate") {
        cache.scripts.push(res);
        state.abilities.scriptSelected = res.label;
      } else if (kind === "rename") {
        const i = cache.scripts.findIndex((x) => x.label === payload.label);
        if (i >= 0) cache.scripts[i] = res;
        state.abilities.scriptSelected = res.label;
      } else if (kind === "delete") {
        cache.scripts = cache.scripts.filter((x) => x.label !== payload.label);
        state.abilities.scriptSelected = null;
      }
    }
    toast(`Script ${kind} ok`, "ok");
    renderAbilityScriptPanel(constName);
  } catch (e) { toast(e.message, "error"); }
}

/* ================================================================== MAPS */
async function initMaps() {
  const data = await api("/api/maps");
  state.maps.list = data.maps;
  state.maps.routes = data.routes;
  renderMapList();
  const current = state.maps.selected;
  const found = current && state.maps.list.find((m) => m.dir === current);
  const target = found || state.maps.routes[0] || state.maps.list[0];
  if (target) await selectMap(target.dir);
}

function visibleMaps() {
  const q = ($("#map-search").value || "").toLowerCase();
  let list = state.maps.list;
  if ($("#map-routes-only").checked) list = list.filter((m) => m.is_route);
  if (q) list = list.filter((m) => m.name.toLowerCase().includes(q) || m.dir.toLowerCase().includes(q));
  return list;
}

function renderMapList() {
  const list = visibleMaps();
  $("#map-list").innerHTML = list.map((m) => `
    <li class="${m.dir === state.maps.selected ? "active" : ""}" data-map="${esc(m.dir)}">
      <span class="mon-name">${esc(m.name)}</span>
      <span class="mon-id">${esc(m.map_type.replace("MAP_TYPE_", ""))} · ${m.objects}</span>
    </li>`).join("") || '<li class="muted">No maps found.</li>';
  $$("#map-list li[data-map]").forEach((li) =>
    li.addEventListener("click", () => selectMap(li.dataset.map)));
}

async function selectMap(dir) {
  state.maps.selected = dir;
  renderMapList();
  state.maps.detail = await api(`/api/maps/${encodeURIComponent(dir)}`);
  renderMapDetail();
}

async function mapAction(action, payload) {
  try {
    state.maps.detail = await post(`/api/maps/${encodeURIComponent(state.maps.selected)}`,
      { action, ...payload });
    renderMapDetail();
    toast("Map saved", "ok");
  } catch (e) { toast(e.message, "error"); }
}

function selectOptions(items, selected) {
  return items.map((i) => {
    const name = typeof i === "string" ? i : i.name;
    const label = typeof i === "string" ? i : (i.label || i.name);
    return `<option value="${esc(name)}"${name === selected ? " selected" : ""}>${esc(label)}</option>`;
  }).join("");
}

function renderMapDetail() {
  const d = state.maps.detail;
  if (!d) return;
  const gfx = d.object_graphics || [];
  const movement = d.movement_types || [];
  const trainerTypes = d.trainer_types || [];
  const elevations = d.elevations || [];
  const objField = (mon, f) => {
    const v = mon[f] ?? "";
    if (f === "graphics_id") return `<select data-obj-field="${f}">${selectOptions(gfx, v)}</select>`;
    if (f === "movement_type") return `<select data-obj-field="${f}">${selectOptions(movement, v)}</select>`;
    if (f === "trainer_type") return `<select data-obj-field="${f}">${selectOptions(trainerTypes, v)}</select>`;
    if (f === "elevation") return `<select data-obj-field="${f}">${selectOptions(elevations, String(v))}</select>`;
    if (["x", "y", "movement_range_x", "movement_range_y"].includes(f))
      return `<input type="number" data-obj-field="${f}" value="${esc(v)}">`;
    return `<input data-obj-field="${f}" value="${esc(v)}">`;
  };
  const objects = (d.object_events || []).map((o, i) => `
    <div class="panel" data-object-index="${i}">
      <div class="row"><h3 style="margin:0">Object ${i + 1}</h3><div class="spacer"></div>
        <button class="small" data-save-object>Save</button>
        <button class="small danger" data-remove-object>Remove</button>
      </div>
      <div class="grid">${d.object_fields.map((f) => field(f, objField(o, f))).join("")}</div>
    </div>`).join("");
  const connections = (d.connections || []).map((cn, i) => `
    <div class="panel" data-conn-index="${i}">
      <div class="row"><h3 style="margin:0">Connection ${i + 1}</h3><div class="spacer"></div>
        <button class="small danger" data-remove-connection>Remove</button></div>
      <div class="grid">
        ${field("map", `<input data-conn-field="map" value="${esc(cn.map || "")}">`)}
        ${field("offset", `<input type="number" data-conn-field="offset" value="${esc(cn.offset ?? 0)}">`)}
        ${field("direction", `<input data-conn-field="direction" value="${esc(cn.direction || "")}">`)}
      </div>
      <div class="row"><button class="small" data-save-connection>Save</button></div>
    </div>`).join("");
  const meta = Object.entries(d.meta || {}).map(([k, v]) => {
    if (typeof v === "boolean")
      return field(k, `<select data-meta-field="${k}"><option${v ? "" : " selected"}>false</option><option${v ? " selected" : ""}>true</option></select>`);
    return field(k, `<input data-meta-field="${k}" value="${esc(v ?? "")}">`);
  }).join("");
  $("#map-detail").innerHTML = `
    <div class="detail-head"><h2>${esc(d.name)}</h2>
      <span class="const">${esc(d.dir)} · ${esc(d.id)}</span>
      <span class="badge ${d.is_route ? "ok" : ""}">${d.is_route ? "route" : "map"}</span>
      <div class="spacer"></div>
      <button id="save-map-meta" class="primary">Save map data</button>
    </div>
    <div class="panel"><h2>Map data</h2><div class="grid">${meta}</div></div>
    <div class="panel"><h2>Connections <span class="badge">${d.connections.length}</span></h2>
      ${connections || '<p class="muted">No connections.</p>'}
      <div class="row"><input id="new-conn-map" placeholder="MAP_ROUTE102">
        <input id="new-conn-direction" placeholder="CONNECTION_NORTH">
        <button id="add-connection" class="small">Add connection</button></div>
    </div>
    <div class="panel"><h2>Object events <span class="badge">${d.object_events.length}</span></h2>
      ${objects}
      <h3>Add object</h3>
      <div class="grid">
        ${field("graphics", `<select id="new-obj-gfx">${selectOptions(gfx, "OBJ_EVENT_GFX_MAN_1")}</select>`)}
        ${field("x", '<input id="new-obj-x" type="number" value="0">')}
        ${field("y", '<input id="new-obj-y" type="number" value="0">')}
        ${field("script", '<input id="new-obj-script" value="0x0">')}
      </div>
      <div class="row" style="margin-top:8px"><button id="add-object" class="primary">Add object</button></div>
    </div>`;
  $("#save-map-meta").onclick = () => {
    const fields = {};
    $$("#map-detail [data-meta-field]").forEach((el) => {
      let v = el.value;
      if (v === "true" || v === "false") v = v === "true";
      fields[el.dataset.metaField] = v;
    });
    mapAction("meta", { fields });
  };
  $$("#map-detail [data-save-object]").forEach((b) => b.onclick = () => {
    const panel = b.closest("[data-object-index]");
    const fields = {};
    panel.querySelectorAll("[data-obj-field]").forEach((el) => { fields[el.dataset.objField] = el.value; });
    mapAction("object", { index: Number(panel.dataset.objectIndex), fields });
  });
  $$("#map-detail [data-remove-object]").forEach((b) => b.onclick = () => {
    const panel = b.closest("[data-object-index]");
    mapAction("remove_object", { index: Number(panel.dataset.objectIndex) });
  });
  $("#add-object").onclick = () => mapAction("add_object", { fields: {
    graphics_id: $("#new-obj-gfx").value,
    x: $("#new-obj-x").value, y: $("#new-obj-y").value,
    script: $("#new-obj-script").value,
  } });
  $$("#map-detail [data-save-connection]").forEach((b) => b.onclick = () => {
    const panel = b.closest("[data-conn-index]");
    const fields = {};
    panel.querySelectorAll("[data-conn-field]").forEach((el) => {
      fields[el.dataset.connField] = el.dataset.connField === "offset" ? Number(el.value) : el.value;
    });
    mapAction("connection", { index: Number(panel.dataset.connIndex), fields });
  });
  $$("#map-detail [data-remove-connection]").forEach((b) => b.onclick = () => {
    const panel = b.closest("[data-conn-index]");
    mapAction("remove_connection", { index: Number(panel.dataset.connIndex) });
  });
  $("#add-connection").onclick = () => mapAction("add_connection", { fields: {
    map: $("#new-conn-map").value || "MAP_ROUTE101",
    offset: 0,
    direction: $("#new-conn-direction").value || "CONNECTION_SOUTH",
  } });
}

/* ==================================================================== BOOT */
function openProjectPicker() {
  const projects = (state.boot && state.boot.projects) || [];
  const rows = projects.map((p) => `
    <label class="check project-option">
      <input type="radio" name="project-pick" value="${esc(p.path)}" ${p.selected ? "checked" : ""}>
      <span><strong>${esc(p.name)}</strong> <span class="muted">[${esc(p.profile)}]</span><br>
      <span class="muted mono">${esc(p.path)}</span></span>
    </label>`).join("");
  openModal(`
    <h2>Select codebase</h2>
    <p class="muted">The editor will read and write only the checkout you select.</p>
    <div id="project-options">${rows || "<p>No pokeemerald checkouts found.</p>"}</div>
    <div class="modal-actions">
      <button id="project-cancel">Keep current</button>
      <button id="project-apply" class="primary" ${projects.length ? "" : "disabled"}>Use selected codebase</button>
    </div>`);
  $("#project-cancel").onclick = closeModal;
  $("#project-apply").onclick = applyProjectSelection;
}

async function applyProjectSelection() {
  const el = document.querySelector('input[name="project-pick"]:checked');
  if (!el) return;
  try {
    await post("/api/project", { path: el.value });
    closeModal();
    state.selected = null;
    state.detail = null;
    state.trainerSelected = null;
    state.trainerDetail = null;
    state.abilities = { list: [], selected: null, detail: null, scripts: {}, scriptSelected: null };
    state.scripts = { symbols: null, lists: [], listId: null, detail: null,
                      suggestions: [], suggestIndex: 0, tokenStart: 0 };
    state.maps = { list: [], routes: [], selected: null, detail: null, routesOnly: false };
    await refreshAll();
    toast("Switched codebase");
  } catch (e) {
    toast(e.message, "error");
  }
}

async function refreshAll() {
  state.boot = await api("/api/bootstrap");
  state.species = state.boot.species;
  $("#project-path").textContent = state.boot.project;
  const info = state.boot.project_info || {};
  $("#project-profile").textContent = info.profile_label || info.profile || "";
  const hasCreators = Object.keys(state.boot.creators || {}).length > 0;
  for (const id of ["#toolbar-new-move", "#toolbar-new-item"]) {
    const el = $(id);
    if (el) el.style.display = hasCreators ? "" : "none";
  }
  renderSpeciesList();
  const jobs = [initEncounters(), initTrainers(), loadBackups()];
  if ($("#tab-maps").classList.contains("active")) jobs.push(initMaps());
  if ($("#tab-abilities").classList.contains("active")) jobs.push(initAbilities());
  if ($("#tab-scripts").classList.contains("active")) jobs.push(initScripts());
  const target = state.selected || (state.species[0] && state.species[0].const);
  if (target) jobs.push(selectSpecies(target));
  await Promise.allSettled(jobs);
  if (state.trainerSelected) await selectTrainer(state.trainerSelected);
}

async function boot() {
  try {
    await refreshAll();
  } catch (e) {
    toast(`Could not load project: ${e.message}`, "error");
    return;
  }
  $("#project-switch").addEventListener("click", openProjectPicker);
  $("#species-search").addEventListener("input", renderSpeciesList);
  $("#trainer-search").addEventListener("input", renderTrainerList);
  $("#map-search").addEventListener("input", renderMapList);
  $("#map-routes-only").addEventListener("change", renderMapList);
  $("#ability-search").addEventListener("input", renderAbilityList);
  $("#add-ability-btn").addEventListener("click", openNewAbility);
  $("#script-editor").addEventListener("input", () => updateSuggestions());
  $("#script-editor").addEventListener("keydown", scriptEditorKeydown);
  $("#script-insert").addEventListener("click", insertScript);
  $("#add-species-btn").addEventListener("click", openAddSpecies);
  $("#run-validation").addEventListener("click", runValidation);
  $("#build-rom").addEventListener("click", buildRom);
  $("#launch-emu").addEventListener("click", launchEmulator);
  $("#toolbar-new-move").addEventListener("click", () => openCreator("moves", ""));
  $("#toolbar-new-item").addEventListener("click", () => openCreator("items", ""));
  $("#compile-menu-btn").addEventListener("click", (ev) => {
    ev.stopPropagation();
    $("#compile-menu").classList.toggle("hidden");
  });
  $("#compile-menu").addEventListener("click", (ev) => ev.stopPropagation());
  document.addEventListener("click", () => $("#compile-menu")?.classList.add("hidden"));
  $("#compile-gba").addEventListener("click", () => { $("#compile-menu").classList.add("hidden"); buildRom(); });
  $("#compile-bps").addEventListener("click", () => { $("#compile-menu").classList.add("hidden"); openBpsModal(); });
  $("#launch-emu-toolbar").addEventListener("click", () => { $("#compile-menu").classList.add("hidden"); launchEmulator(); });
  renderEmulatorInfo();
  const fromHash = () => {
    const h = location.hash.replace("#", "");
    if (["pokemon", "encounters", "trainers", "abilities", "scripts", "maps", "validate"].includes(h)) showTab(h);
  };
  window.addEventListener("hashchange", fromHash);
  fromHash();
  if ((state.boot.projects || []).length > 1) openProjectPicker();
}

boot();
