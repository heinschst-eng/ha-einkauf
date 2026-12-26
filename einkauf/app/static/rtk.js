// Import aus "My Recipe Box" (.rtk = Zip mit recipes_n.json und Bildern, Format: github.com/cmonapp/rtk-format).
// Die Datei wird auf dem Handy gelesen; hochgeladen werden nur die gewaehlten Rezepte mit verkleinertem Bild.
"use strict";
async function readZip(file) {
  const tail = new DataView(await file.slice(Math.max(0, file.size - 65557)).arrayBuffer());
  let p = tail.byteLength - 22;
  while (p >= 0 && tail.getUint32(p, true) !== 0x06054b50) p--;
  if (p < 0) throw new Error("Das ist keine Sicherung von My Recipe Box (.rtk).");
  const size = tail.getUint32(p + 12, true), start = tail.getUint32(p + 16, true);
  const cd = new DataView(await file.slice(start, start + size).arrayBuffer());
  const files = new Map(), dec = new TextDecoder();
  for (let o = 0; o + 46 <= cd.byteLength && cd.getUint32(o, true) === 0x02014b50;) {
    const nl = cd.getUint16(o + 28, true);
    const name = dec.decode(new Uint8Array(cd.buffer, o + 46, nl));
    files.set(name.split("/").pop(), { method: cd.getUint16(o + 10, true), size: cd.getUint32(o + 20, true), at: cd.getUint32(o + 42, true) });
    o += 46 + nl + cd.getUint16(o + 30, true) + cd.getUint16(o + 32, true);
  }
  const blob = async (name) => {
    const f = files.get(name);
    if (!f) return null;
    const h = new DataView(await file.slice(f.at, f.at + 30).arrayBuffer());
    const from = f.at + 30 + h.getUint16(26, true) + h.getUint16(28, true);
    const raw = file.slice(from, from + f.size);
    if (f.method === 0) return raw;
    if (f.method !== 8) throw new Error("Die Sicherung ist in einem unbekannten Format gepackt.");
    return new Response(raw.stream().pipeThrough(new DecompressionStream("deflate-raw"))).blob();
  };
  return { names: [...files.keys()], blob };
}

const rtkText = (v) => {
  const s = String(v ?? "").replace(/<br\s*\/?>|<\/(p|li|div)>/gi, "\n").replace(/<\/?[a-z][^>]*>/gi, "");
  return s.replace(/\r\n?/g, "\n").trim();
};

async function readRtk(file) {
  const zip = await readZip(file);
  const parts = zip.names.filter((n) => /^recipes.*\.json$/i.test(n)).sort();
  if (!parts.length) throw new Error("In der Datei sind keine Rezepte.");
  const out = [], seen = new Set();
  for (const n of parts) {
    const data = JSON.parse((await (await zip.blob(n)).text()).replace(/^\uFEFF/, ""));
    for (const r of Array.isArray(data) ? data : data.recipes || []) {
      let title = rtkText(r.title).replace(/\s+/g, " ");
      if (!title) continue;
      for (let i = 2, t = title; seen.has(title.toLowerCase()); i++) title = `${t} (${i})`;
      seen.add(title.toLowerCase());
      const serv = parseInt((String(r.quantity ?? "").match(/\d+/) || [])[0], 10);
      const pic = (Array.isArray(r.pictures) ? r.pictures : []).map((x) => String(x).split("/").pop()).find((x) => zip.names.includes(x));
      out.push({
        title, pic, url: /^https?:\/\//i.test(r.url || "") ? r.url.trim() : null,
        servings: serv > 0 && serv < 100 ? serv : null,
        ingredients: rtkText(r.ingredients).split("\n").map((x) => x.replace(/^\s*[-–•*·]\s*/, "").trim()).filter(Boolean),
        steps: [rtkText(r.instructions), rtkText(r.notes) && `Notizen:\n${rtkText(r.notes)}`].filter(Boolean).join("\n\n"),
      });
    }
  }
  return { recipes: out.sort((a, b) => a.title.localeCompare(b.title, "de")), zip };
}

