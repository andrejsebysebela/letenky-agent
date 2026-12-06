"""RSS z deal-webov (Secret Flying, Fly4free, r/TravelDeals...) – tu sa objavujú
'error fares' (chybné ceny), ktoré API často nezachytia. Filtrujeme podľa
kľúčových slov (mestá odletu)."""
import html
import re
import xml.etree.ElementTree as ET

from ..http import fetch

ERROR_WORDS = ("error fare", "mistake fare", "chybná cena", "chybna cena", "glitch", "pricing error")


def parse_feed(xml_text, source):
    items = []
    root = ET.fromstring(xml_text.encode("utf-8") if isinstance(xml_text, str) else xml_text)
    ns = {"a": "http://www.w3.org/2005/Atom"}
    for it in root.iter("item"):
        items.append({"title": (it.findtext("title") or "").strip(), "link": (it.findtext("link") or "").strip(),
                      "date": it.findtext("pubDate") or "", "summary": it.findtext("description") or ""})
    for it in root.iter("{http://www.w3.org/2005/Atom}entry"):
        link = it.find("a:link", ns)
        items.append({"title": (it.findtext("a:title", default="", namespaces=ns)).strip(),
                      "link": link.get("href") if link is not None else "",
                      "date": it.findtext("a:updated", default="", namespaces=ns),
                      "summary": it.findtext("a:content", default="", namespaces=ns)})
    for i in items:
        i["source"] = source
        i["title"] = html.unescape(i["title"])
        text = (i["title"] + " " + re.sub("<[^>]+>", " ", i["summary"])).lower()
        i["error_fare"] = any(w in text for w in ERROR_WORDS)
        m = re.search(r"(?:€|eur\s?)\s?(\d{2,5})|(\d{2,5})\s?(?:€|eur)", i["title"], re.I)
        i["price_eur"] = int(m.group(1) or m.group(2)) if m else None
        i["_text"] = text
        del i["summary"]
    return items


def search(cfg):
    rcfg = cfg["sources"]["rss"]
    kws = [k.lower() for k in rcfg.get("keywords", [])]
    out = []
    for url in rcfg.get("feeds", []):
        try:
            items = parse_feed(fetch(url, headers={"Accept": "application/rss+xml, application/xml"}), url.split("/")[2])
        except Exception as e:  # noqa: BLE001
            print(f"[rss] {url}: {e}")
            continue
        for i in items:
            if not kws or any(k in i["_text"] for k in kws):
                i.pop("_text", None)
                out.append(i)
    return out
