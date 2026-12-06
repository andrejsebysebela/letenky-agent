"""Wizz Air – interné API ich webu (timetable). Best-effort: Wizz má anti-bot
ochranu, takže ak zlyhá, agent pokračuje s ostatnými zdrojmi."""
import re
from datetime import timedelta

from ..fx import to_eur
from ..http import fetch, fetch_json, polite_pause
from ..model import Offer, iso_day, today

_VER = None


def api_base():
    global _VER
    if _VER is None:
        txt = fetch("https://wizzair.com/buildnumber")
        m = re.search(r"(https://be\.wizzair\.com/[\d.]+)", txt)
        if not m:
            raise RuntimeError("Wizz buildnumber sa nepodarilo zistiť")
        _VER = m.group(1)
    return _VER


HDRS = {"Origin": "https://wizzair.com", "Referer": "https://wizzair.com/"}


def routes_from(origin):
    js = fetch_json(f"{api_base()}/Api/asset/map?languageCode=en-gb", headers=HDRS)
    for city in js.get("cities", []):
        if city.get("iata") == origin:
            return [c["iata"] for c in city.get("connections", [])]
    return []


def _link(o, d, dep):
    return f"https://wizzair.com/en-gb/booking/select-flight/{o}/{d}/{dep}/null/1/0/0/null"


def parse_timetable(js):
    out = []
    for f in js.get("outboundFlights", []) or []:
        price = f.get("price") or {}
        eur = to_eur(price.get("amount"), price.get("currencyCode"))
        if not eur:
            continue
        o, d, dep = f["departureStation"], f["arrivalStation"], iso_day(f["departureDate"])
        out.append(Offer("wizzair", o, d, dep, eur, "oneway", airline="Wizz Air", link=_link(o, d, dep)))
    return out


def search(cfg, origin):
    s = cfg["search"]
    try:
        dests = routes_from(origin)[: cfg["sources"]["wizzair"].get("max_routes_per_origin", 40)]
    except Exception as e:  # noqa: BLE001
        print(f"[wizzair] {origin}: mapa liniek nedostupná: {e}")
        return []
    offers = []
    start = today() + timedelta(days=s["min_days_ahead"])
    for d in dests:
        for m in range(min(s["months_ahead"], 4)):
            a = start + timedelta(days=30 * m)
            body = {"flightList": [{"departureStation": origin, "arrivalStation": d,
                                    "from": a.isoformat(), "to": (a + timedelta(days=29)).isoformat()}],
                    "priceType": "regular", "adultCount": 1, "childCount": 0, "infantCount": 0}
            try:
                js = fetch_json(f"{api_base()}/Api/search/timetable", data=body, headers=HDRS)
                found = parse_timetable(js)
                # z každého mesiaca stačí najlacnejší deň
                if found:
                    offers.append(min(found, key=lambda x: x.price))
            except Exception as e:  # noqa: BLE001
                print(f"[wizzair] {origin}-{d}: {e}")
                if "403" in str(e) or "429" in str(e):
                    return offers  # zablokované – nebúchame ďalej
            polite_pause(0.8, 2.0)
    return offers
