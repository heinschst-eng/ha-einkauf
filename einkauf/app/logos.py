"""Marktlogos: Webseite finden (bekannte Ketten oder OpenStreetMap) und deren Seitensymbol laden."""
import os
import re
from urllib.parse import urljoin, urlparse

import aiohttp

UA = ("Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/124.0 Mobile Safari/537.36")
OVERPASS = os.environ.get("OVERPASS_URL", "https://overpass-api.de/api/interpreter")
MAX_BYTES = 400_000

# Webseiten bekannter Ketten (Kleinbuchstaben, erstes Wort des Marktnamens)
KNOWN = {
    "aldi": "https://www.aldi-sued.de", "aldi süd": "https://www.aldi-sued.de", "aldi nord": "https://www.aldi-nord.de",
    "rewe": "https://www.rewe.de", "edeka": "https://www.edeka.de", "lidl": "https://www.lidl.de",
    "netto": "https://www.netto-online.de", "penny": "https://www.penny.de", "kaufland": "https://www.kaufland.de",
    "norma": "https://www.norma-online.de", "globus": "https://www.globus.de", "real": "https://www.real.de",
    "dm": "https://www.dm.de", "rossmann": "https://www.rossmann.de", "müller": "https://www.mueller.de",
    "hornbach": "https://www.hornbach.de", "obi": "https://www.obi.de", "bauhaus": "https://www.bauhaus.info",
    "toom": "https://toom.de", "hagebau": "https://www.hagebau.de", "fressnapf": "https://www.fressnapf.de",
    "ikea": "https://www.ikea.com/de/de/", "action": "https://www.action.com/de-de/", "tedi": "https://www.tedi.com",
}


def _norm_url(u):
    u = (u or "").strip()
    if not u:
        return None
    if not re.match(r"https?://", u, re.I):
        u = "https://" + u
    return u


async def website_for(name, lat=None, lon=None):
    low = (name or "").strip().lower()
    if low in KNOWN:
        return KNOWN[low]
    first = low.split()[0] if low else ""
    if first in KNOWN:
        return KNOWN[first]
    if lat is None or lon is None:
        return None
    # OpenStreetMap: Laden mit diesem Namen in der Naehe der Zone
    tok = re.escape(first or low)
    q = (f'[out:json][timeout:15];nwr(around:400,{lat},{lon})["name"~"{tok}",i];out tags 10;')
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20),
                                         headers={"User-Agent": "HomeAssistant-Einkaufsliste"}) as s:
            async with s.post(OVERPASS, data={"data": q}) as r:
                if r.status != 200:
                    return None
                data = await r.json(content_type=None)
    except Exception:  # noqa: BLE001
        return None
    for el in data.get("elements", []):
        t = el.get("tags") or {}
        for k in ("website", "contact:website", "brand:website", "url"):
            if t.get(k):
                return _norm_url(t[k])
    return None


def _icons(html, base):
    """Kandidaten aus <link rel=...icon...>, groesste/apple-touch zuerst."""
    out = []
    for m in re.finditer(r"<link\b[^>]*>", html, re.I):
        tag = m.group(0)
        rel = re.search(r'rel\s*=\s*["\']([^"\']+)', tag, re.I)
        href = re.search(r'href\s*=\s*["\']([^"\']+)', tag, re.I)
        if not rel or not href or "icon" not in rel.group(1).lower() or "mask" in rel.group(1).lower():
            continue
        sizes = re.search(r'sizes\s*=\s*["\'](\d+)x', tag, re.I)
        size = int(sizes.group(1)) if sizes else (180 if "apple" in rel.group(1).lower() else 32)
        if href.group(1).lower().split("?")[0].endswith(".svg"):
            continue                       # SVG nicht uebernehmen (kann Skripte enthalten)
        out.append((size, urljoin(base, href.group(1).replace("&amp;", "&"))))
    out.sort(key=lambda x: -min(x[0], 256))
    return [u for _, u in out]


async def fetch_logo(website):
    """-> (bytes, content_type) oder None"""
    website = _norm_url(website)
    if not website:
        return None
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15),
                                     headers={"User-Agent": UA, "Accept-Language": "de"}) as s:
        cands = []
        try:
            async with s.get(website, allow_redirects=True) as r:
                if r.status < 400:
                    html = (await r.content.read(600_000)).decode("utf-8", "ignore")
                    cands = _icons(html, str(r.url))
                    root = f"{urlparse(str(r.url)).scheme}://{urlparse(str(r.url)).netloc}"
                else:
                    root = f"{urlparse(website).scheme}://{urlparse(website).netloc}"
        except Exception:  # noqa: BLE001
            root = f"{urlparse(website).scheme}://{urlparse(website).netloc}"
        cands += [root + "/apple-touch-icon.png", root + "/favicon.ico"]
        for u in cands:
            try:
                async with s.get(u, allow_redirects=True) as r:
                    ct = (r.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                    if r.status != 200:
                        continue
                    data = await r.content.read(MAX_BYTES + 1)
                    if len(data) > MAX_BYTES or len(data) < 100:
                        continue
                    if ct == "image/svg+xml":
                        continue
                    if not ct.startswith("image/"):
                        if data[:4] == b"\x89PNG":
                            ct = "image/png"
                        elif data[:4] == b"\x00\x00\x01\x00":
                            ct = "image/x-icon"
                        else:
                            continue
                    return data, ct
            except Exception:  # noqa: BLE001
                continue
    return None
