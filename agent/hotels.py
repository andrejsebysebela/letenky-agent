"""Hotelový agent: ku každej výhodnej spiatočnej letenke nájde výhodné ubytovanie
s dobrými recenziami (Google Hotels cez SerpApi), sleduje zmeny cien hotelov
a pre najlepšie balíky spustí prieskum recenzií (agent.research)."""
import json
import os
import statistics
from datetime import date, datetime, timedelta, timezone
from urllib.parse import quote, urlencode

from .http import fetch_json

CACHE = os.path.join(os.path.dirname(__file__), "..", "data", "hotels_cache.json")
SERP = "https://serpapi.com/search.json"


# ---------- cache + rozpočet vyhľadávaní ----------
def load_cache(path=CACHE):
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return {"searches": {}, "budget": {}, "prices": {}}


def save_cache(cache, path=CACHE):
    cutoff = (date.today() - timedelta(days=60)).isoformat()
    cache["searches"] = {k: v for k, v in cache["searches"].items() if v.get("checkout", "9") >= date.today().isoformat()}
    cache["budget"] = {k: v for k, v in cache["budget"].items() if k >= cutoff}
    for k in list(cache["prices"]):
        cache["prices"][k] = {d: p for d, p in cache["prices"][k].items() if d >= cutoff}
        if not cache["prices"][k]:
            del cache["prices"][k]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=0)


def budget_left(cache, hcfg):
    return hcfg.get("daily_search_budget", 8) - cache["budget"].get(date.today().isoformat(), 0)


# ---------- odkazy ----------
def booking_link(city, checkin, checkout, adults, min_score=8):
    q = {"ss": city, "checkin": checkin, "checkout": checkout, "group_adults": adults, "no_rooms": 1,
         "nflt": f"review_score={min_score * 10}", "order": "price"}
    return "https://www.booking.com/searchresults.html?" + urlencode(q)


def google_hotels_link(name_or_city, checkin, checkout):
    return "https://www.google.com/travel/search?q=" + quote(f"{name_or_city} {checkin} {checkout}")


# ---------- vyhľadanie ----------
def parse_serpapi(js):
    out = []
    for p in js.get("properties", []) or []:
        ppn = (p.get("rate_per_night") or {}).get("extracted_lowest")
        total = (p.get("total_rate") or {}).get("extracted_lowest")
        if not ppn or not p.get("overall_rating"):
            continue
        imgs = p.get("images") or []
        out.append({
            "name": p.get("name", ""), "type": p.get("type", "hotel"),
            "rating": float(p["overall_rating"]), "reviews": int(p.get("reviews") or 0),
            "location_rating": p.get("location_rating"), "stars": p.get("extracted_hotel_class"),
            "price_per_night": float(ppn), "price_total": float(total) if total else None,
            "amenities": (p.get("amenities") or [])[:8], "link": p.get("link") or "",
            "img": imgs[0].get("thumbnail", "") if imgs else "",
            "gps": p.get("gps_coordinates"), "token": p.get("property_token", ""),
        })
    return out


def search_serpapi(city, country, checkin, checkout, adults, min_rating, key):
    rating_code = 9 if min_rating >= 4.5 else 8 if min_rating >= 4.0 else 7
    q = {"engine": "google_hotels", "q": f"hotels in {city} {country}".strip(), "check_in_date": checkin,
         "check_out_date": checkout, "adults": adults, "currency": "EUR", "hl": "en", "gl": "sk",
         "rating": rating_code, "sort_by": 3, "api_key": key}
    return parse_serpapi(fetch_json(SERP + "?" + urlencode(q), timeout=40, retries=2))


