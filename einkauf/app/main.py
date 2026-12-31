"""Einkaufsliste – Home-Assistant-App (Ingress)."""
import asyncio
import base64
import json
import logging
import os
import re
import secrets
import re as _re
import shutil
import sqlite3
import tarfile
import time
from pathlib import Path

from aiohttp import WSMsgType, web

from ha import HA
import geo
import products
import logos
import qty as qtymod
from categories import guess_category
from recipes import fetch_recipe
from store import DONE_KEEP, NameTaken, Store, is_staple

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("einkauf")
# Kennung der ausgelieferten Oberflaeche: aendert sie sich (Update), laedt die offene App neu
import hashlib as _hl
ASSET_VERSION = _hl.md5(b"".join((Path(__file__).parent / "static" / f).read_bytes()
                                 for f in ("index.html", "app.js", "rtk.js", "style.css"))).hexdigest()[:10]

BASE = Path(__file__).parent
DATA = Path(os.environ.get("DATA_DIR", "/data"))
OPTIONS_FILE = DATA / "options.json"
SHARE = Path(os.environ.get("SHARE_DIR", "/share/einkauf"))
SNAPSHOT = SHARE / "einkauf-sicherung.db"
SNAPSHOT_EVERY = 6 * 3600
BACKUP_DIR = Path(os.environ.get("BACKUP_DIR", "/backup"))


