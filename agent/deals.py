"""Mozog agenta: dedup, história cien, skóre výhodnosti, 'positioning' kombinácie."""
import json
import os
import statistics
from collections import defaultdict
from datetime import date, timedelta

from . import geo
from .model import Offer, buy_links, today

HIST = os.path.join(os.path.dirname(__file__), "..", "data", "history.json")


# ---------- história ----------
def load_history(path=HIST):
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return {}


def update_history(hist, best_by_key, keep_days=120, day=None):
    day = (day or today()).isoformat()
    cutoff = (date.fromisoformat(day) - timedelta(days=keep_days)).isoformat()
    for key, off in best_by_key.items():
        h = hist.setdefault(key, {})
        h[day] = min(h.get(day, off.price), off.price)
    for key in list(hist):
        hist[key] = {d: p for d, p in hist[key].items() if d >= cutoff}
        if not hist[key]:
            del hist[key]
    return hist


def series(hist, key, day=None, n=30):
    """Posledných n denných miním trasy PRED dneškom: [[deň, cena], ...]."""
    day = (day or today()).isoformat()
    return [[d, p] for d, p in sorted(hist.get(key, {}).items()) if d < day][-n:]


# Európa 3–8 týždňov, exotika 2–4 mesiace pred odletom (analýza 1 953 akciových leteniek, 2026)
DEFAULT_WINDOWS = {"EU": [21, 56], "AF": [60, 120], "AS": [60, 120], "NA": [60, 120],
                   "SA": [60, 120], "OC": [60, 120]}
TOO_EARLY = {"EU": 270}  # ostatné kontinenty 365 dní
CHEAP_MONTHS, PEAK_MONTHS = {4, 5, 9, 10}, {8, 12}
_SEASONS = None


def best_months(country):
    global _SEASONS
    if _SEASONS is None:
        path = os.path.join(os.path.dirname(__file__), "..", "data", "seasons.json")
        try:
            with open(path, encoding="utf-8") as f:
                _SEASONS = json.load(f)
        except OSError:
            _SEASONS = {}
    return _SEASONS.get(country) or []


def holiday(d):
    """Vianoce a Silvester alebo letné prázdniny: ceny vyššie, ponuky sa rýchlo míňajú."""
    if (d.month == 12 and d.day >= 18) or (d.month == 1 and d.day <= 6):
        return "Vianoce a Silvester"
    if d.month in (7, 8):
        return "letné prázdniny"
    return None


def advice(off, cont, cfg, ser, med):
    """Odporúčanie kedy kúpiť. Vracia dict(action, label, reason, window, buy_from).
    Logika z praxe: ceny nízkonákladoviek rastú posledné ~3 týždne pred odletom,
    diaľkové lety bývajú najlacnejšie 2–7 mesiacov vopred; cena pri historickom
    minime alebo prudký pokles = kúpiť hneď."""
    lo, hi = cfg.get("booking_windows", {}).get(cont) or DEFAULT_WINDOWS.get(cont, [30, 120])
    days = (date.fromisoformat(off.depart) - today()).days
    prices = [p for _, p in ser]
    hmin = min(prices) if prices else None
    trend = None
    if len(prices) >= 3:
        trend = "down" if prices[-1] < prices[-3] * 0.97 else "up" if prices[-1] > prices[-3] * 1.03 else "flat"
    res = {"window": [lo, hi], "days_to_departure": days, "trend": trend}

    def out(action, label, reason, **kw):
        res.update(action=action, label=label, reason=reason, **kw)
        return res

    if "error_fare" in off.tags:
        return out("buy", "Kúpiť hneď", "Pravdepodobne chybná cena – zvyčajne zmizne do pár hodín.")
    thr = cfg.get("thresholds", {}).get(cont, {}).get(off.trip_type)
    if thr and off.price <= thr * 0.6:
        return out("buy", "Kúpiť hneď", f"Mimoriadne nízka cena – menej ako 60 % tvojej hranice {thr} €.")
    if hmin is not None and len(prices) >= 4 and off.price <= hmin * 1.02:
        return out("buy", "Kúpiť hneď", f"Najnižšia cena za posledných {len(prices)} meraní.")
    if med and off.price <= med * 0.8:
        return out("buy", "Kúpiť hneď", f"O {round((1 - off.price / med) * 100)} % pod bežnou cenou {med:.0f} €.")
    if days > TOO_EARLY.get(cont, 365):
        start = date.fromisoformat(off.depart) - timedelta(days=hi)
        return out("wait", "Počkať", f"Príliš skoro, takto dopredu je letenka v priemere o 36 % drahšia. Kupuj {lo}–{hi} dní pred odletom, teda od {start.strftime('%d. %m.')}.",
                   buy_from=start.isoformat())
    hol = holiday(date.fromisoformat(off.depart))
    if hol and (not med or off.price <= med) and (not thr or off.price <= thr):
        return out("buy", "Kúpiť hneď", f"Odlet cez {hol}: ponuky miznú a lepšia cena väčšinou nepríde. Ber prvú, ktorá ti dáva zmysel.")
    if days < lo:
        return out("buy" if (not med or off.price <= med) else "soon", "Kúpiť čoskoro",
                   f"Do odletu {days} dní – v tomto období ceny už väčšinou len rastú"
                   + (", posledný týždeň v priemere o 59 %." if days <= 7 else "."))
    if days > hi and (not med or off.price >= med * 0.95):
        start = date.fromisoformat(off.depart) - timedelta(days=hi)
        return out("wait", "Počkať", f"Ideálne je kupovať {lo}–{hi} dní pred odletom, teda od {start.strftime('%d. %m.')}.",
                   buy_from=start.isoformat())
    if trend == "down":
        return out("watch", "Sledovať", "Cena posledné dni klesá – oplatí sa chvíľu počkať, agent dá vedieť.")
    if not med or off.price <= med:
        return out("buy", "Dobrá cena", f"Si v ideálnom okne ({lo}–{hi} dní pred odletom) a cena je pod priemerom.")
    return out("watch", "Sledovať", f"Cena je nad bežnou úrovňou ({med:.0f} €). Agent ti dá vedieť, keď klesne.")


