"""Hlavný beh agenta:  python -m agent.run [--dry-run] [--demo] [--no-notify]

1. stiahne ceny zo všetkých zdrojov pre každé letisko odletu
2. dopočíta 'positioning' kombinácie cez huby
3. ohodnotí ponuky (hranice podľa kontinentu, pokles voči histórii, €/km)
4. zapíše docs/data/deals.json pre web a pošle upozornenia na mobil
"""
import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone

from . import deals as D
from . import geo, hotels, images, notify, research
from .sources import google_flights, rss, ryanair, travelpayouts, wizzair

ROOT = os.path.join(os.path.dirname(__file__), "..")
CONFIG = os.path.join(ROOT, "config.json")
OUT = os.path.join(ROOT, "docs", "data", "deals.json")


def load_config(path=CONFIG):
    with open(path, encoding="utf-8") as f:
        cfg = json.load(f)
    groups = cfg.get("origin_groups") or [{"name": o, "airports": [o]} for o in cfg.get("origins", [])]
    cfg["origin_groups"] = groups
    seen = []
    for g in groups:
        for a in g["airports"]:
            if a not in seen:
                seen.append(a.upper())
    cfg["origins"] = seen
    return cfg


def save_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def collect(cfg):
    src, origins = cfg["sources"], cfg["origins"]
    offers, stats = [], {}

    def add(name, lst):
        stats[name] = stats.get(name, 0) + len(lst)
        offers.extend(lst)

    for o in origins:
        if src["ryanair"]["enabled"]:
            add("ryanair", ryanair.search(cfg, o))
        if src["wizzair"]["enabled"] and "oneway" in cfg["search"]["trip_types"]:
            add("wizzair", wizzair.search(cfg, o))
        if src["travelpayouts"]["enabled"]:
            add("travelpayouts", travelpayouts.search(cfg, o))
    if src["google_flights"]["enabled"]:
        add("google", google_flights.search(cfg))

    hub_offers = []
    if cfg["positioning"]["enabled"] and src["travelpayouts"]["enabled"] and os.environ.get("TRAVELPAYOUTS_TOKEN"):
        for h in cfg["positioning"]["hubs"]:
            if h not in origins:
                hub_offers += travelpayouts.search(cfg, h)
        stats["hub_offers"] = len(hub_offers)
    rss_hits = rss.search(cfg) if src["rss"]["enabled"] else []
    stats["rss"] = len(rss_hits)
    return offers, hub_offers, rss_hits, stats


def apply_destinations(scored, cfg):
    """Cieľové krajiny z config.json → destinations. 'only' = iba tieto krajiny
    (rebríček aj upozornenia), 'prefer' = +10 bodov a štítok."""
    dcfg = cfg.get("destinations") or {}
    countries = {c.upper() for c in dcfg.get("countries", []) if c}
    if not countries:
        return scored
    if dcfg.get("mode", "only") == "only":
        return [d for d in scored if d["country"] in countries]
    for d in scored:
        if d["country"] in countries:
            d["score"] = min(100, d["score"] + 10)
            d["tags"] = sorted(set(d["tags"]) | {"tvoja krajina"})
            d["is_deal"] = d["score"] >= cfg["deal_rules"]["min_score_to_notify"]
    return scored


def process(cfg, offers, hub_offers, rss_hits, hist, per_day_fn=None):
    tt = set(cfg["search"].get("trip_types") or ["oneway", "return"])
    offers = [o for o in D.filter_window(D.dedupe(offers), cfg) if o.trip_type in tt]
    best = D.best_per_route(offers)
    if hub_offers and per_day_fn:
        hub_offers = D.filter_window(D.dedupe(hub_offers), cfg)
        combos = D.build_combos(cfg, cfg["origins"], hub_offers, best, per_day_fn)
        combos = [c for c in combos if c.trip_type in tt]
        for key, c in D.best_per_route(combos).items():
            best.setdefault("combo:" + key, c)
    scored = [D.score_offer(o, cfg, hist) for o in best.values()]
    scored = apply_destinations(scored, cfg)
    scored.sort(key=lambda d: (-d["score"], d["price"]))
    D.update_history(hist, {k: v for k, v in best.items() if not k.startswith("combo:")})
    return scored