def import_from_ha_backup(target):
    """Neueste unverschluesselte HA-Sicherung suchen, die eine Einkaufslisten-App enthaelt,
    und deren Datenbank uebernehmen (Umzug von der lokalen auf die GitHub-Version)."""
    try:
        tars = sorted(BACKUP_DIR.glob("*.tar"), key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return False
    for tp in tars:
        try:
            with tarfile.open(tp) as outer:
                for m in outer.getmembers():
                    if not _re.search(r"(^|/)[^/]*_einkauf\.tar(\.gz)?$", m.name):
                        continue
                    f = outer.extractfile(m)
                    try:
                        with tarfile.open(fileobj=f, mode="r:*") as inner:
                            for im in inner.getmembers():
                                if im.isfile() and im.name.rstrip("/").endswith("einkauf.db"):
                                    data = inner.extractfile(im).read()
                                    if data[:16] == b"SQLite format 3\x00":
                                        target.write_bytes(data)
                                        log.info("Daten aus Home-Assistant-Sicherung %s (%s) uebernommen", tp.name, m.name)
                                        return True
                    except (tarfile.TarError, OSError, EOFError):
                        continue   # verschluesselt oder beschaedigt
        except (tarfile.TarError, OSError):
            continue
    return False
OFF_STATES = {"off", "unavailable", "unknown", "false", "none", ""}

DEFAULT_OPTIONS = {
    "stores": ["Supermarkt"],
    "shop_zones": [],
    "import_lists": ["todo.shopping_list"],
    "auto_items": [],
    "notify_enter": True,
    "notify_partner": True,
    "notify_leave": True,
    "persons": [],
    "open_path": "",
}


def load_options():
    opts = dict(DEFAULT_OPTIONS)
    try:
        opts.update(json.loads(OPTIONS_FILE.read_text()))
    except FileNotFoundError:
        pass
    except Exception as e:  # noqa: BLE001
        log.warning("options.json nicht lesbar: %s", e)
    return opts


def slug(s):
    s = (s or "").lower()
    for a, b in (("ä", "a"), ("ö", "o"), ("ü", "u"), ("ß", "ss")):
        s = s.replace(a, b)
    return re.sub(r"[^a-z0-9]+", "_", s).strip("_")


class App:
    def __init__(self):
        DATA.mkdir(parents=True, exist_ok=True)
        db_file = DATA / "einkauf.db"
        if not db_file.exists():
            # Neuinstallation (z. B. Umzug auf die GitHub-Version): letzte Sicherung uebernehmen
            if SNAPSHOT.exists():
                shutil.copy2(SNAPSHOT, db_file)
                log.info("Daten aus %s uebernommen", SNAPSHOT)
            else:
                import_from_ha_backup(db_file)
        self.opts = load_options()
        self.db = Store(str(DATA / "einkauf.db"), self.opts["stores"], self.opts.get("shop_zones"))
        self.ha = HA(self.on_ha_event)
        self.clients = set()
        self.open_url = self.opts.get("open_path") or None
        self.slug = None
        self.enter_ts = {}          # person -> Zeitpunkt der Ankunft
        self.last_enter_push = {}
        self.last_partner_push = {}
        self.tag_learn_until = 0
        self.tag_learn_item = None      # NFC direkt fuer einen Artikel anlernen (aus den Stammdaten)
        self.pending_tag = None
        self._publish_task = None

    # ================================================================ HA-Personen/Zonen
    def zone_names(self):
        names = {}
        for z in self.db.shop_zones():
            st = self.ha.states.get(z)
            if st:
                names[st["attributes"].get("friendly_name", z)] = z
        return names

    def zone_label(self, zone):
        if not zone:
            return None
        st = self.ha.states.get(zone)
        return st["attributes"].get("friendly_name", zone) if st else zone

    def zone_choices(self):
        out = []
        for eid, st in self.ha.states.items():
            if eid.startswith("zone.") and eid != "zone.home":
                a = st["attributes"]
                out.append({"entity_id": eid, "name": a.get("friendly_name", eid), "lat": a.get("latitude"),
                            "lon": a.get("longitude"), "radius": a.get("radius")})
        return sorted(out, key=lambda z: z["name"])

    def home_coords(self):
        st = self.ha.states.get("zone.home")
        if st and st["attributes"].get("latitude"):
            return float(st["attributes"]["latitude"]), float(st["attributes"]["longitude"])
        return None

    async def create_zone(self, name, lat, lon, radius=80):
        res = await self.ha.call({"type": "zone/create", "name": name, "latitude": float(lat),
                                  "longitude": float(lon), "radius": float(radius), "icon": "mdi:cart"})
        eid = "zone." + res["id"]
        for _ in range(20):                    # warten, bis HA die Zone als Entitaet fuehrt
            if eid in self.ha.states:
                break
            await asyncio.sleep(0.25)
        return eid

    def person_locations(self):
        out = []
        for eid, st in self.ha.states.items():
            a = st["attributes"]
            if eid.startswith("person.") and a.get("latitude") is not None:
                out.append({"name": a.get("friendly_name", eid), "lat": a["latitude"], "lon": a["longitude"],
                            "accuracy": a.get("gps_accuracy")})
        return out

    def persons(self):
        notify_services = set((self.ha.services or {}).get("notify", {}).keys())
        overrides = {p.get("person"): p for p in self.opts.get("persons") or []}
        out = []
        for eid, st in self.ha.states.items():
            if not eid.startswith("person."):
                continue
            a = st["attributes"]
            svc = (overrides.get(eid) or {}).get("notify")
            if not svc:
                for tr in a.get("device_trackers") or []:
                    cand = "mobile_app_" + tr.split(".", 1)[1]
                    if cand in notify_services:
                        svc = cand
                        break
            out.append({"entity_id": eid, "name": a.get("friendly_name", eid), "user_id": a.get("user_id"),
                        "state": st["state"], "notify": svc})
        return out

    def person_for_user(self, user_id):
        for p in self.persons():
            if user_id and p["user_id"] == user_id:
                return p
        return None

    def state_in_zone(self, st):
        """Person-Zustand (dict) befindet sich in einer Einkaufszone?"""
        if not st:
            return False
        zones = set(self.db.shop_zones())
        in_zones = (st.get("attributes") or {}).get("in_zones")
        if in_zones is not None:
            return bool(zones.intersection(in_zones))
        return st.get("state") in self.zone_names()

    def person_in_zone(self, p):
        return bool(p) and self.state_in_zone(self.ha.states.get(p["entity_id"]))

    def stores_at(self, st):
        """Namen der Maerkte, in deren Zone sich die Person (HA-Zustand) gerade befindet."""
        if not st:
            return []
        zones = (st.get("attributes") or {}).get("in_zones")
        if zones is None:
            z = self.zone_names().get(st.get("state"))
            zones = [z] if z else []
        return [r["name"] for r in self.db.store_rows() if r["zone"] and r["zone"] in zones]

    async def resolve_open_url(self):
        if self.opts.get("open_path"):
            self.open_url = self.opts["open_path"]
            return
        info = await self.ha.supervisor_self()
        self.slug = info.get("slug")
        if self.slug:
            self.open_url = await self.ha.panel_url(self.slug) or f"/{self.slug}"
        log.info("Link fuer Benachrichtigungen: %s", self.open_url)

    # ================================================================ HA-Ereignisse
    async def on_ha_event(self, et, data):
        if et == "connected":
            await self.resolve_open_url()
            self.schedule_publish()
            return
        if et == "state_changed":
            eid = data.get("entity_id", "")
            old = (data.get("old_state") or {}).get("state")
            new = (data.get("new_state") or {}).get("state")
            if old == new or new is None:
                return
            if eid.startswith("person."):
                await self.on_person_move(eid, data.get("old_state"), data.get("new_state"))
            for ai in self.opts.get("auto_items") or []:
                if ai.get("entity") == eid and str(new).lower() not in OFF_STATES and str(old).lower() in OFF_STATES:
                    _, created = self.db.add_item(None, ai["item"], None, "Gerät", source="geraet")
                    if created:
                        log.info("Automatisch hinzugefuegt: %s (%s)", ai["item"], eid)
                        await self.changed()
        elif et == "tag_scanned":
            await self.on_tag(data.get("tag_id"), data.get("device_id"))
        elif et == "einkauf_add":
            items = data.get("item") or data.get("items")
            if isinstance(items, str):
                items = [items]
            lid = None
            if data.get("list"):
                row = self.db.one("SELECT id FROM lists WHERE name=? COLLATE NOCASE", (data["list"],))
                lid = row["id"] if row else None
            for it in items or []:
                self.db.add_text(lid or self.db.shop_list_id(), str(it), data.get("user") or "Home Assistant", "ha")
            await self.changed()

    async def on_person_move(self, eid, old_st, new_st):
        if not old_st or old_st.get("state") in ("unknown", "unavailable") or new_st.get("state") in ("unknown", "unavailable"):
            return
        was_in, now_in = self.state_in_zone(old_st), self.state_in_zone(new_st)
        new = new_st.get("state")
        persons = {p["entity_id"]: p for p in self.persons()}
        p = persons.get(eid)
        if p and not p["notify"]:              # nach einem HA-Neustart melden sich die Handys erst spaeter an
            try:
                self.ha.services = await self.ha.call({"type": "get_services"})
                persons = {x["entity_id"]: x for x in self.persons()}
                p = persons.get(eid)
            except Exception as e:  # noqa: BLE001
                log.info("Dienste nicht aktualisiert: %s", e)
        if not p:
            return
        now = time.time()
        if now_in and not was_in:
            self.enter_ts[eid] = now
            await self.changed()
            n_all, per = self.db.open_summary()
            here = self.stores_at(new_st) or list(per)
            per = {k: v for k, v in per.items() if k in here}
            n = sum(len(v) for v in per.values())
            if self.opts["notify_enter"] and n and now - self.last_enter_push.get(eid, 0) > 20 * 60:
                self.last_enter_push[eid] = now
                log.info("Popup an %s: %d Artikel fuer %s%s", p["name"], n, ", ".join(here), "" if p["notify"] else " (kein Handy zugeordnet)")
                parts = ", ".join(f"{s} {len(v)}" for s, v in per.items() if v)
                due = [s["name"] for s in self.db.suggestions(0, 40)
                       if s["n"] >= 3 and (s["store"] or self.db.stores[0]) in here][:3]
                forgot = f" · Vergessen? {', '.join(due)}" if due else ""
                await self.ha.notify(p["notify"], f"{new}: {n} Artikel auf der Liste", f"{parts}{forgot} – tippen zum Öffnen",
                                     url=self.open_url, tag="einkauf_zone",
                                     actions=[{"action": "URI", "title": "Liste öffnen", "uri": self.open_url}])
            # hoechstens alle 45 min, sonst nervt jedes Vorbeifahren und jeder GPS-Sprung
            if self.opts["notify_partner"] and now - self.last_partner_push.get(eid, 0) > 45 * 60:
                self.last_partner_push[eid] = now
                for other in persons.values():
                    if other["entity_id"] != eid and other["notify"] and not self.person_in_zone(other):
                        await self.ha.notify(other["notify"], f"{p['name']} ist beim Einkaufen",
                                             "Fehlt noch was? Jetzt ergänzen – erscheint sofort auf der Liste.",
                                             url=self.open_url, tag="einkauf_partner", timeout=45 * 60)
        elif was_in and not now_in:
            since = self.enter_ts.pop(eid, None)
            await self.ha.clear_notification(p["notify"], "einkauf_zone")
            for other in persons.values():
                if other["entity_id"] != eid and other["notify"]:
                    await self.ha.clear_notification(other["notify"], "einkauf_partner")
            await self.changed()
            if not (self.opts["notify_leave"] and since):
                return
            bought = self.db.one("SELECT COUNT(*) c FROM purchases WHERE user=? AND ts>?", (p["name"], since))["c"]
            n, per = self.db.open_summary()
            left = self.stores_at(old_st)          # nur erinnern, was es in diesem Markt haette geben sollen
            if left:
                per = {k: v for k, v in per.items() if k in left}
                n = sum(len(v) for v in per.values())
            if bought and n:
                names = [x for v in per.values() for x in v]
                txt = ", ".join(names[:6]) + (" …" if len(names) > 6 else "")
                await self.ha.notify(p["notify"], f"{n} Artikel nicht gekauft", f"{txt} – bleiben auf der Liste.",
                                     url=self.open_url, tag="einkauf_rest", timeout=2 * 3600)

    async def on_tag(self, tag_id, device_id):
        if not tag_id:
            return
        t = self.db.tag(tag_id)
        svc, who = None, "NFC"
        if device_id:
            dname = await self.ha.device_name(device_id)
            cand = "mobile_app_" + slug(dname) if dname else None
            for p in self.persons():
                if p["notify"] == cand:
                    svc, who = cand, p["name"]
        if not svc and device_id:
            svc = "mobile_app_" + slug(await self.ha.device_name(device_id) or "")
            if svc not in (self.ha.services or {}).get("notify", {}):
                svc = None
        if self.tag_learn_item and time.time() < self.tag_learn_until:
            item = self.tag_learn_item
            self.tag_learn_item, self.tag_learn_until = None, 0
            self.db.assign_tag(tag_id, item)
            if self.pending_tag and self.pending_tag["tag_id"] == tag_id:
                self.pending_tag = None
            await self.changed()
            await self.ha.notify(svc, item, "NFC-Tag gespeichert", tag="einkauf_nfc", timeout=8)
            return
        if t:
            _, created = self.db.add_item(t["list_id"] or self.db.shop_list_id(), t["name"], None, who, source="nfc")
            await self.changed()
            msg = "steht jetzt auf der Liste" if created else "stand schon auf der Liste"
            await self.ha.notify(svc, t["name"], msg, tag="einkauf_nfc", timeout=8)
        elif time.time() < self.tag_learn_until or tag_id.startswith("einkauf-"):
            self.pending_tag = {"tag_id": tag_id, "ts": time.time()}
            await self.changed()
            await self.ha.notify(svc, "Neuer Tag erkannt", "In der Einkaufsliste einen Artikel zuordnen.",
                                 url=self.open_url, tag="einkauf_nfc", timeout=120)

    # ================================================================ Abgleich / Veroeffentlichung
    async def import_loop(self):
        await self.ha.connected.wait()
        failed = {}
        while True:
            for eid in self.opts.get("import_lists") or []:
                try:
                    items = await self.ha.todo_items(eid)
                except Exception as e:  # noqa: BLE001
                    log.debug("Import %s: %s", eid, e)
                    continue
                if eid in failed:                  # Entfernen klappte nicht: nicht noch einmal uebernehmen
                    items = [it for it in items if it.get("uid") not in failed[eid]] + \
                            [{**it, "again": True} for it in items if it.get("uid") in failed[eid]]
                if not items:
                    failed.pop(eid, None)
                    continue
                src = "alexa" if "alexa" in eid else "ha"
                fresh = [it for it in items if not it.get("again")]
                for it in fresh:
                    try:
                        self.db.add_text(self.db.shop_list_id(), it.get("summary") or "", "Sprache" if src == "alexa" else "HA", src)
                    except Exception:  # noqa: BLE001
                        log.exception("Eintrag nicht uebernommen: %s", it.get("summary"))
                try:
                    await self.ha.todo_remove(eid, [it["uid"] for it in items if it.get("uid")])
                    failed.pop(eid, None)
                except Exception as e:  # noqa: BLE001
                    if fresh:
                        log.warning("Konnte Eintraege aus %s nicht entfernen: %s", eid, e)
                    failed[eid] = {it.get("uid") for it in items if it.get("uid")}
                if fresh:
                    log.info("%d Eintraege aus %s uebernommen", len(fresh), eid)
                    await self.changed()
            await asyncio.sleep(30)

    def snapshot(self):
        """Konsistente Kopie der Datenbank nach /share legen (Sicherung + Umzug)."""
        try:
            SHARE.mkdir(parents=True, exist_ok=True)
            tmp = SNAPSHOT.with_suffix(".tmp")
            dst = sqlite3.connect(str(tmp))
            with dst:
                self.db.db.backup(dst)
            dst.close()
            os.replace(tmp, SNAPSHOT)
            self.last_snapshot = time.time()
        except Exception as e:  # noqa: BLE001
            log.warning("Sicherung nach %s nicht moeglich: %s", SHARE, e)

    async def fill_barcode_images(self):
        for r in self.db.q("SELECT code, qty FROM barcodes WHERE qty IS NOT NULL"):
            if products.pack_qty(r["qty"]) != r["qty"]:
                self.db.x("UPDATE barcodes SET qty=? WHERE code=?", (products.pack_qty(r["qty"]) or None, r["code"]))
        for r in self.db.q("SELECT code, product FROM barcodes WHERE product IS NOT NULL"):
            if products.tidy(r["product"]) != r["product"]:
                self.db.x("UPDATE barcodes SET product=? WHERE code=?", (products.tidy(r["product"]), r["code"]))
        for r in self.db.q("SELECT code FROM barcodes WHERE image IS NULL AND product IS NOT NULL LIMIT 30"):
            info = None
            try:
                info = await products.lookup(r["code"])
            except Exception:  # noqa: BLE001
                pass
            self.db.x("UPDATE barcodes SET image=?, qty=COALESCE(qty, ?) WHERE code=?",
                      ((info or {}).get("image") or "", (info or {}).get("qty") or None, r["code"]))
        await self.changed()

    # ------------------------------------------------------------ Marktlogos
    def logo_path(self, store_id):
        return Path(DATA) / "logos" / f"{store_id}.img"

    def save_logo(self, store_id, data, ctype):
        p = self.logo_path(store_id)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        self.db.x("UPDATE stores SET logo_type=?, logo_ver=?, logo_tried=1 WHERE id=?", (ctype, int(time.time()), store_id))

    async def auto_logo(self, st, website=None):
        """Webseite ermitteln (bekannte Kette / OpenStreetMap an der Zone) und Symbol laden."""
        lat = lon = None
        z = self.ha.states.get(st["zone"]) if st.get("zone") else None
        if z:
            lat, lon = z["attributes"].get("latitude"), z["attributes"].get("longitude")
        site = website or st.get("website") or await logos.website_for(st["name"], lat, lon)
        self.db.x("UPDATE stores SET website=COALESCE(?, website), logo_tried=1 WHERE id=?", (site, st["id"]))
        if not site:
            return False
        got = await logos.fetch_logo(site)
        if not got:
            return False
        self.save_logo(st["id"], *got)
        return True

    async def fill_logos(self):
        changed = False
        for st in self.db.q("SELECT * FROM stores WHERE logo_ver IS NULL AND logo_tried IS NULL"):
            try:
                changed |= await self.auto_logo(st)
            except Exception as e:  # noqa: BLE001
                log.info("Logo fuer %s nicht geladen: %s", st["name"], e)
        if changed:
            await self.changed()

    @staticmethod
    def dish_image_path(dish_id):
        return Path(DATA) / "recipes" / f"{int(dish_id)}.jpg"

    async def dish_image(self, request):
        sid = request.match_info["id"]
        if not sid.isdigit() or not self.dish_image_path(sid).exists():
            raise web.HTTPNotFound()
        return web.Response(body=self.dish_image_path(sid).read_bytes(), content_type="image/jpeg",
                            headers={"Cache-Control": "max-age=604800", "X-Content-Type-Options": "nosniff"})

    def import_dishes(self, dishes):
        added = 0
        for d in dishes:
            serv = d.get("servings")
            did = self.db.import_dish(d.get("title"), d.get("ingredients"), d.get("url"),
                                      serv if isinstance(serv, int) and 0 < serv < 100 else None, d.get("steps"))
            if not did:
                continue
            added += 1
            try:
                img = base64.b64decode(d.get("image") or "")
            except ValueError:
                img = b""
            if img[:3] == b"\xff\xd8\xff" and len(img) < 700_000:
                p = self.dish_image_path(did)
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(img)
                self.db.x("UPDATE dishes SET image=? WHERE id=?", (f"api/dish-image/{did}?v={int(time.time())}", did))
        return added

    async def logo(self, request):
        sid = int(request.match_info["id"])
        st = self.db.one("SELECT logo_type FROM stores WHERE id=?", (sid,))
        p = self.logo_path(sid)
        if not st or not st["logo_type"] or not p.exists():
            raise web.HTTPNotFound()
        return web.Response(body=p.read_bytes(), content_type=st["logo_type"],
                            headers={"Cache-Control": "max-age=604800", "X-Content-Type-Options": "nosniff",
                                     "Content-Security-Policy": "default-src 'none'; sandbox"})

    async def housekeeping(self):
        asyncio.create_task(self.fill_logos())
        asyncio.create_task(self.fill_barcode_images())
        self.snapshot()
        while True:
            try:
                if time.time() - getattr(self, "last_snapshot", 0) > SNAPSHOT_EVERY:
                    self.snapshot()
                self.db.clear_done(older_than=DONE_KEEP)
                self.db.x("DELETE FROM snoozes WHERE until<?", (time.time(),))
            except Exception:  # noqa: BLE001
                log.exception("Aufraeumen fehlgeschlagen")
            await asyncio.sleep(600)

    def schedule_publish(self):
        if self._publish_task and not self._publish_task.done():
            return
        self._publish_task = asyncio.create_task(self._publish())

    async def _publish(self):
        await asyncio.sleep(1.5)
        n, per = self.db.open_summary()
        attrs = {"friendly_name": "Einkaufsliste", "icon": "mdi:cart", "unit_of_measurement": "Artikel",
                 "state_class": "measurement"}
        for s, v in per.items():
            attrs[slug(s)] = v
        attrs["maerkte"] = {s: len(v) for s, v in per.items()}
        await self.ha.set_state("sensor.einkaufsliste_offen", n, attrs)

    async def changed(self):
        self.schedule_publish()
        dead = set()
        for ws in list(self.clients):          # waehrend des Sendens kann sich ein Handy an- oder abmelden
            try:
                await ws.send_str('{"type":"changed"}')
            except Exception:  # noqa: BLE001
                dead.add(ws)
        self.clients -= dead

    # ================================================================ Web
    def user(self, request):
        uid = request.headers.get("X-Remote-User-Id")
        p = self.person_for_user(uid)
        name = (p or {}).get("name") or request.headers.get("X-Remote-User-Display-Name") \
            or request.headers.get("X-Remote-User-Name") or "Test"
        return name, p

    async def state(self, request):
        name, p = self.user(request)
        in_zone = self.person_in_zone(p)
        db = self.db
        shop_id = db.shop_list_id()
        lists = []
        for l in db.q("SELECT * FROM lists WHERE archived=0 ORDER BY kind DESC, sort, id"):
            es = db.entries(l["id"])
            lists.append({**l, "open": sum(1 for e in es if not e["done"]), "total": len(es), "entries": es})
        order, learned = {}, {}
        shop_entries = next(l["entries"] for l in lists if l["id"] == shop_id)
        for s in db.stores:
            key, n = db.sort_key_factory(s)
            order[s] = [e["id"] for e in sorted(shop_entries, key=key)]
            learned[s] = n
        others = [{"name": x["name"], "in_zone": self.person_in_zone(x)} for x in self.persons()
                  if not p or x["entity_id"] != p["entity_id"]]
        days = db.week_days(int(request.query.get("week", 0)))
        return web.json_response({
            "me": {"name": name, "in_zone": in_zone, "zone": p["state"] if in_zone else None,
                   "stores": self.stores_at(self.ha.states.get(p["entity_id"])) if in_zone else []},
            "others": others,
            "ha": self.ha.connected.is_set(),
            "stores": db.stores,
            "store_rows": [{**r, "zone_name": self.zone_label(r["zone"]),
                            "logo": f"api/logo/{r['id']}?v={r['logo_ver']}" if r.get("logo_ver") else None}
                           for r in db.store_rows()],
            "zones": self.zone_choices(),
            "here": self.person_locations(),
            "shop_list_id": shop_id,
            "lists": lists,
            "order": order,
            "learned_sessions": learned,
            "suggestions": db.suggestions(0),
            "suggestions_week": db.suggestions(7),
            "frequent": db.frequent(),
            "catalog": db.catalog(),
            "categories": db.categories(),
            "week": db.week(days),
            "dishes": db.dishes(),
            "tags": db.tags(),
            "barcodes": db.barcodes(),
            "move_targets": db.move_targets(),
            "pack_units": qtymod.PACK_UNITS,
            "pending_tag": self.pending_tag if self.pending_tag and time.time() - self.pending_tag["ts"] < 900 else None,
            "tag_learn": max(0, int(self.tag_learn_until - time.time())),
            "asset_version": ASSET_VERSION,
            "merge_suggestions": db.merge_suggestions(),
        })

    async def api(self, request):
        """Alle schreibenden Aktionen ueber einen Endpunkt: {"op": ..., ...}"""
        name, p = self.user(request)
        b = await request.json()
        op = b.get("op")
        db = self.db
        res = {"ok": True}
        if op == "add":
            created = []
            r = db.add_text(int(b.get("list_id") or db.shop_list_id()), b.get("text", ""), name,
                            b.get("source", "app"), b.get("store"), created=created)
            res["created"] = created
            res["added"] = [eid for eid, new in r if new]
            res["existing"] = [eid for eid, new in r if not new]
        elif op == "add_item":
            eid, new = db.add_item(int(b.get("list_id") or db.shop_list_id()), b["name"], b.get("qty"), name,
                                   b.get("source", "app"), store=b.get("store"))
            res["added"] = [eid] if new else []
        elif op == "check":
            here = self.stores_at(self.ha.states.get(p["entity_id"])) if p else []
            ts = float(b["ts"]) if b.get("ts") else None       # offline abgehakt und nachgereicht
            if ts and not time.time() - 86400 < ts <= time.time():
                ts = None
            learn = self.person_in_zone(p) or bool(ts and b.get("in_zone"))
            res["dropped"] = db.check(int(b["id"]), name, b.get("store"), learn, here, ts) == "dropped"
        elif op == "uncheck":
            db.uncheck(int(b["id"]))
        elif op == "update_entry":
            db.update_entry(int(b["id"]), b.get("data", {}))
        elif op == "miss":
            res["ask"] = db.miss(int(b["id"]), b["from"], b["to"])
        elif op == "miss_undo":
            db.miss_undo(int(b["id"]), b.get("store"))
        elif op == "miss_answer":
            db.miss_answer(int(b["item_id"]), b["from"], b["to"], bool(b.get("always")))
        elif op == "delete_entry":
            res["snapshot"] = db.delete_entry(int(b["id"]))
        elif op == "restore_entry":
            db.restore_entry(b.get("snapshot") or {})
        elif op == "clear_done":
            db.clear_done(int(b["list_id"]))
        elif op == "snooze":
            db.snooze(int(b["item_id"]))
        elif op == "update_item":
            data = b.get("data", {})
            if "interval_days" in data:
                v = data["interval_days"]
                data["interval_days"] = float(v) if v not in (None, "", 0, "0") else None
            try:
                db.update_item(int(b["item_id"]), data)
            except NameTaken as e:
                return web.json_response({"ok": False, "conflict": e.name, "conflict_id": e.item_id})
        elif op == "store_logo":
            st = db.one("SELECT * FROM stores WHERE id=?", (int(b["id"]),))
            if b.get("clear"):
                db.x("UPDATE stores SET logo_type=NULL, logo_ver=NULL WHERE id=?", (st["id"],))
            elif b.get("image"):
                m = re.match(r"data:image/(png|jpeg|webp);base64,(.+)$", b["image"] or "", re.S)
                raw = base64.b64decode(m.group(2)) if m else b""
                if not m or len(raw) > logos.MAX_BYTES:
                    return web.json_response({"ok": False, "error": "Bild nicht lesbar oder zu groß"})
                self.save_logo(st["id"], raw, f"image/{m.group(1)}")
            else:
                web_in = (b.get("website") or "").strip() or None
                if web_in:
                    db.x("UPDATE stores SET website=? WHERE id=?", (logos._norm_url(web_in), st["id"]))
                    st = db.one("SELECT * FROM stores WHERE id=?", (st["id"],))
                if not await self.auto_logo(st, logos._norm_url(web_in) if web_in else None):
                    return web.json_response({"ok": False, "error": "Kein Logo gefunden – Webseite eintragen oder eigenes Bild wählen"})
        elif op == "delete_alias":
            db.delete_alias(b["name"])
        elif op == "dismiss_merge":
            db.dismiss_merge(b["key"])
        elif op == "merge_item":
            db.merge_items(int(b["item_id"]), int(b["into_id"]))
        elif op == "set_pack":
            db.set_pack(int(b["item_id"]), b.get("amount"), b.get("unit"))
            if b.get("entry_id") and b.get("packs"):
                db.update_entry(int(b["entry_id"]), {"packs": int(b["packs"])})
        elif op == "item_detail":
            res["item"] = db.item_detail(int(b["item_id"]))
        elif op == "delete_item":
            db.delete_item(int(b["item_id"]))
        elif op == "create_list":
            res["id"] = db.create_list(b["name"].strip(), "project", b.get("icon"), b.get("store"))
        elif op == "update_list":
            db.update_list(int(b["id"]), b.get("data", {}))
        elif op == "delete_list":
            db.delete_list(int(b["id"]))
        elif op == "set_meal":
            res.update(db.save_meal(b.get("meal_id"), b.get("day"), b.get("title"), b.get("ingredients"),
                                    b.get("add", True), name, b.get("add_lines"), b.get("url"), b.get("image"),
                                    b.get("servings"), b.get("merge"), b.get("portions")))
        elif op == "delete_meal":
            res["removed"] = db.delete_meal(int(b["meal_id"]))
        elif op == "get_dish":
            res["dish"] = db.dish_detail(b["name"])
        elif op == "update_dish":
            try:
                res.update(db.update_dish(int(b["id"]), b.get("name"), b.get("short"), b.get("ingredients") or [],
                                          b.get("url"), name, b.get("servings"), b.get("steps")))
            except ValueError as e:
                return web.json_response({"ok": False, "error": str(e)})
        elif op == "readd":
            res["id"] = db.readd(int(b["id"]), name)
        elif op == "check_similar":
            res["similar"] = db.similar_on_list(b.get("lines") or [])
        elif op in ("add_store", "update_store", "move_store", "delete_store", "geo_search"):
            try:
                if op == "geo_search":
                    name, place = (b.get("name") or "").strip(), (b.get("place") or "").strip()
                    res["results"] = await geo.search_shops(name or place, place or None, self.home_coords())
                    if not res["results"]:      # Rueckfall: freie Adress-/Ortssuche
                        res["results"] = await geo.search(" ".join(x for x in (name, place) if x), self.home_coords())
                        res["fallback"] = True
                    res["here"] = self.person_locations()
                    return web.json_response(res)
                zone = b.get("zone")
                nz = b.get("new_zone")
                if nz:
                    zone = await self.create_zone(nz["name"], nz["lat"], nz["lon"], nz.get("radius", 80))
                if op == "add_store":
                    db.add_store(b["name"], zone)
                elif op == "update_store":
                    db.update_store(int(b["id"]), b.get("name"), zone if ("zone" in b or nz) else "__keep__")
                elif op == "move_store":
                    db.move_store(int(b["id"]), int(b["dir"]))
                elif op == "delete_store":
                    db.delete_store(int(b["id"]))
            except Exception as e:  # noqa: BLE001
                return web.json_response({"ok": False, "error": str(e)})
        elif op == "delete_dish":
            d = db.dish_detail(b["name"])
            db.delete_dish(b["name"])
            if d:
                self.dish_image_path(d["id"]).unlink(missing_ok=True)
        elif op == "import_dishes":
            res["added"] = self.import_dishes(b.get("dishes") or [])
        elif op == "move_meal":
            db.move_meal(int(b["meal_id"]), b["to"])
        elif op == "import_recipe":
            try:
                rec = await fetch_recipe(b["url"].strip())
            except Exception as e:  # noqa: BLE001
                return web.json_response({"ok": False, "error": str(e)})
            rec["staples"] = [is_staple(i) for i in rec["ingredients"]]
            return web.json_response({"ok": True, "recipe": rec})
        elif op == "tag_learn":
            self.tag_learn_until = time.time() + 120 if b.get("on", True) else 0
            it = db.one("SELECT name FROM items WHERE id=?", (int(b["item_id"]),)) if b.get("item_id") else None
            self.tag_learn_item = it["name"] if it and b.get("on", True) else None
        elif op == "assign_tag":
            db.assign_tag(b["tag_id"], b["item"], b.get("list_id"))
            if self.pending_tag and self.pending_tag["tag_id"] == b["tag_id"]:
                self.pending_tag = None
            self.tag_learn_until = 0
        elif op == "new_qr_tag":
            tag_id = f"einkauf-{slug(b['item'])[:20]}-{secrets.token_hex(3)}"
            db.assign_tag(tag_id, b["item"], b.get("list_id"))
            res["tag_id"] = tag_id
        elif op == "delete_tag":
            db.delete_tag(b["tag_id"])
        elif op == "scan" and b.get("enroll"):       # Artikel einpflegen: nichts auf die Liste setzen
            code = str(b.get("code", "")).strip()
            bc = db.barcode(code)
            if not bc:
                return web.json_response({**res, **await self.lookup_code(code)})
            return web.json_response({**res, "known": True, "name": bc["name"]})
        elif op == "scan":
            res.update(await self.scan(str(b.get("code", "")).strip(), b.get("list_id"), b.get("store"), name))
            if not res.get("added"):
                return web.json_response(res)
        elif op == "assign_barcode":
            it = db.assign_barcode(b["code"], b["item"].strip(), b.get("product"), b.get("brand"),
                                   (b.get("qty") or "").strip(), b.get("image"))
            if b.get("category"):
                db.update_item(it["id"], {"category": b["category"]})
            pq = qtymod.parse((b.get("qty") or "").strip())
            if it["pack_amount"] is None and pq and pq[0] > 0:
                db.set_pack(it["id"], pq[0], pq[1] or "Stück")
                it = db.one("SELECT * FROM items WHERE id=?", (it["id"],))
            if b.get("add", True):
                db.count_scan(b["code"])
                eid, new = db.add_item(int(b.get("list_id") or db.shop_list_id()), it["name"],
                                       None if it["pack_amount"] is not None else (b.get("qty") or "").strip() or None,
                                       name, "scan", store=b.get("store"))
                res["added"] = new
        elif op == "link_barcode":
            code = str(b.get("code", "")).strip()
            if not products.valid_code(code):
                return web.json_response({"ok": False, "error": "Das ist keine gültige Barcode-Nummer."})
            it = db.one("SELECT * FROM items WHERE id=?", (int(b["item_id"]),))
            old = db.barcode(code)
            if old and old["item_id"] != it["id"] and not b.get("force"):
                return web.json_response({"ok": True, "conflict": old["name"]})
            info = None
            if not (old and old["product"]):
                try:
                    info = await products.lookup(code)
                except Exception:  # noqa: BLE001
                    info = None
            info = info or {}
            db.assign_barcode(code, it["name"], info.get("product"), info.get("brand"),
                              info.get("qty") or (old["qty"] if old else None), info.get("image"))
            pq = qtymod.parse(info.get("qty") or "")
            if it["pack_amount"] is None and pq and pq[0] > 0:
                db.set_pack(it["id"], pq[0], pq[1] or "Stück")
            res["product"] = info.get("product") or (old["product"] if old else None)
        elif op == "delete_barcode":
            db.delete_barcode(b["code"])
        elif op == "dismiss_pending_tag":
            self.pending_tag = None
        else:
            raise web.HTTPBadRequest(text=f"unbekannte Aktion {op}")
        await self.changed()
        return web.json_response(res)

    async def scan(self, code, list_id, store, user):
        """Barcode/QR aus der App: bekannt -> direkt auf die Liste, sonst Produktdaten nachschlagen."""
        db = self.db
        list_id = int(list_id or db.shop_list_id())
        m = re.search(r"/tag/(einkauf-[\w-]+)", code)     # eigene QR-Etiketten
        if m:
            t = db.tag(m.group(1))
            if t:
                eid, new = db.add_item(t["list_id"] or list_id, t["name"], None, user, "nfc", store=store)
                return {"known": True, "name": t["name"], "added": new}
        bc = db.barcode(code)
        if bc:
            db.count_scan(code)
            ex = db.one("SELECT 1 FROM entries e JOIN items i ON i.id=e.item_id WHERE e.list_id=? AND i.name=? AND e.done=0",
                        (list_id, bc["name"]))
            fixed = db.one("SELECT pack_amount FROM items WHERE id=?", (bc["item_id"],))["pack_amount"] is not None
            eid, new = db.add_item(list_id, bc["name"], None if ex or fixed else bc["qty"], user, "scan", store=store)
            return {"known": True, "name": bc["name"], "added": new, "already": not new}
        return await self.lookup_code(code)

    async def lookup_code(self, code):
        db = self.db
        if not products.valid_code(code):
            return {"known": False, "invalid": True, "code": code}
        info = None
        try:
            info = await products.lookup(code)
        except Exception as e:  # noqa: BLE001
            log.warning("Produktsuche fehlgeschlagen: %s", e)
        cands = db.barcode_candidates([info["product"], info["name"], *info["cats"]]) if info else []
        cat = guess_category(cands[0] if cands else info["name"]) if info else None
        return {"known": False, "code": code, "info": info, "candidates": cands, "category": cat}

    async def ws_handler(self, request):
        ws = web.WebSocketResponse(heartbeat=25)
        await ws.prepare(request)
        self.clients.add(ws)
        try:
            async for m in ws:
                if m.type == WSMsgType.ERROR:
                    break
        finally:
            self.clients.discard(ws)
        return ws

    async def index(self, request):
        html = (BASE / "static" / "index.html").read_text(encoding="utf-8")
        return web.Response(text=html, content_type="text/html",
                            headers={"Cache-Control": "no-store"})

    async def startup(self, app):
        await self.ha.start()
        asyncio.create_task(self.import_loop())
        asyncio.create_task(self.housekeeping())

    @web.middleware
    async def only_ingress(self, request, handler):
        # Im HA-Betrieb nur Zugriffe ueber den Ingress-Proxy des Supervisors zulassen
        if self.ha.enabled and request.remote not in ("172.30.32.2", "127.0.0.1"):
            raise web.HTTPForbidden()
        return await handler(request)

    def web_app(self):
        app = web.Application(client_max_size=8 * 1024 ** 2, middlewares=[self.only_ingress])
        app.router.add_get("/", self.index)
        app.router.add_get("/api/state", self.state)
        app.router.add_post("/api/do", self.api)
        app.router.add_get("/ws", self.ws_handler)
        app.router.add_get("/api/logo/{id}", self.logo)
        app.router.add_get("/api/dish-image/{id}", self.dish_image)
        app.router.add_static("/static", BASE / "static", append_version=False)
        app.on_startup.append(self.startup)
        return app


if __name__ == "__main__":
    a = App()
    web.run_app(a.web_app(), host="0.0.0.0", port=int(os.environ.get("PORT", 8099)), access_log=None)
