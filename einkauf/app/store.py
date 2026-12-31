"""Datenhaltung (SQLite) und Lernlogik."""
import json
import math
import re
import sqlite3
import statistics
import time
from datetime import datetime, timedelta

import difflib

import qty as qtymod
from categories import CAT_IDS, CATEGORIES, guess_category

DAY = 86400.0
SESSION_GAP = 45 * 60          # neue Einkaufs-Sitzung nach 45 min Pause
DONE_KEEP = 18 * 3600          # erledigte Eintraege so lange sichtbar
FAST_UNDO = 5                  # so schnell zurueckgenommen = Fehlklick, kein Kauf
ONLY_RECIPE = """EXISTS(SELECT 1 FROM entry_parts p WHERE p.entry_id=e.id AND p.src LIKE 'meal:%')
                 AND NOT EXISTS(SELECT 1 FROM entry_parts p WHERE p.entry_id=e.id AND p.src NOT LIKE 'meal:%')"""
SUGGEST_NOW = 0.85             # Anteil des Rhythmus, ab dem ein Artikel "faellig" ist
# Startwert, bis der eigene Rhythmus gelernt ist: so oft kauft man das ueblicherweise (Tage)
TYPICAL_DAYS = {"obst": 7, "brot": 7, "milch": 7, "fleisch": 7, "kuehl": 7, "tk": 21, "vorrat": 28, "konserven": 28,
                "gewuerze": 60, "fruehstueck": 21, "suesses": 14, "getraenke": 10, "drogerie": 35, "haushalt": 45, "tier": 14}
MIN_PURCHASES = 3              # ab so vielen Kaeufen wird ein Rhythmus gelernt

SCHEMA = """
CREATE TABLE IF NOT EXISTS lists(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'shop',
  icon TEXT, store TEXT, created REAL, archived INTEGER DEFAULT 0, sort INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS items(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, category TEXT,
  default_store TEXT, interval_days REAL, pinned INTEGER DEFAULT 0, created REAL);
CREATE TABLE IF NOT EXISTS entries(
  id INTEGER PRIMARY KEY, list_id INTEGER NOT NULL, item_id INTEGER NOT NULL,
  qty TEXT, note TEXT, store TEXT, added_by TEXT, added_at REAL, source TEXT,
  done INTEGER DEFAULT 0, done_by TEXT, done_at REAL, purchase_id INTEGER);
CREATE TABLE IF NOT EXISTS sessions(
  id INTEGER PRIMARY KEY, store TEXT, user TEXT, started REAL, last REAL, learn INTEGER);
CREATE TABLE IF NOT EXISTS purchases(
  id INTEGER PRIMARY KEY, item_id INTEGER, store TEXT, ts REAL, session_id INTEGER,
  position INTEGER, user TEXT);
CREATE TABLE IF NOT EXISTS snoozes(item_id INTEGER PRIMARY KEY, until REAL);
CREATE TABLE IF NOT EXISTS tags(
  tag_id TEXT PRIMARY KEY, item_id INTEGER, list_id INTEGER, created REAL);
CREATE TABLE IF NOT EXISTS dishes(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE,
  ingredients TEXT, used INTEGER DEFAULT 0, last_used REAL);
CREATE TABLE IF NOT EXISTS meals(
  id INTEGER PRIMARY KEY, day TEXT NOT NULL, pos INTEGER DEFAULT 0, dish_id INTEGER, title TEXT, note TEXT, lines TEXT);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS barcodes(
  code TEXT PRIMARY KEY, item_id INTEGER NOT NULL, product TEXT, brand TEXT, qty TEXT, created REAL,
  scans INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS ix_purch_item ON purchases(item_id, ts);
CREATE INDEX IF NOT EXISTS ix_entries_list ON entries(list_id, done);
"""

QTY_UNITS = r"(?:x|stk\.?|stück|g|gr|kg|ml|l|liter|pkg\.?|pck\.?|packung(?:en)?|pack|flasche(?:n)?|dose(?:n)?|becher|glas|gläser|bund|netz|tüte(?:n)?|rolle(?:n)?)"
QTY_RE_PRE = re.compile(rf"^\s*(\d+(?:[.,]\d+)?\s*{QTY_UNITS}?)\s+(.+)$", re.I)
QTY_RE_POST = re.compile(rf"^\s*(.+?)\s+(\d+(?:[.,]\d+)?\s*{QTY_UNITS}?)\s*$", re.I)


# Komma trennt Artikel, ausser in Zahlen ('1,5 l Milch')
SPLIT_RE = re.compile(r"[;\n]+|,(?!\d)|(?<!\d),")
NUM_WORDS = {"ein": 1, "eine": 1, "einen": 1, "zwei": 2, "drei": 3, "vier": 4, "fünf": 5, "sechs": 6, "sieben": 7,
             "acht": 8, "neun": 9, "zehn": 10, "zwölf": 12}
NUM_WORD_RE = re.compile(r"^(" + "|".join(sorted(NUM_WORDS, key=len, reverse=True)) + r")\s+(.+)$", re.I)


# 'Apfelsaft, wenn es keinen Punsch gibt' / 'Cocktailtomaten ca. 30 Stück' -> Hinweis zum Artikel, kein eigener Artikel
NOTE_WORDS = r"(?:wenn|falls|aber|nur|bitte|oder|am besten|möglichst|mindestens|mind\.|höchstens|ca\.|circa|ungefähr|nicht|egal|für (?:den|die|das|dem|heute|morgen))"
NOTE_START = re.compile(rf"^{NOTE_WORDS}(?=\s|\d|$)", re.I)
NOTE_INSIDE = re.compile(rf"^(\S.*?)\s+({NOTE_WORDS}\s.+)$", re.I)
NOTE_PAREN = re.compile(r"^(\S.*?)\s*\(([^()]+)\)\s*$")


def split_note(text):
    for rx in (NOTE_PAREN, NOTE_INSIDE):
        m = rx.match(text)
        if m:
            return m.group(1).strip(" -–:"), m.group(2).strip()
    return text, None


def parse_text(text: str, known=lambda name: False):
    """'2 Milch, Brot, 500g Hack' -> [(name, qty, hinweis), ...]. known: gibt es den Artikel genau so schon?"""
    out = []
    for part in SPLIT_RE.split(text):
        part = part.strip()
        if not part:
            continue
        note = None
        if not known(part.replace("\x01", ",")):
            if out and NOTE_START.match(part):
                name, qty, old = out[-1]
                out[-1] = (name, qty, f"{old}, {part}" if old else part)
                continue
            part, note = split_note(part)
        w = NUM_WORD_RE.match(part)            # Sprachassistent: 'zwei Milch'
        if w:
            part = f"{NUM_WORDS[w.group(1).lower()]} {w.group(2)}"
        qty = None
        m = QTY_RE_PRE.match(part)
        if m:
            qty, part = m.group(1), m.group(2)
        else:
            m = QTY_RE_POST.match(part)
            if m and not m.group(1).isdigit():
                part, qty = m.group(1), m.group(2)
        qty = re.sub(r"\s+", " ", qty).strip() if qty else None
        if qty:
            qty = re.sub(r"^(\d+)\s*x$", r"\1", qty, flags=re.I)
        if qty == "1":
            qty = None
        name = part.strip(" -.")
        if name:
            name = name[0].upper() + name[1:]
            if re.fullmatch(r"tomaten?", name, re.I) and re.search(r"\bdosen?\b", qty or "", re.I):
                name = "Dosen Tomaten"
            out.append((name, qty, note))
    return out


def canned_tomatoes(text):
    """'Tomaten, passierte' / 'Dose gehackte Tomaten' sind keine frischen Tomaten."""
    t = text.lower()
    if "tomate" not in t or "mark" in t:
        return "Passierte Tomaten" if re.search(r"\bpassata\b", t) else None
    if "passiert" in t or "passata" in t:
        return "Passierte Tomaten"
    if re.search(r"\bdosen?\b|dose/n|gehackt|stückig|geschält|pizzatomaten", t):
        return "Dosen Tomaten"
    if "getrocknet" in t:
        return "Getrocknete Tomaten"
    return None


ING_UNITS = (r"(?:g|gr|kg|mg|ml|cl|dl|l|liter|el|tl|msp\.?|prise(?:/n|n)?|pck\.?|päckchen|packung(?:/en|en)?|paket(?:/e|e)?|"
             r"dose(?:/n|n)?|becher|glas|gläser|bund|bd\.?|zehe(?:/n|n)?|stange(?:/n|n)?|stück|stk\.?|"
             r"scheibe(?:/n|n)?|tasse(?:/n|n)?|würfel|beutel|flasche(?:/n|n)?|zweig(?:/e|e)?|blatt|blätter|"
             r"handvoll|kopf|köpfe|knolle(?:/n|n)?|tl\.|el\.|tüte(?:/n|n)?|netz|schale(?:/n|n)?|rolle(?:/n|n)?|"
             r"ecke(?:/n|n)?|spritzer|schuss|kugel(?:/n|n)?)")
ING_RE = re.compile(rf"^\s*((?:ca\.\s*)?(?:\d+(?:[.,]\d+)?|[½¼¾⅓⅔]|\d+\s*/\s*\d+)(?:\s*[-–]\s*\d+(?:[.,]\d+)?)?"
                    rf"(?:\s*{ING_UNITS}\b\.?)?)\s+(.+)$", re.I)
STAPLES = {"salz", "pfeffer", "salz und pfeffer", "wasser", "öl", "olivenöl", "rapsöl", "sonnenblumenöl",
           "zucker", "pflanzenöl", "speiseöl"}


def _plural(m):
    """'(n)' / '/n' am Wort: Mehrzahl-Kuerzel weglassen (den Artikel findet die App in Ein- und Mehrzahl)"""
    return m.group(1)


def parse_ingredient(line: str):
    """'500 g Hackfleisch, gemischtes' -> ('Hackfleisch', '500 g'); 'n. B. Salz' -> ('Salz', None)"""
    line = re.sub(r"([A-Za-zÄÖÜäöüß])(?:\((?:n|e|en|er|s)\)|/(?:n|e|en|er))(?![A-Za-zÄÖÜäöüß])", _plural, line or "")   # 'Prise(n)', 'Möhre/n'
    line = re.sub(r"^(\s*[\d.,/½¼¾⅓⅔ -]+)knoblauchzehen?\b", r"\1Zehen Knoblauch", line, flags=re.I)
    if (line or "").strip().endswith(":"):       # Zwischenueberschrift 'Für den Teig:'
        return None, None
    m = re.match(r"^\s*(?:saft|abrieb|schale)\s+(?:von\s+)?(\d+|einer?|der)\s+(?:bio-?)?(zitrone|limette|orange)", line, re.I)
    if m:
        return m.group(2).capitalize() + "n", m.group(1) if m.group(1).isdigit() else "1"
    line = re.sub(r"^(\s*\d+\s+)(?:kl\.|gr\.|kleine?[rsn]?|gro(?:ß|ss)e?[rsn]?)\s+"
                  r"(?=(?:dose|glas|gläser|bund|packung|pck|becher|kopf|stück|flasche|stange))", r"\1", line, flags=re.I)
    line = re.sub(r"^\s*(n\.\s*b\.|nach belieben|etwas|evtl\.|eventuell|wenig|einige|ein paar)\s+", "", line.strip(), flags=re.I)
    qty = None
    m = ING_RE.match(line)
    if m:
        qty, line = m.group(1), m.group(2)
        qty = re.sub(r"\s+", " ", qty).strip()
        one = re.match(r"^(ca\.\s*)?(1|½|¼|¾|⅓|⅔)\b(?!\s*[-–/])", qty) is not None
        qty = qty.replace("/n", "" if one else "n").replace("/e", "" if one else "e")
    if qty and re.fullmatch(r"\d+", qty):
        if int(qty) >= 50:                     # '750 Sojagranulat': niemand braucht 750 Stueck
            qty += " g"
    elif qty and re.match(r"1\s+[a-zäöü]+en$", qty, re.I):
        qty = {"1 zehen": "1 Zehe"}.get(qty.lower(), qty)
    canned = canned_tomatoes(f"{qty or ''} {line}")
    if canned:
        return canned, qty
    name = re.split(r"[,(]", line, maxsplit=1)[0].strip(" -.;")
    name = re.sub(r"^((mittel|m\.\s*-?\s*)?gro(ß|ss)e[nrs]?|mittlere[nrs]?|kl\.|gr\.|kleine[nrs]?|frische[nrs]?|reife[nrs]?|getrocknete[nrs]?|"
                  r"tiefgekühlte[nrs]?|gehackte[nrs]?|geriebene[nrs]?|gemischte[nrs]?)\s+", "", name, flags=re.I)
    name = re.sub(r"\s+", " ", name)
    if not name:
        return None, None
    return name[0].upper() + name[1:], qty