# ---------- výber: najlepšia hodnota / najlacnejší dobrý / top hodnotenie ----------
def pick(hotels, hcfg, nights):
    good = [h for h in hotels if h["rating"] >= hcfg["min_rating"] and h["reviews"] >= hcfg["min_reviews"]]
    if not good:
        return [], None
    for h in good:
        if not h["price_total"]:
            h["price_total"] = round(h["price_per_night"] * nights, 2)
    med = statistics.median(h["price_per_night"] for h in good)
    for h in good:
        q = min(1.0, max(0.0, (h["rating"] - 3.8) / 1.1))            # kvalita 0–1
        p = min(1.0, max(0.0, 1 - h["price_per_night"] / (2 * med)))  # lacnosť 0–1
        trust = min(1.0, h["reviews"] / 1500)                          # počet recenzií
        h["value_score"] = round(100 * (0.45 * q + 0.45 * p + 0.10 * trust))
        h["vs_median_pct"] = round((h["price_per_night"] / med - 1) * 100)
    picks, seen = [], set()

    def add(h, label):
        if h and h["name"] not in seen:
            seen.add(h["name"])
            picks.append(dict(h, label=label))

    add(max(good, key=lambda h: h["value_score"]), "Najlepšia hodnota")
    add(min(good, key=lambda h: h["price_per_night"]), "Najlacnejší s dobrými recenziami")
    add(max((h for h in good if h["price_per_night"] <= med * 1.3), key=lambda h: (h["rating"], h["reviews"]),
            default=None), "Najlepšie hodnotený za rozumnú cenu")
    return picks, med


def heuristic_research(h, city, median):
    """Krátky prieskum bez AI – z dát, ktoré máme (keď chýba ANTHROPIC_API_KEY)."""
    pros, cons = [], []
    if h["rating"] >= 4.6:
        pros.append(f"výborné hodnotenie {h['rating']}/5")
    elif h["rating"] >= 4.3:
        pros.append(f"veľmi dobré hodnotenie {h['rating']}/5")
    if h["reviews"] >= 1000:
        pros.append(f"spoľahlivé – {h['reviews']} recenzií")
    elif h["reviews"] < 300:
        cons.append(f"menej recenzií ({h['reviews']}), hodnotenie je menej isté")
    if h.get("location_rating"):
        (pros if h["location_rating"] >= 4 else cons).append(f"poloha {h['location_rating']}/5")
    if median and h["price_per_night"] <= median * 0.8:
        pros.append(f"o {abs(h['vs_median_pct'])} % lacnejší ako bežný dobrý hotel v meste")
    if h.get("amenities"):
        pros.append("vybavenie: " + ", ".join(h["amenities"][:4]))
    return {"source": "auto", "score": round(h["rating"] * 2, 1),
            "summary": f"{h['name']} v meste {city}: {h['rating']}/5 z {h['reviews']} recenzií, "
                       f"{h['price_per_night']:.0f} € za noc.",
            "pros": pros, "cons": cons, "red_flags": [], "airport_transfer": "", "tip":
            "Over aktuálne recenzie z posledných 3 mesiacov a či cena obsahuje miestnu daň.", "sources": []}