def baseline(hist, key, day=None):
    day = (day or today()).isoformat()
    vals = [p for d, p in hist.get(key, {}).items() if d < day]
    return (statistics.median(vals), len(vals)) if vals else (None, 0)


# ---------- skóre ----------
def _ratio_score(ratio):
    """ratio = cena/hranica. 1.0 → 70 b., 0.5 → 100 b., 2.0 → 0 b."""
    if ratio <= 1:
        return min(100.0, 70 + 30 * (1 - ratio) / 0.5)
    return max(0.0, 70 - 70 * (ratio - 1))


def score_offer(off, cfg, hist):
    rules, th = cfg["deal_rules"], cfg["thresholds"]
    gi = geo.info(off.dest)
    dist = geo.distance_km(off.origin, off.dest)
    legs = 2 if off.trip_type == "return" else 1
    epk = round(off.price / (dist * legs) * 100, 2) if dist else None
    med, n = baseline(hist, off.key)
    drop = round((med - off.price) / med * 100, 1) if med else None

    parts, reasons = {}, []
    cont = gi["continent"]
    if cont in th:
        thr = th[cont][off.trip_type]
        parts["threshold"] = _ratio_score(off.price / thr)
        if off.price <= thr:
            reasons.append(f"pod hranicou {thr} € pre {geo.CONTINENT_NAMES.get(cont, cont)}")
    if med and n >= rules["min_history_samples"] and drop is not None:
        parts["drop"] = max(0.0, min(100.0, 70 * drop / rules["drop_vs_median_pct"]))
        if drop >= rules["drop_vs_median_pct"]:
            reasons.append(f"o {drop:.0f} % lacnejšie ako bežne ({med:.0f} €)")
    if epk is not None and dist and dist >= 1500:
        parts["per_km"] = _ratio_score(epk / rules["max_eur_per_100km"])
        if epk <= rules["max_eur_per_100km"]:
            reasons.append(f"{epk} € / 100 km")
    score = round(max(parts.values()) if parts else 0)
    if "error_fare" in off.tags:
        score = max(score, 95)

    tags = set(off.tags)
    d0 = date.fromisoformat(off.depart)
    if off.stops == 0:
        tags.add("priamy")
    if (d0 - today()).days <= 14:
        tags.add("last-minute")
    if off.ret and d0.weekday() in (3, 4, 5) and 1 <= (off.nights or 0) <= 3:
        tags.add("víkend")
    bm = best_months(gi["country"])
    if d0.month in bm:
        tags.add("ideálna sezóna")
    if d0.month in CHEAP_MONTHS:
        tags.add("mimosezóna")
    if holiday(d0):
        tags.add("sviatky")

    ser = series(hist, off.key)
    prev = ser[-1][1] if ser else None
    change = round(off.price - prev, 2) if prev else None
    d = off.to_dict()
    d.update(prev_price=prev, change_eur=change,
             change_pct=round(change / prev * 100, 1) if prev else None,
             history=ser, advice=advice(off, cont, cfg, ser, med), links=buy_links(off),
             days_to_departure=(d0 - today()).days,origin_city=geo.info(off.origin)["city"], dest_city=gi["city"], country=gi["country"],
             continent=cont, distance_km=dist, eur_per_100km=epk, median=med, history_n=n,
             drop_pct=drop, score=score, reasons=reasons, tags=sorted(tags), best_months=bm,
             is_deal=score >= rules["min_score_to_notify"])
    # prudký pokles oproti poslednému meraniu = tiež zaujímavé
    drop_last = rules.get("drop_vs_last_pct", 20)
    if d["change_pct"] is not None and d["change_pct"] <= -drop_last:
        d["reasons"].append(f"zlacnela o {abs(d['change_eur']):.0f} € od posledného merania")
        d["score"] = max(d["score"], rules["min_score_to_notify"] + 2)
        d["is_deal"] = True
        d["tags"].append("zlacnela")
    return d


