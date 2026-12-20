"""Mengen lesen, addieren und schoen ausgeben ('500 g' + '1 kg' = '1,5 kg')."""
import re

FRAC = {"½": 0.5, "¼": 0.25, "¾": 0.75, "⅓": 1 / 3, "⅔": 2 / 3}
QTY_RE = re.compile(r"^\s*(?:ca\.?\s*)?(\d+(?:[.,]\d+)?|[½¼¾⅓⅔]|\d+\s*/\s*\d+)"
                    r"(?:\s*[-–]\s*(\d+(?:[.,]\d+)?))?\s*(.*?)\s*$", re.I)
# Einheit -> (Basis, Faktor)
UNITS = {
    "g": ("g", 1), "gr": ("g", 1), "gramm": ("g", 1), "kg": ("g", 1000), "mg": ("g", 0.001),
    "ml": ("ml", 1), "cl": ("ml", 10), "dl": ("ml", 100), "l": ("ml", 1000), "liter": ("ml", 1000),
    "": ("", 1), "x": ("", 1), "stk": ("", 1), "stück": ("", 1), "st": ("", 1),
}
# Zaehleinheiten: Normalform (Einzahl, Mehrzahl)
COUNT = {
    "dose": ("Dose", "Dosen"), "dosen": ("Dose", "Dosen"),
    "zehe": ("Zehe", "Zehen"), "zehen": ("Zehe", "Zehen"),
    "prise": ("Prise", "Prisen"), "prisen": ("Prise", "Prisen"),
    "glas": ("Glas", "Gläser"), "gläser": ("Glas", "Gläser"),
    "packung": ("Packung", "Packungen"), "packungen": ("Packung", "Packungen"),
    "pck": ("Pck.", "Pck."), "päckchen": ("Päckchen", "Päckchen"), "pkg": ("Pck.", "Pck."),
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


def combine(qtys):
    """Liste von Mengen-Texten zusammenfassen. None-Eintraege (ohne Menge) werden ignoriert."""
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
    parts = [fmt(sums[u], u) for u in order] + raw
    return " + ".join(parts) if parts else None
