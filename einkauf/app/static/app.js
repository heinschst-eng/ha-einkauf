/* Einkaufsliste – Oberflaeche */
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const vibrate = (ms = 12) => { try { navigator.vibrate && navigator.vibrate(ms); } catch (e) {} };

const ico = (n, c = "") => `<svg class="i ${c}" aria-hidden="true"><use href="#i-${n}"/></svg>`;
// Abteilungen im Markt: Symbol und Farbton. Gleiche Helligkeit, damit keine Farbe schreit.
const DEPT = { obst: ["carrot", 145], brot: ["croissant", 70], milch: ["milk", 235], fleisch: ["beef", 22], kuehl: ["refrigerator", 200],
  tk: ["snowflake", 262], vorrat: ["wheat", 92], konserven: ["soup", 45], gewuerze: ["cooking-pot", 118], fruehstueck: ["coffee", 58, 0.07],
  suesses: ["candy", 350], getraenke: ["cup-soda", 215], drogerie: ["bath", 318], haushalt: ["spray-can", 290], tier: ["paw-print", 128, 0.09] };
const dept = (id) => DEPT[id] || ["package", 0, 0];
const catTile = (id, c = "") => `<span class="tile ${c}" style="--c:${catColor(id)}">${ico(dept(id)[0])}</span>`;

let S = null;                 // Zustand vom Server
let view = "list";
let storeTab = null;          // "Alle" oder Marktname
let histAll = false;           // Verlauf ganz zeigen
let moreTab = "rezepte";
// Sonntags wird geplant: dann gleich die naechste Woche zeigen
const homeWeek = () => (new Date().getDay() === 0 ? 1 : 0);
let weekOffset = homeWeek();
let projectId = null;
let assistOpen = false;
let assistTimer = null;
const weekEdit = {};          // "n:<tag>" / "m:<id>" -> Bearbeitungszustand

const SRC = { nfc: "NFC", alexa: "Sprache", ha: "HA", geraet: "Gerät", essen: "Essen", vorschlag: "Vorschlag" };
const DAYS = ["So", "Mo", "Di", "Mi", "Do", "Fr", "Sa"];
const DAYS_LONG = ["Sonntag", "Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag"];

// ---------------------------------------------------------------- Server
async function api(body) {
  let r;
  try { r = await fetch("api/do", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }); }
  catch (e) { if (!body.quiet) toast("Keine Verbindung – nicht gespeichert"); throw Object.assign(new Error("offline"), { offline: true }); }
  if (r.status >= 502 && r.status <= 504) { if (!body.quiet) toast("Keine Verbindung – nicht gespeichert"); throw Object.assign(new Error("offline"), { offline: true }); }
  if (!r.ok) { toast("Fehler: " + (await r.text())); throw new Error(r.status); }
  return r.json();
}

// Funkloch im Markt: Abhaken wird auf dem Handy gemerkt und nachgereicht, sobald wieder Netz da ist
let offline = false, waiting = [];
try { waiting = JSON.parse(localStorage.getItem("einkauf-warteschlange") || "[]"); } catch (e) {}
const saveWaiting = () => { try { localStorage.setItem("einkauf-warteschlange", JSON.stringify(waiting)); } catch (e) {} };
async function checkOp(op, id, store) {
  const body = { op, id, store, ts: Date.now() / 1000, in_zone: !!S.me.in_zone, quiet: true };
  if (!waiting.length) {
    try { return await api(body); } catch (e) { if (!e.offline) throw e; }
  }
  const had = waiting.length;
  waiting = waiting.filter((w) => w.id !== id);
  if (op === "check" || waiting.length === had) waiting.push(body);     // Haken + Rueckgaengig heben sich auf
  saveWaiting(); offline = true; applyWaiting(); render();
  return { queued: true };
}
function applyWaiting() {
  for (const w of waiting) for (const l of S.lists) {
    const e = l.entries.find((x) => x.id === w.id);
    if (e) { e.done = w.op === "check" ? 1 : 0; e.done_at = w.ts; e.done_by = S.me.name; }
  }
}
let flushing = false;
async function flushWaiting() {
  if (flushing || !waiting.length) return;
  flushing = true;
  try {
    while (waiting.length) {
      const w = waiting[0];
      try { await api(w); } catch (e) { if (e.offline) return; }
      waiting = waiting.filter((x) => x !== w); saveWaiting();
    }
    toast("Wieder verbunden – alles nachgetragen");
    load();
  } finally { flushing = false; }
}
setInterval(() => { if (offline || waiting.length) load(); }, 6000);
let loading = null, again = false, bootVersion = null;
async function load() {
  if (loading) { again = true; return loading; }
  loading = (async () => {
    let st;
    try {
      const r = await fetch(`api/state?week=${weekOffset}`, { cache: "no-store" });
      if (!r.ok) throw new Error(r.status);
      st = await r.json();
    } catch (e) { offline = true; if (S) renderStatus(); return; }
    offline = false;
    const hadStores = S ? S.me.stores || [] : [];
    S = st;
    // Ankunft am Markt: passenden Reiter waehlen (auch wenn die App schon offen war)
    const nowStores = S.me.stores || [];
    if (nowStores.length && !nowStores.some((x) => hadStores.includes(x))) storeTab = hereTab();
    if (waiting.length) { applyWaiting(); flushWaiting(); }
    if (bootVersion === null) bootVersion = S.asset_version;
    else if (S.asset_version && S.asset_version !== bootVersion && !editingInline() && $("#sheet").hidden
             && document.activeElement !== addInput) { location.reload(); return; }   // neue Version eingespielt
    render();
  })();
  try { await loading; } finally { loading = null; if (again) { again = false; load(); } }
}
let reloadT = null;
const reloadSoon = () => { clearTimeout(reloadT); reloadT = setTimeout(load, 120); };

function connectWs() {
  const u = new URL("ws", location.href);
  u.protocol = u.protocol === "https:" ? "wss:" : "ws:";
  let ws;
  try { ws = new WebSocket(u); } catch (e) { setTimeout(connectWs, 5000); return; }
  ws.onmessage = reloadSoon;
  ws.onopen = reloadSoon;
  ws.onclose = () => setTimeout(connectWs, 3000);
}
// Markt vor Ort, fuer den etwas auf der Liste steht (sonst "Alle")
function hereTab() {
  const open = shopList().entries.filter((e) => !e.done);
  return (S.me.stores || []).find((st) => open.some((e) => storeOf(e) === st)) || (S.me.stores || [])[0] || "Alle";
}
let hiddenAt = 0;
document.addEventListener("visibilitychange", () => {
  if (document.hidden) { hiddenAt = Date.now(); return; }
  if (hiddenAt && Date.now() - hiddenAt > 30 * 60000) weekOffset = homeWeek();      // nach einer Pause wieder die passende Woche
  load();
});

// ---------------------------------------------------------------- Helpers
const catColor = (id) => { const [, h, c] = dept(id); return `oklch(0.79 ${c ?? 0.125} ${h})`; };
const catName = (id) => (S.categories.find((c) => c.id === id) || {}).name || "Sonstiges";
const shopList = () => S.lists.find((l) => l.id === S.shop_list_id);
const storeOf = (e) => (S.stores.includes(e.store) ? e.store : S.stores[0]);
const openItemIds = () => new Set(shopList().entries.filter((e) => !e.done).map((e) => e.item_id));

let toastT = null;
function toast(text, undo) {
  const t = $("#toast");
  t.innerHTML = `<span>${esc(text)}</span>` + (undo ? `<button>Rückgängig</button>` : "");
  t.hidden = false;
  if (undo) $("button", t).onclick = () => { t.hidden = true; undo(); };
  clearTimeout(toastT);
  toastT = setTimeout(() => (t.hidden = true), undo ? 5000 : 2600);
}

function openSheet(html, onMount) {
  const ae = document.activeElement;              // Tastatur vom Eingabefeld schliessen, sonst verdeckt sie das Fenster
  if (ae && ae !== document.body && !$("#sheet").contains(ae)) ae.blur();
  $("#sheet").classList.remove("kb");
  $("#toast").hidden = true;
  $("#sheet").innerHTML = `<button class="grab" aria-label="Schließen"></button>` + html;
  $("#sheet .grab").onclick = closeSheet;
  $("#sheet").scrollTop = 0;
  $("#sheet").hidden = false;
  $("#sheet-backdrop").hidden = false;
  onMount && onMount($("#sheet"));
  syncHistory();
}
function closeSheet() { $("#sheet").hidden = true; $("#sheet-backdrop").hidden = true; syncHistory(); }
// Tippt man im Fenster in ein Feld, rutscht es nach oben – die Tastatur der HA-App verdeckt sonst den unteren Teil
const isTyping = (el) => el && (el.tagName === "TEXTAREA" || (el.tagName === "INPUT" && !["checkbox", "radio", "file", "button"].includes(el.type)));
$("#sheet").addEventListener("focusin", (e) => {
  if (!isTyping(e.target)) return;
  $("#sheet").classList.add("kb");
  setTimeout(() => e.target.scrollIntoView({ block: "center", behavior: "smooth" }), 250);
});
$("#sheet").addEventListener("focusout", () => setTimeout(() => {
  if (!isTyping(document.activeElement) || !$("#sheet").contains(document.activeElement)) $("#sheet").classList.remove("kb");
}, 120));

// Zuruecktaste (Android/HA-App): schliesst erst Fenster, Rueckfragen, aufgeklappte Zeilen, dann zurueck zur Liste.
// Solange etwas offen ist, liegt genau ein eigener Eintrag im Verlauf.
try { history.scrollRestoration = "manual"; } catch (e) {}      // Zurueck soll die Ansicht nicht verschieben
let layered = false, popPending = false, backT = null;
function anythingOpen() {
  return !$("#sheet").hidden || !!$(".dlg-wrap") || view !== "list" || openEntry !== null;
}
// history.back() wirkt verzoegert: deshalb erst kurz abwarten (Fenster zu -> naechstes auf) und nie zwei Schritte gleichzeitig
function syncHistory() {
  if (popPending) return;                       // popstate gleicht danach ab
  clearTimeout(backT);
  if (anythingOpen()) {
    if (!layered) { history.pushState({ einkauf: 1 }, ""); layered = true; }
  } else if (layered) {
    backT = setTimeout(() => {
      if (anythingOpen() || !layered || popPending) return;
      layered = false; popPending = true;
      history.back();
      setTimeout(() => { if (popPending) { popPending = false; syncHistory(); } }, 800);
    }, 60);
  }
}
window.addEventListener("popstate", () => {
  if (popPending) { popPending = false; syncHistory(); return; }
  clearTimeout(backT);
  layered = false;
  const dlg = $$(".dlg-wrap").pop();
  if (dlg) $('[data-r="0"]', dlg).click();
  else if (!$("#sheet").hidden) { $("#sheet").hidden = true; $("#sheet-backdrop").hidden = true; }
  else if (openEntry !== null) collapseEntry();
  else if (view === "projects" && projectId) { projectId = null; renderProjects(); renderStatus(); }
  else if (view !== "list") $('#tabbar [data-view="list"]').click();
  syncHistory();
});

// Eigene Rueckfragen statt Browser-Fenster: ask() -> true/false, askText() -> Text oder null
function dialog({ title, text, input, ok = "OK", no = "Abbrechen", danger = false }) {
  return new Promise((resolve) => {
    const wrap = document.createElement("div");
    wrap.className = "dlg-wrap";
    wrap.innerHTML = `<div class="dlg" role="dialog" aria-modal="true">
      ${title ? `<h3>${esc(title)}</h3>` : ""}${text ? `<p>${esc(text)}</p>` : ""}
      ${input !== undefined ? `<input type="text" class="dlg-input" value="${esc(input)}">` : ""}
      <div class="dlg-actions"><button class="btn-ghost" data-r="0">${esc(no)}</button>
      <button class="btn ${danger ? "danger" : ""}" data-r="1">${esc(ok)}</button></div></div>`;
    document.body.appendChild(wrap);
    syncHistory();
    const inp = $(".dlg-input", wrap);
    const done = (r) => { wrap.remove(); setTimeout(syncHistory, 0); resolve(input !== undefined ? (r ? inp.value.trim() || null : null) : r); };
    $$("[data-r]", wrap).forEach((b) => (b.onclick = () => done(b.dataset.r === "1")));
    wrap.addEventListener("click", (e) => { if (e.target === wrap) done(false); });
    if (inp) { inp.focus(); inp.select(); inp.addEventListener("keydown", (e) => { if (e.key === "Enter") done(true); if (e.key === "Escape") done(false); }); }
    else $("[data-r='1']", wrap).focus();
  });
}
const ask = (title, text, ok = "Löschen") => dialog({ title, text, ok, danger: true });
const askText = (title, value) => dialog({ title, input: value || "", ok: "Speichern" });
$("#sheet-backdrop").onclick = closeSheet;

function fmtAgo(d) { return d <= 0 ? "heute" : d <= 1 ? "vor 1 Tag" : `vor ${Math.round(d)} Tagen`; }
function fmtEvery(d) { return d <= 1 ? "jeden Tag" : `alle ${Math.round(d)} Tage`; }

// ---------------------------------------------------------------- Render
let holdUntil = 0, holdT = null;        // Haken-Bewegung zu Ende laufen lassen, bevor neu gezeichnet wird
function render() {
  if (!S) return;
  if (Date.now() < holdUntil) { clearTimeout(holdT); holdT = setTimeout(render, holdUntil - Date.now() + 5); return; }
  if (storeTab === null) storeTab = hereTab();
  renderStatus();
  renderPending();
  if (editingInline() && (view === "list" || view === "projects")) { pendingRender = true; return; }
  if (view === "list") { renderShop(); renderAssist(); }
  if (view === "week") renderWeek();
  if (view === "projects") renderProjects();
  if (view === "more") renderMore();
  syncHistory();
}

function renderStatus() {
  const todo = (S.merge_suggestions || []).length;       // offene Aufgaben unter "Mehr"
  const mb = $("#more-badge");
  mb.hidden = !todo;
  mb.textContent = todo > 9 ? "9+" : String(todo);
  const p = [];
  if (S.me.in_zone) p.push(`<span class="pill live">Einkaufsmodus</span>`);
  for (const o of S.others) if (o.in_zone) p.push(`<span class="pill live">${esc(o.name)} kauft ein</span>`);
  if (offline) p.push(`<span class="pill off">kein Netz${waiting.length ? ` · ${waiting.length} gemerkt` : ""}</span>`);
  else if (!S.ha) p.push(`<span class="pill off">ohne HA</span>`);
  $("#status").innerHTML = p.join("");
  $("#title").textContent = { list: "Einkauf", week: "Woche", projects: "Projekte", more: "Mehr" }[view];
}

function renderPending() {
  const pt = S.pending_tag;
  const box = $("#pending");
  if (!pt) { box.innerHTML = ""; return; }
  if ($("#pending-input") && document.activeElement === $("#pending-input")) return;
  box.innerHTML = `<div class="banner"><b>Neuer Tag erkannt</b> – welcher Artikel soll beim Scannen auf die Liste?
    <input id="pending-input" list="catalog-list" placeholder="z. B. Klopapier">
    <div class="row-actions"><button class="btn" id="pending-ok">Zuordnen</button>
    <button class="btn-ghost" id="pending-no">Verwerfen</button></div></div>`;
  $("#pending-ok").onclick = async () => {
    const v = $("#pending-input").value.trim();
    if (!v) return;
    await api({ op: "assign_tag", tag_id: pt.tag_id, item: v });
    toast(`Tag zugeordnet: ${v}`);
    load();
  };
  $("#pending-no").onclick = async () => { await api({ op: "dismiss_pending_tag" }); load(); };
  ensureCatalogDatalist();
}

