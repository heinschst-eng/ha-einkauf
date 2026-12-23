"""Produktdaten zu Barcodes aus den freien Open-*-Facts-Datenbanken (Lebensmittel, Drogerie, Haushalt, Tierfutter)."""
import os
import re

import aiohttp

import qty as Q

UA = "HomeAssistant-Einkaufsliste/0.6 (private Home-Assistant-Installation)"
SOURCES = [
    "https://world.openfoodfacts.org",
    "https://world.openbeautyfacts.org",
    "https://world.openproductsfacts.org",
    "https://world.openpetfoodfacts.org",
]
FIELDS = "product_name,product_name_de,generic_name_de,generic_name,brands,quantity,categories_tags,image_front_small_url"

QTY_RX = re.compile(r"\b\d+([.,]\d+)?\s*(%|g|kg|ml|l|cl|stk|stück|x)\b\.?", re.I)


def valid_code(code: str) -> bool:
    return bool(re.fullmatch(r"\d{8}|\d{12,14}", code or ""))


def _clean(name: str, brands: str) -> str:
    n = name or ""
    for b in (brands or "").split(","):
        b = b.strip()
        if len(b) > 1:
            n = re.sub(re.escape(b), "", n, flags=re.I)
    n = QTY_RX.sub("", n)
    n = re.sub(r"\s{2,}", " ", n).strip(" -,–")
    return n[:1].upper() + n[1:] if n else ""


def tidy(product: str) -> str:
    """'ALDI King's Crown Tomaten gehackt 400g 0.59€ 1kg 1.48€' -> 'King's Crown Tomaten gehackt'"""
    t = re.sub(r"\b\d{8,14}\b.*$", "", product or "")
    t = re.sub(r"\s*\d+[.,]\d+\s*€.*$", "", t)
    t = re.sub(r"^ALDI\s+", "", t)
    t = re.sub(r"\s+\d+([.,]\d+)?\s*(g|kg|ml|l)\s*$", "", t, flags=re.I)
    return re.sub(r"\s{2,}", " ", t).strip(" -,–") or product


async def lookup(code: str):
    """-> dict(name, product, brand, qty, image, cats) oder None"""
    base = os.environ.get("PRODUCTS_URL")
    urls = [base] if base else SOURCES
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8), headers={"User-Agent": UA}) as s:
        for u in urls:
            try:
                async with s.get(f"{u}/api/v2/product/{code}.json", params={"fields": FIELDS, "lc": "de"}) as r:
                    if r.status != 200:
                        continue
                    data = await r.json(content_type=None)
            except Exception:  # noqa: BLE001 – naechste Quelle probieren
                continue
            p = data.get("product") or {}
            if data.get("status") != 1 or not p:
                continue
            full = (p.get("product_name_de") or p.get("product_name") or "").strip()
            generic = (p.get("generic_name_de") or "").strip()
            brand = (p.get("brands") or "").split(",")[0].strip()
            if not (full or generic):
                continue
            return {
                "product": tidy(full or generic),
                "name": _clean(generic or full, p.get("brands")) or full or generic,
                "brand": brand,
                "qty": pack_qty(p.get("quantity") or ""),
                "image": p.get("image_front_small_url"),
                "cats": [c.split(":", 1)[-1].replace("-", " ") for c in (p.get("categories_tags") or [])
                         if c.startswith(("de:", "en:"))][-6:],
            }
    return None


def pack_qty(raw: str) -> str:
    """'200g' -> '200 g', '400 g e' -> '400 g', '1 l' -> '1 l'; Mehrfachpackungen bleiben lesbar."""
    s = re.sub(r"\s*(℮|\be\b)\s*$", "", (raw or "").strip(), flags=re.I).strip()
    if not s:
        return ""
    p = Q.parse(s)
    if p:
        return Q.fmt(*p)
    m = re.fullmatch(r"(\d+)\s*[x×]\s*(.+)", s, re.I)
    if m and Q.parse(m.group(2)):
        return f"{m.group(1)} × {Q.fmt(*Q.parse(m.group(2)))}"
    return s[:20]
