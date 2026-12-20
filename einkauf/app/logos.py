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
    """Kandidaten aus <link rel=...icon...> und dem Web-Manifest: [(geschaetzte Groesse, url)]"""
    out, manifest = [], None
    for m in re.finditer(r"<link\b[^>]*>", html, re.I):
        tag = m.group(0)
        rel = re.search(r'rel\s*=\s*["\']([^"\']+)', tag, re.I)
        href = re.search(r'href\s*=\s*["\']([^"\']+)', tag, re.I)
        if not rel or not href:
            continue
        r = rel.group(1).lower()
        url = urljoin(base, href.group(1).replace("&amp;", "&"))
        if r == "manifest":
            manifest = url
            continue
        if "icon" not in r or "mask" in r or url.lower().split("?")[0].endswith(".svg"):
            continue                       # SVG nicht uebernehmen (kann Skripte enthalten)
        sizes = re.search(r'sizes\s*=\s*["\'](\d+)x', tag, re.I)
        size = int(sizes.group(1)) if sizes else (180 if "apple" in r else 32)
        out.append((size, url))
    return out, manifest


def _dims(data):
    """Kantenlaenge eines PNG/ICO, sonst None"""
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) > 24:
        return int.from_bytes(data[16:20], "big")
    if data[:4] == b"\x00\x00\x01\x00" and len(data) > 8:
        n = int.from_bytes(data[4:6], "little")
        best = 0
        for i in range(min(n, 20)):
            w = data[6 + i * 16] if len(data) > 6 + i * 16 else 0
            best = max(best, w or 256)
        return best
    return None


async def fetch_logo(website):
    """Groesstes brauchbares Seitensymbol laden -> (bytes, content_type) oder None"""
    website = _norm_url(website)
    if not website:
        return None
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15),
                                     headers={"User-Agent": UA, "Accept-Language": "de"}) as s:
        cands, root = [], f"{urlparse(website).scheme}://{urlparse(website).netloc}"
        try:
            async with s.get(website, allow_redirects=True) as r:
                root = f"{urlparse(str(r.url)).scheme}://{urlparse(str(r.url)).netloc}"
                if r.status < 400:
                    html = (await r.content.read(800_000)).decode("utf-8", "ignore")
                    cands, manifest = _icons(html, str(r.url))
                    if manifest:
                        try:
                            async with s.get(manifest) as mr:
                                mj = await mr.json(content_type=None)
                            for ic in mj.get("icons") or []:
                                src = ic.get("src") or ""
                                if src.lower().split("?")[0].endswith(".svg"):
                                    continue
                                sz = re.match(r"(\d+)", ic.get("sizes") or "")
                                cands.append((int(sz.group(1)) if sz else 128, urljoin(manifest, src)))
                        except Exception:  # noqa: BLE001
                            pass
        except Exception:  # noqa: BLE001
            pass
        cands += [(180, root + "/apple-touch-icon.png"), (180, root + "/apple-touch-icon-precomposed.png"),
                  (32, root + "/favicon.ico")]
        # passende Groesse zuerst (ca. 96-256 px), riesige danach, winzige zuletzt
        cands.sort(key=lambda c: (0 if 96 <= c[0] <= 256 else 1 if c[0] > 256 else 2, -min(c[0], 256)))
        best, seen = None, set()
        for est, u in cands:
            if u in seen:
                continue
            seen.add(u)
            try:
                async with s.get(u, allow_redirects=True) as r:
                    if r.status != 200:
                        continue
                    ct = (r.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                    data = await r.content.read(MAX_BYTES + 1)
            except Exception:  # noqa: BLE001
                continue
            if len(data) > MAX_BYTES or len(data) < 100 or "svg" in ct:
                continue
            if data[:8] == b"\x89PNG\r\n\x1a\n":
                ct = "image/png"
            elif data[:4] == b"\x00\x00\x01\x00":
                ct = "image/x-icon"
            elif data[:3] == b"\xff\xd8\xff":
                ct = "image/jpeg"
            elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
                ct = "image/webp"
            else:
                continue
            size = _dims(data) or est
            if best is None or size > best[0]:
                best = (size, data, ct)
            if size >= 96:
                break
        return (best[1], best[2]) if best else None
