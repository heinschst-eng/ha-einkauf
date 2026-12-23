"""Rezept-Import per Link (schema.org/Recipe als JSON-LD – Chefkoch, REWE, Lecker u. v. m.)."""
import html as htmlmod
import json
import re

import aiohttp

UA = ("Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0 Mobile Safari/537.36")
LD_RE = re.compile(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.I | re.S)
OG_IMAGE = re.compile(r'<meta[^>]+(?:property|name)=["\'](?:og|twitter):image(?::url)?["\'][^>]*content=["\']([^"\']+)'
                      r'|<meta[^>]+content=["\']([^"\']+)["\'][^>]*(?:property|name)=["\'](?:og|twitter):image', re.I)
OG_TITLE = re.compile(r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)', re.I)


def _is_recipe(node):
    t = node.get("@type") if isinstance(node, dict) else None
    return t == "Recipe" or (isinstance(t, list) and "Recipe" in t)


def _walk(node):
    if isinstance(node, list):
        for n in node:
            yield from _walk(n)
    elif isinstance(node, dict):
        yield node
        if "@graph" in node:
            yield from _walk(node["@graph"])


def _text(v):
    return re.sub(r"\s+", " ", htmlmod.unescape(str(v))).strip()


def _image(v):
    if isinstance(v, list):
        v = v[0] if v else None
    if isinstance(v, dict):
        v = v.get("url") or v.get("contentUrl") or v.get("thumbnailUrl")
        return _image(v) if isinstance(v, (list, dict)) else v
    return v if isinstance(v, str) else None


def _og_image(page):
    m = OG_IMAGE.search(page)
    u = htmlmod.unescape(m.group(1) or m.group(2)) if m else None
    return u if u and u.startswith("http") else None


def _servings(v):
    if isinstance(v, list):
        v = v[0] if v else None
    m = re.search(r"\d+", str(v or ""))
    return int(m.group()) if m else None


def parse_recipe(page, url=None):
    for block in LD_RE.findall(page):
        try:
            data = json.loads(block.strip(), strict=False)
        except ValueError:
            continue
        for node in _walk(data):
            if not _is_recipe(node):
                continue
            ings = [_text(i) for i in node.get("recipeIngredient") or node.get("ingredients") or [] if str(i).strip()]
            return {
                "title": _text(node.get("name") or ""),
                "ingredients": ings,
                "image": _image(node.get("image")) or _og_image(page),
                "servings": _servings(node.get("recipeYield")),
                "url": node.get("url") if isinstance(node.get("url"), str) and node.get("url").startswith("http") else url,
            }
    m = OG_TITLE.search(page)
    if m:
        return {"title": _text(m.group(1)), "ingredients": [], "image": None, "servings": None, "url": url}
    return None


async def fetch_recipe(url):
    if not re.match(r"^https?://", url or ""):
        raise ValueError("Kein gültiger Link")
    timeout = aiohttp.ClientTimeout(total=15)
    async with aiohttp.ClientSession(timeout=timeout, headers={"User-Agent": UA, "Accept-Language": "de-DE,de"}) as s:
        async with s.get(url, allow_redirects=True) as r:
            if r.status >= 400:
                raise ValueError(f"Seite antwortet mit Fehler {r.status}")
            page = await r.text(errors="replace")
            final = str(r.url)
    rec = parse_recipe(page, final)
    if not rec or not rec["title"]:
        raise ValueError("Auf der Seite wurde kein Rezept gefunden")
    return rec