function ensureCatalogDatalist() {
  let dl = $("#catalog-list");
  if (!dl) { dl = document.createElement("datalist"); dl.id = "catalog-list"; document.body.appendChild(dl); }
  dl.innerHTML = S.catalog.map((c) => `<option value="${esc(c.name)}">`).join("");
}

// ---------- Liste
let openEntry = null;            // hoechstens eine ausgeklappte Zeile
let pendingRender = false;
const editingInline = () => { const a = document.activeElement; return !!(a && a.tagName === "INPUT" && a.closest(".details")); };
function collapseEntry() {           // ohne Neuaufbau, damit der eigentliche Tipp nicht verloren geht
  if (openEntry === null) return;
  flushInline();
  openEntry = null;
  $$(".entry-wrap.open").forEach((w) => { w.classList.remove("open"); const d = $(".details", w); if (d) d.remove(); });
  syncHistory();
}

// Menge/Notiz direkt in der aufgeklappten Zeile
let inlineDirty = null;          // { id, qty, note }
async function flushInline() {
  const d = inlineDirty;
  inlineDirty = null;
  if (!d) return;
  const data = { note: d.note };
  if (d.packs !== undefined) data.packs = d.packs; else data.qty = d.qty;
  await api({ op: "update_entry", id: d.id, data });
  load();
}

// Andere Maerkte, der uebliche Ausweichmarkt zuerst
function moveOrder(cur) {
  const pref = (S.move_targets || {})[cur] || [];
  const rank = (x) => { const i = pref.indexOf(x); return i < 0 ? 99 : i; };
  return S.stores.filter((x) => x !== cur).sort((a, b) => rank(a) - rank(b));
}

function entryDetails(e, list) {
  const rows = [];
  for (const p of e.products || []) {
    rows.push(`<div class="prod">${p.image ? `<img src="${esc(p.image)}" alt="" loading="lazy" referrerpolicy="no-referrer">` : `<span class="prod-ph">${ico("package")}</span>`}
      <div><b>${esc(p.product)}</b><div class="muted">${esc([p.brand, p.qty].filter(Boolean).join(" · "))}</div></div></div>`);
  }
  rows.push(`<div class="inline-edit">
      ${e.pack !== null && e.pack !== undefined
        ? `<div class="stepper"><button data-step="-1" aria-label="weniger">−</button><input type="number" inputmode="numeric" min="1" data-ipacks value="${e.packs || 1}" aria-label="Anzahl"><button data-step="1" aria-label="mehr">+</button></div>
           ${e.pack ? `<span class="pack-lbl">× ${esc(e.pack)}</span>` : ""}`
        : `<input type="text" data-iqty value="${esc(e.qty || "")}" placeholder="Menge" enterkeyhint="done" aria-label="Menge">`}
      <input type="text" data-inote value="${esc(e.note || "")}" placeholder="Notiz" enterkeyhint="done" aria-label="Notiz"></div>`);
  if (e.added_by || e.added_at) rows.push(`<div class="det"><span class="ico">${ico("user")}</span><span>Angelegt${e.added_by ? ` von <b>${esc(e.added_by)}</b>` : ""}${e.added_at ? `, ${esc(ago(e.added_at))}` : ""}</span></div>`);
  (e.meals || []).forEach((m, i) => {
    const dish = (e.meal_dishes || [])[i];
    rows.push(dish ? `<button class="det det-link" data-dish="${esc(dish)}"><span class="ico">${ico("utensils")}</span><b>${esc(m)}</b><span class="go">${ico("chevron-right")}</span></button>`
      : `<div class="det"><span class="ico">${ico("utensils")}</span><b>${esc(m)}</b></div>`);
  });
  rows.push(`<div class="det"><span class="ico">${ico("clock")}</span><span>${e.last_ts
    ? `Zuletzt gekauft ${esc(ago(e.last_ts))}${e.last_store ? ` bei ${esc(e.last_store)}` : ""}${e.last_by ? ` (${esc(e.last_by)})` : ""}${e.buys > 1 ? ` · ${e.buys}× insgesamt` : ""}`
    : "Noch nie gekauft"}</span></div>`);
  let move = "";
  if (list.kind === "shop" && S.stores.length > 1) {
    const cur = storeOf(e);
    move = `<div class="det-label">Gibt's bei ${esc(cur)} nicht? Ab zu:</div>
      <div class="chips">${moveOrder(cur).map((x) => `<button class="chip move" data-move="${e.id}|${esc(x)}">${esc(x)}</button>`).join("")}</div>`;
  }
  return `<div class="details" data-details="${e.id}">
    <button class="det-more" data-itemsheet="${e.item_id}" aria-label="Artikel bearbeiten">${ico("ellipsis")}</button>
    ${rows.join("")}${move}</div>`;
}

function entryRow(e, opts = {}, list = null) {
  const meta = [];
  if (e.note && !e.done) meta.push(esc(e.note));
  if (e.done && e.done_at) meta.push(`${esc(ago(e.done_at))}${e.done_by ? " · " + esc(e.done_by) : ""}`);
  const open = !e.done && openEntry === e.id;
  return `<div class="entry-wrap ${open ? "open" : ""}" data-wrap="${e.id}"><div class="swipe-bg">Entfernen</div><div class="entry ${e.done ? "done" : ""}" data-id="${e.id}">
    <button class="box" data-box="${e.id}" style="--c:${catColor(e.category)}" aria-label="${e.done ? "Wieder auf die Liste" : "Abhaken"}">${ico(e.done ? "repeat" : "check")}</button>
    <div class="main"><div class="name">${esc(e.name)}${!e.done && e.meals && e.meals.length
        ? `<span class="mealmark" title="${esc(e.meals.join(", "))}">${ico("utensils")}${e.meals.length > 1 ? `<b>${e.meals.length}</b>` : ""}</span>` : ""}</div>
      ${meta.length ? `<div class="meta">${meta.join(", ")}</div>` : ""}</div>
    ${e.qty ? `<span class="qty">${esc(e.qty)}</span>` : ""}
  </div>${open && list ? entryDetails(e, list) : ""}</div>`;
}

async function removeEntry(e) {
  if (openEntry === e.id) inlineDirty = null;
  await flushInline();
  openEntry = null;
  const r = await api({ op: "delete_entry", id: e.id });
  vibrate(10);
  toast(`${e.name} entfernt`, async () => { await api({ op: "restore_entry", snapshot: r.snapshot }); load(); });
  load();
}

// Zeile zur Seite wischen = von der Liste nehmen (zaehlt nicht als Kauf)
let swipedAt = 0;
function bindSwipe(el, e) {
  let sx = 0, sy = 0, dx = 0, mode = null, pid = null;
  const wrap = el.parentElement;
  el.addEventListener("pointerdown", (ev) => {
    if (ev.button > 0 || ev.target.closest(".box")) return;
    sx = ev.clientX; sy = ev.clientY; dx = 0; mode = null; pid = ev.pointerId;
  });
  el.addEventListener("pointermove", (ev) => {
    if (ev.pointerId !== pid) return;
    const mx = ev.clientX - sx, my = ev.clientY - sy;
    if (!mode) {
      if (Math.abs(mx) > 12 && Math.abs(mx) > Math.abs(my) * 1.4) { mode = "x"; el.setPointerCapture(pid); wrap.classList.add("swiping"); }
      else if (Math.abs(my) > 12) { mode = "y"; }
    }
    if (mode === "x") { dx = mx; el.style.transform = `translateX(${dx}px)`; wrap.classList.toggle("far", Math.abs(dx) > el.offsetWidth * 0.33); }
  });
  const end = (ev) => {
    if (ev.pointerId !== pid) return;
    pid = null;
    if (mode !== "x") return;
    swipedAt = Date.now();
    const w = el.offsetWidth;
    if (Math.abs(dx) > w * 0.33) {
      el.style.transition = "transform .18s ease-out";
      el.style.transform = `translateX(${dx > 0 ? w : -w}px)`;
      setTimeout(() => { wrap.style.display = "none"; removeEntry(e); }, 170);
    } else {
      el.style.transition = "transform .15s";
      el.style.transform = "";
      setTimeout(() => { el.style.transition = ""; wrap.classList.remove("swiping", "far"); }, 160);
    }
  };
  el.addEventListener("pointerup", end);
  el.addEventListener("pointercancel", end);
}

function bindEntries(root, list) {
  const find = (id) => list.entries.find((x) => x.id === id);
  $$(".entry", root).forEach((el) => {
    const e0 = find(+el.dataset.id);
    if (e0 && !e0.done) bindSwipe(el, e0);
    el.onclick = async (ev) => {
      if (Date.now() - swipedAt < 400) return;
      const id = +el.dataset.id;
      const e = find(id);
      if (!e) return;
      if (ev.target.closest(".box")) {           // nur der Kreis hakt ab
        vibrate();
        if (e.done) {
          const had = list.entries.some((x) => !x.done && x.item_id === e.item_id);
          const r = await api({ op: "readd", id });
          toast(had ? `${e.name} steht schon drauf` : `${e.name} wieder auf der Liste`,
            had || r.id === id ? null : async () => { await api({ op: "delete_entry", id: r.id }); load(); });
          load(); return;
        }
        el.classList.add("ticked");
        holdUntil = Date.now() + 520;
        const wrap = el.parentElement;
        setTimeout(() => { wrap.style.height = wrap.offsetHeight + "px"; void wrap.offsetHeight; wrap.classList.add("gone"); wrap.style.height = "0px"; }, 260);
        if (openEntry === id) inlineDirty = null;
        await flushInline();
        openEntry = null;
        const store = list.kind === "shop" && storeTab !== "Alle" ? storeTab : null;
        const r = await checkOp("check", id, store);
        if (r.dropped) toast(`${e.name} wieder entfernt`);
        else toast(r.queued ? `${e.name} erledigt (kein Netz, wird nachgetragen)` : `${e.name} erledigt`,
          async () => { await checkOp("uncheck", id); load(); });
        load();
        return;
      }
      if (e.done) return;                        // Verlauf: nur der Kreis setzt wieder auf die Liste
      await flushInline();
      openEntry = openEntry === id ? null : id;   // Zeile: Details auf/zu, andere klappen zu
      render();
      syncHistory();
    };
  });
  $$(".details", root).forEach((d) => {
    const id = +d.dataset.details;
    const q = $("[data-iqty]", d), n = $("[data-inote]", d), pk = $("[data-ipacks]", d);
    const mark = () => {
      inlineDirty = { id, note: n.value.trim() };
      if (pk) inlineDirty.packs = Math.max(1, parseInt(pk.value, 10) || 1); else inlineDirty.qty = q.value.trim();
    };
    let stepT = null;
    $$("[data-step]", d).forEach((btn) => (btn.onclick = () => {
      pk.value = Math.max(1, (parseInt(pk.value, 10) || 1) + +btn.dataset.step);
      vibrate(6); mark();
      clearTimeout(stepT); stepT = setTimeout(flushInline, 600);
    }));
    [q || pk, n].forEach((inp) => {
      inp.addEventListener("input", mark);
      inp.addEventListener("change", flushInline);
      inp.addEventListener("keydown", (ev) => { if (ev.key === "Enter") { ev.preventDefault(); inp.blur(); } });
      inp.addEventListener("blur", () => setTimeout(() => { if (!editingInline() && pendingRender) { pendingRender = false; render(); } }, 50));
    });
  });
  $$("[data-dish]", root).forEach((b) => (b.onclick = async () => { await flushInline(); openEntry = null; render(); openDishSheet(null, b.dataset.dish); }));
  $$("[data-itemsheet]", root).forEach((b) => (b.onclick = async () => { await flushInline(); openEntry = null; openItemSheet(+b.dataset.itemsheet); }));
  $$("[data-move]", root).forEach((b) => (b.onclick = async () => {
    const [id, st] = b.dataset.move.split("|");
    await flushInline();
    const e = find(+id), from = storeOf(e), before = e.store;
    const r = await api({ op: "miss", id: +id, from, to: st });
    openEntry = null;
    toast(`${e.name} → ${st}`, async () => { await api({ op: "miss_undo", id: +id, store: before }); load(); });
    load();
    if (r.ask) {
      const always = await dialog({ title: `${e.name} immer bei ${st}?`, text: `Gab es bei ${from} jetzt schon mehrmals nicht. Soll es künftig gleich bei ${st} stehen?`,
        ok: `Immer ${st}`, no: "Nein" });
      await api({ op: "miss_answer", item_id: e.item_id, from, to: st, always });
      if (always) toast(`${e.name} steht künftig bei ${st}`);
      load();
    }
  }));
}

// Marktlogo oder farbiger Kreis mit Anfangsbuchstaben
function storeLogo(name, size = 40) {
  const r = (S.store_rows || []).find((x) => x.name === name);
  if (r && r.logo) return `<img class="slogo" src="${esc(r.logo)}" alt="${esc(name)}" style="width:${size}px;height:${size}px" loading="lazy">`;
  let h = 0;
  for (const c of name) h = (h * 31 + c.charCodeAt(0)) % 360;
  return `<span class="slogo initial" style="width:${size}px;height:${size}px;background:hsl(${h} 55% 42%)">${esc(name.slice(0, 2))}</span>`;
}