def short_name(title: str) -> str:
    """'Vegetarische Spinat-Lasagne mit Tomatensoße von Caro_Dame' -> 'Vegetarische Spinat-Lasagne'"""
    t = re.sub(r"\s+", " ", (title or "")).strip()
    t = re.sub(r"\s+von\s+\S+$", "", t)                       # Chefkoch-Autor
    t = re.split(r"\s+[-–—|:]\s+", t, maxsplit=1)[0]          # Untertitel abschneiden
    t = re.sub(r"\b(Rezepte?|Rezept-Idee)\b", "", t, flags=re.I)
    t = re.sub(r"\s{2,}", " ", t).strip(" -–,")
    if len(t) > 30 and " mit " in t:
        t = t.split(" mit ", 1)[0]
    if len(t) > 34:
        t = t[:32].rsplit(" ", 1)[0] + " …"
    return t or (title or "").strip()


def fix_fraction(line):
    """'1 1/2 TL Salz' / '1½ TL Salz' -> '1,5 TL Salz'"""
    def f(m):
        part = qtymod.FRAC.get(m.group(2)) or (int(m.group(3)) / max(1, int(m.group(4))))
        return f"{int(m.group(1)) + part:.2f}".rstrip("0").rstrip(".").replace(".", ",")
    return re.sub(r"^(\d+)\s*(?:([½¼¾⅓⅔])|(?<=\s)(\d)/(\d))(?=\s)", f, line)


def split_line(line: str):
    """'500 g Hackfleisch, gemischtes' -> ('500 g', 'Hackfleisch, gemischtes')"""
    m = ING_RE.match(line or "")
    return (m.group(1).strip(), m.group(2).strip()) if m else ("", (line or "").strip())


def is_staple(line: str):
    name, qty = parse_ingredient(line)
    return bool(name) and (name.lower() in STAPLES or bool(re.search(r"\b(prisen?|msp)\b", qty or "", re.I)))


# Grundsortiment mit typischen Packungsgroessen (Discounter). Gemuese, das in Rezepten meist
# stueckweise vorkommt, zaehlt in Stueck. Vorhandene Artikel bekommen nur eine Einheit, wenn sie noch keine haben.
BASE_ITEMS = [
    ("Milch", "milch", 1, "l"), ("Butter", "milch", 250, "g"), ("Eier", "milch", 10, "Stück"),
    ("Quark", "milch", 500, "g"), ("Joghurt", "milch", 500, "g"), ("Frischkäse", "milch", 200, "g"),
    ("Schmand", "milch", 200, "g"), ("Creme Fraiche|Crème fraîche", "milch", 200, "g"), ("Sahne|Süße Sahne|Schlagsahne", "milch", 200, "ml"),
    ("Mozzarella", "milch", 125, "g"), ("Reibekäse|Mozzarella Reibekäse|Geriebener Käse", "milch", 200, "g"), ("Parmesan", "milch", 100, "g"),
    ("Mehl", "vorrat", 1, "kg"), ("Zucker", "vorrat", 1, "kg"), ("Nudeln", "vorrat", 500, "g"),
    ("Spaghetti", "vorrat", 500, "g"), ("Reis", "vorrat", 1, "kg"), ("Haferflocken", "vorrat", 500, "g"),
    ("Paniermehl", "vorrat", 500, "g"), ("Lasagneplatte", "vorrat", 500, "g"),
    ("Hackfleisch", "fleisch", 500, "g"), ("Rinderhackfleisch", "fleisch", 500, "g"),
    ("Dosen Tomaten|Gehackte Tomaten|Tomaten aus der Dose", "konserven", 400, "g"), ("Passierte Tomaten", "konserven", 500, "g"),
    ("Kidneybohnen", "konserven", 400, "g"), ("Mais", "konserven", 285, "g"), ("Kokosmilch", "konserven", 400, "ml"),
    ("Salz", "gewuerze", 500, "g"), ("Öl|Rapsöl|Sonnenblumenöl", "gewuerze", 1, "l"), ("Olivenöl", "gewuerze", 500, "ml"),
    ("Essig", "konserven", 1, "l"), ("Backpulver", "gewuerze", 1, "Packung"),
    ("Kartoffeln", "obst", 2.5, "kg"), ("Zwiebel", "obst", 1, "Stück"), ("Paprika", "obst", 1, "Stück"),
    ("Knoblauch", "obst", 1, "Stück"), ("Zitronen", "obst", 1, "Stück"), ("Gurke", "obst", 1, "Stück"),
    ("Brot", "brot", 1, "Stück"), ("Toast", "brot", 1, "Packung"),
    ("Kaffeebohnen", "fruehstueck", 1, "kg"),
    ("Klopapier|Toilettenpapier", "drogerie", 1, "Packung"), ("Küchenrolle", "drogerie", 1, "Packung"),
    ("Spülmittel", "haushalt", 1, "Flasche"), ("Spülmaschinentabs", "haushalt", 1, "Packung"),
    ("Spülmaschinensalz", "haushalt", 1, "Packung"), ("Müllbeutel", "haushalt", 1, "Rolle"),
]


# Gleiche Dinge, verschiedene Namen – die App fragt, ob sie zusammengelegt werden sollen
SYNONYMS = [
    {"karotte", "möhre", "mohrrübe", "gelbe rübe"}, {"sahne", "süße sahne", "schlagsahne"},
    {"lauchzwiebel", "frühlingszwiebel"}, {"lauch", "porree"}, {"paprika", "paprikaschote"},
    {"klopapier", "toilettenpapier"}, {"rote bete", "rote beete"}, {"creme fraiche", "crème fraîche"},
    {"spülmaschinentabs", "geschirrspültabs", "spültabs"}, {"küchenrolle", "küchenpapier"},
    {"hackfleisch", "hack", "gemischtes hack"}, {"kartoffel", "erdapfel"}, {"brötchen", "semmel", "weckle"},
    {"pfannkuchen", "eierkuchen"}, {"aubergine", "melanzani"}, {"tomatenmark", "tomatenpüree"},
    {"dosen tomaten", "gehackte tomaten", "stückige tomaten", "tomaten aus der dose"},
    {"ketchup", "tomatenketchup"}, {"küchenrolle", "zewa", "zewa tücher", "zewa tuch"},
    {"mozarella, gerieben", "mozzarella, gerieben", "mozzarella reibekäse", "geriebener mozzarella"},
    {"öl", "rapsöl", "sonnenblumenöl", "speiseöl"}, {"reibekäse", "geriebener käse"},
]


def _base_form(n):
    n = n.lower().strip()
    for suf in ("en", "n", "s"):
        if n.endswith(suf) and len(n) - len(suf) >= 4:
            return n[: -len(suf)]
    return n


IRREGULAR = [("ei", "eier"), ("apfel", "äpfel"), ("nuss", "nüsse"), ("blatt", "blätter"), ("saft", "säfte")]
NO_PLURAL = {"kohl", "kohle", "reis", "reise", "senf", "mais"}      # sonst Kohl = Kohle


def name_variants(name):
    """Einzahl/Mehrzahl-Varianten: 'Zwiebeln' -> 'Zwiebel', 'Ei' -> 'Eier' usw."""
    n = name.strip()
    low = n.lower()
    for one, many in IRREGULAR:
        for a, b in ((one, many), (many, one)):
            if low == a or (len(a) > 3 and low.endswith(a)):
                v = low[:len(low) - len(a)] + b
                return [v[:1].upper() + v[1:]]
    if len(n) < 4 or low in NO_PLURAL:
        return []
    out = []
    for suf in ("en", "n", "e", "s", "er"):
        if low.endswith(suf) and len(n) - len(suf) >= 3:
            out.append(n[: -len(suf)])
    for suf in ("n", "en", "e", "s", "er"):
        out.append(n + suf)
    return [v for v in dict.fromkeys(out) if v.lower() != low]


class NameTaken(Exception):
    def __init__(self, name, item_id):
        super().__init__(name)
        self.name, self.item_id = name, item_id


