"""Mengen lesen, addieren und schoen ausgeben ('500 g' + '1 kg' = '1,5 kg')."""
import math
import re

FRAC = {"½": 0.5, "¼": 0.25, "¾": 0.75, "⅓": 1 / 3, "⅔": 2 / 3}
QTY_RE = re.compile(r"^\s*(?:ca\.?\s*)?(\d+(?:[.,]\d+)?|[½¼¾⅓⅔]|\d+\s*/\s*\d+)"
                    r"(?:\s*[-–]\s*(\d+(?:[.,]\d+)?))?\s*(.*?)\s*$", re.I)
# Einheit -> (Basis, Faktor)
UNITS = {
    "g": ("g", 1), "gr": ("g", 1), "gramm": ("g", 1), "kg": ("g", 1000), "mg": ("g", 0.001),
    "ml": ("ml", 1), "cl": ("ml", 10), "dl": ("ml", 100), "l": ("ml", 1000), "liter": ("ml", 1000),
    "": ("", 1), "x": ("", 1), "pcs": ("", 1), "pc": ("", 1), "stücke": ("", 1), "stk": ("", 1), "stück": ("", 1), "st": ("", 1),
}
# Zaehleinheiten: Normalform (Einzahl, Mehrzahl)
COUNT = {
    "dose": ("Dose", "Dosen"), "dosen": ("Dose", "Dosen"),
    "zehe": ("Zehe", "Zehen"), "zehen": ("Zehe", "Zehen"),
    "prise": ("Prise", "Prisen"), "prisen": ("Prise", "Prisen"),
    "glas": ("Glas", "Gläser"), "gläser": ("Glas", "Gläser"),
    "packung": ("Packung", "Packungen"), "packungen": ("Packung", "Packungen"),
    "paket": ("Packung", "Packungen"), "pakete": ("Packung", "Packungen"), "pck": ("Pck.", "Pck."), "päckchen": ("Päckchen", "Päckchen"), "pkg": ("Pck.", "Pck."),
    "flasche": ("Flasche", "Flaschen"), "flaschen": ("Flasche", "Flaschen"),
    "becher": ("Becher", "Becher"), "bund": ("Bund", "Bund"), "el": ("EL", "EL"), "tl": ("TL", "TL"),
    "stange": ("Stange", "Stangen"), "stangen": ("Stange", "Stangen"),
    "scheibe": ("Scheibe", "Scheiben"), "scheiben": ("Scheibe", "Scheiben"),
    "tüte": ("Tüte", "Tüten"), "tüten": ("Tüte", "Tüten"), "beutel": ("Beutel", "Beutel"),
    "rolle": ("Rolle", "Rollen"), "rollen": ("Rolle", "Rollen"), "netz": ("Netz", "Netze"),
    "würfel": ("Würfel", "Würfel"), "kopf": ("Kopf", "Köpfe"), "köpfe": ("Kopf", "Köpfe"),
    "msp": ("Msp.", "Msp."), "tasse": ("Tasse", "Tassen"), "tassen": ("Tasse", "Tassen"),
}


def _num(s):
    s = s.strip()
    if s in FRAC:
        return FRAC[s]
    if "/" in s:
        a, b = s.split("/")
        return float(a) / float(b)
    return float(s.replace(",", "."))


def parse(q):
    """'2 Dosen' -> (2.0, 'Dose'); '1,5 kg' -> (1500.0, 'g'); unlesbar -> None"""
    if not q:
        return None
    m = QTY_RE.match(q)
    if not m:
        return None
    amount = _num(m.group(2) or m.group(1)) if m.group(2) else _num(m.group(1))
    unit = m.group(3).lower().strip(" .").replace("/n", "").replace("/e", "")
    if unit in UNITS:
        base, f = UNITS[unit]
        return amount * f, base
    if unit in COUNT:
        return amount, COUNT[unit][0]
    if not re.fullmatch(r"[a-zäöüß.]{1,12}", unit):
        return None
    return amount, unit


def _fmt_num(x):
    r = round(x, 2)
    if abs(r - round(r)) < 0.01:
        return str(int(round(r)))
    return f"{r:.2f}".rstrip("0").rstrip(".").replace(".", ",")


def fmt(amount, unit):
    if unit == "g":
        return f"{_fmt_num(amount / 1000)} kg" if amount >= 1000 else f"{_fmt_num(amount)} g"
    if unit == "ml":
        return f"{_fmt_num(amount / 1000)} l" if amount >= 1000 else f"{_fmt_num(amount)} ml"
    if unit == "":
        return _fmt_num(amount)
    plural = next((p for s, p in COUNT.values() if s == unit), unit)
    return f"{_fmt_num(amount)} {plural if amount > 1 else unit}"