function renderShop() {
  const list = shopList();
  const open = list.entries.filter((e) => !e.done);
  const done = list.entries.filter((e) => e.done).sort((a, b) => b.done_at - a.done_at);
  const byId = Object.fromEntries(list.entries.map((e) => [e.id, e]));
  const counts = Object.fromEntries(S.stores.map((s) => [s, open.filter((e) => storeOf(e) === s).length]));

  // Alle Maerkte in einer waagerecht scrollbaren Zeile: mit Artikeln und vor Ort zuerst, leere blass dahinter
  const hereStores = S.me.stores || [];
  if (storeTab !== "Alle" && !S.stores.includes(storeTab)) storeTab = "Alle";
  const busy = (st) => counts[st] > 0 || hereStores.includes(st);
  const tabs = ["Alle", ...S.stores.filter(busy), ...S.stores.filter((st) => !busy(st))];
  const bar = $("#store-tabs");
  const keepScroll = bar.scrollLeft;
  bar.innerHTML = tabs.map((t) => {
    const n = t === "Alle" ? open.length : counts[t];
    if (t === "Alle") return `<button data-store="Alle" class="all ${storeTab === "Alle" ? "on" : ""}">Alle${n ? `<span class="count">${n}</span>` : ""}</button>`;
    return `<button data-store="${esc(t)}" class="logo-tab ${t === storeTab ? "on" : ""} ${!n ? "empty" : ""}" title="${esc(t)}" aria-label="${esc(t)}">
      ${storeLogo(t, 40)}${n ? `<span class="badge-c">${n}</span>` : ""}</button>`;
  }).join("");
  bar.scrollLeft = keepScroll;
  const cur = $("#store-tabs .on");
  if (cur && (cur.offsetLeft < bar.scrollLeft || cur.offsetLeft + cur.offsetWidth > bar.scrollLeft + bar.clientWidth))
    bar.scrollTo({ left: cur.offsetLeft - 8, behavior: "smooth" });
  $$("#store-tabs button[data-store]").forEach((b) => (b.onclick = () => { storeTab = b.dataset.store; renderShop(); }));

  let html = "";
  const stores = storeTab === "Alle" ? S.stores : [storeTab];
  const storesOpen = S.stores.filter((s) => counts[s] > 0).length;
  for (const s of stores) {
    const ids = S.order[s].filter((id) => byId[id] && !byId[id].done && storeOf(byId[id]) === s);
    if (!ids.length) continue;
    const learned = S.learned_sessions[s];
    // Abteilungen in der Reihenfolge des Laufwegs (mittlere Position ihrer Artikel)
    const groups = new Map();
    ids.forEach((id, i) => { const c = byId[id].category; if (!groups.has(c)) groups.set(c, { ids: [], sum: 0 }); const g = groups.get(c); g.ids.push(id); g.sum += i; });
    const depts = [...groups].sort((a, b) => a[1].sum / a[1].ids.length - b[1].sum / b[1].ids.length);
    html += `<div class="group">${storeTab === "Alle" && storesOpen > 1 ? `<div class="store-title">${storeLogo(s, 30)}<b>${esc(s)}</b></div>` : ""}
      ${depts.map(([c, g]) => `<section class="aisle" style="--c:${catColor(c)}"><h3 class="sign">${catTile(c)}<span>${esc(catName(c))}</span></h3>
        <div class="entries">${g.ids.map((id) => entryRow(byId[id], {}, list)).join("")}</div></section>`).join("")}
      ${storeTab !== "Alle" ? `<div class="learn-note">${learned ? `Sortiert nach eurem Laufweg (${learned} ${learned === 1 ? "Einkauf" : "Einkäufe"} gelernt)` : "Sortiert nach Kategorie – lernt mit jedem Einkauf euren Laufweg"}</div>` : ""}
    </div>`;
  }
  // Einkauf im Gang: was in den letzten 3 Stunden abgehakt wurde, liegt "im Wagen"
  const since = Date.now() / 1000 - 3 * 3600, mine = (e) => storeTab === "Alle" || storeOf(e) === storeTab;
  const cart = done.filter((e) => e.done_at > since && mine(e)), left = open.filter(mine).length;
  $("#trip").innerHTML = cart.length && left ? `<div class="trip"><span><b>${cart.length}</b> im Wagen, <b>${left}</b> ${left === 1 ? "fehlt" : "fehlen"} noch</span>
    <div class="progress"><div style="width:${Math.round(100 * cart.length / (cart.length + left))}%"></div></div></div>` : "";
  if (!open.length && cart.length > 2) {
    const min = Math.max(1, Math.round((cart[0].done_at - cart[cart.length - 1].done_at) / 60));
    const cats = [...new Set(cart.map((e) => e.category))].slice(0, 6);
    html = `<div class="empty finish"><div class="tiles">${cats.map((c) => catTile(c)).join("")}</div><b>Alles im Wagen</b>${cart.length} Artikel in ${min} ${min === 1 ? "Minute" : "Minuten"}.</div>`;
  } else if (!open.length) html = `<div class="empty"><div class="tiles">${["obst", "milch", "brot"].map((c) => catTile(c)).join("")}</div><b>Die Liste ist leer</b>Tippe auf das Plus und trag ein, was fehlt.</div>`;
  else if (!html) html = `<div class="empty"><div class="tiles">${storeLogo(storeTab, 52)}</div><b>Nichts für ${esc(storeTab)}</b>Was du jetzt eintippst, landet bei ${esc(storeTab)}.</div>`;
  const hist = (storeTab === "Alle" ? done : done.filter((e) => storeOf(e) === storeTab)).slice(0, 50);
  if (hist.length) {
    html += `<div class="group-title hist-title"><b>Zuletzt gekauft</b><small>Pfeile setzen es wieder auf die Liste</small></div>
      <div class="entries history">${hist.slice(0, histAll ? 50 : 5).map((e) => entryRow(e, { noEdit: true })).join("")}</div>${hist.length > 5 ? `<button class="btn-ghost wide" id="hist-more">${histAll ? "Weniger zeigen" : `Alle ${hist.length} zeigen`}</button>` : ""}`;
  }
  $("#shop-list").innerHTML = html;
  if ($("#hist-more")) $("#hist-more").onclick = () => { histAll = !histAll; renderShop(); };
  bindEntries($("#shop-list"), list);
}

// ---------- Schnelleingabe + Assistent
const addInput = $("#add-input");
async function addFromInput() {
  const text = addInput.value.trim();
  if (!text) return;
  addInput.value = "";
  if (/^\d{8}$|^\d{12,14}$/.test(text)) { renderAutocomplete(); return handleCode(text, scanTarget()); }
  const r = await api({ op: "add", list_id: S.shop_list_id, text, store: storeTab && storeTab !== "Alle" ? storeTab : null });
  vibrate(8);
  await load();
  renderAutocomplete();
  const ids = [...r.added, ...r.existing];
  const single = ids.length === 1 ? ids[0] : null;
  if (r.created && r.created.length) {
    askPacks(r.created, single ? () => focusEntry(single) : null);
  } else if (single) {
    if (!r.added.length) toast("Steht schon auf der Liste");
    focusEntry(single);
  } else {
    keepAssist();
  }
}

// Eintrag auf der Liste zeigen und aufklappen (Menge/Notiz)
let noAssistUntil = 0;
function focusEntry(id) {
  const e = shopList().entries.find((x) => x.id === id);
  if (!e) return;
  noAssistUntil = Date.now() + 1500;
  addInput.value = "";
  addInput.blur();
  assistOpen = false;
  $("#autocomplete").innerHTML = "";
  if (storeTab !== "Alle" && storeOf(e) !== storeTab) storeTab = storeOf(e);
  openEntry = id;
  render();
  setTimeout(() => {
    const w = $(`.entry-wrap[data-wrap="${id}"]`);
    if (!w) return;
    w.scrollIntoView({ behavior: "smooth", block: "center" });
    w.classList.add("flash");
  }, 60);
}

// ---------- feste Einheit / Packungsgroesse
function packFields(id, amount, unit, allowNone) {
  const units = S.pack_units || ["Stück", "g", "kg", "ml", "l"];
  const cur = unit === null || unit === undefined ? (allowNone ? "" : "Stück") : unit;
  return `<div class="pack-row">
    <input type="number" inputmode="decimal" min="0" step="any" id="${id}-amt" value="${amount ?? 1}" ${cur === "" ? "disabled" : ""} aria-label="Packungsgröße">
    <select id="${id}-unit">${allowNone ? `<option value="" ${cur === "" ? "selected" : ""}>keine feste Einheit</option>` : ""}
      ${units.map((u) => `<option ${u === cur ? "selected" : ""}>${esc(u)}</option>`).join("")}</select></div>`;
}
function bindPackFields(sh, id) {
  const amt = $(`#${id}-amt`, sh), unit = $(`#${id}-unit`, sh);
  unit.addEventListener("change", () => {
    amt.disabled = unit.value === "";
    if (unit.value === "Stück" || ["Packung", "Dose", "Flasche", "Becher", "Glas", "Bund", "Rolle", "Beutel", "Netz"].includes(unit.value)) amt.value = amt.value || 1;
  });
  return () => (unit.value === "" ? { amount: null, unit: null } : { amount: amt.value || 1, unit: unit.value });
}
function guessPack(q) {          // "500 g" -> Packung 500 g; "3" -> 3 Stueck
  const m = (q || "").match(/^(\d+(?:[.,]\d+)?)\s*(g|kg|ml|l)$/i);
  if (m) return { amount: m[1].replace(",", "."), unit: m[2].toLowerCase(), count: 1 };
  const n = parseInt(q, 10);
  return { amount: 1, unit: "Stück", count: n > 0 ? n : 1 };
}
function askPacks(queue, done) {
  const c = queue[0];
  if (!c) return;
  const g = guessPack(c.qty);
  openSheet(`<h3>Neu: ${esc(c.name)}</h3>
    <label>Feste Einheit</label>${packFields("n", g.amount, g.unit, false)}
    <div class="info" style="margin-top:8px">Danach gibst du auf der Liste nur noch die Anzahl an, z. B. 3 × 200 g. Ändern geht später in den Stammdaten (⋯).</div>
    <label>Anzahl</label>
    <div class="stepper big"><button data-nstep="-1">−</button><input type="number" inputmode="numeric" min="1" id="n-count" value="${g.count}"><button data-nstep="1">+</button></div>
    <div class="sheet-actions"><button class="btn-ghost" id="n-skip">Ohne Einheit</button><button class="btn" id="n-save">Speichern</button></div>`,
  (sh) => {
    const get = bindPackFields(sh, "n");
    const cnt = $("#n-count", sh);
    $$("[data-nstep]", sh).forEach((b) => (b.onclick = () => { cnt.value = Math.max(1, (parseInt(cnt.value, 10) || 1) + +b.dataset.nstep); }));
    const next = () => { closeSheet(); if (queue.length > 1) setTimeout(() => askPacks(queue.slice(1), done), 150); else if (done) setTimeout(done, 120); };
    const save = async () => {
      const e = shopList().entries.find((x) => x.id === c.entry_id) || {};
      const p = get();
      await api({ op: "set_pack", item_id: e.item_id, amount: p.amount, unit: p.unit, entry_id: c.entry_id,
        packs: Math.max(1, parseInt(cnt.value, 10) || 1) });
      await load();
      next();
    };
    $("#n-save", sh).onclick = save;
    $("#n-skip", sh).onclick = next;
    $$("input", sh).forEach((i) => i.addEventListener("keydown", (ev) => { if (ev.key === "Enter") { ev.preventDefault(); save(); } }));
  });
}
addInput.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); addFromInput(); } });
addInput.addEventListener("input", () => { renderAutocomplete(); renderAssist(); });
addInput.addEventListener("focus", () => {
  if (window.scrollY > 0) requestAnimationFrame(() => window.scrollTo(0, 0));      // sonst liegen die Vorschlaege ausser Sicht
  assistOpen = true; renderAssist(); renderAutocomplete(); });
addInput.addEventListener("blur", () => { setTimeout(() => { if (document.activeElement !== addInput) { assistOpen = false; renderAutocomplete(); if (Date.now() > noAssistUntil) keepAssist(); else renderAssist(); } }, 250); });

function keepAssist() {           // Vorschlaege nach dem Befuellen noch kurz zeigen
  assistOpen = true;
  clearTimeout(assistTimer);
  assistTimer = setTimeout(() => { if (document.activeElement !== addInput) { assistOpen = false; renderAssist(); renderAutocomplete(); } }, 20000);
  renderAssist();
}

function norm(s) { return s.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, ""); }
function similar(a, b) {          // Bigramm-Aehnlichkeit 0..1
  if (a === b) return 1;
  if (a.length < 2 || b.length < 2) return 0;
  const bg = (x) => { const m = new Map(); for (let i = 0; i < x.length - 1; i++) { const k = x.slice(i, i + 2); m.set(k, (m.get(k) || 0) + 1); } return m; };
  const A = bg(a), B = bg(b);
  let hit = 0;
  for (const [k, n] of A) hit += Math.min(n, B.get(k) || 0);
  return (2 * hit) / (a.length + b.length - 2);
}
const splitItems = (v) => v.split(/;|,(?!\d)|(?<!\d),/);      // "1,5 l Milch" bleibt zusammen
function renderAutocomplete() {
  const box = $("#autocomplete");
  const raw = splitItems(addInput.value).pop().trim();
  if (!raw || !S || document.activeElement !== addInput) { box.innerHTML = ""; return; }
  const qtyM = raw.match(/^(\d+[.,]?\d*\s*(x|g|kg|l|ml|stk)?)\s+/i);
  const nameRaw = qtyM ? raw.slice(qtyM[0].length).trim() : raw;
  const q = norm(nameRaw);
  if (!q) { box.innerHTML = ""; return; }
  const open = shopList().entries.filter((e) => !e.done);
  const onIds = new Set(open.map((e) => e.item_id));
  const onList = open.map((e) => {
    const n = norm(e.name);
    const score = n === q ? 3 : n.startsWith(q) ? 2.5 : n.includes(q) || (q.length >= 4 && q.includes(n)) ? 2 : similar(n, q);
    return { e, score };
  }).filter((x) => x.score >= 0.55).sort((a, b) => b.score - a.score).slice(0, 3);
  const hits = S.catalog.filter((c) => !onIds.has(c.id) && (norm(c.name).includes(q) || (c.aliases || []).some((a) => norm(a).startsWith(q))))
    .sort((a, b) => (norm(a.name).startsWith(q) ? 0 : 1) - (norm(b.name).startsWith(q) ? 0 : 1) || a.name.length - b.name.length)
    .slice(0, 5);
  const exact = S.catalog.some((c) => norm(c.name) === q || (c.aliases || []).some((a) => norm(a) === q)) || onList.some((x) => norm(x.e.name) === q);
  let html = "";
  if (onList.length) html += `<div class="ac-label">${onList.some((x) => x.score >= 2) ? "Schon auf der Liste" : "Ähnlich auf der Liste"}</div>`
    + onList.map((x) => `<button class="onlist" data-jump="${x.e.id}"><span>${esc(x.e.name)}${x.e.qty ? ` <small class="muted">${esc(x.e.qty)}</small>` : ""}</span><span class="muted">ansehen</span></button>`).join("");
  if (hits.length) html += (onList.length ? `<div class="ac-label">Hinzufügen</div>` : "")
    + hits.map((h) => `<button data-name="${esc(h.name)}"><span class="ac-name">${catTile(h.category, "s")}<span>${esc(h.name)}${h.pack ? ` <small class="muted">${esc(h.pack)}</small>` : ""}</span></span></button>`).join("");
  if (!exact) html += `<button class="addnew" data-new="1"><span>„${esc(nameRaw)}“ hinzufügen?</span>${ico("plus")}</button>`;
  box.innerHTML = html;
  $$("button", box).forEach((b) => (b.onmousedown = (e) => e.preventDefault()));
  $$("[data-jump]", box).forEach((b) => (b.onclick = () => focusEntry(+b.dataset.jump)));
  $$("[data-name], [data-new]", box).forEach((b) => (b.onclick = async () => {
    const parts = splitItems(addInput.value);
    parts.pop();
    parts.push((qtyM ? qtyM[1] + " " : "") + (b.dataset.name || nameRaw));
    addInput.value = parts.join(", ");
    await addFromInput();
  }));
}

