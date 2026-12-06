"""Travelpayouts / Aviasales Data API – ceny, ktoré našli používatelia Aviasales
za posledné dni (cache). Pokrýva aj diaľkové lety a prestupy, celý svet.
Token je zadarmo: travelpayouts.com → Tools → API (program Aviasales)."""
import os
from datetime import timedelta

from ..http import fetch_json, polite_pause
from ..model import Offer, iso_day, today

URL = "https://api.travelpayouts.com/aviasales/v3/prices_for_dates"


def parse(js, trip_type):
    out = []
    for r in js.get("data", []) or []:
        o = r.get("origin_airport") or r.get("origin")
        d = r.get("destination_airport") or r.get("destination")
        link = r.get("link")
        link = f"https://www.aviasales.com{link}" if link else ""
        out.append(Offer("travelpayouts", o, d, iso_day(r["departure_at"]), float(r["price"]),
                         trip_type, ret=iso_day(r.get("return_at")) if trip_type == "return" else None,
                         airline=r.get("airline", ""),
                         stops=max(r.get("transfers", 0) or 0, r.get("return_transfers", 0) or 0),
                         link=link))
    return out


def search(cfg, origin, token=None):
    token = token or os.environ.get("TRAVELPAYOUTS_TOKEN")
    if not token:
        print("[travelpayouts] chýba TRAVELPAYOUTS_TOKEN – preskakujem")
        return []
    s = cfg["search"]
    offers = []
    start = today() + timedelta(days=s["min_days_ahead"])
    months = sorted({(start + timedelta(days=30 * i)).strftime("%Y-%m") for i in range(s["months_ahead"])})
    for month in months:
        for tt in s["trip_types"]:
            q = (f"{URL}?origin={origin}&departure_at={month}&sorting=price&direct=false"
                 f"&limit=1000&currency=eur&one_way={'true' if tt == 'oneway' else 'false'}")
            if tt == "return":
                q += f"&return_at={month}"
            try:
                offers += parse(fetch_json(q, headers={"X-Access-Token": token}), tt)
            except Exception as e:  # noqa: BLE001
                print(f"[travelpayouts] {origin} {month} {tt}: {e}")
            polite_pause(0.2, 0.5)
    return [o for o in offers if o.stops <= s["max_stops"]]