def attach(scored, cfg, research_fn=None, cache=None, now=None, save=True):
    """Doplní ku kandidátom d['hotels'] a d['package']. Vráti počet nových vyhľadávaní."""
    hcfg = cfg.get("hotels", {})
    if not hcfg.get("enabled"):
        return 0
    key = os.environ.get("SERPAPI_KEY")
    cache = cache if cache is not None else load_cache()
    now = now or datetime.now(timezone.utc)
    today = date.today().isoformat()
    trav = hcfg.get("travelers", 2)
    cands = [d for d in scored if d["trip_type"] == "return" and d.get("ret") and d["continent"] != "??"
             and hcfg["nights_min"] <= (d.get("nights") or 0) <= hcfg["nights_max"]]
    cands.sort(key=lambda d: (-d["score"], d["price"]))
    searches = researched = 0
    rcfg = cfg.get("research", {})
    for d in cands:
        ck = f"{d['dest_city']}|{d['depart']}|{d['ret']}"
        entry = cache["searches"].get(ck)
        fresh = entry and (now - datetime.fromisoformat(entry["at"])) < timedelta(hours=hcfg.get("cache_hours", 24))
        if not fresh and d["is_deal"] and key and searches < hcfg["max_searches_per_run"] and budget_left(cache, hcfg) > 0:
            try:
                found = search_serpapi(d["dest_city"], d["country"], d["depart"], d["ret"], trav, hcfg["min_rating"], key)
                entry = {"at": now.isoformat(), "checkout": d["ret"], "hotels": found}
                cache["searches"][ck] = entry
            except Exception as e:  # noqa: BLE001
                print(f"[hotels] {ck}: {e}")
            searches += 1
            cache["budget"][today] = cache["budget"].get(today, 0) + 1
        if not entry:
            # bez dát aspoň odkazy s vyplnenými dátumami a filtrom hodnotenia
            d["hotel_links"] = [{"name": "Booking.com (hodnotenie 8+)",
                                 "url": booking_link(d["dest_city"], d["depart"], d["ret"], trav)},
                                {"name": "Google Hotels", "url": google_hotels_link(f"hotels in {d['dest_city']}", d["depart"], d["ret"])}]
            continue
        picks, med = pick(entry["hotels"], hcfg, d["nights"])
        if not picks:
            continue
        cap = hcfg.get("max_per_night", {}).get(d["continent"])
        for h in picks:
            pk = f"{h['name']}|{d['depart']}|{d['ret']}"
            hist = cache["prices"].setdefault(pk, {})
            prev = [p for day, p in sorted(hist.items()) if day < today]
            h["prev_price_per_night"] = prev[-1] if prev else None
            h["change_pct"] = round((h["price_per_night"] / prev[-1] - 1) * 100) if prev else None
            hist[today] = h["price_per_night"]
            h["is_deal"] = bool((cap and h["price_per_night"] <= cap) or h["vs_median_pct"] <= -25
                                or (h["change_pct"] is not None and h["change_pct"] <= -15))
            h["links"] = [x for x in [
                {"name": "Web hotela / ponuka", "url": h["link"]} if h["link"] else None,
                {"name": "Google Hotels", "url": google_hotels_link(h["name"], d["depart"], d["ret"])},
                {"name": "Booking.com", "url": booking_link(h["name"] + " " + d["dest_city"], d["depart"], d["ret"], trav)},
            ] if x]
            # prieskum: AI pre najlepšiu voľbu najlepších balíkov, inak automatický
            rk = f"{h['name']}|{d['dest_city']}"
            r = cache.setdefault("research", {}).get(rk)
            if r and (now - datetime.fromisoformat(r["at"])).days >= rcfg.get("cache_days", 14):
                r = None
            if (not r and research_fn and h is picks[0] and d["is_deal"]
                    and researched < rcfg.get("max_per_run", 3)):
                researched += 1
                try:
                    res = research_fn(h, d, cfg)
                    if res:
                        r = {"at": now.isoformat(), "data": res}
                        cache["research"][rk] = r
                except Exception as e:  # noqa: BLE001
                    print(f"[research] {rk}: {e}")
            h["research"] = r["data"] if r else heuristic_research(h, d["dest_city"], med)
        best = picks[0]
        flight_total = round(d["price"] * trav, 2)
        d["hotels"] = picks
        d["hotel_median_per_night"] = med
        d["package"] = {"travelers": trav, "flight_total": flight_total, "hotel_total": best["price_total"],
                        "total": round(flight_total + best["price_total"], 2),
                        "per_person": round((flight_total + best["price_total"]) / trav, 2),
                        "hotel": best["name"]}
        d["hotel_links"] = [{"name": "Booking.com (hodnotenie 8+)", "url": booking_link(d["dest_city"], d["depart"], d["ret"], trav)}]
        if best["is_deal"] and d["is_deal"]:
            d["tags"] = sorted(set(d["tags"]) | {"let+hotel"})
            d["reasons"].append(f"výhodný hotel {best['name']} {best['rating']}/5 za {best['price_per_night']:.0f} €/noc")
    if save:
        save_cache(cache)
    return searches