function renderAssist() {
  const box = $("#assist");
  if (!S || !assistOpen || addInput.value.trim()) { box.innerHTML = ""; return; }
  const openIds = openItemIds();
  const sugg = S.suggestions.filter((s) => !openIds.has(s.item_id)).slice(0, 5);
  const freq = S.frequent.filter((f) => !openIds.has(f.item_id) && !sugg.some((s) => s.item_id === f.item_id)).slice(0, 12);
  let html = "";
  if (sugg.length) {
    html += `<div class="card"><div class="muted" style="font-size:13px;margin-bottom:2px">Wäre mal wieder Zeit für …</div>
      ${sugg.map((s) => `<div class="sugg"><div class="txt"><b>${esc(s.name)}</b>
        <small>${fmtAgo(s.since_days)}, sonst ${fmtEvery(s.interval_days)}</small></div>
        <button class="no" data-snooze="${s.item_id}">Noch da</button><button class="yes" data-add="${esc(s.name)}">Drauf</button></div>`).join("")}</div>`;
  }
  if (freq.length) {
    html += `<div class="chips" style="margin:4px 0 8px">${freq.map((f) => `<button class="chip" data-add="${esc(f.name)}">+ ${esc(f.name)}</button>`).join("")}</div>`;
  }
  box.innerHTML = html;
  $$("[data-add]", box).forEach((b) => {
    b.onmousedown = (e) => e.preventDefault();
    b.onclick = async () => {
      vibrate(8);
      b.disabled = true;
      await api({ op: "add_item", name: b.dataset.add, source: b.classList.contains("yes") ? "vorschlag" : "app",
        store: b.classList.contains("yes") || storeTab === "Alle" ? null : storeTab });
      keepAssist(); load();
    };
  });
  $$("[data-snooze]", box).forEach((b) => {
    b.onmousedown = (e) => e.preventDefault();
    b.onclick = async () => { await api({ op: "snooze", item_id: +b.dataset.snooze }); keepAssist(); load(); };
  });
}

// ---------- Bearbeiten
async function openItemSheet(itemId) {
  const { item } = await api({ op: "item_detail", item_id: itemId });
  const rhythm = item.learned_interval ? `Gelernt: etwa ${fmtEvery(item.learned_interval)} (${item.purchases} Käufe)`
    : `${item.purchases}× gekauft – Rhythmus wird ab dem zweiten Kauf gelernt`;
  const stores = ["", ...S.stores];
  openSheet(`<h3>${esc(item.name)}</h3>
    <label>Name</label><input type="text" id="i-name" value="${esc(item.name)}">
    ${(item.aliases || []).length ? `<label>Auch erkannt als</label><div class="chips">${item.aliases.map((a) => `<button class="chip" data-alias="${esc(a)}">${esc(a)} ✕</button>`).join("")}</div>` : ""}
    <label>Kategorie</label><select id="i-cat">${S.categories.map((c) => `<option value="${c.id}" ${c.id === item.category ? "selected" : ""}>${esc(c.name)}</option>`).join("")}</select>
    <label>Standard-Markt</label><div class="chips" id="i-store">${stores.map((s) => `<button class="chip ${(item.default_store || "") === s ? "on" : ""}" data-s="${esc(s)}">${s || "egal"}</button>`).join("")}</div>
    <label>Feste Einheit</label>${packFields("i", item.pack_amount_ui, item.pack_unit_ui, true)}
    <label>Rhythmus</label><div class="info">${rhythm}</div>
    <input type="number" id="i-int" min="0" step="1" value="${item.interval_days || ""}" placeholder="eigener Rhythmus in Tagen (optional)" style="margin-top:8px">
    <label>Barcode, QR-Code &amp; NFC</label>
    <div id="i-codes" data-item="${item.id}">${codesHtml(item)}</div>
    <div class="code-actions">
      <button class="btn-ghost" id="i-scan">${BARCODE_SVG} Barcode</button>
      <button class="btn-ghost" id="i-qr">▦ QR-Etikett</button>
      <button class="btn-ghost" id="i-nfc">📶 NFC</button>
    </div>
    <div class="sheet-actions"><button class="btn-ghost danger" id="i-del">Artikel löschen</button><button class="btn" id="i-save">Speichern</button></div>`,
  (sh) => {
    let store = item.default_store || "";
    $$("#i-store .chip", sh).forEach((b) => (b.onclick = () => { store = b.dataset.s; $$("#i-store .chip", sh).forEach((x) => x.classList.toggle("on", x === b)); }));
    $$("[data-alias]", sh).forEach((b) => (b.onclick = async () => { await api({ op: "delete_alias", name: b.dataset.alias }); b.remove(); load(); }));
    bindCodes(sh, item);
    const tgt = { id: item.id, name: item.name };
    $("#i-scan", sh).onclick = () => startScan(tgt);
    $("#i-qr", sh).onclick = async () => {
      const r = await api({ op: "new_qr_tag", item: item.name });
      await load();
      showQr(r.tag_id, item.name);
    };
    $("#i-nfc", sh).onclick = () => learnNfcFor(item, $("#i-nfc", sh));
    const getPack = bindPackFields(sh, "i");
    $("#i-save", sh).onclick = async () => {
      const pk = getPack();
      if (String(pk.amount) !== String(item.pack_amount_ui ?? null) || pk.unit !== (item.pack_unit_ui ?? null))
        await api({ op: "set_pack", item_id: item.id, amount: pk.amount, unit: pk.unit });
      const r = await api({ op: "update_item", item_id: item.id, data: { name: $("#i-name").value.trim() || item.name, category: $("#i-cat").value,
        default_store: store || null, interval_days: $("#i-int").value } });
      if (r.conflict) {
        if (!(await dialog({ title: `„${r.conflict}“ gibt es schon`, ok: "Zusammenführen",
          text: `Beide Artikel zu „${r.conflict}“ zusammenführen? Einträge auf der Liste, Käufe, Barcodes und Tags von „${item.name}“ wandern mit.` }))) return;
        await api({ op: "merge_item", item_id: item.id, into_id: r.conflict_id });
        toast(`${item.name} → ${r.conflict}`);
      }
      closeSheet(); load();
    };
    $("#i-del", sh).onclick = async () => {
      if (!(await ask(`${item.name} löschen?`, "Der Artikel verschwindet samt Kaufhistorie und gelerntem Rhythmus."))) return;
      await api({ op: "delete_item", item_id: item.id }); closeSheet(); load();
    };
  });
}

// ---------- Codes in den Stammdaten
const BARCODE_SVG = `<svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor" aria-hidden="true" style="vertical-align:-3px"><path d="M2 5h2v14H2zm3 0h1v14H5zm2 0h3v14H7zm4 0h1v14h-1zm3 0h2v14h-2zm3 0h1v14h-1zm2 0h3v14h-3z"/></svg>`;
function codesHtml(item) {
  const rows = [];
  for (const b of item.barcodes || []) rows.push(`<div class="tag-row"><span class="code-ico">${BARCODE_SVG}</span><div class="txt"><b>${esc(b.product || "Barcode")}</b>
      <small>${esc([b.brand, b.qty, b.code].filter(Boolean).join(" · "))}</small></div>
      <button class="btn-ghost danger" data-ibc="${esc(b.code)}" aria-label="Barcode löschen">${ico("x")}</button></div>`);
  for (const t of item.tags || []) {
    const qr = t.tag_id.startsWith("einkauf-");
    rows.push(`<div class="tag-row"><span class="code-ico">${qr ? "▦" : "📶"}</span><div class="txt"><b>${qr ? "QR-Etikett" : "NFC-Tag"}</b>
      <small>${esc(t.tag_id)}</small></div>
      ${qr ? `<button class="btn-ghost" data-iqr="${esc(t.tag_id)}">QR</button>` : ""}
      <button class="btn-ghost danger" data-itag="${esc(t.tag_id)}" aria-label="Tag löschen">${ico("x")}</button></div>`);
  }
  return rows.length ? rows.join("") : `<p class="muted" style="margin:4px 0">Noch nichts hinterlegt.</p>`;
}
function bindCodes(sh, item) {
  $$("[data-ibc]", sh).forEach((x) => (x.onclick = async () => {
    if (!(await ask("Barcode löschen?", "Beim nächsten Scan fragt die App wieder, was es ist."))) return;
    await api({ op: "delete_barcode", code: x.dataset.ibc }); refreshCodes(item.id); load();
  }));
  $$("[data-itag]", sh).forEach((x) => (x.onclick = async () => {
    if (!(await ask("Tag löschen?", "Beim Scannen kommt dann nichts mehr auf die Liste."))) return;
    await api({ op: "delete_tag", tag_id: x.dataset.itag }); refreshCodes(item.id); load();
  }));
  $$("[data-iqr]", sh).forEach((x) => (x.onclick = () => showQr(x.dataset.iqr, item.name)));
}
async function refreshCodes(itemId) {
  const box = $("#i-codes");
  if (!box || $("#sheet").hidden || +box.dataset.item !== itemId) return null;
  const { item } = await api({ op: "item_detail", item_id: itemId });
  box.innerHTML = codesHtml(item);
  bindCodes($("#sheet"), item);
  const u = $("#i-unit"), a = $("#i-amt");      // Packungsgroesse aus dem Barcode uebernommen
  if (u && a && u.value === "" && item.pack_unit_ui) { u.value = item.pack_unit_ui; a.value = item.pack_amount_ui; a.disabled = false; }
  return item;
}
async function linkCode(code, it, force = false) {
  const tag = code.match(/home-assistant\.io\/tag\/([\w-]+)/);
  if (tag) {                     // eigenes QR-Etikett / HA-Tag einem Artikel zuordnen
    await api({ op: "assign_tag", tag_id: tag[1], item: it.name });
    toast(`Code gehört jetzt zu ${it.name}`);
  } else {
    const r = await api({ op: "link_barcode", code, item_id: it.id, force });
    if (!r.ok) return toast(r.error || "Barcode nicht gespeichert");
    if (r.conflict) {
      if (await ask("Barcode schon vergeben", `Der Code gehört bisher zu ${r.conflict}. Zu ${it.name} umhängen?`, "Umhängen"))
        return linkCode(code, it, true);
      return;
    }
    toast(r.product ? `${r.product} → ${it.name}` : `Barcode für ${it.name} gespeichert`);
  }
  vibrate(15);
  await load();
  refreshCodes(it.id);
}
let nfcPoll = null;
async function learnNfcFor(item, btn) {
  const before = ((await api({ op: "item_detail", item_id: item.id })).item.tags || []).length;
  await api({ op: "tag_learn", on: true, item_id: item.id });
  toast("Jetzt den NFC-Tag ans Handy halten");
  let left = 120;
  clearInterval(nfcPoll);
  const stop = () => { clearInterval(nfcPoll); nfcPoll = null; if (btn.isConnected) btn.textContent = "📶 NFC"; };
  btn.textContent = `📶 Tag scannen … ${left}`;
  nfcPoll = setInterval(async () => {
    left -= 2;
    if (!btn.isConnected || $("#sheet").hidden) { stop(); api({ op: "tag_learn", on: false }); return; }
    if (left <= 0) { stop(); return; }
    btn.textContent = `📶 Tag scannen … ${left}`;
    const it = await refreshCodes(item.id);
    if (it && (it.tags || []).length > before) { stop(); vibrate(20); toast(`NFC-Tag für ${item.name} gespeichert`); }
  }, 2000);
}