def build_output(cfg, scored, rss_hits, stats, started):
    continents = {}
    for d in scored:
        c = continents.setdefault(d["continent"], {"count": 0, "deals": 0, "cheapest": None})
        c["count"] += 1
        c["deals"] += d["is_deal"]
        if c["cheapest"] is None or d["price"] < c["cheapest"]:
            c["cheapest"] = d["price"]
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "duration_s": round(time.time() - started, 1),
        "origins": [{"code": o, **{k: v for k, v in geo.info(o).items() if k in ("city", "country")}}
                    for o in cfg["origins"]],
        "thresholds": cfg["thresholds"],
        "groups": cfg["origin_groups"],
        "travelers": cfg.get("hotels", {}).get("travelers", 2),
        "booking_windows": cfg.get("booking_windows", D.DEFAULT_WINDOWS),
        "config": {**{k: cfg[k] for k in ("origin_groups", "thresholds") if k in cfg},
                   "hotels": {k: cfg.get("hotels", {}).get(k) for k in ("enabled", "travelers", "min_rating", "min_reviews")},
                   "destinations": cfg.get("destinations", {"countries": [], "mode": "only"}),
                   "search": {"trip_types": cfg["search"]["trip_types"]}},
        "stats": stats,
        "continents": continents,
        "offers": scored[:1500],
        "news": rss_hits[:60],
    }


def demo_data(cfg):
    """Syntetické dáta na vyskúšanie webu bez internetu. Označené ako DEMO."""
    import random
    from datetime import timedelta

    from .model import Offer, google_link, today
    random.seed(7)
    dests = {"STN": 18, "BGY": 15, "BCN": 35, "CRL": 12, "MLA": 30, "ATH": 45, "TFS": 70, "PMO": 25,
             "OPO": 40, "DUB": 28, "CPH": 38, "OSL": 33, "RAK": 55, "HRG": 120, "TLV": 80, "DXB": 210,
             "BKK": 390, "NRT": 520, "LIS": 45, "FCO": 25, "MAD": 40, "JFK": 330, "MIA": 410, "CUN": 470, "GRU": 560, "EZE": 690,
             "SYD": 780, "CPT": 520, "ZNZ": 430, "DPS": 560, "MLE": 450, "SJO": 520, "KEF": 60}
    offers = []
    for o in cfg["origins"]:
        for d, base in dests.items():
            for tt in cfg["search"]["trip_types"]:
                if random.random() < 0.35:
                    continue
                dep = today() + timedelta(days=random.randint(5, 170))
                ret = dep + timedelta(days=random.randint(2, 12)) if tt == "return" else None
                p = round(base * (1.8 if tt == "return" else 1) * random.uniform(0.45, 1.6), 0)
                src = "ryanair" if base < 60 and random.random() < .6 else random.choice(["travelpayouts", "wizzair", "google"])
                offers.append(Offer(src, o, d, dep.isoformat(), p, tt, ret=ret.isoformat() if ret else None,
                                    airline={"ryanair": "Ryanair", "wizzair": "Wizz Air"}.get(src, random.choice(["Emirates", "Turkish", "LOT", "Qatar", "Lufthansa"])),
                                    stops=0 if base < 100 else random.choice([0, 1, 1, 2]),
                                    link=google_link(o, d, dep.isoformat(), ret.isoformat() if ret else None)))
    news = [{"title": "DEMO: Vienna to Bangkok, Thailand from €329 roundtrip", "link": "https://example.com/1",
             "source": "demo", "date": "", "error_fare": False, "price_eur": 329},
            {"title": "DEMO: ERROR FARE – Budapest to New York €199 roundtrip", "link": "https://example.com/2",
             "source": "demo", "date": "", "error_fare": True, "price_eur": 199}]
    return offers, news


def demo_history(offers):
    import random
    from datetime import timedelta

    from .model import today
    random.seed(11)
    hist = {}
    for o in offers:
        if random.random() < 0.25:
            continue
        base = o.price * random.uniform(0.9, 1.5)
        h = hist.setdefault(o.key, {})
        for i in range(21, 0, -1):
            base *= random.uniform(0.94, 1.06)
            h[(today() - timedelta(days=i)).isoformat()] = round(base, 0)
    return hist