async function rtkImage(zip, name) {
  try {
    const bmp = await createImageBitmap(await zip.blob(name));
    const f = Math.min(1, 480 / Math.max(bmp.width, bmp.height));
    const c = document.createElement("canvas");
    c.width = Math.max(1, Math.round(bmp.width * f)); c.height = Math.max(1, Math.round(bmp.height * f));
    const g = c.getContext("2d");
    g.fillStyle = "#fff"; g.fillRect(0, 0, c.width, c.height);
    g.drawImage(bmp, 0, 0, c.width, c.height);
    bmp.close();
    return c.toDataURL("image/jpeg", 0.8).split(",")[1];
  } catch (e) { return null; }          // Bild fehlt oder ist defekt: Rezept trotzdem uebernehmen
}

async function openRtkImport(file) {
  toast("Datei wird gelesen …");
  let data;
  try { data = await readRtk(file); } catch (e) {
    return dialog({ title: "Import nicht möglich", text: e instanceof SyntaxError ? "Die Rezepte in der Datei sind nicht lesbar." : e.message, no: "Schließen" });
  }
  const have = new Set(S.dishes.map((d) => d.name.toLowerCase())), urls = new Set(S.dishes.map((d) => d.url).filter(Boolean));
  const list = data.recipes.map((r) => { const there = have.has(r.title.toLowerCase()) || (r.url && urls.has(r.url)); return { ...r, there, on: !there }; });
  const fresh = list.filter((r) => !r.there);
  const label = () => { const n = list.filter((r) => r.on).length; return n ? `${n} ${n === 1 ? "Rezept" : "Rezepte"} übernehmen` : "Nichts ausgewählt"; };
  openSheet(`<h3>Rezepte übernehmen</h3>
    <div class="info">${list.length} ${list.length === 1 ? "Rezept" : "Rezepte"} in der Datei${list.length - fresh.length ? `, ${list.length - fresh.length} davon schon vorhanden` : ""}.</div>
    ${fresh.length > 1 ? `<div class="row-actions"><button class="btn-ghost small" data-all="1">Alle</button><button class="btn-ghost small" data-all="0">Keine</button></div>` : ""}
    <div class="rtk-list">${list.map((r, i) => `<label class="rtk ${r.there ? "there" : ""}"><input type="checkbox" data-r="${i}" ${r.on ? "checked" : ""} ${r.there ? "disabled" : ""}>
      <span><b>${esc(r.title)}</b><small class="muted">${r.there ? "schon vorhanden" : `${r.ingredients.length} ${r.ingredients.length === 1 ? "Zutat" : "Zutaten"}${r.servings ? ` · für ${r.servings}` : ""}`}</small></span></label>`).join("")}</div>
    <div class="sheet-actions"><button class="btn-ghost" id="rtk-cancel">Abbrechen</button><button class="btn" id="rtk-go">${label()}</button></div>`, (sh) => {
    const go = $("#rtk-go", sh);
    const sync = () => { go.textContent = label(); go.disabled = !list.some((r) => r.on); };
    sync();
    $$("[data-r]", sh).forEach((c) => (c.onchange = () => { list[+c.dataset.r].on = c.checked; sync(); }));
    $$("[data-all]", sh).forEach((b) => (b.onclick = () => {
      fresh.forEach((r) => (r.on = b.dataset.all === "1"));
      $$("[data-r]", sh).forEach((c) => (c.checked = list[+c.dataset.r].on));
      sync();
    }));
    let stop = false;
    $("#rtk-cancel", sh).onclick = () => { stop = true; closeSheet(); };
    go.onclick = async () => {
      const todo = list.filter((r) => r.on);
      $$("input, [data-all]", sh).forEach((x) => (x.disabled = true));
      go.disabled = true;
      let added = 0;
      try {
        for (let i = 0; i < todo.length && !stop; i += 8) {
          go.textContent = `${i} von ${todo.length} …`;
          const part = [];
          for (const { title, url, servings, ingredients, steps, pic } of todo.slice(i, i + 8))
            part.push({ title, url, servings, ingredients, steps, image: pic ? await rtkImage(data.zip, pic) : null });
          added += (await api({ op: "import_dishes", dishes: part })).added;
        }
        if (!stop) closeSheet();
        toast(`${added} ${added === 1 ? "Rezept" : "Rezepte"} übernommen`);
      } catch (e) {
        closeSheet();
        toast(`Abgebrochen – ${added} übernommen. Nochmal starten setzt fort.`);
      }
      load();
    };
  });
}
$("#rtk-btn").onclick = () => $("#rtk-file").click();
$("#rtk-file").onchange = (e) => { const f = e.target.files[0]; e.target.value = ""; if (f) openRtkImport(f); };