// ---------- Woche
const STAPLES = ["salz", "pfeffer", "salz und pfeffer", "wasser", "öl", "olivenöl", "rapsöl", "sonnenblumenöl", "zucker", "pflanzenöl", "speiseöl"];
const looksStaple = (line) => {
  if (/:\s*$/.test(line)) return true;          // Zwischenueberschrift 'Für den Teig:'
  if (/^\s*\d+\s*(prise|msp)/i.test(line)) return true;
  const n = line.toLowerCase().replace(/^(n\.\s*b\.|etwas|nach belieben)\s+/, "").replace(/^[\d.,½¼¾\s-]+(g|kg|ml|l|el|tl|prise\w*|msp\.?)?\s+/, "").split(/[,(]/)[0].trim();
  return STAPLES.includes(n);
};
const findUrl = (v) => (v.match(/https?:\/\/[^\s"'<>]+/i) || [null])[0];
const chefkochSearch = (q) => `https://www.chefkoch.de/rs/s0/${encodeURIComponent(q.trim())}/Rezepte.html`;
const expanded = new Set();   // Mahlzeiten mit aufgeklappten Zutaten
const adding = new Set();     // Tage mit offenem Feld fuer ein weiteres Gericht
let ddPicked = false;
let drag = null;

const isToday = (key) => {
  const t = new Date();
  return key === `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, "0")}-${String(t.getDate()).padStart(2, "0")}`;
};
const allMeals = () => S.week.flatMap((d) => d.meals);

// Bearbeitungszustand: "n:<tag>" = neues Gericht an diesem Tag, "m:<id>" = Zutaten einer Mahlzeit auf die Liste
function startEdit(key, data, extra = {}) {
  weekEdit[key] = {
    title: data.title || data.dish || data.name || "", url: data.url || null, image: data.image || null, servings: data.servings || null,
    portions: data.servings ? data.portions || data.servings : null,
    items: (data.ingredients || []).map((line, i) => ({
      line, on: data.lines ? data.lines.includes(line) : data.skip ? !data.skip.includes(line) && !(looksStaple(line)) : data.staples ? !data.staples[i] : !looksStaple(line) })),
    ...extra,
  };
}

function dishSuggestions() {
  const inWeek = new Set(allMeals().map((m) => (m.dish || "").toLowerCase()));
  const now = Date.now() / 1000;
  return S.dishes.filter((d) => !inWeek.has(d.name.toLowerCase()) && d.used && (!d.last_used || now - d.last_used > 10 * 86400))
    .sort((a, b) => b.used - a.used || (a.last_used || 0) - (b.last_used || 0)).slice(0, 6);
}

// Menge einer Zutatenzeile auf die geplanten Portionen umrechnen (nur Anzeige, gespeichert bleibt das Rezept)
const FRACS = { "½": 0.5, "¼": 0.25, "¾": 0.75, "⅓": 1 / 3, "⅔": 2 / 3 };
function scaleLine(line, portions, servings) {
  if (!portions || !servings || portions === servings) return line;
  const f = portions / servings;
  return line.replace(/^(\s*(?:ca\.\s*)?)(\d+\s*\/\s*\d+|[\d.,]+|[½¼¾⅓⅔])(?:(\s*[-–]\s*)([\d.,]+))?(?=\s|[a-zA-Z])/, (all, pre, a, dash, b) => {
    const num = (x) => FRACS[x] || (x.includes("/") ? x.split("/")[0] / x.split("/")[1] : parseFloat(x.replace(",", ".")));
    const out = (x) => { const v = num(x) * f; return isNaN(v) ? x : String(v >= 10 ? Math.round(v) : Math.round(v * 100) / 100).replace(".", ","); };
    return pre + out(a) + (b ? dash + out(b) : "");
  });
}

function editorHtml(key) {
  const ed = weekEdit[key];
  const n = ed.items.filter((i) => i.on).length;
  return `<div class="editor">
    ${ed.servings && ed.items.length ? `<div class="portions"><span>Portionen${ed.portions !== ed.servings ? `<small class="muted"> · Rezept für ${ed.servings}</small>` : ""}</span>
      <div class="stepper"><button data-port="${key}|-1" aria-label="weniger">−</button><b>${ed.portions}</b><button data-port="${key}|1" aria-label="mehr">+</button></div></div>` : ""}
    ${ed.items.length ? `<div class="muted small">Tippen = nicht auf die Liste (Vorrat)</div>` : ""}
    <div class="ings">${ed.items.map((it, i) => `<button class="chip ing ${it.on ? "on" : "off"}" data-tog="${key}|${i}">${it.on ? "✓ " : ""}${esc(scaleLine(it.line, ed.portions, ed.servings))}</button>`).join("")}</div>
    <input class="ing-add" data-key="${key}" placeholder="+ Zutat hinzufügen" enterkeyhint="done">
    ${!ed.url && ed.title && !ed.mealId ? `<a class="small" href="${chefkochSearch(ed.title)}" target="_blank" rel="noopener">Rezepte zu „${esc(ed.title)}“ bei Chefkoch suchen ↗</a>` : ""}
    <div class="row-actions"><button class="btn" data-save="${key}">${n ? `Speichern + ${n} auf die Liste` : "Speichern"}</button>
    ${n && !ed.mealId ? `<button class="btn-ghost" data-save-only="${key}">Nur speichern</button>` : ""}
    <button class="btn-ghost" data-cancel="${key}">Abbrechen</button></div></div>`;
}

function mealHtml(m) {
  const key = "m:" + m.id;
  const n = m.ingredients.length;
  const open = expanded.has(m.id);
  let foot;
  if (weekEdit[key]) foot = editorHtml(key);
  else foot = `<div class="meal-foot"><button class="ing-toggle" data-exp="${m.id}">${n ? `${ico("chevron-down", open ? "up" : "")}${n} ${n === 1 ? "Zutat" : "Zutaten"}` : "Keine Zutaten"}</button>
      <button class="btn-ghost small ${m.on_list || m.bought ? "onlist" : ""}" data-tolist="${m.id}">${m.on_list ? "✓ Auf der Liste" : m.bought ? "✓ Eingekauft" : "Auf die Liste …"}</button></div>`
    + (open && n ? `<div class="ings">${m.ingredients.map((x) => `<span class="chip">${esc(scaleLine(x, m.portions, m.servings))}</span>`).join("")}</div>` : "");
  return `<div class="meal" data-meal="${m.id}">
    <div class="dish-row">${m.image ? `<img class="thumb" src="${esc(m.image)}" alt="" loading="lazy" referrerpolicy="no-referrer">` : `<span class="thumb ph">${ico("utensils")}</span>`}
      <div class="dish-title" data-dish-open="${m.id}" title="${esc(m.title)}">${esc(m.short)}</div>
      ${m.url ? `<a class="recipe-link" href="${esc(m.url)}" target="_blank" rel="noopener" title="Rezept öffnen">${ico("external-link")}</a>` : ""}
      <span class="drag" data-drag="${m.id}" title="Ziehen zum Verschieben">${ico("grip-vertical")}</span></div>
    ${foot}</div>`;
}

function newSlotHtml(day, hasMeals) {
  const key = "n:" + day;
  if (weekEdit[key]) {
    const ed = weekEdit[key];
    return `<div class="meal new">
      <div class="dish-row">${ed.image ? `<img class="thumb" src="${esc(ed.image)}" alt="">` : ""}<div class="dish-title static">${esc(ed.title)}</div></div>
      ${editorHtml(key)}</div>`;
  }
  if (hasMeals && !adding.has(day)) return `<button class="add-more" data-addmore="${day}">+ Gericht</button>`;
  return `<input class="dish" data-slot="${day}" placeholder="${hasMeals ? "Weiteres Gericht (oder Rezept-Link)" : "Was gibt's? (oder Rezept-Link)"}" enterkeyhint="done" autocomplete="off">
    <div class="dd" data-dd="${day}" hidden></div>`;
}

function renderWeek() {
  const days = S.week.filter((d) => !d.extra).map((d) => d.day);
  const d0 = new Date(days[0] + "T12:00"), d6 = new Date(days[6] + "T12:00");
  const f = (d) => `${d.getDate()}.${d.getMonth() + 1}.`;
  const rel = { "-1": "Letzte Woche", 0: "Diese Woche", 1: "Nächste Woche" }[weekOffset];
  $("#week-label").innerHTML = `${rel ? `<small>${rel}</small>` : ""}${f(d0)} – ${f(d6)}`;

  const active = document.activeElement;
  if (drag || (active && active.closest && active.closest("#week-days") && active.tagName === "INPUT")) { renderWeekLists(); return; }

  $("#week-days").innerHTML = S.week.map((d) => {
    const head = d.extra
      ? `<div class="day-head"><b>Extras</b><small>Dessert, Kuchen, Snacks</small></div>`
      : (() => { const dt = new Date(d.day + "T12:00"); return `<div class="day-head"><b>${isToday(d.day) ? "Heute" : DAYS_LONG[dt.getDay()]}</b><small>${dt.getDate()}.${dt.getMonth() + 1}.</small></div>`; })();
    const empty = !d.meals.length && !weekEdit["n:" + d.day];
    return `<div class="card day ${isToday(d.day) ? "today" : !d.extra && new Date(d.day + "T23:59") < new Date() ? "past" : ""} ${d.extra ? "extra" : ""} ${empty ? "empty-day" : ""}" data-day="${d.day}">
      ${head}${d.meals.map(mealHtml).join("")}${newSlotHtml(d.day, d.meals.length > 0)}</div>`;
  }).join("");
  bindWeek();
  renderWeekLists();
}

function bindWeek() {
  // Tag antippen: alle Zutaten des Tages auf/zu
  $$("#week-days .day-head").forEach((h) => (h.onclick = () => {
    const d = S.week.find((x) => x.day === h.closest(".day").dataset.day);
    if (!d || !d.meals.length) return;
    const allOpen = d.meals.every((m) => expanded.has(m.id));
    d.meals.forEach((m) => (allOpen ? expanded.delete(m.id) : expanded.add(m.id)));
    renderWeek();
  }));
  $$("[data-exp]").forEach((b) => (b.onclick = () => { const id = +b.dataset.exp; expanded.has(id) ? expanded.delete(id) : expanded.add(id); renderWeek(); }));
  $$("[data-dish-open]").forEach((el) => (el.onclick = () => openDishSheet(allMeals().find((m) => m.id === +el.dataset.dishOpen))));
  $$("[data-tolist]").forEach((b) => (b.onclick = () => {
    const m = allMeals().find((x) => x.id === +b.dataset.tolist);
    startEdit("m:" + m.id, m, { mealId: m.id, day: null, title: m.dish });
    renderWeek();
  }));
  $$("[data-addmore]").forEach((b) => (b.onclick = () => {
    adding.add(b.dataset.addmore); renderWeek();
    const inp = $(`input.dish[data-slot="${b.dataset.addmore}"]`); if (inp) inp.focus();
  }));
  $$("#week-days input.dish").forEach((inp) => {
    const day = inp.dataset.slot;
    inp.addEventListener("focus", () => { ddPicked = false; renderDropdown(day, inp.value); });
    inp.addEventListener("input", () => renderDropdown(day, inp.value));
    inp.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); inp.blur(); } });
    inp.addEventListener("blur", () => setTimeout(() => {
      const dd = $(`[data-dd="${day}"]`);
      if (dd) dd.hidden = true;
      if (ddPicked) return;
      const v = inp.value.trim();
      if (v) commitDish(day, v);
      else if (adding.has(day)) { adding.delete(day); renderWeek(); }
    }, 200));
  });
  $$("[data-tog]").forEach((b) => (b.onclick = () => { const [key, i] = b.dataset.tog.split("|"); const it = weekEdit[key].items[+i]; it.on = !it.on; renderWeek(); }));
  $$("[data-port]").forEach((b) => (b.onclick = () => {
    const i = b.dataset.port.lastIndexOf("|"), ed = weekEdit[b.dataset.port.slice(0, i)];
    ed.portions = Math.max(1, Math.min(99, ed.portions + +b.dataset.port.slice(i + 1)));
    renderWeek();
  }));
  $$(".ing-add").forEach((inp) => inp.addEventListener("keydown", (e) => {
    if (e.key !== "Enter") return;
    e.preventDefault();
    const v = inp.value.trim();
    if (!v) return;
    const key = inp.dataset.key;
    splitItems(v).map((x) => x.trim()).filter(Boolean).forEach((line) =>
      weekEdit[key].items.push({ line: scaleLine(line, weekEdit[key].servings, weekEdit[key].portions), on: true }));   // eingetippt fuer die geplanten Portionen
    inp.value = ""; inp.blur(); renderWeek();
    const again = $(`.ing-add[data-key="${key}"]`); if (again) again.focus();
  }));
  $$("[data-save]").forEach((b) => (b.onclick = () => saveMeal(b.dataset.save, true)));
  $$("[data-save-only]").forEach((b) => (b.onclick = () => saveMeal(b.dataset.saveOnly, false)));
  $$("[data-cancel]").forEach((b) => (b.onclick = () => {
    const key = b.dataset.cancel;
    delete weekEdit[key];
    if (key.startsWith("n:")) adding.delete(key.slice(2));
    renderWeek();
  }));
  $$("[data-drag]").forEach((h) => h.addEventListener("pointerdown", startDrag));
}

function ago(ts) {
  if (!ts) return "";
  const d = Math.floor((Date.now() / 1000 - ts) / 86400);
  if (d <= 0) {
    const h = Math.floor((Date.now() / 1000 - ts) / 3600);
    return h <= 0 ? "gerade eben" : `vor ${h} Std.`;
  }
  return d === 1 ? "gestern" : d < 14 ? `vor ${d} Tagen` : d < 60 ? `vor ${Math.round(d / 7)} Wochen` : `vor ${Math.round(d / 30)} Monaten`;
}
function dishRow(d) {
  const meta = [d.ingredients.length ? `${d.ingredients.length} ${d.ingredients.length === 1 ? "Zutat" : "Zutaten"}` : null,
    d.last_used ? `zuletzt ${ago(d.last_used)}` : null, d.url ? "Rezept" : null].filter(Boolean).join(" · ");
  return `<div class="dd-item" data-dish="${esc(d.name)}">
    ${d.image ? `<img class="thumb sm" src="${esc(d.image)}" alt="" loading="lazy" referrerpolicy="no-referrer">` : `<span class="thumb sm ph">${ico("utensils")}</span>`}
    <div class="dd-main"><div class="dd-name">${esc(d.short || d.name)}</div>${meta ? `<div class="dd-meta">${meta}</div>` : ""}</div>
    <button class="dd-del" data-deldish="${esc(d.name)}" aria-label="Gericht vergessen">${ico("x")}</button></div>`;
}
function renderDropdown(day, raw) {
  const dd = $(`[data-dd="${day}"]`);
  if (!dd) return;
  const v = raw.trim();
  const link = findUrl(v);
  let html = "";
  if (link) {
    html = `<div class="dd-item action" data-import="1"><span class="thumb sm ph">↓</span><div class="dd-main"><div class="dd-name">Rezept übernehmen</div>
      <div class="dd-meta">${esc(link.replace(/^https?:\/\/(www\.)?/, "").slice(0, 48))}…</div></div></div>`;
  } else if (v) {
    const q = norm(v);
    const hits = S.dishes.filter((d) => norm(d.name).includes(q) || norm(d.short || "").includes(q))
      .sort((a, b) => (norm(a.name).startsWith(q) ? 0 : 1) - (norm(b.name).startsWith(q) ? 0 : 1) || b.used - a.used).slice(0, 6);
    html = hits.map(dishRow).join("");
    if (!hits.some((d) => norm(d.name) === q)) {
      html += `<div class="dd-item action" data-new="1"><span class="thumb sm ph">+</span><div class="dd-main"><div class="dd-name">„${esc(v)}“ als neues Gericht</div></div></div>`;
    }
    html += `<a class="dd-item action link" href="${chefkochSearch(v)}" target="_blank" rel="noopener"><span class="thumb sm ph">↗</span>
      <div class="dd-main"><div class="dd-name">Rezepte bei Chefkoch suchen</div><div class="dd-meta">Link danach hier einfügen oder teilen</div></div></a>`;
  } else {
    const later = dishSuggestions();
    const inWeek = new Set(allMeals().map((m) => (m.dish || "").toLowerCase()));
    const fav = S.dishes.filter((d) => !inWeek.has(d.name.toLowerCase()) && !later.includes(d) && d.used).sort((a, b) => b.used - a.used).slice(0, 4);
    if (later.length) html += `<div class="dd-head">Länger nicht gegessen</div>` + later.map(dishRow).join("");
    if (fav.length) html += `<div class="dd-head">Oft gekocht</div>` + fav.map(dishRow).join("");
    html += `<div class="dd-hint">Gericht eintippen oder Rezept-Link einfügen (auch geteilt aus der Chefkoch-App)</div>`;
  }
  dd.innerHTML = html;
  dd.hidden = !html;
  const inp = $(`input.dish[data-slot="${day}"]`);
  const pick = (val) => { ddPicked = true; dd.hidden = true; if (inp) inp.blur(); commitDish(day, val); };
  $$(".dd-item, .dd-del", dd).forEach((el) => el.addEventListener("mousedown", (e) => { if (!el.classList.contains("link")) e.preventDefault(); }));
  $$("[data-dish]", dd).forEach((el) => (el.onclick = (e) => { if (!e.target.closest(".dd-del")) pick(el.dataset.dish); }));
  $$("[data-new], [data-import]", dd).forEach((el) => (el.onclick = () => pick(v)));
  $$("[data-deldish]", dd).forEach((b) => (b.onclick = async (e) => {
    e.stopPropagation();
    ddPicked = true;
    const typed = inp ? inp.value : "";
    const name = b.dataset.deldish;
    if (await ask("Gericht vergessen?", `„${name}“ wird aus den gemerkten Rezepten entfernt. Der Wochenplan bleibt unverändert.`, "Vergessen")) {
      await api({ op: "delete_dish", name });
      S.dishes = S.dishes.filter((d) => d.name !== name);
      toast(`„${name}“ vergessen`);
    }
    const fresh = $(`input.dish[data-slot="${day}"]`);
    ddPicked = false;
    if (fresh) { fresh.value = typed; fresh.focus(); renderDropdown(day, typed); }
  }));
}

async function commitDish(day, v) {
  const key = "n:" + day;
  const link = findUrl(v);
  if (link) {
    toast("Rezept wird geladen …");
    const r = await api({ op: "import_recipe", url: link });
    if (!r.ok) { toast(r.error || "Import fehlgeschlagen"); renderWeek(); return; }
    startEdit(key, r.recipe, { day });
    toast(`${r.recipe.title}: ${r.recipe.ingredients.length} Zutaten`);
    renderWeek(); return;
  }
  const known = S.dishes.find((d) => d.name.toLowerCase() === v.toLowerCase() || (d.short || "").toLowerCase() === v.toLowerCase());
  if (known) startEdit(key, { ...known, title: known.name }, { day });
  else startEdit(key, { title: v }, { day });
  renderWeek();
  if (!known) { const a = $(`.ing-add[data-key="${key}"]`); if (a) a.focus(); }
}

function mealToast(r, title) {
  const p = [];
  if (r.added && r.added.length) p.push(`${r.added.length} neu`);
  if (r.summed && r.summed.length) p.push(`${r.summed.length} ergänzt`);
  if (r.removed && r.removed.length) p.push(`${r.removed.length} entfernt`);
  toast(p.length ? `${title}: ${p.join(", ")}` : `${title} gespeichert`);
}