def demo_hotels(scored, cfg):
    """Ukážkové (vymyslené) hotely pre web – mená sú zámerne fiktívne."""
    import random
    random.seed(5)
    trav = cfg["hotels"]["travelers"]
    words = ["Azul", "Harbor", "Garden", "Old Town", "Riverside", "Plaza", "Sunset", "Cedar", "Atrium"]
    for d in scored:
        if d["trip_type"] != "return" or not d.get("nights") or not d["is_deal"] or random.random() < 0.35:
            continue
        base = {"EU": 70, "AF": 55, "AS": 45, "NA": 120, "SA": 60, "OC": 115}.get(d["continent"], 80)
        picks = []
        names = random.sample(words, 3)
        for label in ("Najlepšia hodnota", "Najlacnejší s dobrými recenziami", "Najlepšie hodnotený za rozumnú cenu"):
            ppn = round(base * random.uniform(0.55, 1.2))
            rating = round(random.uniform(4.2, 4.8), 1)
            reviews = random.randint(180, 4200)
            ch = random.choice([None, None, -18, -9, 6])
            picks.append({"name": f"Hotel {names[len(picks)]} {d['dest_city']} (ukážka)", "label": label,
                          "rating": rating, "reviews": reviews, "location_rating": round(random.uniform(3.8, 4.9), 1),
                          "stars": random.choice([3, 3, 4]), "price_per_night": ppn, "price_total": ppn * d["nights"],
                          "vs_median_pct": random.randint(-35, 10), "value_score": random.randint(60, 92),
                          "change_pct": ch, "prev_price_per_night": round(ppn / (1 + ch / 100)) if ch else None,
                          "is_deal": True, "img": "", "amenities": ["Free Wi-Fi", "Breakfast", "Air conditioning"],
                          "links": [{"name": "Google Hotels", "url": hotels.google_hotels_link("hotels in " + d["dest_city"], d["depart"], d["ret"])},
                                    {"name": "Booking.com", "url": hotels.booking_link(d["dest_city"], d["depart"], d["ret"], trav)}],
                          "research": {"source": "demo", "score": round(rating * 2 - random.uniform(0.3, 1.2), 1),
                                       "summary": "Ukážkový prieskum. Po nasadení tu bude súhrn skutočných recenzií, ktoré agent nájde na webe.",
                                       "pros": ["čisté izby a ochotný personál", "10 minút pešo do centra", "dobré raňajky"],
                                       "cons": ["menšie izby", "hluk z ulice v izbách do ulice"], "red_flags": [],
                                       "airport_transfer": "Metro alebo autobus z letiska približne 30 minút, okolo 2 €.",
                                       "tip": "Pri priamej rezervácii býva o niečo lacnejšie; mestská daň sa platí na mieste.",
                                       "sources": []}})
        # popisy podľa skutočných čísel (ako v ostrom režime)
        cheap = min(picks, key=lambda h: h["price_per_night"])
        top = max(picks, key=lambda h: h["rating"])
        rest = [h for h in picks if h is not cheap and h is not top]
        first = rest[0] if rest else top
        first["label"] = "Najlepšia hodnota"
        cheap["label"] = "Najlacnejší s dobrými recenziami" if cheap is not first else cheap["label"]
        if top is not first:
            top["label"] = "Najlepšie hodnotený za rozumnú cenu"
        picks = [first] + [h for h in (cheap, top) if h is not first]
        picks = [h for i, h in enumerate(picks) if h not in picks[:i]]
        best = picks[0]
        ft = d["price"] * trav
        d["hotels"] = picks
        d["package"] = {"travelers": trav, "flight_total": ft, "hotel_total": best["price_total"],
                        "total": ft + best["price_total"], "per_person": round((ft + best["price_total"]) / trav, 2),
                        "hotel": best["name"]}
        d["hotel_links"] = [{"name": "Booking.com (hodnotenie 8+)", "url": hotels.booking_link(d["dest_city"], d["depart"], d["ret"], trav)}]
        d["tags"] = sorted(set(d["tags"]) | {"let+hotel"})


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="nič neposiela, len vypíše")
    ap.add_argument("--no-notify", action="store_true")
    ap.add_argument("--demo", action="store_true", help="syntetické dáta (test webu)")
    args = ap.parse_args(argv)

    started = time.time()
    cfg = load_config()
    hist = D.load_history()
    state = notify.load_state()

    if args.demo:
        offers, rss_hits = demo_data(cfg)
        hist = demo_history(offers)
        hub_offers, stats = [], {"demo": len(offers)}
        per_day = None
    else:
        offers, hub_offers, rss_hits, stats = collect(cfg)
        per_day = ryanair.cheapest_per_day

    scored = process(cfg, offers, hub_offers, rss_hits, hist, per_day)
    if args.demo:
        demo_hotels(scored, cfg)
    else:
        n = hotels.attach(scored, cfg, research.research_hotel)
        stats["hotel_searches"] = n
    if not args.demo:
        # fotky pre najlepšie ponuky v každej skupine letísk
        top = []
        for g in cfg["origin_groups"]:
            top += [d for d in scored if d["origin"] in g["airports"]][:12]
        images.attach(top)
    out = build_output(cfg, scored, rss_hits, stats, started)
    if args.demo:
        out["demo"] = True
    save_json(OUT, out)
    if not args.demo:
        save_json(D.HIST, hist)

    print(f"Ponúk: {len(scored)} | výhodných: {sum(d['is_deal'] for d in scored)} | zdroje: {stats}")
    if not args.no_notify and not args.demo:
        n = notify.dispatch(scored, rss_hits, cfg, state, dry_run=args.dry_run)
        if not args.dry_run:
            save_json(notify.STATE, state)
        print(f"Upozornení: {n}")
    if not scored and not args.demo:
        print("VAROVANIE: žiadne ponuky – zdroje mohli zlyhať", file=sys.stderr)


if __name__ == "__main__":
    main()