class Store:
    def __init__(self, path, stores, zones=None):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.db.execute("""CREATE TABLE IF NOT EXISTS stores(
            id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, zone TEXT, sort INTEGER DEFAULT 0)""")
        self.db.execute("""CREATE TABLE IF NOT EXISTS entry_parts(
            id INTEGER PRIMARY KEY, entry_id INTEGER NOT NULL, src TEXT NOT NULL, label TEXT, qty TEXT)""")
        if not self.db.execute("SELECT 1 FROM stores").fetchone():
            # Erststart: Maerkte aus den App-Optionen uebernehmen (alle an der ersten Zone)
            z = (zones or [None])[0]
            for i, n in enumerate(stores or ["Aldi"]):
                self.db.execute("INSERT INTO stores(name,zone,sort) VALUES(?,?,?)", (n, z, i))
        cols = {r[1] for r in self.db.execute("PRAGMA table_info(dishes)").fetchall()}
        for col, typ in (("url", "TEXT"), ("image", "TEXT"), ("servings", "INTEGER"), ("short", "TEXT")):
            if col not in cols:
                self.db.execute(f"ALTER TABLE dishes ADD COLUMN {col} {typ}")
        scols = {r[1] for r in self.db.execute("PRAGMA table_info(stores)").fetchall()}
        for col, typ in (("website", "TEXT"), ("logo_type", "TEXT"), ("logo_ver", "INTEGER"), ("logo_tried", "INTEGER")):
            if col not in scols:
                self.db.execute(f"ALTER TABLE stores ADD COLUMN {col} {typ}")
        if not self.db.execute("SELECT 1 FROM settings WHERE key='logos_v2'").fetchone():
            # kleine Seitensymbole (ico) einmal neu holen, jetzt in groesserer Aufloesung
            self.db.execute("UPDATE stores SET logo_tried=NULL, logo_ver=NULL, logo_type=NULL WHERE logo_type LIKE '%icon%'")
            self.db.execute("UPDATE stores SET logo_tried=NULL WHERE logo_ver IS NULL")
            self.db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('logos_v2','1')")
        if "recipe" not in {r[1] for r in self.db.execute("PRAGMA table_info(purchases)").fetchall()}:
            self.db.execute("ALTER TABLE purchases ADD COLUMN recipe INTEGER DEFAULT 0")      # nur fuer ein Rezept gekauft
            self.db.execute(f"UPDATE purchases SET recipe=1 WHERE id IN (SELECT e.purchase_id FROM entries e WHERE {ONLY_RECIPE})")
        if "packs" not in {r[1] for r in self.db.execute("PRAGMA table_info(purchases)").fetchall()}:
            self.db.execute("ALTER TABLE purchases ADD COLUMN packs INTEGER")                # fuer die uebliche Menge
            if "packs" in {r[1] for r in self.db.execute("PRAGMA table_info(entries)").fetchall()}:
                self.db.execute("UPDATE purchases SET packs=(SELECT e.packs FROM entries e WHERE e.purchase_id=purchases.id)")
        self.db.execute("DELETE FROM entry_parts WHERE entry_id NOT IN (SELECT id FROM entries)")
        # 'Gibt's hier nicht': bei welchem Markt etwas fehlte und wohin es wanderte
        self.db.execute("""CREATE TABLE IF NOT EXISTS misses(
            item_id INTEGER NOT NULL, from_store TEXT, to_store TEXT, entry_id INTEGER, ts REAL)""")
        # Zweitnamen: nach Umbenennen/Zusammenlegen finden Rezepte, Alexa und Eintippen weiter den richtigen Artikel
        self.db.execute("""CREATE TABLE IF NOT EXISTS aliases(
            name TEXT PRIMARY KEY COLLATE NOCASE, item_id INTEGER NOT NULL)""")
        if "skip" not in {r[1] for r in self.db.execute("PRAGMA table_info(dishes)").fetchall()}:
            self.db.execute("ALTER TABLE dishes ADD COLUMN skip TEXT")
            self._backfill_skip = True
        icols = {r[1] for r in self.db.execute("PRAGMA table_info(items)").fetchall()}
        if "pack_amount" not in icols:
            self.db.execute("ALTER TABLE items ADD COLUMN pack_amount REAL")
            self.db.execute("ALTER TABLE items ADD COLUMN pack_unit TEXT")
        if "packs" not in {r[1] for r in self.db.execute("PRAGMA table_info(entries)").fetchall()}:
            self.db.execute("ALTER TABLE entries ADD COLUMN packs INTEGER")
        bcols = {r[1] for r in self.db.execute("PRAGMA table_info(barcodes)").fetchall()}
        if "image" not in bcols:
            self.db.execute("ALTER TABLE barcodes ADD COLUMN image TEXT")
        ecols = {r[1] for r in self.db.execute("PRAGMA table_info(entries)").fetchall()}
        if "qty_fixed" not in ecols:
            self.db.execute("ALTER TABLE entries ADD COLUMN qty_fixed INTEGER DEFAULT 0")
        mcols = {r[1] for r in self.db.execute("PRAGMA table_info(meals)").fetchall()}
        if "id" not in mcols:
            # v0.4: mehrere Gerichte pro Tag -> Mahlzeiten bekommen eine eigene ID
            self.db.execute("""CREATE TABLE meals_new(id INTEGER PRIMARY KEY, day TEXT NOT NULL, pos INTEGER DEFAULT 0,
                               dish_id INTEGER, title TEXT, note TEXT, lines TEXT)""")
            for r in self.db.execute("SELECT * FROM meals").fetchall():
                cur = self.db.execute("INSERT INTO meals_new(day,pos,dish_id,title,note) VALUES(?,0,?,?,?)",
                                      (r["day"], r["dish_id"], r["title"], r["note"]))
                self.db.execute("UPDATE entry_parts SET src=? WHERE src=?", (f"meal:{cur.lastrowid}", "meal:" + r["day"]))
            self.db.execute("DROP TABLE meals")
            self.db.execute("ALTER TABLE meals_new RENAME TO meals")
        if "steps" not in {r[1] for r in self.db.execute("PRAGMA table_info(dishes)").fetchall()}:
            self.db.execute("ALTER TABLE dishes ADD COLUMN steps TEXT")          # Zubereitung (importierte Rezepte)
        for t in ("dishes", "meals"):          # geplante Portionen
            if "portions" not in {r[1] for r in self.db.execute(f"PRAGMA table_info({t})").fetchall()}:
                self.db.execute(f"ALTER TABLE {t} ADD COLUMN portions INTEGER")
        for r in self.db.execute("SELECT id, name FROM dishes WHERE short IS NULL").fetchall():
            self.db.execute("UPDATE dishes SET short=? WHERE id=?", (short_name(r["name"]), r["id"]))
        if not self.db.execute("SELECT 1 FROM lists WHERE kind='shop'").fetchone():
            self.db.execute("INSERT INTO lists(name,kind,icon,created,sort) VALUES('Einkauf','shop','mdi:cart',?,0)", (time.time(),))
        self.db.commit()
        if getattr(self, "_backfill_skip", False):
            for m in self.q("""SELECT m.dish_id, m.lines, d.ingredients FROM meals m JOIN dishes d ON d.id=m.dish_id
                               WHERE m.lines IS NOT NULL ORDER BY m.id"""):
                self._remember_skip(m["dish_id"], json.loads(m["ingredients"] or "[]"), json.loads(m["lines"]))
        self.seed_base_items()
        if not self.one("SELECT 1 FROM settings WHERE key='recat_v2'"):   # 'Sonstiges' mit besserer Zuordnung neu raten
            for it in self.q("SELECT id, name FROM items WHERE category='sonstiges'"):
                self.x("UPDATE items SET category=? WHERE id=?", (guess_category(it["name"]), it["id"]))
            self.set_setting("recat_v2", 1)
        if not self.one("SELECT 1 FROM settings WHERE key='clean_v3'"):
            self._clean_v3()
            self.set_setting("clean_v3", 1)

    def _clean_v3(self):
        """Fehler frueherer Versionen geradeziehen: 'Möhre/n', 'Stück/e Ingwer', Hinweise im Namen, falsche Kategorien."""
        for it in self.q("SELECT * FROM items"):
            note = None
            if re.search(r"[a-zäöüß](/|\()(n|e|en|er)\b", it["name"], re.I):
                name = parse_ingredient("1 " + it["name"])[0]
            else:
                name, note = split_note(it["name"])
                name = name.strip(" ,")
            if name and name != it["name"]:
                other = self.find_item(name)
                if other and other["id"] != it["id"]:
                    self.merge_items(it["id"], other["id"])
                else:
                    self.update_item(it["id"], {"name": name})
                iid = other["id"] if other else it["id"]
                if note:
                    self.x("UPDATE entries SET note=? WHERE item_id=? AND note IS NULL", (note, iid))
                    self.delete_alias(it["name"])
        for it in self.q("SELECT id, name, category FROM items"):
            n, new = it["name"].lower(), guess_category(it["name"])
            wrong = it["category"] == "sonstiges" or (new == "getraenke" and it["category"] in ("milch", "obst") and "zitron" not in n) \
                or (new == "konserven" and "dosentomate" in n)
            if wrong and new != "sonstiges":
                self.x("UPDATE items SET category=? WHERE id=?", (new, it["id"]))

    # ------------------------------------------------------------ Maerkte
    @property
    def stores(self):
        return [r["name"] for r in self.q("SELECT name FROM stores ORDER BY sort, id")] or ["Einkauf"]

    def store_rows(self):
        return self.q("SELECT * FROM stores ORDER BY sort, id")

    def shop_zones(self):
        return sorted({r["zone"] for r in self.store_rows() if r["zone"]})

    def add_store(self, name, zone=None):
        name = name.strip()
        if not name:
            raise ValueError("Name fehlt")
        if self.one("SELECT 1 FROM stores WHERE name=? COLLATE NOCASE", (name,)):
            raise ValueError(f"{name} gibt es schon")
        n = self.one("SELECT COALESCE(MAX(sort),0)+1 n FROM stores")["n"]
        self.x("INSERT INTO stores(name,zone,sort) VALUES(?,?,?)", (name, zone, n))

    def update_store(self, store_id, name=None, zone="__keep__"):
        st = self.one("SELECT * FROM stores WHERE id=?", (store_id,))
        if not st:
            return
        if name and name.strip() and name.strip() != st["name"]:
            new = name.strip()
            if self.one("SELECT 1 FROM stores WHERE name=? COLLATE NOCASE AND id<>?", (new, store_id)):
                raise ValueError(f"{new} gibt es schon")
            for t, c in (("entries", "store"), ("items", "default_store"), ("purchases", "store"), ("sessions", "store"), ("misses", "from_store"), ("misses", "to_store")):
                self.x(f"UPDATE {t} SET {c}=? WHERE {c}=?", (new, st["name"]))
            self.x("UPDATE stores SET name=? WHERE id=?", (new, store_id))
        if zone != "__keep__":
            self.x("UPDATE stores SET zone=? WHERE id=?", (zone or None, store_id))

    def move_store(self, store_id, direction):
        rows = self.store_rows()
        idx = next((i for i, r in enumerate(rows) if r["id"] == store_id), None)
        j = idx + direction if idx is not None else None
        if j is None or not 0 <= j < len(rows):
            return
        rows[idx], rows[j] = rows[j], rows[idx]
        for i, r in enumerate(rows):
            self.x("UPDATE stores SET sort=? WHERE id=?", (i, r["id"]))

    def delete_store(self, store_id):
        st = self.one("SELECT * FROM stores WHERE id=?", (store_id,))
        if not st or len(self.store_rows()) <= 1:
            raise ValueError("Mindestens ein Markt muss bleiben")
        self.x("UPDATE entries SET store=NULL WHERE store=?", (st["name"],))
        self.x("UPDATE items SET default_store=NULL WHERE default_store=?", (st["name"],))
        self.x("DELETE FROM stores WHERE id=?", (store_id,))

    # ------------------------------------------------------------ helpers
    def q(self, sql, args=()):
        return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    def one(self, sql, args=()):
        r = self.db.execute(sql, args).fetchone()
        return dict(r) if r else None

    def x(self, sql, args=()):
        cur = self.db.execute(sql, args)
        self.db.commit()
        return cur.lastrowid

    def setting(self, key, default=None):
        r = self.one("SELECT value FROM settings WHERE key=?", (key,))
        return json.loads(r["value"]) if r else default

    def new_id(self, table):
        """Fortlaufende Nummer, die nie wiederverwendet wird. Sonst erbt ein neuer Eintrag Reste eines geloeschten
        (Gericht gilt als eingekauft; im Funkloch Abgehaktes trifft den falschen Artikel)."""
        n = max(self.one(f"SELECT COALESCE(MAX(id),0) n FROM {table}")["n"], self.setting(f"last_id_{table}", 0)) + 1
        self.set_setting(f"last_id_{table}", n)
        return n

    def set_setting(self, key, value):
        self.x("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)", (key, json.dumps(value)))

    def shop_list_id(self):
        return self.one("SELECT id FROM lists WHERE kind='shop' ORDER BY sort,id LIMIT 1")["id"]

    # ------------------------------------------------------------ items
    def find_item(self, name):
        """Artikel per Name finden, auch in Einzahl/Mehrzahl ('Zwiebeln' findet 'Zwiebel')."""
        name = (name or "").strip()
        if not name:
            return None
        for n in [name, *name_variants(name)]:
            it = self.one("SELECT * FROM items WHERE name=? COLLATE NOCASE", (n,)) or \
                self.one("SELECT i.* FROM aliases a JOIN items i ON i.id=a.item_id WHERE a.name=?", (n,))
            if it:
                return it
        return None

    # ---- Zweitnamen
    def add_alias(self, name, item_id):
        name = (name or "").strip()
        if len(name) < 2 or self.one("SELECT 1 FROM items WHERE name=? COLLATE NOCASE", (name,)):
            return
        self.x("INSERT OR REPLACE INTO aliases(name,item_id) VALUES(?,?)", (name, item_id))

    def delete_alias(self, name):
        self.x("DELETE FROM aliases WHERE name=?", (name,))

    def ingredient(self, line):
        """Rezeptzeile -> (Artikelname, Menge). Kennt Artikel mit Komma im Namen und Zweitnamen."""
        name, qty = parse_ingredient(line)
        full = split_line(line)[1].strip()
        it = self.one("SELECT * FROM items WHERE name=? COLLATE NOCASE", (full,)) if "," in full else None
        it = it or self.find_item(name)
        return (it["name"] if it else name), qty

    def ensure_items(self, lines):
        """Zutaten eines Rezepts als Artikel anlegen, falls es sie noch nicht gibt."""
        for line in lines or []:
            n, _ = self.ingredient(line)
            if n and len(n) >= 3 and not re.fullmatch(r"(el|tl|msp|prise\w*)", n, re.I):
                self.get_or_create_item(n)

    def merge_suggestions(self):
        """Paare von Artikeln, die wohl dasselbe sind. -> [{'a': id, 'a_name', 'b': id, 'b_name'}]"""
        items = self.q("SELECT id, name FROM items")
        dismissed = set(json.loads((self.one("SELECT value FROM settings WHERE key='merge_dismissed'") or {"value": "[]"})["value"]))
        by_form = {}
        for it in items:
            by_form.setdefault(_base_form(it["name"]), []).append(it)
        out, seen = [], set()

        def add(x, y):
            key = "|".join(sorted((x["name"].lower(), y["name"].lower())))
            if x["id"] == y["id"] or key in seen or key in dismissed:
                return
            seen.add(key)
            out.append({"a": x["id"], "a_name": x["name"], "b": y["id"], "b_name": y["name"], "key": key})
        for group in SYNONYMS:
            forms = {_base_form(g) for g in group}
            hits = [it for f in forms for it in by_form.get(f, [])]
            for i in range(1, len(hits)):
                add(hits[0], hits[i])
        for it in items:                      # 'M.-große Champignons' ~ 'Champignons'
            words = it["name"].split()
            if len(words) < 2:
                continue
            prefix = words[:-1]
            if not all(re.search(r"gro(ß|ss)|klein|mittel|^bio$|festkochend|mehligkochend|vorwiegend|^m\.", w.lower())
                       for w in prefix):
                continue
            for other in by_form.get(_base_form(words[-1]), []):
                add(other, it)
            # 'Zwiebel gelb' ~ 'Zwiebel', 'Bunte Paprika' ~ 'Paprika'
        for it in items:
            words = it["name"].split()
            if len(words) == 2:
                for word, rest in (words, words[::-1]):
                    if re.fullmatch(r"(gelb|braun|bunt|weiß|frisch)(e|er|es|en)?", rest, re.I):
                        for other in by_form.get(_base_form(word), []):
                            add(other, it)
        longer = [it for it in items if len(it["name"]) >= 7]
        for i, x in enumerate(longer):        # Tippfehler: 'Mozarella' ~ 'Mozzarella'
            for y in longer[i + 1:]:
                a, b = x["name"].lower(), y["name"].lower()
                if a[0] == b[0] and abs(len(a) - len(b)) <= 2 and difflib.SequenceMatcher(None, a, b).ratio() >= 0.92:
                    add(x, y)
        return out[:10]

    def dismiss_merge(self, key):
        cur = set(json.loads((self.one("SELECT value FROM settings WHERE key='merge_dismissed'") or {"value": "[]"})["value"]))
        cur.add(key)
        self.x("INSERT OR REPLACE INTO settings(key,value) VALUES('merge_dismissed',?)", (json.dumps(sorted(cur)),))

    def seed_base_items(self):
        if self.one("SELECT 1 FROM settings WHERE key='base_items_v1'"):
            return
        # doppelte Einzahl/Mehrzahl-Artikel zusammenlegen (z. B. Zwiebeln -> Zwiebel)
        for it in self.q("SELECT * FROM items ORDER BY length(name)"):
            if not self.one("SELECT 1 FROM items WHERE id=?", (it["id"],)):
                continue
            for v in name_variants(it["name"]):
                other = self.one("SELECT * FROM items WHERE name=? COLLATE NOCASE AND id<>?", (v, it["id"]))
                if other and len(other["name"]) > len(it["name"]):
                    self.merge_items(other["id"], it["id"])
        for names, cat, amount, unit in BASE_ITEMS:
            alts = names.split("|")
            name = alts[0]
            it = next((x for x in (self.find_item(n) for n in alts) if x), None)
            if not it:
                iid = self.x("INSERT INTO items(name,category,created) VALUES(?,?,?)", (name, cat, time.time()))
                it = self.one("SELECT * FROM items WHERE id=?", (iid,))
            if it["pack_amount"] is None:
                self.set_pack(it["id"], amount, unit)
        self.x("INSERT OR REPLACE INTO settings(key,value) VALUES('base_items_v1','1')")

    def get_or_create_item(self, name):
        name = name.strip()
        it = self.find_item(name)
        if it:
            return it
        iid = self.x("INSERT INTO items(name,category,created) VALUES(?,?,?)",
                     (name, guess_category(name), time.time()))
        return self.one("SELECT * FROM items WHERE id=?", (iid,))

    def update_item(self, item_id, data):
        allowed = {"name", "category", "default_store", "interval_days", "pinned"}
        sets = {k: v for k, v in data.items() if k in allowed}
        if "category" in sets and sets["category"] not in CAT_IDS:
            del sets["category"]
        if not sets:
            return
        if "name" in sets:
            sets["name"] = (sets["name"] or "").strip()
            other = self.one("SELECT id, name FROM items WHERE name=? COLLATE NOCASE AND id<>?", (sets["name"], item_id))
            if other:
                raise NameTaken(other["name"], other["id"])
            old = self.one("SELECT name FROM items WHERE id=?", (item_id,))
            self.delete_alias(sets["name"])
            renamed = old["name"] if old and old["name"].lower() != sets["name"].lower() else None
        else:
            renamed = None
        cols = ",".join(f"{k}=?" for k in sets)
        self.x(f"UPDATE items SET {cols} WHERE id=?", (*sets.values(), item_id))
        if renamed:
            self.add_alias(renamed, item_id)

    def merge_items(self, src_id, dst_id):
        """Artikel src in dst aufgehen lassen: Eintraege, Kaeufe, Codes wandern mit, src verschwindet."""
        if src_id == dst_id:
            return
        src = self.one("SELECT * FROM items WHERE id=?", (src_id,))
        dst = self.one("SELECT * FROM items WHERE id=?", (dst_id,))
        if not src or not dst:
            return
        fill = {k: src[k] for k in ("category", "default_store", "interval_days", "pack_amount", "pack_unit")
                if dst[k] is None and src[k] is not None}
        if dst["pack_amount"] is not None:
            fill.pop("pack_unit", None)
        if fill:
            self.x(f"UPDATE items SET {','.join(k + '=?' for k in fill)} WHERE id=?", (*fill.values(), dst_id))
        self.x("UPDATE misses SET item_id=? WHERE item_id=?", (dst_id, src_id))
        if src["pinned"] and not dst["pinned"]:
            self.x("UPDATE items SET pinned=1 WHERE id=?", (dst_id,))
        for e in self.q("SELECT * FROM entries WHERE item_id=? AND done=0", (src_id,)):
            t = self.one("SELECT * FROM entries WHERE item_id=? AND list_id=? AND done=0", (dst_id, e["list_id"]))
            if not t:
                self.x("UPDATE entries SET item_id=? WHERE id=?", (dst_id, e["id"]))
                continue
            # beide offen auf derselben Liste: Mengen-Anteile zusammenlegen
            for ent in (t, e):
                if not self.one("SELECT 1 FROM entry_parts WHERE entry_id=?", (ent["id"],)) and (ent["qty"] or ent["packs"]):
                    self.x("INSERT INTO entry_parts(entry_id,src,label,qty) VALUES(?,?,?,?)",
                           (ent["id"], f"manual" if ent is t else f"merge:{e['id']}", None,
                            str(ent["packs"]) if ent["packs"] else ent["qty"]))
            self.x("UPDATE entry_parts SET entry_id=? WHERE entry_id=?", (t["id"], e["id"]))
            if e["note"] and not t["note"]:
                self.x("UPDATE entries SET note=? WHERE id=?", (e["note"], t["id"]))
            self.x("DELETE FROM entries WHERE id=?", (e["id"],))
            self._recalc(t["id"])
        self.x("UPDATE entries SET item_id=? WHERE item_id=?", (dst_id, src_id))
        for t in ("purchases", "barcodes", "tags", "aliases"):
            self.x(f"UPDATE {t} SET item_id=? WHERE item_id=?", (dst_id, src_id))
        self.x("DELETE FROM snoozes WHERE item_id=?", (src_id,))
        self.x("DELETE FROM items WHERE id=?", (src_id,))
        self.add_alias(src["name"], dst_id)
        dst = self.one("SELECT * FROM items WHERE id=?", (dst_id,))
        if dst["pack_amount"] is not None:   # offene Eintraege auf feste Einheit bringen
            self.set_pack(dst_id, *self._pack_args(dst))
        return dst

    @staticmethod
    def _pack_args(it):
        f = Store.pack_form(it)
        return f["pack_amount_ui"], f["pack_unit_ui"]

    def delete_item(self, item_id):
        self.x("DELETE FROM entry_parts WHERE entry_id IN (SELECT id FROM entries WHERE item_id=?)", (item_id,))
        for t in ("entries", "purchases", "snoozes", "tags", "barcodes", "aliases", "misses"):
            self.x(f"DELETE FROM {t} WHERE item_id=?", (item_id,))
        self.x("DELETE FROM items WHERE id=?", (item_id,))

    # ------------------------------------------------------------ entries
    def match_store(self, word):
        w = (word or "").strip().lower()
        if not w:
            return None
        names = self.stores
        for n in names:
            if n.lower() == w:
                return n
        hits = [n for n in names if n.lower().startswith(w)]
        return hits[0] if len(hits) == 1 else None

    def add_text(self, list_id, text, user=None, source="app", store=None, created=None):
        """Fuegt einen oder mehrere Artikel hinzu. 'Zahnpasta @dm' ordnet den Markt zu.
        Gibt [(entry_id, neu?)] zurueck."""
        res = []
        for it in self.q("SELECT name FROM items WHERE name LIKE '%,%'"):   # 'Rote Bete, geschält' nicht zerteilen
            text = re.sub(re.escape(it["name"]), it["name"].replace(",", "\x01"), text, flags=re.I)
        exact = lambda n: bool(self.one("SELECT 1 FROM items WHERE name=? COLLATE NOCASE", (n,)))
        todo = []
        for name, qty, note in parse_text(text, exact):
            name, note = name.replace("\x01", ","), note and note.replace("\x01", ",")
            if not self.find_item(name):
                both = re.split(r"\s+(?:und|&)\s+", name)      # 'Milch und Butter' (Sprache): beides bekannt -> zwei Artikel
                pairs = [parse_text(x)[0] for x in both if x.strip()]
                if len(pairs) > 1 and all(self.find_item(n) for n, _, _ in pairs):
                    todo += [(n, qty if i == 0 and qty else q, note) for i, (n, q, _) in enumerate(pairs)]
                    continue
                m = re.match(r"^(\S.*?)\s+(für\s.+)$", name)   # 'Wiener für Bene'
                if m and not note and self.find_item(m.group(1)):
                    name, note = m.group(1), m.group(2)
            todo.append((name, qty, note))
        for name, qty, note in todo:
            st = store
            m = re.search(r"\s*@(\S+)\s*$", name)
            if m:
                st = self.match_store(m.group(1)) or st
                name = name[:m.start()].strip()
            if not name:
                continue
            known = self.find_item(name)
            eid, new = self.add_item(list_id, name, qty, user, source, store=st)
            if created is not None and not known:
                created.append({"entry_id": eid, "name": name.strip(), "qty": qty})
            if st and not new:
                self.x("UPDATE entries SET store=? WHERE id=?", (st, eid))
            if note:
                old = self.one("SELECT note FROM entries WHERE id=?", (eid,))["note"]
                if note.lower() not in (old or "").lower():
                    self.x("UPDATE entries SET note=? WHERE id=?", (f"{old}, {note}" if old else note, eid))
            res.append((eid, new))
        return res

    def add_item(self, list_id, name, qty=None, user=None, source="app", store=None, part=None):
        """part = (quelle, beschriftung), z. B. ('meal:2026-12-18', 'Lasagne') – Mengen werden dann addiert
        und koennen spaeter wieder abgezogen werden."""
        list_id = list_id or self.shop_list_id()
        it = self.get_or_create_item(name)
        fixed = it["pack_amount"] is not None
        ex = self.one("SELECT * FROM entries WHERE list_id=? AND item_id=? AND done=0", (list_id, it["id"]))
        if ex:
            parts = self.q("SELECT * FROM entry_parts WHERE entry_id=?", (ex["id"],))
            if part:
                if not parts:   # bisherigen Eintrag als eigenen Anteil festhalten
                    self.x("INSERT INTO entry_parts(entry_id,src,label,qty) VALUES(?,?,?,?)",
                           (ex["id"], "manual", None, str(ex["packs"]) if fixed and ex["packs"] else ex["qty"]))
                self.x("DELETE FROM entry_parts WHERE entry_id=? AND src=?", (ex["id"], part[0]))
                self.x("INSERT INTO entry_parts(entry_id,src,label,qty) VALUES(?,?,?,?)", (ex["id"], part[0], part[1], qty))
                self._recalc(ex["id"])
            elif parts:
                if qty:
                    self.x("DELETE FROM entry_parts WHERE entry_id=? AND src='manual'", (ex["id"],))
                    self.x("INSERT INTO entry_parts(entry_id,src,label,qty) VALUES(?,?,?,?)", (ex["id"], "manual", None, qty))
                    self._recalc(ex["id"])
            elif qty and fixed:
                self._set_packs(ex["id"], it, qtymod.packs_for(
                    qtymod.need_amount(qty, it["pack_amount"], it["pack_unit"], False), it["pack_amount"]))
            elif qty and qty != ex["qty"]:
                self.x("UPDATE entries SET qty=? WHERE id=?", (qty, ex["id"]))
            return ex["id"], False
        store = store or it["default_store"]
        eid = self.x("INSERT INTO entries(id,list_id,item_id,qty,store,added_by,added_at,source) VALUES(?,?,?,?,?,?,?,?)",
                     (self.new_id("entries"), list_id, it["id"], None if fixed else qty, store, user, time.time(), source))
        if part:
            self.x("INSERT INTO entry_parts(entry_id,src,label,qty) VALUES(?,?,?,?)", (eid, part[0], part[1], qty))
        if part:
            self._recalc(eid)
        elif fixed or not qty:
            usual = self.usual_packs(it["id"]) if not qty else 1
            if fixed:
                self._set_packs(eid, it, usual if not qty else qtymod.packs_for(
                    qtymod.need_amount(qty, it["pack_amount"], it["pack_unit"], False), it["pack_amount"]))
        self.x("DELETE FROM snoozes WHERE item_id=?", (it["id"],))
        return eid, True

    def usual_packs(self, item_id):
        """So viele Packungen kauft ihr meistens (mind. 2 der letzten 3 selbst eingetragenen Kaeufe gleich), sonst 1."""
        last = [r["packs"] for r in self.q("""SELECT packs FROM purchases WHERE item_id=? AND packs IS NOT NULL
                                              AND COALESCE(recipe,0)=0 ORDER BY ts DESC LIMIT 3""", (item_id,))]
        best = max(set(last), key=last.count) if last else 1
        return best if last.count(best) >= 2 else 1

    def _set_packs(self, entry_id, it, packs):
        self.x("UPDATE entries SET packs=?, qty=? WHERE id=?",
               (packs, qtymod.pack_display(packs, it["pack_amount"], it["pack_unit"]), entry_id))

    def _recalc(self, entry_id):
        e = self.one("SELECT e.qty_fixed, i.* FROM entries e JOIN items i ON i.id=e.item_id WHERE e.id=?", (entry_id,))
        if not e or e["qty_fixed"]:
            return                         # Menge wurde von Hand festgelegt
        parts = self.q("SELECT src, qty FROM entry_parts WHERE entry_id=? ORDER BY id", (entry_id,))
        if e["pack_amount"] is not None:   # erst alles addieren, dann auf ganze Packungen aufrunden
            total = sum(qtymod.need_amount(x, e["pack_amount"], e["pack_unit"], p["src"] != "manual") or 0
                        for p in parts for x in qtymod.split_parts(p["qty"]))
            self._set_packs(entry_id, e, qtymod.packs_for(total, e["pack_amount"]) if parts else 1)
            return
        self.x("UPDATE entries SET qty=? WHERE id=?",
               (qtymod.combine([x for p in parts for x in qtymod.split_parts(p["qty"])], whole=True), entry_id))

    def set_pack(self, item_id, amount, unit):
        """Feste Packungsgroesse setzen (amount None = keine) und offene Eintraege umrechnen."""
        pk = qtymod.pack_from(amount, unit) if amount not in (None, "") else None
        self.x("UPDATE items SET pack_amount=?, pack_unit=? WHERE id=?",
               (pk[0] if pk else None, pk[1] if pk else None, item_id))
        it = self.one("SELECT * FROM items WHERE id=?", (item_id,))
        for e in self.q("SELECT * FROM entries WHERE item_id=? AND done=0", (item_id,)):
            if not pk:
                self.x("UPDATE entries SET packs=NULL WHERE id=?", (e["id"],))
                continue
            has_parts = self.one("SELECT 1 FROM entry_parts WHERE entry_id=?", (e["id"],))
            if has_parts and not e["qty_fixed"]:
                self._recalc(e["id"])
            else:
                q = str(e["packs"]) if e["packs"] else e["qty"]
                self._set_packs(e["id"], it, qtymod.packs_for(qtymod.need_amount(q, pk[0], pk[1], False), pk[0]))
        return it

    def remove_meal_parts(self, meal_id):
        """Anteile einer Mahlzeit von der Liste nehmen (nur offene Eintraege)."""
        src = f"meal:{meal_id}"
        removed = []
        for p in self.q("""SELECT p.id, p.entry_id, i.name, e.qty_fixed FROM entry_parts p JOIN entries e ON e.id=p.entry_id
                           JOIN items i ON i.id=e.item_id WHERE p.src=? AND e.done=0""", (src,)):
            self.x("DELETE FROM entry_parts WHERE id=?", (p["id"],))
            rest = self.q("SELECT * FROM entry_parts WHERE entry_id=?", (p["entry_id"],))
            if not rest:
                if not p["qty_fixed"]:     # von Hand angepasste Eintraege bleiben stehen
                    self.x("DELETE FROM entries WHERE id=?", (p["entry_id"],))
                    removed.append(p["name"])
            elif all(r["src"] == "manual" for r in rest):
                if not p["qty_fixed"]:
                    self._recalc(p["entry_id"])
                self.x("DELETE FROM entry_parts WHERE entry_id=?", (p["entry_id"],))
            else:
                self._recalc(p["entry_id"])
        return removed

    def similar_on_list(self, lines):
        """Zutaten, die nicht exakt, aber aehnlich schon auf der Einkaufsliste stehen."""
        open_names = [r["name"] for r in self.q(
            "SELECT i.name FROM entries e JOIN items i ON i.id=e.item_id WHERE e.list_id=? AND e.done=0",
            (self.shop_list_id(),))]
        lower = {n.lower() for n in open_names}
        out = []
        for line in lines:
            name, _ = self.ingredient(line)
            if not name or name.lower() in lower:
                continue
            a = name.lower()
            best, score = None, 0
            for n in open_names:
                b = n.lower()
                r = difflib.SequenceMatcher(None, a, b).ratio()
                if len(a) >= 4 and len(b) >= 4 and (a in b or b in a):
                    r = max(r, 0.9)
                if r > score:
                    best, score = n, r
            if best and score >= 0.8:
                out.append({"line": line, "name": name, "existing": best})
        return out

    def update_entry(self, entry_id, data):
        e = self.one("SELECT * FROM entries WHERE id=?", (entry_id,))
        if not e:
            return
        if data.get("packs") is not None:
            it = self.one("SELECT * FROM items WHERE id=?", (e["item_id"],))
            if it["pack_amount"] is not None:
                n = max(1, int(data["packs"]))
                if n != e["packs"]:
                    self._set_packs(entry_id, it, n)
                    self.x("UPDATE entries SET qty_fixed=1 WHERE id=?", (entry_id,))
                data = {k: v for k, v in data.items() if k not in ("qty", "packs")}
        if "qty" in data and (data["qty"] or None) != e["qty"]:
            self.x("UPDATE entries SET qty_fixed=1 WHERE id=?", (entry_id,))   # Menge bleibt, Zuordnung auch
        for k in ("qty", "note", "store"):
            if k in data:
                v = data[k] or None
                self.x(f"UPDATE entries SET {k}=? WHERE id=?", (v, entry_id))
        if "store" in data and data.get("remember_store"):
            self.x("UPDATE items SET default_store=? WHERE id=?", (data["store"] or None, e["item_id"]))
        if "list_id" in data:
            if not e["done"] and self._open_twin(e, int(data["list_id"])):
                self.delete_entry(entry_id)
            else:
                self.x("UPDATE entries SET list_id=? WHERE id=?", (int(data["list_id"]), entry_id))

    def miss(self, entry_id, from_store, to_store):
        """Im Markt nicht bekommen -> Eintrag zum anderen Markt. True, wenn das schon oefter so war (dann nachfragen)."""
        e = self.one("SELECT e.item_id, e.store, i.default_store FROM entries e JOIN items i ON i.id=e.item_id WHERE e.id=?", (entry_id,))
        if not e:
            return False
        self.x("UPDATE entries SET store=? WHERE id=?", (to_store, entry_id))
        self.x("DELETE FROM misses WHERE entry_id=? AND from_store=?", (entry_id, from_store))
        self.x("INSERT INTO misses VALUES(?,?,?,?,?)", (e["item_id"], from_store, to_store, entry_id, time.time()))
        if e["default_store"] == to_store:
            return False
        n = self.one("""SELECT COUNT(DISTINCT date(ts,'unixepoch','localtime')) n FROM misses
                        WHERE item_id=? AND from_store=? AND to_store=?""", (e["item_id"], from_store, to_store))["n"]
        return n >= 2

    def miss_undo(self, entry_id, store):
        self.x("UPDATE entries SET store=? WHERE id=?", (store, entry_id))
        self.x("DELETE FROM misses WHERE entry_id=? AND ts=(SELECT MAX(ts) FROM misses WHERE entry_id=?)", (entry_id, entry_id))

    def miss_answer(self, item_id, from_store, to_store, always):
        """'Kuenftig immer dort?' – bei Nein wird erst nach zwei weiteren Malen wieder gefragt."""
        if always:
            self.x("UPDATE items SET default_store=? WHERE id=?", (to_store, item_id))
        self.x("DELETE FROM misses WHERE item_id=? AND from_store=? AND to_store=?", (item_id, from_store, to_store))

    def move_targets(self):
        """{'Aldi': ['Rewe', ...]} – wohin Fehlendes meistens geht (fuer die Reihenfolge der Knoepfe)"""
        out = {}
        for r in self.q("SELECT from_store, to_store, COUNT(*) n FROM misses GROUP BY 1,2 ORDER BY n DESC"):
            out.setdefault(r["from_store"], []).append(r["to_store"])
        return out

    def delete_entry(self, entry_id):
        """Entfernt ohne Kauf. Gibt den alten Stand zurueck, damit 'Rueckgaengig' alles wiederherstellt."""
        snap = {"entry": self.one("SELECT * FROM entries WHERE id=?", (entry_id,)),
                "parts": self.q("SELECT * FROM entry_parts WHERE entry_id=?", (entry_id,))}
        self.x("DELETE FROM entry_parts WHERE entry_id=?", (entry_id,))
        self.x("DELETE FROM entries WHERE id=?", (entry_id,))
        return snap if snap["entry"] else None

    def restore_entry(self, snap):
        e = snap.get("entry") or {}
        if not e.get("id") or self.one("SELECT 1 FROM entries WHERE id=?", (e["id"],)):
            return
        if not self.one("SELECT 1 FROM items WHERE id=?", (e.get("item_id"),)) or (not e.get("done") and self._open_twin(e)):
            return
        cols = [c for c in e if c in {r[1] for r in self.db.execute("PRAGMA table_info(entries)").fetchall()}]
        self.x(f"INSERT INTO entries({','.join(cols)}) VALUES({','.join('?' * len(cols))})", [e[c] for c in cols])
        for p in snap.get("parts") or []:
            self.x("INSERT INTO entry_parts(entry_id,src,label,qty) VALUES(?,?,?,?)",
                   (e["id"], p["src"], p["label"], p["qty"]))

    def check(self, entry_id, user, user_store, in_zone, here=None, ts=None):
        """Abhaken. user_store: Markt, in dem der Nutzer gerade einkauft (oder None)."""
        e = self.one("SELECT e.*, l.kind FROM entries e JOIN lists l ON l.id=e.list_id WHERE e.id=?", (entry_id,))
        if not e or e["done"]:
            return
        now = min(ts, time.time()) if ts else time.time()
        if e["source"] == "readd" and now - e["added_at"] < 30:      # im Verlauf vertippt und gleich zurueck
            self.delete_entry(entry_id)
            return "dropped"
        pid = None
        if e["kind"] == "shop":
            here = here or []
            # ohne gewaehlten Reiter: Markt des Artikels, sonst der Markt, in dem die Person gerade steht
            store = user_store or e["store"] or (here[0] if here and self.stores[0] not in here else self.stores[0])
            in_zone = bool(in_zone and (not here or store in here))  # Laufweg nur im richtigen Markt lernen
            sess = self.one("SELECT * FROM sessions WHERE store=? AND user IS ? AND last>? ORDER BY last DESC LIMIT 1",
                            (store, user, now - SESSION_GAP))
            if sess:
                sid = sess["id"]
                self.x("UPDATE sessions SET last=?, learn=MAX(learn,?) WHERE id=?", (now, 1 if in_zone else 0, sid))
            else:
                sid = self.x("INSERT INTO sessions(store,user,started,last,learn) VALUES(?,?,?,?,?)",
                             (store, user, now, now, 1 if in_zone else 0))
            pos = self.one("SELECT COALESCE(MAX(position)+1,0) c FROM purchases WHERE session_id=?", (sid,))["c"]
            pid = self.x("INSERT INTO purchases(item_id,store,ts,session_id,position,user,packs,recipe) VALUES(?,?,?,?,?,?,?,?)",
                         (e["item_id"], store, now, sid, pos, user, e["packs"],
                          1 if self.one(f"SELECT 1 FROM entries e WHERE e.id=? AND {ONLY_RECIPE}", (entry_id,)) else 0))
        self.x("UPDATE entries SET done=1, done_by=?, done_at=?, purchase_id=? WHERE id=?", (user, now, pid, entry_id))

    def _open_twin(self, e, list_id=None):
        return self.one("SELECT id FROM entries WHERE list_id=? AND item_id=? AND done=0 AND id<>?",
                        (list_id or e["list_id"], e["item_id"], e["id"]))

    def uncheck(self, entry_id):
        e = self.one("SELECT * FROM entries WHERE id=?", (entry_id,))
        if not e or not e["done"]:
            return
        if e["purchase_id"]:
            self.x("DELETE FROM purchases WHERE id=?", (e["purchase_id"],))
        if self._open_twin(e):                 # steht inzwischen wieder offen drauf: nicht doppelt
            self.delete_entry(entry_id)
            return
        self.x("UPDATE entries SET done=0, done_by=NULL, done_at=NULL, purchase_id=NULL WHERE id=?", (entry_id,))

    def clear_done(self, list_id=None, older_than=None, keep=50):
        if list_id is not None and older_than is None:
            self.x("DELETE FROM entries WHERE done=1 AND list_id=?", (list_id,))
        else:   # Verlauf: je Liste die letzten 'keep' erledigten behalten
            for l in self.q("SELECT id FROM lists"):
                self.x("""DELETE FROM entries WHERE done=1 AND list_id=? AND id NOT IN
                          (SELECT id FROM entries WHERE done=1 AND list_id=? ORDER BY done_at DESC LIMIT ?)""",
                       (l["id"], l["id"], keep))
        self.x("DELETE FROM entry_parts WHERE entry_id NOT IN (SELECT id FROM entries)")

    def readd(self, entry_id, user=None):
        """Erledigten Artikel erneut auf die Liste setzen (Verlauf bleibt erhalten)."""
        e = self.one("SELECT e.*, i.name FROM entries e JOIN items i ON i.id=e.item_id WHERE e.id=?", (entry_id,))
        if not e:
            return None
        if e["done"] and e["done_at"] and time.time() - e["done_at"] < FAST_UNDO:
            self.uncheck(entry_id)            # Fehlklick: Kauf zaehlt nicht fuer die Statistik
            return entry_id
        ex = self.one("SELECT id FROM entries WHERE list_id=? AND item_id=? AND done=0", (e["list_id"], e["item_id"]))
        if ex:
            return ex["id"]
        fixed = self.one("SELECT pack_amount FROM items WHERE id=?", (e["item_id"],))["pack_amount"] is not None
        eid, _ = self.add_item(e["list_id"], e["name"], str(e["packs"]) if fixed and e["packs"] else e["qty"],
                               user, "readd", e["store"])
        return eid

    # ------------------------------------------------------------ lists
    def create_list(self, name, kind="project", icon=None, store=None):
        return self.x("INSERT INTO lists(name,kind,icon,store,created,sort) VALUES(?,?,?,?,?,?)",
                      (name, kind, icon or "mdi:hammer-wrench", store, time.time(), 10))

    def update_list(self, list_id, data):
        for k in ("name", "icon", "store", "archived"):
            if k in data:
                self.x(f"UPDATE lists SET {k}=? WHERE id=?", (data[k], list_id))

    def delete_list(self, list_id):
        if list_id == self.shop_list_id():
            return
        self.x("DELETE FROM entry_parts WHERE entry_id IN (SELECT id FROM entries WHERE list_id=?)", (list_id,))
        self.x("DELETE FROM entries WHERE list_id=?", (list_id,))
        self.x("DELETE FROM tags WHERE list_id=?", (list_id,))
        self.x("DELETE FROM lists WHERE id=?", (list_id,))

    # ------------------------------------------------------------ learning: rhythm
    def rhythm(self, item_id, manual=None):
        """-> (interval_days | None, last_ts | None, n_purchases)"""
        rows = self.q("SELECT ts, COALESCE(recipe,0) recipe FROM purchases WHERE item_id=? ORDER BY ts", (item_id,))
        days, last_day = [], None
        for r in rows:                         # pro Tag nur ein Kauf
            d = datetime.fromtimestamp(r["ts"]).date()
            if d != last_day:
                days.append(r["ts"])
                last_day = d
        last = days[-1] if days else None
        if len(days) >= MIN_PURCHASES:
            gaps = [(b - a) / DAY for a, b in zip(days, days[1:])][-6:]
            return max(1.0, statistics.median(gaps)), last, len(days)
        if manual:
            return float(manual), last, len(days)
        if len(days) == 2 and not all(r["recipe"] for r in rows):     # zwei Kaeufe: Abstand mit dem ueblichen mitteln
            cat = self.one("SELECT category FROM items WHERE id=?", (item_id,))["category"]
            return (max(1.0, (days[1] - days[0]) / DAY) + TYPICAL_DAYS.get(cat, 21)) / 2, last, 2
        return None, last, len(days)

    def suggestions(self, horizon_days=0.0, limit=12):
        now = time.time()
        open_ids = {r["item_id"] for r in self.q(
            "SELECT e.item_id FROM entries e JOIN lists l ON l.id=e.list_id WHERE e.done=0 AND l.kind='shop'")}
        snoozed = {r["item_id"] for r in self.q("SELECT item_id FROM snoozes WHERE until>?", (now,))}
        recipe_only = {r["item_id"] for r in self.q("SELECT item_id FROM purchases GROUP BY 1 HAVING MIN(COALESCE(recipe,0))=1")}
        out = []
        for it in self.q("SELECT * FROM items"):
            if it["id"] in open_ids or it["id"] in snoozed:
                continue
            interval, last, n = self.rhythm(it["id"], it["interval_days"])
            if not interval or not last or it["id"] in recipe_only:
                continue
            since = (now - last) / DAY
            ratio_now = since / interval
            ratio_h = (since + horizon_days) / interval
            if ratio_now >= SUGGEST_NOW or (horizon_days and ratio_h >= 1.0):
                out.append({
                    "item_id": it["id"], "name": it["name"], "category": it["category"],
                    "since_days": round(since), "interval_days": round(interval, 1),
                    "ratio": round(ratio_now, 2), "due_now": ratio_now >= SUGGEST_NOW,
                    "learned": n >= MIN_PURCHASES, "n": n, "store": it["default_store"],
                })
        out.sort(key=lambda s: -s["ratio"])
        return out[:limit]

    def snooze(self, item_id):
        it = self.one("SELECT * FROM items WHERE id=?", (item_id,))
        if not it:
            return
        interval, _, _ = self.rhythm(item_id, it["interval_days"])
        days = max(2.0, 0.35 * (interval or 7))
        self.x("INSERT OR REPLACE INTO snoozes(item_id,until) VALUES(?,?)", (item_id, time.time() + days * DAY))

    def frequent(self, limit=12):
        """Stammartikel: von selbst aus Haeufigkeit und Rhythmus. Gerade Gekauftes fehlt, bald Faelliges steht vorn,
        lange nicht mehr Gekauftes verschwindet. Nur fuers Rezept Gekauftes zaehlt wenig."""
        now = time.time()
        snoozed = {r["item_id"] for r in self.q("SELECT item_id FROM snoozes WHERE until>?", (now,))}
        days = {}
        for r in self.q("""SELECT item_id, date(ts,'unixepoch','localtime') d, MAX(ts) ts, MIN(COALESCE(recipe,0)) recipe
                           FROM purchases WHERE ts>? GROUP BY 1, 2 ORDER BY 3""", (now - 365 * DAY,)):
            days.setdefault(r["item_id"], []).append(r)
        out = []
        for it in self.q("SELECT * FROM items"):
            buys = days.get(it["id"])
            if not buys or it["id"] in snoozed:
                continue
            typical = TYPICAL_DAYS.get(it["category"], 21)
            gaps = [max(1.0, (y["ts"] - x["ts"]) / DAY) for x, y in zip(buys, buys[1:])][-6:]
            if len(buys) >= MIN_PURCHASES:
                interval = statistics.median(gaps)
            elif it["interval_days"]:
                interval = float(it["interval_days"])
            else:                              # noch wenig bekannt: uebliche Haltbarkeit der Kategorie als Startwert
                interval = (gaps[0] + typical) / 2 if gaps else typical
            since = (now - buys[-1]["ts"]) / DAY
            ready = (since + 2) / interval     # 2 Tage Vorlauf bis zum Einkauf
            if ready < 0.6:
                continue
            often = math.log1p(sum((0.3 if x["recipe"] else 1.0) * 0.5 ** ((now - x["ts"]) / DAY / 90) for x in buys))
            score = often * min(1.0, ready) * min(1.0, 3 * interval / max(since, 0.1))
            if score >= 0.3:
                out.append({"item_id": it["id"], "name": it["name"], "category": it["category"],
                            "n": len(buys), "score": round(score, 2)})
        out.sort(key=lambda x: (-x["score"], x["name"].lower()))
        return out[:limit]

    # ------------------------------------------------------------ learning: walking order
    def _real_trip(self, session_id):
        """Einkauf auch ohne GPS erkennen: viele Artikel, ueber Minuten verteilt abgehakt. Wer zu Hause nachtraegt,
        tippt alles in Sekunden durch – daraus laesst sich kein Laufweg lernen."""
        ts = [r["ts"] for r in self.q("SELECT ts FROM purchases WHERE session_id=? ORDER BY ts", (session_id,))]
        gaps = [b - a for a, b in zip(ts, ts[1:])]
        return len(ts) >= 8 and ts[-1] - ts[0] >= 360 and sum(g >= 8 for g in gaps) >= 0.6 * len(gaps)

    def order_model(self, store):
        """Lernt aus den letzten Einkaeufen die Reihenfolge im Markt.
        Liefert (item_score, cat_score) mit Werten 0..1 (0 = zuerst)."""
        sessions = [s for s in self.q("""SELECT s.id, s.learn FROM sessions s WHERE s.store=?
                             AND (SELECT COUNT(*) FROM purchases p WHERE p.session_id=s.id)>=3
                             ORDER BY s.last DESC LIMIT 40""", (store,)) if s["learn"] or self._real_trip(s["id"])][:15]
        item_acc, cat_acc = {}, {}
        for age, s in enumerate(sessions):
            w = 0.85 ** age
            rows = self.q("""SELECT p.item_id, p.position, i.category FROM purchases p
                             JOIN items i ON i.id=p.item_id WHERE p.session_id=? ORDER BY p.position""", (s["id"],))
            n = len(rows)
            for idx, r in enumerate(rows):
                pos = idx / (n - 1)
                a = item_acc.setdefault(r["item_id"], [0.0, 0.0])
                a[0] += w * pos
                a[1] += w
                c = cat_acc.setdefault(r["category"], [0.0, 0.0])
                c[0] += w * pos
                c[1] += w
        item_score = {k: v[0] / v[1] for k, v in item_acc.items()}
        cat_score = {k: v[0] / v[1] for k, v in cat_acc.items()}
        return item_score, cat_score, len(sessions)

    def sort_key_factory(self, store):
        item_score, cat_score, n = self.order_model(store)
        # Nicht gelernte Kategorien zwischen die gelernten Nachbarn (Standardreihenfolge) einordnen
        default = {}
        for i, c in enumerate(CAT_IDS):
            if c in cat_score:
                continue
            prev = [cat_score[x] for x in CAT_IDS[:i] if x in cat_score]
            nxt = [cat_score[x] for x in CAT_IDS[i + 1:] if x in cat_score]
            if prev and nxt:
                default[c] = (prev[-1] + nxt[0]) / 2
            elif prev:
                default[c] = prev[-1] + 0.01 * (i + 1)
            elif nxt:
                default[c] = nxt[0] - 0.01 * (len(CAT_IDS) - i)
            else:
                default[c] = i / (len(CAT_IDS) - 1)

        def key(e):
            if e["item_id"] in item_score:
                s = item_score[e["item_id"]]
            elif e["category"] in cat_score:
                s = cat_score[e["category"]] + 0.001
            else:
                s = default.get(e["category"], 1.0) + 0.002
            return (s, e["name"].lower())
        return key, n

    # ------------------------------------------------------------ dishes / meal plan
    def week_days(self, offset=0):
        """Mo-So der aktuellen Woche (offset in Wochen)."""
        today = datetime.now().date()
        monday = today - timedelta(days=today.weekday())
        monday += timedelta(days=7 * offset)
        return [(monday + timedelta(days=i)).isoformat() for i in range(7)]

    @staticmethod
    def extra_key(days):
        return days[0] + "#extra"

    def _on_list_meals(self):
        return {r["src"] for r in self.q("""SELECT DISTINCT p.src FROM entry_parts p JOIN entries e ON e.id=p.entry_id
                                            WHERE e.done=0 AND p.src LIKE 'meal:%'""")}

    def week(self, days):
        keys = days + [self.extra_key(days)]
        on = self._on_list_meals()
        bought = {r["src"] for r in self.q("""SELECT DISTINCT p.src FROM entry_parts p JOIN entries e ON e.id=p.entry_id
                                              WHERE e.done=1 AND p.src LIKE 'meal:%'""")}
        rows = self.q(f"""SELECT m.*, d.name dish, d.short, d.ingredients, d.url, d.image, d.servings
                          FROM meals m LEFT JOIN dishes d ON d.id=m.dish_id
                          WHERE m.day IN ({','.join('?' * len(keys))}) ORDER BY m.pos, m.id""", keys)
        out = []
        for k in keys:
            meals = []
            for r in rows:
                if r["day"] != k:
                    continue
                meals.append({"id": r["id"], "title": r["title"], "short": r["short"] or short_name(r["title"]),
                              "dish": r["dish"] or r["title"],
                              "ingredients": json.loads(r["ingredients"]) if r["ingredients"] else [],
                              "lines": json.loads(r["lines"]) if r["lines"] else None,
                              "url": r["url"], "image": r["image"], "servings": r["servings"], "portions": r["portions"],
                              "on_list": f"meal:{r['id']}" in on,
                              "bought": f"meal:{r['id']}" in bought and f"meal:{r['id']}" not in on})
            out.append({"day": k, "extra": k.endswith("#extra"), "meals": meals})
        return out

    def _factor(self, meal_id, dish):
        """Geplante Portionen im Verhaeltnis zum Rezept (Rezept fuer 8, geplant fuer 4 -> 0,5)"""
        m = self.one("SELECT portions FROM meals WHERE id=?", (meal_id,))
        return m["portions"] / dish["servings"] if m and m["portions"] and dish["servings"] else 1

    def _upsert_dish(self, title, ingredients, url=None, image=None, servings=None):
        dish = self.one("SELECT * FROM dishes WHERE name=? COLLATE NOCASE", (title,))
        if ingredients is None and dish:
            ingredients = json.loads(dish["ingredients"] or "[]")
        ingredients = [i.strip() for i in (ingredients or []) if i and i.strip()]
        ing_json = json.dumps(ingredients, ensure_ascii=False)
        self.ensure_items(ingredients) if dish else None
        if dish:
            self.x("""UPDATE dishes SET ingredients=?, used=used+1, last_used=?, url=COALESCE(?,url),
                      image=COALESCE(?,image), servings=COALESCE(?,servings) WHERE id=?""",
                   (ing_json, time.time(), url, image, servings, dish["id"]))
            return self.one("SELECT * FROM dishes WHERE id=?", (dish["id"],)), ingredients
        self.ensure_items(ingredients)
        did = self.x("INSERT INTO dishes(id,name,short,ingredients,used,last_used,url,image,servings) VALUES(?,?,?,?,1,?,?,?,?)",
                     (self.new_id("dishes"), title, short_name(title), ing_json, time.time(), url, image, servings))
        return self.one("SELECT * FROM dishes WHERE id=?", (did,)), ingredients

    def _remember_skip(self, dish_id, ingredients, lines):
        """Abgewaehlte Zutaten (haben wir da) je Rezept merken – Vorauswahl beim naechsten Mal."""
        self.x("UPDATE dishes SET skip=? WHERE id=?",
               (json.dumps([i for i in ingredients if i not in lines], ensure_ascii=False), dish_id))

    def _add_meal_lines(self, meal_id, dish, lines, user, merge=None, result=None):
        result = result if result is not None else {"added": [], "summed": [], "removed": []}
        lid = self.shop_list_id()
        merge = merge or {}
        label = dish["short"] or short_name(dish["name"])
        grouped = {}                       # gleicher Artikel mehrfach im Rezept -> ein Anteil
        factor = self._factor(meal_id, dish)
        for line in lines:
            name, qty = self.ingredient(line)
            qty = qtymod.scale(qty, factor)
            if not name:
                continue
            if merge.get(line):                # zusammengelegt: fuer naechstes Mal merken
                target = self.find_item(merge[line])
                if target:
                    self.add_alias(name, target["id"])
                name = merge[line]
            g = grouped.setdefault(name.lower(), {"name": name, "qty": []})
            if qty:
                g["qty"].append(qty)
        for g in grouped.values():
            _, new = self.add_item(lid, g["name"], " + ".join(g["qty"]) or None, user, source="essen",
                                   part=(f"meal:{meal_id}", label))
            (result["added"] if new else result["summed"]).append(g["name"])
        self.x("UPDATE meals SET lines=? WHERE id=?", (json.dumps(list(lines), ensure_ascii=False), meal_id))
        return result

    def save_meal(self, meal_id, day, title, ingredients=None, add_to_list=True, user=None,
                  add_lines=None, url=None, image=None, servings=None, merge=None, portions=None):
        """Neue Mahlzeit (meal_id None) an 'day' anlegen oder bestehende aendern.
        Gibt {'id', 'added', 'summed', 'removed'} zurueck."""
        title = (title or "").strip()
        old = self.one("SELECT * FROM meals WHERE id=?", (meal_id,)) if meal_id else None
        result = {"id": meal_id, "added": [], "summed": [], "removed": []}
        if not title:
            if old:
                result["removed"] = self.delete_meal(old["id"])
            return result
        dish, ingredients = self._upsert_dish(title, ingredients, url, image, servings)
        if old:
            if add_to_list or (old["title"] or "").lower() != dish["name"].lower():
                result["removed"] = self.remove_meal_parts(old["id"])
            self.x("UPDATE meals SET dish_id=?, title=? WHERE id=?", (dish["id"], dish["name"], old["id"]))
            mid = old["id"]
        else:
            pos = self.one("SELECT COALESCE(MAX(pos),-1)+1 n FROM meals WHERE day=?", (day,))["n"]
            mid = self.x("INSERT INTO meals(id,day,pos,dish_id,title) VALUES(?,?,?,?,?)", (self.new_id("meals"), day, pos, dish["id"], dish["name"]))
        result["id"] = mid
        if portions and dish["servings"]:
            portions = max(1, min(99, int(portions)))
            self.x("UPDATE meals SET portions=? WHERE id=?", (portions, mid))
            self.x("UPDATE dishes SET portions=? WHERE id=?", (portions, dish["id"]))      # Vorauswahl beim naechsten Mal
        if add_to_list:
            self._add_meal_lines(mid, dish, add_lines if add_lines is not None else ingredients, user, merge, result)
            if add_lines is not None:
                self._remember_skip(dish["id"], ingredients, add_lines)
            again = set(result["removed"]) & set(result["added"])
            result["removed"] = [r for r in result["removed"] if r not in again]
            result["added"] = [r for r in result["added"] if r not in again]
            result["summed"] += sorted(again)
        return result

    def delete_meal(self, meal_id):
        removed = self.remove_meal_parts(meal_id)
        self.x("DELETE FROM meals WHERE id=?", (meal_id,))
        return removed

    def move_meal(self, meal_id, to_day):
        """Mahlzeit an einen anderen Tag (oder zu den Extras) haengen. Die Einkaufsliste bleibt, wie sie ist."""
        pos = self.one("SELECT COALESCE(MAX(pos),-1)+1 n FROM meals WHERE day=?", (to_day,))["n"]
        self.x("UPDATE meals SET day=?, pos=? WHERE id=?", (to_day, pos, meal_id))

    def import_dish(self, title, ingredients, url=None, servings=None, steps=None):
        """Rezept aus einer Sicherung uebernehmen. Artikel entstehen erst beim Einplanen, sonst waere der
        Artikelstamm danach voll mit selten gebrauchten Zutaten. None, wenn es den Namen schon gibt."""
        title = re.sub(r"\s+", " ", title or "").strip()[:200]
        if not title or self.one("SELECT 1 FROM dishes WHERE name=? COLLATE NOCASE", (title,)):
            return None
        lines = [fix_fraction(str(i).strip())[:300] for i in ingredients or [] if str(i).strip()][:200]
        return self.x("INSERT INTO dishes(id,name,short,ingredients,used,url,servings,steps) VALUES(?,?,?,?,0,?,?,?)",
                      (self.new_id("dishes"), title, short_name(title), json.dumps(lines, ensure_ascii=False),
                       url if re.match(r"https?://", url or "") else None, servings, (steps or "").strip()[:20000] or None))

    def dish_detail(self, name):
        d = self.one("SELECT * FROM dishes WHERE name=? COLLATE NOCASE", (name,))
        if not d:
            return None
        lines = json.loads(d["ingredients"] or "[]")
        return {"id": d["id"], "name": d["name"], "short": d["short"] or short_name(d["name"]), "url": d["url"],
                "image": d["image"], "servings": d["servings"], "steps": d["steps"],
                "rows": [{"qty": q, "text": t} for q, t in (split_line(l) for l in lines)]}

    def update_dish(self, dish_id, name, short, ingredients, url=None, user=None, servings=None, steps=None):
        d = self.one("SELECT * FROM dishes WHERE id=?", (dish_id,))
        if not d:
            raise ValueError("Rezept nicht gefunden")
        name = (name or "").strip() or d["name"]
        if self.one("SELECT 1 FROM dishes WHERE name=? COLLATE NOCASE AND id<>?", (name, dish_id)):
            raise ValueError(f"Ein Rezept „{name}“ gibt es schon")
        old_all = json.loads(d["ingredients"] or "[]")
        new_all = [i.strip() for i in ingredients if i and i.strip()]
        self.ensure_items(new_all)
        self.x("UPDATE dishes SET name=?, short=?, ingredients=?, url=? WHERE id=?",
               (name, (short or "").strip() or short_name(name), json.dumps(new_all, ensure_ascii=False),
                (url or "").strip() or None, dish_id))
        if steps is not None:
            self.x("UPDATE dishes SET steps=? WHERE id=?", (steps.strip() or None, dish_id))
        if servings:
            self.x("UPDATE dishes SET servings=? WHERE id=?", (max(1, min(99, int(servings))), dish_id))
        self.x("UPDATE meals SET title=? WHERE dish_id=?", (name, dish_id))
        dish = self.one("SELECT * FROM dishes WHERE id=?", (dish_id,))
        # Einkaufsliste nachziehen fuer Mahlzeiten, deren Zutaten schon draufstehen
        on = self._on_list_meals()
        synced = 0
        for m in self.q("SELECT * FROM meals WHERE dish_id=?", (dish_id,)):
            if f"meal:{m['id']}" not in on:
                continue
            old_sel = set(json.loads(m["lines"])) if m["lines"] else set(old_all)
            sel = [l for l in new_all if l in old_sel or (l not in old_all and not is_staple(l))]
            self.remove_meal_parts(m["id"])
            self._add_meal_lines(m["id"], dish, sel, user)
            synced += 1
        return {"synced": synced}

    def delete_dish(self, name):
        self.x("UPDATE meals SET dish_id=NULL WHERE dish_id=(SELECT id FROM dishes WHERE name=? COLLATE NOCASE)", (name,))
        self.x("DELETE FROM dishes WHERE name=? COLLATE NOCASE", (name,))

    def dishes(self):
        return [{"name": d["name"], "short": d["short"] or short_name(d["name"]),
                 "ingredients": json.loads(d["ingredients"] or "[]"), "used": d["used"],
                 "last_used": d["last_used"], "url": d["url"], "image": d["image"], "servings": d["servings"], "portions": d["portions"],
                 "skip": json.loads(d["skip"]) if d["skip"] else None}
                for d in self.q("SELECT * FROM dishes ORDER BY used DESC, last_used DESC LIMIT 3000")]

    # ------------------------------------------------------------ tags
    def tags(self):
        return self.q("""SELECT t.tag_id, t.item_id, t.list_id, i.name item, l.name list
                         FROM tags t LEFT JOIN items i ON i.id=t.item_id LEFT JOIN lists l ON l.id=t.list_id
                         ORDER BY i.name""")

    def assign_tag(self, tag_id, item_name, list_id=None):
        it = self.get_or_create_item(item_name)
        self.x("INSERT OR REPLACE INTO tags(tag_id,item_id,list_id,created) VALUES(?,?,?,?)",
               (tag_id, it["id"], list_id, time.time()))
        return it

    def tag(self, tag_id):
        return self.one("SELECT t.*, i.name FROM tags t JOIN items i ON i.id=t.item_id WHERE t.tag_id=?", (tag_id,))

    def delete_tag(self, tag_id):
        self.x("DELETE FROM tags WHERE tag_id=?", (tag_id,))

    # ------------------------------------------------------------ barcodes
    def barcode(self, code):
        return self.one("SELECT b.*, i.name FROM barcodes b JOIN items i ON i.id=b.item_id WHERE b.code=?", (code,))

    def barcodes(self):
        return self.q("""SELECT b.code, b.product, b.brand, b.qty, b.scans, i.name item, i.id item_id
                         FROM barcodes b JOIN items i ON i.id=b.item_id ORDER BY i.name COLLATE NOCASE, b.product""")

    def assign_barcode(self, code, item_name, product=None, brand=None, qty=None, image=None):
        it = self.get_or_create_item(item_name)
        self.x("""INSERT INTO barcodes(code,item_id,product,brand,qty,image,created) VALUES(?,?,?,?,?,?,?)
                  ON CONFLICT(code) DO UPDATE SET item_id=excluded.item_id,
                    product=COALESCE(excluded.product, product), brand=COALESCE(excluded.brand, brand),
                    qty=excluded.qty, image=COALESCE(excluded.image, image)""",
               (code, it["id"], product, brand, qty or None, image, time.time()))
        return it

    @staticmethod
    def pack_form(it):
        """Packung fuer das Formular: {'pack_amount_ui': 200, 'pack_unit_ui': 'g'} (kg/l bei grossen Mengen)"""
        a, u = it["pack_amount"], it["pack_unit"]
        if a is None:
            return {"pack_amount_ui": None, "pack_unit_ui": None}
        if u in ("g", "ml") and a >= 1000 and a % 100 == 0:
            return {"pack_amount_ui": a / 1000, "pack_unit_ui": "kg" if u == "g" else "l"}
        return {"pack_amount_ui": a, "pack_unit_ui": u or "Stück"}

    def products_for(self, item_ids):
        if not item_ids:
            return {}
        ph = ",".join("?" * len(item_ids))
        out = {}
        for r in self.q(f"""SELECT item_id, code, product, brand, qty, NULLIF(image,'') image FROM barcodes
                           WHERE item_id IN ({ph}) AND product IS NOT NULL ORDER BY scans DESC, created DESC""",
                        list(item_ids)):
            out.setdefault(r.pop("item_id"), []).append(r)
        return out

    def count_scan(self, code):
        self.x("UPDATE barcodes SET scans=scans+1 WHERE code=?", (code,))

    def delete_barcode(self, code):
        self.x("DELETE FROM barcodes WHERE code=?", (code,))

    def barcode_candidates(self, texts, limit=5):
        """Vorhandene Artikel, die im Produktnamen stecken ('Frische Vollmilch' -> 'Milch')."""
        hay = " ".join(t for t in texts if t).lower()
        if not hay:
            return []
        words = re.findall(r"[a-zäöüß]+", hay)
        found = []
        for it in self.q("SELECT name FROM items"):
            n = it["name"].lower().strip()
            if len(n) < 3:
                continue
            if " " in n:
                hit = n in hay
            else:
                hit = any(w == n or (w.endswith(n) and len(n) >= 4) or (w.startswith(n) and len(n) >= 5) for w in words)
            if hit:
                found.append(it["name"])
        found.sort(key=lambda x: -len(x))
        return found[:limit]

    # ------------------------------------------------------------ views
    def entries(self, list_id):
        rows = self.q("""SELECT e.id, e.item_id, e.qty, e.note, e.store, e.done, e.done_by, e.done_at,
                                e.added_by, e.source, e.qty_fixed, i.name, i.category, i.default_store,
                                e.packs, i.pack_amount, i.pack_unit,
                                (SELECT MAX(ts) FROM purchases pu WHERE pu.item_id=e.item_id
                                  AND (e.purchase_id IS NULL OR pu.id<>e.purchase_id)) AS last_ts,
                                (SELECT pu.store || char(31) || COALESCE(pu.user,'') FROM purchases pu WHERE pu.item_id=e.item_id
                                  AND (e.purchase_id IS NULL OR pu.id<>e.purchase_id) ORDER BY ts DESC LIMIT 1) AS last_info,
                                (SELECT COUNT(*) FROM purchases pu WHERE pu.item_id=e.item_id) AS buys,
                                e.added_at,
                                (SELECT GROUP_CONCAT(COALESCE(d.short, m.title, p.label) || char(30) || COALESCE(d.name, ''), char(31)) FROM entry_parts p
                                 LEFT JOIN meals m ON p.src = 'meal:' || m.id LEFT JOIN dishes d ON d.id = m.dish_id
                                 WHERE p.entry_id=e.id AND p.src LIKE 'meal:%') AS meals
                         FROM entries e JOIN items i ON i.id=e.item_id WHERE e.list_id=?""", (list_id,))
        for r in rows:
            li = (r.pop("last_info") or "").split("\x1f")
            r["last_store"], r["last_by"] = (li[0] or None, li[1] or None) if len(li) == 2 else (None, None)
            seen, dishes = [], []
            for x in (r["meals"] or "").split("\x1f"):
                label, _, dish = x.partition("\x1e")
                if label and label not in seen:
                    seen.append(label)
                    dishes.append(dish or None)
            r["meals"], r["meal_dishes"] = seen, dishes
        prods = self.products_for({r["item_id"] for r in rows if not r["done"]})
        for r in rows:
            r["products"] = prods.get(r["item_id"], [])
            r["pack"] = qtymod.pack_label(r["pack_amount"], r["pack_unit"]) if r["pack_amount"] is not None else None
            if r["pack"] is not None and not r["packs"]:
                r["packs"] = 1
        return rows

    def open_summary(self):
        lid = self.shop_list_id()
        rows = [e for e in self.entries(lid) if not e["done"]]
        per = {s: [] for s in self.stores}
        for e in rows:
            st = e["store"] if e["store"] in per else self.stores[0]
            per[st].append(e["name"])
        return len(rows), per

    def catalog(self):
        al = {}
        for a in self.q("SELECT name, item_id FROM aliases"):
            al.setdefault(a["item_id"], []).append(a["name"])
        return [{"aliases": al.get(i["id"], []), "id": i["id"], "name": i["name"], "category": i["category"], "default_store": i["default_store"],
                 "interval_days": i["interval_days"], "pinned": i["pinned"],
                 "pack": qtymod.pack_label(i["pack_amount"], i["pack_unit"]) if i["pack_amount"] is not None else None}
                for i in self.q("SELECT * FROM items ORDER BY name COLLATE NOCASE")]

    def item_detail(self, item_id):
        it = self.one("SELECT * FROM items WHERE id=?", (item_id,))
        if not it:
            return None
        interval, last, n = self.rhythm(item_id, it["interval_days"])
        it.update({"learned_interval": round(interval, 1) if interval and n >= MIN_PURCHASES else None,
                   "last_purchase": last, "purchases": n})
        it.update(self.pack_form(it))
        it["barcodes"] = self.q("SELECT code, product, brand, qty FROM barcodes WHERE item_id=? ORDER BY scans DESC",
                                (item_id,))
        it["aliases"] = [a["name"] for a in self.q("SELECT name FROM aliases WHERE item_id=? ORDER BY name", (item_id,))]
        it["tags"] = self.q("SELECT tag_id FROM tags WHERE item_id=? ORDER BY created", (item_id,))
        return it

    def categories(self):
        return [{"id": c[0], "name": c[1], "color": c[2]} for c in CATEGORIES]