async function saveMeal(key, add) {
  const ed = weekEdit[key];
  const lines = ed.items.filter((i) => i.on).map((i) => i.line);
  const send = async (merge) => {
    const r = await api({ op: "set_meal", meal_id: ed.mealId || null, day: ed.day, title: ed.title,
      ingredients: ed.items.map((i) => i.line), add, add_lines: lines, url: ed.url, image: ed.image, servings: ed.servings, portions: ed.portions, merge });
    delete weekEdit[key];
    if (key.startsWith("n:")) adding.delete(key.slice(2));
    mealToast(r, ed.title);
    load();
  };
  if (!add) return send(null);
  const { similar } = await api({ op: "check_similar", lines });
  if (!similar || !similar.length) return send(null);
  const choice = similar.map(() => true);
  openSheet(`<h3>Schon auf der Liste?</h3>
    <div class="muted small" style="margin-bottom:10px">Diese Zutaten ähneln Artikeln, die schon draufstehen. Zusammenlegen addiert die Mengen.</div>
    <div class="places">${similar.map((x, i) => `<button class="place on" data-sim="${i}"><span class="radio"></span>
      <span class="ptxt"><b>${esc(x.name)} → ${esc(x.existing)}</b><small>zusammenlegen</small></span></button>`).join("")}</div>
    <div class="sheet-actions"><button class="btn" id="sim-ok">Weiter</button></div>`, (sh) => {
    $$("[data-sim]", sh).forEach((b) => (b.onclick = () => {
      const i = +b.dataset.sim;
      choice[i] = !choice[i];
      b.classList.toggle("on", choice[i]);
      $("small", b).textContent = choice[i] ? "zusammenlegen" : "getrennt eintragen";
    }));
    $("#sim-ok", sh).onclick = () => {
      const merge = {};
      similar.forEach((x, i) => { if (choice[i]) merge[x.line] = x.existing; });
      closeSheet();
      send(merge);
    };
  });
}

// Rezept bearbeiten: Name, Kurzname, Link, Zutaten (Menge + Bezeichnung)
// Zutaten im Rezept: Vorschlaege aus den Stammdaten (neue Namen werden beim Speichern angelegt)
function bindIngSuggest(inp) {
  const row = inp.closest(".ing-row");
  const close = () => { const n = row.nextElementSibling; if (n && n.classList.contains("ing-ac")) n.remove(); };
  const show = () => {
    close();
    const raw = inp.value.trim();
    const q = norm(raw);
    if (q.length < 2) return;
    const stem = q.replace(/(en|n|e|s|er)$/, "");
    const hits = S.catalog.filter((c) => { const n = norm(c.name); return n !== q && (n.includes(q) || (stem.length >= 3 && n.startsWith(stem))); })
      .sort((a, b) => (norm(a.name).startsWith(q) ? 0 : 1) - (norm(b.name).startsWith(q) ? 0 : 1) || a.name.length - b.name.length)
      .slice(0, 5);
    const exact = S.catalog.some((c) => norm(c.name) === q);
    if (!hits.length && exact) return;
    const box = document.createElement("div");
    box.className = "autocomplete ing-ac";
    box.innerHTML = hits.map((h) => `<button data-n="${esc(h.name)}"><span class="ac-name">${catTile(h.category, "s")}<span>${esc(h.name)}${h.pack ? ` <small class="muted">${esc(h.pack)}</small>` : ""}</span></span></button>`).join("")
      + (!exact ? `<button class="addnew" data-n="${esc(raw)}"><span>„${esc(raw)}“ hinzufügen?</span>${ico("plus")}</button>` : "");
    row.after(box);
    $$("button", box).forEach((b) => {
      b.onmousedown = (e) => e.preventDefault();
      b.onclick = () => {
        inp.value = b.dataset.n; close();
        if (b.classList.contains("addnew")) toast(`„${b.dataset.n}“ wird beim Speichern als neuer Artikel angelegt`);
        const q2 = $(".q", row); if (!q2.value) q2.focus();
      };
    });
  };
  inp.addEventListener("input", show);
  inp.addEventListener("focus", show);
  inp.addEventListener("blur", () => setTimeout(close, 150));
}

async function openDishSheet(meal, dishName) {
  const name = meal ? meal.dish : dishName;
  const { dish } = await api({ op: "get_dish", name });
  if (!dish) return toast("Rezept nicht gefunden");
  let rows = dish.rows.map((r) => ({ ...r }));
  const rowsHtml = () => rows.map((r, i) => `<div class="ing-row" data-row="${i}">
      <input class="q" value="${esc(r.qty)}" placeholder="Menge" inputmode="text">
      <input class="t" value="${esc(r.text)}" placeholder="Zutat">
      <button class="dd-del" data-rm="${i}" aria-label="Zutat entfernen">${ico("x")}</button></div>`).join("");
  const collect = (sh) => { rows = $$(".ing-row", sh).map((el) => ({ qty: $(".q", el).value.trim(), text: $(".t", el).value.trim() })); };
  openSheet(`<h3>Rezept bearbeiten</h3>
    <label>Name</label><input type="text" id="d-name" value="${esc(dish.name)}">
    <label>Kurzname (Wochenplan und Liste)</label><input type="text" id="d-short" value="${esc(dish.short)}">
    <label>Rezept-Link</label><input type="text" id="d-url" value="${esc(dish.url || "")}" placeholder="https://…">
    <label>Rezept ist für … Portionen</label><input type="number" inputmode="numeric" min="1" max="99" id="d-serv" value="${dish.servings || ""}" placeholder="z. B. 4">
    <label>Zutaten</label>
    <div id="d-rows" class="ing-rows">${rowsHtml()}</div>
    <button class="btn-ghost small" id="d-addrow" style="margin-top:8px">+ Zutat</button>
    ${dish.steps ? `<label>Zubereitung</label><textarea id="d-steps">${esc(dish.steps)}</textarea>` : ""}
    <div class="sheet-actions">${meal ? `<button class="btn-ghost danger" id="d-remove">Vom Tag entfernen</button>`
      : `<button class="btn-ghost danger" id="d-delete">Rezept löschen</button>`}<button class="btn" id="d-save">Speichern</button></div>`,
  (sh) => {
    const bindRows = () => {
      $$("[data-rm]", sh).forEach((b) => (b.onclick = () => {
        collect(sh); rows.splice(+b.dataset.rm, 1); $("#d-rows", sh).innerHTML = rowsHtml(); bindRows();
      }));
      $$(".ing-row .t", sh).forEach(bindIngSuggest);
    };
    bindRows();
    $("#d-addrow", sh).onclick = () => {
      collect(sh); rows.push({ qty: "", text: "" }); $("#d-rows", sh).innerHTML = rowsHtml(); bindRows();
      const last = $$(".ing-row", sh).pop(); if (last) $(".q", last).focus();
    };
    $("#d-save", sh).onclick = async () => {
      collect(sh);
      const ingredients = rows.filter((r) => r.text).map((r) => (r.qty ? `${r.qty} ${r.text}` : r.text));
      const r = await api({ op: "update_dish", id: dish.id, name: $("#d-name", sh).value.trim(), short: $("#d-short", sh).value.trim(),
        url: $("#d-url", sh).value.trim(), ingredients, servings: parseInt($("#d-serv", sh).value, 10) || null,
        ...($("#d-steps", sh) ? { steps: $("#d-steps", sh).value } : {}) });
      if (r.ok === false) return toast(r.error);
      closeSheet();
      toast(r.synced ? "Rezept gespeichert – Einkaufsliste angepasst" : "Rezept gespeichert");
      load();
    };
    const rm = $("#d-remove", sh);
    if (rm) rm.onclick = async () => {
      const r = await api({ op: "delete_meal", meal_id: meal.id });
      closeSheet();
      toast(r.removed && r.removed.length ? `${meal.short} entfernt – ${r.removed.length} ${r.removed.length === 1 ? "Zutat" : "Zutaten"} von der Liste genommen` : `${meal.short} entfernt`);
      load();
    };
    const del = $("#d-delete", sh);
    if (del) del.onclick = async () => {
      if (!(await ask("Rezept löschen?", `„${dish.short}“ wird aus den gemerkten Rezepten entfernt. Der Wochenplan bleibt unverändert.`))) return;
      await api({ op: "delete_dish", name: dish.name });
      closeSheet(); toast(`„${dish.short}“ gelöscht`); load();
    };
  });
}

// Drag & Drop (Maus und Touch): Griff ⠿ einer Mahlzeit auf einen anderen Tag oder zu den Extras ziehen
function startDrag(e) {
  e.preventDefault();
  const el = e.target.closest(".meal");
  const r = el.getBoundingClientRect();
  const ghost = el.cloneNode(true);
  ghost.classList.add("card");
  Object.assign(ghost.style, { position: "fixed", left: r.left + "px", top: r.top + "px", width: r.width + "px",
    margin: 0, zIndex: 60, pointerEvents: "none", opacity: 0.95, boxShadow: "0 12px 30px rgba(0,0,0,.35)", transform: "scale(1.02)" });
  document.body.appendChild(ghost);
  el.classList.add("dragging");
  drag = { id: +el.dataset.meal, src: el.closest(".day").dataset.day, el, ghost, dy: e.clientY - r.top, y: e.clientY,
    y0: e.clientY, moved: false, target: null, raf: 0 };
  vibrate(20);
  const move = (ev) => { drag.y = ev.clientY; if (Math.abs(drag.y - drag.y0) > 24) drag.moved = true; place(); };
  const place = () => {
    drag.ghost.style.top = drag.y - drag.dy + "px";
    let tgt = null;
    for (const c of $$("#week-days .day")) { const b = c.getBoundingClientRect(); if (drag.y >= b.top && drag.y <= b.bottom) tgt = c; }
    $$("#week-days .day").forEach((c) => c.classList.toggle("drop-target", c === tgt && c.dataset.day !== drag.src));
    drag.target = tgt;
  };
  const scroll = () => {
    if (!drag) return;
    // erst scrollen, wenn wirklich gezogen wird – und nur am Rand, in Richtung der Bewegung
    const bottom = innerHeight - ($("#tabbar") ? $("#tabbar").offsetHeight : 0);
    if (drag.moved) {
      if (drag.y < 70 && drag.y < drag.y0) window.scrollBy(0, -10);
      else if (drag.y > bottom - 50 && drag.y > drag.y0) window.scrollBy(0, 10);
    }
    place();
    drag.raf = requestAnimationFrame(scroll);
  };
  drag.raf = requestAnimationFrame(scroll);
  const up = async () => {
    window.removeEventListener("pointermove", move);
    window.removeEventListener("pointerup", up);
    window.removeEventListener("pointercancel", up);
    cancelAnimationFrame(drag.raf);
    const { id, src, target, ghost: g, el: m } = drag;
    g.remove(); m.classList.remove("dragging");
    $$("#week-days .day").forEach((x) => x.classList.remove("drop-target"));
    drag = null;
    if (target && target.dataset.day !== src) {
      vibrate(15);
      await api({ op: "move_meal", meal_id: id, to: target.dataset.day });
      load();
    }
  };
  window.addEventListener("pointermove", move);
  window.addEventListener("pointerup", up);
  window.addEventListener("pointercancel", up);
}

function renderWeekLists() {
  const openIds = openItemIds();
  const due = S.suggestions_week.filter((s) => !openIds.has(s.item_id));
  $("#week-due").innerHTML = due.length ? `<div class="card">${due.map((s) => `<div class="sugg"><div class="txt"><b>${esc(s.name)}</b>
      <small>${s.due_now ? "jetzt fällig" : "im Lauf der Woche fällig"} · etwa ${fmtEvery(s.interval_days)}</small></div>
      <button class="no" data-snooze="${s.item_id}">Noch da</button><button class="yes" data-add="${esc(s.name)}">Drauf</button></div>`).join("")}
      <div class="row-actions"><button class="btn-ghost" id="due-all">Alle drauf</button></div></div>`
    : `<div class="card muted">Noch nichts fällig. Die App lernt euren Rhythmus ab dem zweiten Kauf eines Artikels.</div>`;
  $$("#week-due [data-add]").forEach((b) => (b.onclick = async () => { await api({ op: "add_item", name: b.dataset.add, source: "vorschlag" }); load(); }));
  $$("#week-due [data-snooze]").forEach((b) => (b.onclick = async () => { await api({ op: "snooze", item_id: +b.dataset.snooze }); load(); }));
  const da = $("#due-all");
  if (da) da.onclick = async () => { for (const s of due) await api({ op: "add_item", name: s.name, source: "vorschlag" }); toast(`${due.length} Artikel auf die Liste`); load(); };

  $("#week-frequent").innerHTML = S.frequent.length ? S.frequent.map((f) => `<button class="chip ${openIds.has(f.item_id) ? "on" : ""}" data-f="${esc(f.name)}" data-id="${f.item_id}">${openIds.has(f.item_id) ? "✓ " : "+ "}${esc(f.name)}</button>`).join("")
    : `<span class="muted">Gerade nichts. Was ihr oft kauft, erscheint hier von selbst, sobald es wieder dran ist.</span>`;
  $$("#week-frequent [data-f]").forEach((b) => (b.onclick = async () => {
    if (b.classList.contains("on")) return;
    vibrate(8); await api({ op: "add_item", name: b.dataset.f }); load();
  }));
}
$$(".weeknav [data-week]").forEach((b) => (b.onclick = () => { weekOffset += +b.dataset.week; load(); }));