# ---------- spracovanie ----------
def dedupe(offers):
    """Najlacnejšia ponuka pre každý (trasa, dátumy)."""
    best = {}
    for o in offers:
        if not o.origin or not o.dest or o.origin == o.dest or o.price <= 0:
            continue
        if o.uid not in best or o.price < best[o.uid].price:
            best[o.uid] = o
    return list(best.values())


def best_per_route(offers):
    """Pre rebríček: najlacnejší termín pre každú trasu + zoznam ďalších lacných dátumov."""
    groups = defaultdict(list)
    for o in offers:
        groups[o.key].append(o)
    result = {}
    for key, lst in groups.items():
        lst.sort(key=lambda x: x.price)
        top = lst[0]
        top.alt_dates = [{"depart": x.depart, "ret": x.ret, "price": x.price, "link": x.link} for x in lst[1:6]]
        result[key] = top
    return result


def filter_window(offers, cfg):
    s = cfg["search"]
    lo = today() + timedelta(days=s["min_days_ahead"])
    out = []
    for o in offers:
        try:
            d = date.fromisoformat(o.depart)
        except (TypeError, ValueError):
            continue
        if d < lo:
            continue
        if o.trip_type == "return" and o.nights is not None and not (
                s["return_nights_min"] <= o.nights <= s["return_nights_max"]):
            continue
        out.append(o)
    return out


# ---------- positioning (lacný let do hubu + diaľkový let z hubu) ----------
def build_combos(cfg, user_origins, hub_offers, direct_best, per_day_fn, max_candidates=15):
    """hub_offers: ponuky z hubov (napr. BGY→JFK). per_day_fn(o, d, 'YYYY-MM') → {deň: cena}.
    Vráti Offer(source='combo') ak kombinácia vyjde lacnejšie než priamy let z domova."""
    pcfg = cfg["positioning"]
    cands = [o for o in hub_offers if geo.info(o.dest)["continent"] not in ("EU", "??")]
    cands.sort(key=lambda o: o.price)
    cache, combos = {}, []

    def prices(o, d, month):
        k = (o, d, month)
        if k not in cache:
            try:
                cache[k] = per_day_fn(o, d, month)
            except Exception as e:  # noqa: BLE001
                print(f"[combo] {o}-{d} {month}: {e}")
                cache[k] = {}
        return cache[k]

    for L in cands[:max_candidates]:
        for O in user_origins:
            if O == L.origin:
                continue
            dep = date.fromisoformat(L.depart)
            # odlet do hubu deň vopred (bezpečnejšie pri samostatných letenkách)
            days = [dep - timedelta(days=1)]
            if pcfg.get("min_layover_hours", 5) <= 6:
                days.append(dep)
            outs = [(prices(O, L.origin, d.strftime("%Y-%m")).get(d.isoformat()), d) for d in days]
            outs = [x for x in outs if x[0]]
            if not outs:
                continue
            out_p, out_d = min(outs)
            back_p, back_d = 0.0, None
            if L.ret:
                r = date.fromisoformat(L.ret)
                backs = [(prices(L.origin, O, d.strftime("%Y-%m")).get(d.isoformat()), d)
                         for d in (r, r + timedelta(days=1))]
                backs = [x for x in backs if x[0]]
                if not backs:
                    continue
                back_p, back_d = min(backs)
            total = round(out_p + L.price + back_p, 2)
            direct = direct_best.get(f"{O}-{L.dest}-{L.trip_type}")
            if direct and total >= direct.price * 0.85:
                continue
            note = (f"{O}→{L.origin} {out_d} ({out_p:.0f} €) + {L.origin}→{L.dest} {L.depart}"
                    f" ({L.price:.0f} €)" + (f" + {L.origin}→{O} {back_d} ({back_p:.0f} €)" if back_d else ""))
            if direct:
                note += f" | priamo z {O}: {direct.price:.0f} €"
            combos.append(Offer("combo", O, L.dest, out_d.isoformat(), total, L.trip_type,
                                ret=(back_d.isoformat() if back_d else None), airline=f"Ryanair + {L.airline}",
                                stops=L.stops + 1, link=L.link, tags=["self-transfer", f"cez {L.origin}"],
                                note=note))
    return combos
