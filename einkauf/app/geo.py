"""Ortssuche ueber OpenStreetMap (Nominatim) fuer neue Einkaufszonen."""
import math
import re
import os

import aiohttp

UA = "HomeAssistant-Einkaufsliste/0.2 (private Home-Assistant-Installation)"


def distance_m(lat1, lon1, lat2, lon2):
    r = 6371000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


async def search(query, near=None, limit=6):
    params = {"q": query, "format": "jsonv2", "limit": str(limit), "countrycodes": "de,at",
              "accept-language": "de", "addressdetails": "1"}
    if near:
        lat, lon = near
        params["viewbox"] = f"{lon - 0.35},{lat + 0.25},{lon + 0.35},{lat - 0.25}"
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=12), headers={"User-Agent": UA}) as s:
        async with s.get(os.environ.get("GEO_URL", "https://nominatim.openstreetmap.org/search"), params=params) as r:
            if r.status >= 400:
                raise ValueError(f"Ortssuche nicht erreichbar ({r.status})")
            data = await r.json()
    out = []
    for d in data:
        a = d.get("address") or {}
        street = " ".join(x for x in (a.get("road"), a.get("house_number")) if x)
        town = a.get("town") or a.get("city") or a.get("village") or a.get("municipality") or ""
        title = d.get("name") or street or d.get("display_name", "").split(",")[0]
        sub = ", ".join(x for x in (street if street != title else "", town) if x)
        lat, lon = float(d["lat"]), float(d["lon"])
        out.append({"title": title, "sub": sub, "lat": lat, "lon": lon,
                    "dist_km": round(distance_m(near[0], near[1], lat, lon) / 1000, 1) if near else None})
    if near:
        out.sort(key=lambda x: x["dist_km"])
    return out


OVERPASS = "https://overpass-api.de/api/interpreter"
_STOP = {"markt", "filiale", "supermarkt", "laden", "shop", "store", "gmbh", "und", "der", "die", "das"}


def _tokens(name):
    toks = [t for t in re.split(r"[^0-9a-zäöüß]+", name.lower()) if len(t) >= 2]
    return [t for t in toks if t not in _STOP] or toks


def _rx(tok):
    return "(^|[^[:alnum:]])" + re.escape(tok) + "([^[:alnum:]]|$)"


async def _overpass(session, toks, lat, lon, radius):
    name_f = "".join(f'["name"~"{_rx(t)}",i]' for t in toks)
    brand_f = f'["brand"~"{_rx(toks[0])}",i]'
    around = f"(around:{int(radius)},{lat},{lon})"
    q = (f'[out:json][timeout:20];('
         f'nwr["shop"]{name_f}{around};'
         f'nwr["shop"]{brand_f}{around};'
         f'nwr["amenity"]{name_f}{around};'
         f');out center;')
    async with session.post(os.environ.get("OVERPASS_URL", OVERPASS), data={"data": q}) as r:
        if r.status >= 400:
            raise ValueError(f"Ladensuche nicht erreichbar ({r.status})")
        return (await r.json()).get("elements", [])


async def search_shops(name, place=None, home=None, limit=8):
    """Laeden mit diesem Namen in der Naehe von 'place' (oder von zuhause) finden."""
    toks = _tokens(name or place or "")
    if not toks:
        return []
    center = home
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=25), headers={"User-Agent": UA}) as s:
        if place:
            async with s.get(os.environ.get("GEO_URL", "https://nominatim.openstreetmap.org/search"),
                             params={"q": place, "format": "jsonv2", "limit": "1", "countrycodes": "de,at"}) as r:
                data = await r.json() if r.status < 400 else []
            if data:
                center = (float(data[0]["lat"]), float(data[0]["lon"]))
        if not center:
            return []
        radius = 8000 if place else 25000
        els = []
        try:
            els = await _overpass(s, toks, center[0], center[1], radius)
            if not els and len(toks) > 1:
                els = await _overpass(s, toks[:1], center[0], center[1], radius)
        except Exception:  # noqa: BLE001 – Ladensuche optional, Ortssuche als Rueckfall
            els = []
    out, seen = [], set()
    ref = home or center
    for e in els:
        t = e.get("tags") or {}
        lat = e.get("lat") or (e.get("center") or {}).get("lat")
        lon = e.get("lon") or (e.get("center") or {}).get("lon")
        if lat is None:
            continue
        street = " ".join(x for x in (t.get("addr:street"), t.get("addr:housenumber")) if x)
        town = t.get("addr:city") or t.get("addr:place") or ""
        key = (round(lat, 4), round(lon, 4))
        if key in seen:
            continue
        seen.add(key)
        out.append({"title": t.get("name") or t.get("brand") or name, "sub": ", ".join(x for x in (street, town) if x),
                    "lat": lat, "lon": lon, "dist_km": round(distance_m(ref[0], ref[1], lat, lon) / 1000, 1),
                    "kind": "shop"})
    out.sort(key=lambda x: x["dist_km"])
    return out[:limit]