// ---------- Projekte
function renderProjects() {
  const projects = S.lists.filter((l) => l.kind === "project");
  if (projectId && !projects.find((p) => p.id === projectId)) projectId = null;
  $("#projects").hidden = !!projectId;
  $("#project-detail").hidden = !projectId;
  if (!projectId) {
    $("#projects").innerHTML = (projects.length ? "" : `<div class="empty"><div class="tiles"><span class="tile" style="--c:oklch(0.79 0.1 58)">${ico("hammer")}</span></div><b>Noch kein Projekt</b>Für alles, was nicht zum Wocheneinkauf gehört, z. B. Material fürs Baumhaus.</div>`) + projects.map((p) => {
      const pct = p.total ? Math.round(((p.total - p.open) / p.total) * 100) : 0;
      return `<div class="card project" data-p="${p.id}"><div class="p-main"><b>${esc(p.name)}</b>
        <div class="muted" style="font-size:13px">${p.open} offen${p.store ? " · " + esc(p.store) : ""}</div>
        <div class="progress"><div style="width:${pct}%"></div></div></div>${ico("chevron-right")}</div>`;
    }).join("") + `<button class="btn" id="project-new" style="width:100%;padding:14px;margin-top:6px">+ Neues Projekt</button>`;
    $$("[data-p]").forEach((el) => (el.onclick = () => { projectId = +el.dataset.p; renderProjects(); }));
    $("#project-new").onclick = () => openSheet(`<h3>Neues Projekt</h3>
      <label>Name</label><input type="text" id="np-name" placeholder="z. B. Baumhaus">
      <label>Wo einkaufen? (optional)</label><input type="text" id="np-store" placeholder="z. B. Baumarkt">
      <div class="sheet-actions"><button class="btn" id="np-ok">Anlegen</button></div>`, (sh) => {
      $("#np-name", sh).focus();
      $("#np-ok", sh).onclick = async () => {
        const name = $("#np-name").value.trim();
        if (!name) return;
        const r = await api({ op: "create_list", name, store: $("#np-store").value.trim() || null });
        projectId = r.id; closeSheet(); load();
      };
    });
    return;
  }
  const p = projects.find((x) => x.id === projectId);
  $("#title").textContent = p.name;
  const open = p.entries.filter((e) => !e.done).sort((a, b) => a.added_at - b.added_at);
  const done = p.entries.filter((e) => e.done);
  $("#project-list").innerHTML = (open.length ? `<div class="entries">${open.map((e) => entryRow(e, {}, p)).join("")}</div>` : `<div class="empty"><b>Noch leer</b>Material oben eintragen.</div>`)
    + (done.length ? `<h2>Erledigt</h2><div class="entries">${done.map((e) => entryRow(e, { noEdit: true })).join("")}</div>` : "");
  bindEntries($("#project-list"), p);
}
$("#project-back").onclick = () => { projectId = null; renderProjects(); renderStatus(); };
async function addProject() {
  const v = $("#padd-input").value.trim();
  if (!v) return;
  $("#padd-input").value = "";
  await api({ op: "add", list_id: projectId, text: v });
  load();
}
$("#padd-btn").onclick = () => { addProject(); $("#padd-input").focus(); };
$("#padd-input").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); addProject(); } });
$("#project-rename").onclick = async () => {
  const p = S.lists.find((l) => l.id === projectId);
  const n = await askText("Projekt umbenennen", p.name);
  if (n && n.trim()) { await api({ op: "update_list", id: projectId, data: { name: n.trim() } }); load(); }
};
$("#project-delete").onclick = async () => {
  const p = S.lists.find((l) => l.id === projectId);
  if (!(await ask("Projekt löschen?", `„${p.name}“ wird mit allen Einträgen gelöscht.`))) return;
  await api({ op: "delete_list", id: projectId }); projectId = null; load();
};

// ---------- Mehr
const TAG_URL = (id) => `https://www.home-assistant.io/tag/${id}`;
function qrImg(text, cell = 5) {
  const qr = qrcode(0, "M");
  qr.addData(text);
  qr.make();
  return qr.createDataURL(cell, 2);
}
function renderStores() {
  const rows = S.store_rows;
  $("#stores").innerHTML = rows.map((r, i) => `<div class="store-row" data-store-id="${r.id}">
      ${storeLogo(r.name, 34)}<div class="txt"><b>${esc(r.name)}</b><small>${r.zone ? "Popup: " + esc(r.zone_name) : "ohne Popup"}${i === 0 ? " · Standardmarkt" : ""}</small></div>
      <button class="btn-ghost small" aria-label="nach oben" data-mv="${r.id}|-1" ${i === 0 ? "disabled" : ""}>${ico("arrow-up")}</button>
      <button class="btn-ghost small" data-mv="${r.id}|1" aria-label="nach unten" ${i === rows.length - 1 ? "disabled" : ""}>${ico("arrow-down")}</button></div>`).join("")
    + `<button class="btn" id="store-add" style="width:100%;margin-top:10px">+ Markt hinzufügen</button>`;
  $$("#stores [data-mv]").forEach((b) => (b.onclick = async (e) => {
    e.stopPropagation();
    const [id, dir] = b.dataset.mv.split("|");
    await api({ op: "move_store", id: +id, dir: +dir }); load();
  }));
  $$("#stores .store-row").forEach((el) => (el.onclick = (e) => {
    if (e.target.closest("button")) return;
    openStoreSheet(rows.find((r) => r.id === +el.dataset.storeId));
  }));
  $("#store-add").onclick = () => openStoreSheet(null);
}

function openStoreSheet(store) {
  let sel = store && store.zone ? { type: "zone", zone: store.zone } : { type: store ? "none" : "search" };
  let results = [];
  const draw = (sh) => {
    const opt = (key, title, sub, active) => `<button class="place ${active ? "on" : ""}" data-place="${esc(key)}">
      <span class="radio"></span><span class="ptxt"><b>${esc(title)}</b>${sub ? `<small>${esc(sub)}</small>` : ""}</span></button>`;
    let html = "";
    results.forEach((r, i) => { html += opt("res:" + i, r.title, [r.sub, r.dist_km != null ? r.dist_km + " km" : ""].filter(Boolean).join(" · "), sel.type === "new" && sel.src === "res:" + i); });
    html += opt("none", "Kein Popup", "Markt nur als Reiter in der Liste", sel.type === "none");
    for (const z of S.zones) html += opt("zone:" + z.entity_id, z.name, `vorhandene Zone · ${Math.round(z.radius || 0)} m`, sel.type === "zone" && sel.zone === z.entity_id);
    for (const h of S.here) html += opt(`here:${h.lat},${h.lon}`, `Aktueller Standort von ${h.name}`, "neue Zone hier anlegen – praktisch, wenn ihr gerade dort seid",
      sel.type === "new" && sel.src === "here:" + h.name);
    $("#place-list", sh).innerHTML = html;
    $$("[data-place]", sh).forEach((b) => (b.onclick = () => {
      const k = b.dataset.place;
      if (k === "none") sel = { type: "none" };
      else if (k.startsWith("zone:")) sel = { type: "zone", zone: k.slice(5) };
      else if (k.startsWith("here:")) { const h = S.here.find((x) => k === `here:${x.lat},${x.lon}`); sel = { type: "new", lat: h.lat, lon: h.lon, src: "here:" + h.name }; }
      else if (k.startsWith("res:")) { const r = results[+k.slice(4)]; sel = { type: "new", lat: r.lat, lon: r.lon, src: k }; }
      draw(sh);
    }));
  };
  openSheet(`<h3>${store ? esc(store.name) : "Markt hinzufügen"}</h3>
    <label>Name</label><input type="text" id="st-name" value="${esc(store ? store.name : "")}" placeholder="z. B. dm, Lidl, Bauhaus">
    ${store ? `<label>Logo</label>
    <div class="logo-edit"><span id="st-logo">${storeLogo(store.name, 56)}</span>
      <div class="logo-btns"><input type="text" id="st-web" value="${esc(store.website || "")}" placeholder="Webseite, z. B. hornbach.de">
        <div class="chips"><button class="chip move" id="st-fetch">Logo holen</button>
        <button class="chip move" id="st-pick">Eigenes Bild</button>
        ${store.logo ? `<button class="chip" id="st-clear">Entfernen</button>` : ""}</div></div></div>
    <input type="file" id="st-file" accept="image/*" hidden>` : ""}
    <label>Wo? Ort oder Straße – leer lassen = rund um Zuhause</label>
    <div class="searchrow"><input type="text" id="st-q" placeholder="z. B. Roth" enterkeyhint="search">
      <button class="btn" id="st-go">Läden suchen</button></div>
    <div class="muted small" id="st-hint" style="margin-top:6px">Sucht Läden mit dem Namen oben, z. B. alle dm-Filialen in Roth.</div>
    <div id="place-list" class="places"></div>
    <div class="sheet-actions">${store ? `<button class="btn-ghost danger" id="st-del">Löschen</button>` : ""}<button class="btn" id="st-save">Speichern</button></div>`,
  (sh) => {
    draw(sh);
    const doSearch = async () => {
      const name = $("#st-name", sh).value.trim(), place = $("#st-q", sh).value.trim();
      if (!name && !place) return toast("Erst den Namen des Markts eingeben");
      $("#st-go", sh).textContent = "Suche …";
      const r = await api({ op: "geo_search", name, place });
      $("#st-go", sh).textContent = "Läden suchen";
      if (!r.ok) { toast(r.error || "Suche fehlgeschlagen"); return; }
      results = r.results;
      $("#st-hint", sh).textContent = r.fallback
        ? "Keinen Laden mit diesem Namen gefunden – das sind Adressen. Tipp: nur die Marke als Name, z. B. „dm“."
        : results.length ? `${results.length} Läden gefunden, nach Entfernung sortiert.` : "";
      if (!results.length) toast("Nichts gefunden – Name kürzer oder anderen Ort probieren");
      else { sel = { type: "new", lat: results[0].lat, lon: results[0].lon, src: "res:0" }; }
      draw(sh);
    };
    $("#st-go", sh).onclick = doSearch;
    $("#st-q", sh).addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); doSearch(); } });
    if (!store) $("#st-name", sh).focus();
    if (store) {
      const refresh = async () => { await load(); const r = S.store_rows.find((x) => x.id === store.id); if (r) { store.logo = r.logo; $("#st-logo", sh).innerHTML = storeLogo(r.name, 56); } };
      $("#st-fetch", sh).onclick = async () => {
        $("#st-fetch", sh).textContent = "Suche …";
        const r = await api({ op: "store_logo", id: store.id, website: $("#st-web", sh).value.trim() });
        $("#st-fetch", sh).textContent = "Logo holen";
        if (!r.ok) return toast(r.error || "Kein Logo gefunden");
        toast("Logo übernommen"); refresh();
      };
      $("#st-pick", sh).onclick = () => $("#st-file", sh).click();
      $("#st-file", sh).onchange = async (ev) => {
        const f = ev.target.files[0];
        if (!f) return;
        const img = new Image();
        img.src = URL.createObjectURL(f);
        await img.decode();
        const c = document.createElement("canvas");              // auf 128 px verkleinern, quadratisch
        const side = Math.min(img.width, img.height);
        c.width = c.height = 128;
        c.getContext("2d").drawImage(img, (img.width - side) / 2, (img.height - side) / 2, side, side, 0, 0, 128, 128);
        const r = await api({ op: "store_logo", id: store.id, image: c.toDataURL("image/png") });
        if (!r.ok) return toast(r.error || "Bild nicht gespeichert");
        toast("Bild übernommen"); refresh();
      };
      if ($("#st-clear", sh)) $("#st-clear", sh).onclick = async () => { await api({ op: "store_logo", id: store.id, clear: true }); refresh(); };
    }
    if ($("#st-del", sh)) $("#st-del", sh).onclick = async () => {
      if (!(await ask(`${store.name} löschen?`, "Offene Artikel dieses Markts wandern zum Standardmarkt. Die Zone in Home Assistant bleibt bestehen."))) return;
      const r = await api({ op: "delete_store", id: store.id });
      if (!r.ok) return toast(r.error);
      closeSheet(); load();
    };
    $("#st-save", sh).onclick = async () => {
      const name = $("#st-name", sh).value.trim();
      if (!name) return toast("Bitte einen Namen eingeben");
      if (sel.type === "search") sel = { type: "none" };
      const body = { op: store ? "update_store" : "add_store", id: store && store.id, name };
      if (sel.type === "none") body.zone = null;
      else if (sel.type === "zone") body.zone = sel.zone;
      else body.new_zone = { name: `Einkauf ${name}`, lat: sel.lat, lon: sel.lon, radius: 80 };
      $("#st-save", sh).disabled = true;
      const r = await api(body);
      $("#st-save", sh).disabled = false;
      if (!r.ok) return toast(r.error || "Speichern fehlgeschlagen");
      closeSheet();
      toast(body.new_zone ? `${name} angelegt – Zone „Einkauf ${name}“ erstellt` : `${name} gespeichert`);
      load();
    };
  });
}

function renderDishesMore() {
  const q = norm($("#dish-search").value || "");
  const list = S.dishes.filter((d) => !q || norm(d.name).includes(q) || norm(d.short || "").includes(q))
    .sort((a, b) => (a.short || a.name).localeCompare(b.short || b.name, "de"));
  $("#dish-list-more").innerHTML = list.length ? `<div class="entries">${list.slice(0, 1000).map((d) => `<div class="entry" data-dishname="${esc(d.name)}">
      ${d.image ? `<img class="thumb sm" style="margin-left:-2px" src="${esc(d.image)}" alt="" loading="lazy" referrerpolicy="no-referrer">` : `<span class="thumb sm ph">${ico("utensils")}</span>`}
      <div class="main"><div class="name">${esc(d.short || d.name)}</div>
      <div class="meta">${d.ingredients.length} ${d.ingredients.length === 1 ? "Zutat" : "Zutaten"}${d.used ? ` · ${d.used}× geplant` : ""}${d.url ? " · Rezept-Link" : ""}</div></div>
      <span class="edit">${ico("chevron-right")}</span></div>`).join("")}</div>` : `<p class="muted">Noch keine Rezepte. Im Wochenplan ein Gericht eintragen oder einen Rezept-Link einfügen.</p>`;
  $$("#dish-list-more [data-dishname]").forEach((el) => (el.onclick = () => openDishSheet(null, el.dataset.dishname)));
}

