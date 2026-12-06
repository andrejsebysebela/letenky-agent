"""Fotky destinácií pre karty na webe – náhľady z Wikipédie (voľné licencie).
Cache v data/images.json, za jeden beh max. N nových dopytov."""
import json
import os
from urllib.parse import quote

from .http import fetch_json

CACHE = os.path.join(os.path.dirname(__file__), "..", "data", "images.json")


def load():
    if os.path.exists(CACHE):
        with open(CACHE, encoding="utf-8") as f:
            return json.load(f)
    return {}


def lookup(city):
    js = fetch_json(f"https://en.wikipedia.org/api/rest_v1/page/summary/{quote(city.replace(' ', '_'))}",
                    headers={"Accept": "application/json"}, retries=1)
    img = (js.get("originalimage") or js.get("thumbnail") or {}).get("source", "")
    if img and "/thumb/" not in img and js.get("thumbnail"):
        img = js["thumbnail"]["source"]
    # väčší náhľad (Wikimedia podporuje šírku v názve súboru)
    return img.replace("/320px-", "/800px-") if img else ""


def attach(offers, max_new=30):
    cache, new = load(), 0
    for d in offers:
        city = d.get("dest_city")
        if not city:
            continue
        if city not in cache and new < max_new:
            try:
                cache[city] = lookup(city)
            except Exception:  # noqa: BLE001
                cache[city] = ""
            new += 1
        d["img"] = cache.get(city, "")
    if new:
        os.makedirs(os.path.dirname(CACHE), exist_ok=True)
        with open(CACHE, "w", encoding="utf-8") as f:
            json.dump(cache, f, ensure_ascii=False, indent=0)
