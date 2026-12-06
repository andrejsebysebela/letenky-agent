"""Google Flights cez knižnicu `fast-flights` (voliteľné, pip install fast-flights).
Používa sa len pre 'watchlist' konkrétnych diaľkových trás – Google nemá
'kamkoľvek' API, a príliš veľa requestov vedie k blokovaniu."""
import re
from datetime import timedelta

from ..http import polite_pause
from ..model import Offer, google_link, today


def search(cfg):
    gcfg = cfg["sources"]["google_flights"]
    try:
        from fast_flights import FlightData, Passengers, get_flights  # type: ignore
    except ImportError:
        print("[google] knižnica fast-flights nie je nainštalovaná – preskakujem")
        return []
    offers = []
    n = gcfg.get("dates_per_route", 4)
    for w in gcfg.get("watchlist", []):
        for i in range(n):
            dep = today() + timedelta(days=30 + i * (cfg["search"]["months_ahead"] * 30 // max(n, 1)))
            ret = dep + timedelta(days=w.get("nights", 7))
            try:
                res = get_flights(
                    flight_data=[FlightData(date=dep.isoformat(), from_airport=w["from"], to_airport=w["to"]),
                                 FlightData(date=ret.isoformat(), from_airport=w["to"], to_airport=w["from"])],
                    trip="round-trip", seat="economy", passengers=Passengers(adults=1),
                    fetch_mode="fallback")
                best = None
                for f in res.flights:
                    m = re.search(r"[\d.,]+", str(f.price).replace(",", ""))
                    if m and (best is None or float(m.group()) < best[0]):
                        best = (float(m.group()), f)
                if best:
                    offers.append(Offer("google", w["from"], w["to"], dep.isoformat(), best[0], "return",
                                        ret=ret.isoformat(), airline=getattr(best[1], "name", ""),
                                        stops=int(getattr(best[1], "stops", 0) or 0),
                                        link=google_link(w["from"], w["to"], dep.isoformat(), ret.isoformat())))
            except Exception as e:  # noqa: BLE001
                print(f"[google] {w}: {e}")
            polite_pause(2, 4)
    return offers