// ------------------------------------------------------------ Barcodes
// In der HA-App wird deren eingebauter Scanner benutzt (gleiche Herkunft wie das Ingress-Fenster).
function haExternal() {
  try {
    const ext = window.parent.document.querySelector("home-assistant")?.hass?.auth?.external;
    return ext && ext.config && ext.config.hasBarCodeScanner ? ext : null;
  } catch (e) { return null; }
}
let scanCtx = null;          // { listId, store, ext, last, lastT, orig }
function scanTarget() {
  if (view === "projects" && projectId) return { listId: projectId, store: null };
  return { listId: S.shop_list_id, store: storeTab && storeTab !== "Alle" ? storeTab : null };
}
function startScan(assign, enroll = false) {
  if (assign && assign.type) assign = null;     // Klick-Ereignis statt Artikel
  const ext = haExternal();
  const tgt = { ...scanTarget(), enroll: enroll === true };
  if (!ext) return assign ? manualLink(assign) : manualCode(tgt);
  const pw = window.parent;
  scanCtx = { ...tgt, assign, ext, last: null, lastT: 0, orig: pw.externalBus };
  pw.externalBus = (msg) => {
    if (scanCtx && msg && msg.type === "command" && /^bar_code\//.test(msg.command)) {
      try { ext.fireMessage({ id: msg.id, type: "result", success: true, result: null }); } catch (e) {}
      onNativeScan(msg);
      return;
    }
    return scanCtx && scanCtx.orig ? scanCtx.orig(msg) : undefined;
  };
  ext.fireMessage({ type: "bar_code/scan", payload: {
    title: assign ? `Code für ${assign.name}` : tgt.enroll ? "Artikel einscannen" : "Barcode scannen",
    description: assign ? "Barcode oder QR-Code vor die Kamera halten." : `Packung vor die Kamera halten – du kannst mehrere nacheinander scannen.${tgt.enroll ? " Nichts davon kommt auf die Liste." : ""}`,
    alternative_option_label: "Nummer eintippen" } });
}
function stopScan(close = true) {
  if (!scanCtx) return;
  const { ext, orig } = scanCtx;
  try { window.parent.externalBus = orig; } catch (e) {}
  if (close) try { ext.fireMessage({ type: "bar_code/close" }); } catch (e) {}
  scanCtx = null;
}
async function onNativeScan(msg) {
  const ctx = scanCtx;
  if (msg.command === "bar_code/aborted") {
    stopScan(false);
    if (msg.payload && msg.payload.reason === "alternative_options") (ctx.assign ? manualLink(ctx.assign) : manualCode(ctx));
    load();
    return;
  }
  const code = String(msg.payload && msg.payload.rawValue || "").trim();
  if (!code || (code === ctx.last && Date.now() - ctx.lastT < 4000)) return;
  ctx.last = code; ctx.lastT = Date.now();
  if (ctx.assign) { stopScan(true); return linkCode(code, ctx.assign); }
  const r = await handleCode(code, ctx, true);
  if (r === "notified") return;
  stopScan(true);
}
async function handleCode(code, tgt, native = false) {
  const r = await api({ op: "scan", code, list_id: tgt.listId, store: tgt.store, enroll: tgt.enroll || undefined });
  vibrate(15);
  if (r.known) {
    const text = tgt.enroll ? `${r.name} ist schon erfasst` : r.added ? `${r.name} hinzugefügt` : `${r.name} steht schon drauf`;
    if (native && scanCtx) {
      try { scanCtx.ext.fireMessage({ type: "bar_code/notify", payload: { message: text } }); return "notified"; } catch (e) {}
    }
    toast(text);
    load();
    return "done";
  }
  if (r.invalid) {
    if (native && scanCtx) {
      try { scanCtx.ext.fireMessage({ type: "bar_code/notify", payload: { message: "Unbekannter Code" } }); return "notified"; } catch (e) {}
    }
    toast("Kein Produkt-Barcode");
    return "done";
  }
  if (native) stopScan(true);
  openBarcodeSheet(r, tgt);
  return "sheet";
}
async function manualLink(it) {
  const v = await dialog({ title: `Barcode für ${it.name}`, text: "Die Ziffern unter dem Strichcode eintippen.", input: "", ok: "Speichern" });
  if (v) linkCode(v.replace(/\s+/g, ""), it);
}
async function manualCode(tgt) {
  const v = await dialog({ title: "Barcode-Nummer", text: "Die Ziffern unter dem Strichcode eintippen.", input: "", ok: "Suchen" });
  if (!v) return;
  handleCode(v.replace(/\s+/g, ""), tgt);
}
function openBarcodeSheet(r, tgt) {
  const info = r.info;
  const cands = r.candidates || [];
  const suggest = cands[0] || (info ? info.name : "");
  openSheet(`<h3>Neuer Barcode</h3>
    ${info ? `<div class="scan-head">${info.image ? `<img src="${esc(info.image)}" alt="" referrerpolicy="no-referrer">` : ""}
      <div><b>${esc(info.product)}</b><div class="muted">${esc([info.brand, info.qty].filter(Boolean).join(" · "))}</div></div></div>`
      : `<div class="info">Zu ${esc(r.code)} wurde online nichts gefunden. Sag einmal, was es ist – ab dann kennt die App den Code.</div>`}
    <label>${tgt.enroll ? "Artikel" : "Auf die Liste als"}</label>
    <input type="text" id="b-name" value="${esc(suggest)}" autocomplete="off" placeholder="z. B. Milch">
    ${cands.length || info ? `<div class="chips" style="margin-top:8px">${[...new Set([...cands, info && info.name].filter(Boolean))].map((c) =>
      `<button class="chip ${c === suggest ? "on" : ""}" data-n="${esc(c)}">${esc(c)}</button>`).join("")}</div>` : ""}
    <label>Packungsgröße (feste Einheit)</label>
    <input type="text" id="b-qty" value="${esc(info && info.qty || "")}" autocomplete="off" placeholder="z. B. 200 g (optional)">
    <label>Kategorie</label><select id="b-cat">${S.categories.map((c) => `<option value="${c.id}" ${c.id === r.category ? "selected" : ""}>${esc(c.name)}</option>`).join("")}</select>
    <div class="info" style="margin-top:12px">Tipp: allgemein benennen („Milch“ statt Markenname), dann landen alle Sorten auf demselben Artikel.</div>
    <div class="sheet-actions"><button class="btn-ghost" id="b-cancel">Abbrechen</button>
      ${haExternal() ? `<button class="btn-ghost" id="b-more">Speichern &amp; weiter</button>` : ""}
      <button class="btn" id="b-save">Speichern</button></div>`,
  (sh) => {
    const nameEl = $("#b-name", sh);
    const known = (n) => S.catalog.find((c) => norm(c.name) === norm(n));
    const qEl = $("#b-qty", sh), qDefault = qEl.value;
    const syncCat = () => {
      const k = known(nameEl.value);
      if (k && k.category) $("#b-cat", sh).value = k.category;
      const fixed = k && k.pack !== null && k.pack !== undefined;
      qEl.disabled = !!fixed;
      qEl.value = fixed ? (k.pack || "1 Stück") : qDefault;
    };
    $$("[data-n]", sh).forEach((b) => (b.onclick = () => { nameEl.value = b.dataset.n; $$("[data-n]", sh).forEach((x) => x.classList.toggle("on", x === b)); syncCat(); }));
    nameEl.addEventListener("input", syncCat);
    syncCat();
    $("#b-cancel", sh).onclick = closeSheet;
    const save = async (more) => {
      const item = nameEl.value.trim();
      if (!item) return nameEl.focus();
      const k = known(item);
      const res = await api({ op: "assign_barcode", code: r.code, item, list_id: tgt.listId, store: tgt.store,
        product: info && info.product, brand: info && info.brand, image: info && info.image, qty: $("#b-qty", sh).value.trim(),
        category: k ? null : $("#b-cat", sh).value,
        ...(tgt.enroll ? { add: false } : {}) });
      closeSheet();
      toast(tgt.enroll ? `${item} gespeichert` : res.added ? `${item} hinzugefügt` : `${item} steht schon drauf`);
      await load();
      if (more) startScan(null, tgt.enroll);
    };
    $("#b-save", sh).onclick = () => save(false);
    if ($("#b-more", sh)) $("#b-more", sh).onclick = () => save(true);
  });
}
$("#scan-btn").onclick = () => startScan();
$("#pscan-btn").onclick = () => startScan();
$("#enroll-btn").onclick = () => startScan(null, true);

function renderMerges() {
  const list = S.merge_suggestions || [];
  const box = $("#merge-box");
  if (!list.length) { box.innerHTML = ""; return; }
  box.innerHTML = `<h2>Doppelt angelegt? <span class="count-badge">${list.length}</span></h2><div class="card">${list.map((m, i) => `<div class="merge-row">
      <div class="txt"><b>${esc(m.a_name)}</b> und <b>${esc(m.b_name)}</b> sind wohl dasselbe.</div>
      <div class="chips"><button class="chip move" data-mg="${i}|a">Alles zu „${esc(m.a_name)}“</button>
      <button class="chip move" data-mg="${i}|b">Alles zu „${esc(m.b_name)}“</button>
      <button class="chip" data-mgno="${i}">Nein, verschieden</button></div></div>`).join("")}</div>`;
  $$("[data-mg]", box).forEach((b) => (b.onclick = async () => {
    const [i, keep] = b.dataset.mg.split("|");
    const m = list[+i];
    const [into, from, fromName, intoName] = keep === "a" ? [m.a, m.b, m.b_name, m.a_name] : [m.b, m.a, m.a_name, m.b_name];
    await api({ op: "merge_item", item_id: from, into_id: into });
    toast(`${fromName} → ${intoName}`);
    load();
  }));
  $$("[data-mgno]", box).forEach((b) => (b.onclick = async () => { await api({ op: "dismiss_merge", key: list[+b.dataset.mgno].key }); load(); }));
}

const MORE = { rezepte: "Rezepte", artikel: "Artikel", maerkte: "Märkte", info: "Info" };
function renderMore() {
  const todo = (S.merge_suggestions || []).length;
  $("#more-tabs").innerHTML = Object.entries(MORE).map(([k, t]) => `<button data-mt="${k}" class="${k === moreTab ? "on" : ""}">${t}${k === "artikel" && todo ? `<span class="count-badge">${todo}</span>` : ""}</button>`).join("");
  $$("[data-mt]").forEach((b) => (b.onclick = () => { moreTab = b.dataset.mt; window.scrollTo(0, 0); renderMore(); }));
  $$("[data-more]").forEach((d) => (d.hidden = d.dataset.more !== moreTab));
  renderStores();
  renderMerges();
  renderDishesMore();

  const coded = new Set(S.barcodes.map((b) => b.item_id));
  $("#enroll-info").textContent = `${coded.size} von ${S.catalog.length} mit Barcode`;
  const q = norm($("#catalog-search").value || "");
  const items = S.catalog.filter((c) => !q || norm(c.name).includes(q) || (c.aliases || []).some((a) => norm(a).includes(q))).slice(0, 500);
  $("#catalog").innerHTML = items.length ? `<div class="entries">${items.map((c) => `<div class="entry" data-item="${c.id}">
      ${catTile(c.category)}
      <div class="main"><div class="name">${esc(c.name)}</div>
      <div class="meta">${esc(catName(c.category))}${c.default_store ? " · " + esc(c.default_store) : ""}${c.interval_days ? " · alle " + c.interval_days + " T." : ""}</div></div>
      <span class="edit">${ico("chevron-right")}</span></div>`).join("")}</div>` : `<p class="muted">Keine Artikel.</p>`;
  $$("#catalog [data-item]").forEach((el) => (el.onclick = () => openItemSheet(+el.dataset.item)));

  const lines = [`Home Assistant: ${S.ha ? "verbunden" : "nicht verbunden"}`, `Angemeldet als: ${esc(S.me.name)}`];
  for (const s of S.stores) lines.push(`${esc(s)}: ${S.learned_sessions[s]} Einkäufe für den Laufweg gelernt`);
  lines.push(`${S.catalog.length} Artikel bekannt, ${S.dishes.length} Gerichte`);
  $("#info").innerHTML = lines.join("<br>");
}
$("#catalog-search").addEventListener("input", renderMore);
$("#dish-search").addEventListener("input", renderDishesMore);
function showQr(tagId, item) {
  openSheet(`<h3>${esc(item)}</h3><div class="qr"><img src="${qrImg(TAG_URL(tagId), 6)}" alt="QR"></div>
    <p class="muted">Mit der Home-Assistant-App oder der Handykamera scannen – ${esc(item)} landet auf der Liste.
    Den gleichen Code kannst du auch in der Companion-App auf einen NFC-Tag schreiben: <br><small>${esc(tagId)}</small></p>
    <div class="sheet-actions"><button class="btn" id="qr-print-one">Drucken</button></div>`, (sh) => {
    $("#qr-print-one", sh).onclick = () => printLabels([{ tag_id: tagId, item }]);
  });
}
function printLabels(tags) {
  if (!tags.length) return toast("Noch keine Tags");
  $("#print-area").innerHTML = tags.map((t) => `<div class="label"><img src="${qrImg(TAG_URL(t.tag_id), 6)}"><div>${esc(t.item)}</div></div>`).join("");
  setTimeout(() => window.print(), 100);
}

// ---------------------------------------------------------------- Navigation
$$("#tabbar [data-view]").forEach((b) => (b.onclick = () => {
  view = b.dataset.view;
  if (view === "more" && S && (S.merge_suggestions || []).length) moreTab = "artikel";      // dort wartet das rote Badge
  $("#toast").hidden = true;
  $$("#tabbar [data-view]").forEach((x) => x.classList.toggle("active", x === b));
  $$(".view").forEach((v) => v.classList.toggle("active", v.id === "view-" + view));
  if (view !== "projects") projectId = null;
  window.scrollTo(0, 0);
  render();
  syncHistory();
}));

// Plus in Daumenreichweite: von ueberall sofort eintippen
$("#fab").onclick = () => {
  const project = view === "projects" && projectId;
  if (!project && view !== "list") $('#tabbar [data-view="list"]').click();
  const inp = project ? $("#padd-input") : addInput;
  inp.focus({ preventScroll: true });
  requestAnimationFrame(() => window.scrollTo(0, 0));
};

document.addEventListener("pointerdown", (e) => {
  if (openEntry === null) return;
  if (e.target.closest(".entry-wrap.open") || e.target.closest(".entry") || e.target.closest("#sheet")
      || e.target.closest(".dlg-wrap") || e.target.closest("#toast")) return;   // andere Zeile: deren Klick regelt das
  collapseEntry();
}, true);

// Farben des aktiven Home-Assistant-Designs uebernehmen (Ingress laeuft im gleichen Ursprung)
const HA_VARS = { "--accent": "--primary-color", "--bg": "--primary-background-color", "--card": "--card-background-color",
  "--text": "--primary-text-color", "--muted": "--secondary-text-color", "--line": "--divider-color",
  "--danger": "--error-color", "--warn": "--warning-color" };
let lastTheme = "";
function applyHaTheme() {
  try {
    const pd = window.parent && window.parent !== window ? window.parent.document : null;
    if (!pd) return;
    const cs = getComputedStyle(pd.documentElement);
    const root = document.documentElement;
    const vals = Object.entries(HA_VARS).map(([mine, ha]) => [mine, cs.getPropertyValue(ha).trim()]);
    const sig = vals.map((v) => v[1]).join("|");
    if (sig === lastTheme) return;
    lastTheme = sig;
    for (const [mine, v] of vals) if (v) root.style.setProperty(mine, v); else root.style.removeProperty(mine);
    const dark = cs.getPropertyValue("--primary-background-color").trim();
    if (dark) {
      const c = document.createElement("canvas").getContext("2d");
      c.fillStyle = dark;
      const hex = c.fillStyle.replace("#", "");
      const lum = hex.length === 6 ? (parseInt(hex.slice(0, 2), 16) * 299 + parseInt(hex.slice(2, 4), 16) * 587 + parseInt(hex.slice(4, 6), 16) * 114) / 1000 : 0;
      root.dataset.scheme = lum < 128 ? "dark" : "light";
    }
    const acc = cs.getPropertyValue("--primary-color").trim();        // lesbare Schrift auf der Akzentfarbe
    if (acc) {
      const c = document.createElement("canvas").getContext("2d");
      c.fillStyle = acc;
      const n = parseInt(c.fillStyle.slice(1), 16);
      root.style.setProperty("--on-accent", ((n >> 16) * 299 + ((n >> 8) & 255) * 587 + (n & 255) * 114) / 1000 > 105 ? "#04202e" : "#fff");
    }
  } catch (e) { /* anderer Ursprung oder ausserhalb von HA: eigene Standardfarben */ }
}
applyHaTheme();
setInterval(applyHaTheme, 4000);

// Schnellstart vom Startbildschirm: HA-Pfad /<app>/scan oder /<app>/neu
function deepLinkAction() {
  let pl;
  try { pl = window.parent.location; } catch (e) { return null; }
  const m = pl.pathname.match(/^(\/[^/]+)\/(scan|neu|eintragen)\/?$/) || [];
  const q = new URLSearchParams(pl.search).get("aktion");
  const act = m[2] || q;
  if (!act) return null;
  try { window.parent.history.replaceState(window.parent.history.state, "", m[1] || pl.pathname); } catch (e) {}
  return act === "scan" ? "scan" : "neu";
}
function runDeepLink() {
  const act = deepLinkAction();
  if (!act || !S) return;
  if (view !== "list") $('#tabbar [data-view="list"]').click();
  closeSheet();
  window.scrollTo(0, 0);
  if (act === "scan") startScan();
  else { addInput.focus(); addInput.click(); }
}
load().then(() => { connectWs(); runDeepLink(); });
setInterval(runDeepLink, 700);            // App lief schon im Hintergrund