def combine(qtys, whole=False):
    """whole: angebrochene Packungen/Stueck aufrunden (im Laden gibt es kein halbes Bund).
    Liste von Mengen-Texten zusammenfassen. None-Eintraege (ohne Menge) werden ignoriert."""
    sums, order, raw = {}, [], []
    for q in qtys:
        if not q:
            continue
        p = parse(q)
        if p is None:
            if q not in raw:
                raw.append(q)
            continue
        amount, unit = p
        if unit not in sums:
            sums[unit] = 0.0
            order.append(unit)
        sums[unit] += amount
    if whole:
        sums = {u: math.ceil(a - 0.03) or 1 if u == "" or u in CONTAINERS else a for u, a in sums.items()}
    parts = [fmt(sums[u], u) for u in order] + raw
    return " + ".join(parts) if parts else None


# ---------------------------------------------------------------- feste Packungsgroessen
# Auswahl in der App: (Anzeige, Einheit fuer parse)
PACK_UNITS = ["Stück", "g", "kg", "ml", "l", "Packung", "Dose", "Flasche", "Becher", "Glas", "Bund", "Rolle", "Beutel", "Netz"]
CONTAINERS = {"Dose", "Glas", "Packung", "Pck.", "Päckchen", "Flasche", "Becher", "Bund", "Tüte", "Beutel",
              "Rolle", "Netz", "Kopf", "Stange"}


def pack_from(amount, unit):
    """(1.5, 'kg') -> (1500.0, 'g'); (1, 'Stück') -> (1.0, ''); ungueltig -> None"""
    try:
        a = float(str(amount).replace(",", "."))
    except (TypeError, ValueError):
        return None
    if a <= 0:
        return None
    return parse(f"{_fmt_num(a)} {unit or ''}".strip())


def pack_label(amount, unit):
    """Text der Packung: '200 g', '1 l', '10 Stück', '' (1 Stueck), '1 Dose'"""
    if amount is None:
        return ""
    if unit == "":
        return "" if abs(amount - 1) < 1e-9 else f"{_fmt_num(amount)} Stück"
    return fmt(amount, unit)


def pack_display(packs, amount, unit):
    """Anzeige auf der Liste: '3 × 200 g', '3 Dosen', '3', None (1 Stueck)"""
    if not packs:
        return None
    if unit == "" and abs(amount - 1) < 1e-9:
        return None if packs == 1 else str(packs)
    if unit in CONTAINERS or (unit not in ("g", "ml", "") and abs(amount - 1) < 1e-9):
        return fmt(packs, unit)
    return f"{packs} × {pack_label(amount, unit)}"


def need_amount(q, amount, unit, recipe):
    """Wie viel (in Packungs-Basiseinheit) eine Mengenangabe bedeutet.
    Getippte Zahl ohne Einheit = Anzahl Packungen; Rezept-Zahl bei Stueck-Artikeln = Einzelstuecke."""
    if not q:
        return None
    p = parse(q)
    if p is None:
        return None
    a, u = p
    if u == unit:
        if u == "" and not recipe:
            return a * amount
        if u in CONTAINERS or (u not in ("g", "ml", "") and abs(amount - 1) < 1e-9):
            return a * amount
        return a
    if {u, unit} == {"g", "ml"}:
        return a                      # im Haushalt nah genug: 500 ml passierte Tomaten ~ 500 g
    if u == "" and recipe and unit in ("g", "ml"):
        return None                   # '6 Kartoffeln' bei 2,5-kg-Packung: Stueckzahl sagt nichts ueber Packungen
    if u == "" or u in CONTAINERS:
        return a * amount
    return None                       # unvergleichbar (z. B. EL bei 200 g): zaehlt nur, wenn sonst nichts da ist


def scale(q, f):
    """Menge auf andere Portionszahl umrechnen; unlesbare Angaben bleiben, wie sie sind."""
    if not q or abs(f - 1) < 1e-9:
        return q
    p = parse(q)
    if not p:
        return q
    a = p[0] * f
    return fmt(round(a) if p[1] in ("g", "ml") and a >= 10 else a, p[1])


def packs_for(total, amount):
    if not total:
        return 1
    return max(1, math.ceil(total / amount - 1e-9))


def split_parts(q):
    """'250 g + 2 EL' -> ['250 g', '2 EL'] (mehrere Zeilen eines Rezepts fuer denselben Artikel)"""
    return [x.strip() for x in (q or "").split(" + ") if x.strip()]
