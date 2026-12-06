"""Ryanair – verejné 'farfnd' API, ktoré používa ich vlastná stránka 'Fare Finder'.

Trik: bez arrivalAirportIataCode vráti najlacnejšiu letenku do KAŽDEJ destinácie
(= vyhľadávanie 'kamkoľvek'), za celé zvolené obdobie naraz.
"""
from datetime import timedelta

from ..http import fetch_json, polite_pause
from ..model import Offer, iso_day, today

BASE = "https://services-api.ryanair.com/farfnd/v4"


def _link(o, d, dep, ret=None):
    url = (f"https://www.ryanair.com/gb/en/trip/flights/select?adults=1&teens=0&children=0&infants=0"
           f"&dateOut={dep}&originIata={o}&destinationIata={d}&isReturn={'true' if ret else 'false'}")
    if ret:
        url += f"&dateIn={ret}"
    return url


def _common(origin, start, end):
    return (f"departureAirportIataCode={origin}&language=en&market=en-gb&currency=EUR"
            f"&outboundDepartureDateFrom={start}&outboundDepartureDateTo={end}"
            f"&outboundDepartureTimeFrom=00:00&outboundDepartureTimeTo=23:59")


def parse_oneway(js):
    out = []
    for f in js.get("fares", []):
        ob = f["outbound"]
        o, d = ob["departureAirport"]["iataCode"], ob["arrivalAirport"]["iataCode"]
        dep = iso_day(ob["departureDate"])
        out.append(Offer("ryanair", o, d, dep, float(ob["price"]["value"]), "oneway",
                         airline="Ryanair", link=_link(o, d, dep),
                         note=ob.get("flightNumber", "")))
    return out


def parse_return(js):
    out = []
    for f in js.get("fares", []):
        ob, ib = f["outbound"], f["inbound"]
        o, d = ob["departureAirport"]["iataCode"], ob["arrivalAirport"]["iataCode"]
        dep, ret = iso_day(ob["departureDate"]), iso_day(ib["departureDate"])
        price = f.get("summary", {}).get("price", {}).get("value")
        if price is None:
            price = ob["price"]["value"] + ib["price"]["value"]
        out.append(Offer("ryanair", o, d, dep, float(price), "return", ret=ret,
                         airline="Ryanair", link=_link(o, d, dep, ret)))
    return out


def search(cfg, origin, dest=None):
    s = cfg["search"]
    start = today() + timedelta(days=s["min_days_ahead"])
    offers = []
    # Mesiac po mesiaci: API vracia 1 najlacnejší let na destináciu za obdobie,
    # takže kratšie okná = viac nájdených termínov a lepšie pokrytie.
    for m in range(s["months_ahead"]):
        a = start + timedelta(days=30 * m)
        b = a + timedelta(days=29)
        q = _common(origin, a, b)
        if dest:
            q += f"&arrivalAirportIataCode={dest}"
        if "oneway" in s["trip_types"]:
            try:
                offers += parse_oneway(fetch_json(f"{BASE}/oneWayFares?{q}"))
            except Exception as e:  # noqa: BLE001
                print(f"[ryanair] {origin} oneway {a}: {e}")
            polite_pause()
        if "return" in s["trip_types"] and not dest:
            rq = (q + f"&inboundDepartureDateFrom={a}&inboundDepartureDateTo={b + timedelta(days=s['return_nights_max'])}"
                  f"&inboundDepartureTimeFrom=00:00&inboundDepartureTimeTo=23:59"
                  f"&durationFrom={s['return_nights_min']}&durationTo={s['return_nights_max']}")
            try:
                offers += parse_return(fetch_json(f"{BASE}/roundTripFares?{rq}"))
            except Exception as e:  # noqa: BLE001
                print(f"[ryanair] {origin} return {a}: {e}")
            polite_pause()
    return offers


def cheapest_per_day(origin, dest, month):
    """Ceny na každý deň v mesiaci (month='2027-02') pre jednu trasu → {deň: cena}."""
    url = (f"https://www.ryanair.com/api/farfnd/v4/oneWayFares/{origin}/{dest}/cheapestPerDay"
           f"?outboundMonthOfYear={month}-01&currency=EUR")
    js = fetch_json(url)
    out = {}
    for f in js.get("outbound", {}).get("fares", []):
        if f.get("price") and not f.get("unavailable") and not f.get("soldOut"):
            out[f["day"]] = float(f["price"]["value"])
    return out
