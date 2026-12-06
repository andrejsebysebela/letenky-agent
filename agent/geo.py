"""Letiská → mesto, krajina, kontinent, súradnice. Dáta z OurAirports (verejné)."""
import csv
import io
import json
import math
import os

from .http import fetch

CACHE = os.path.join(os.path.dirname(__file__), "..", "data", "airports.json")
OURAIRPORTS = "https://davidmegginson.github.io/ourairports-data/airports.csv"

CONTINENT_NAMES = {
    "EU": "Európa", "AF": "Afrika", "AS": "Ázia", "NA": "Severná Amerika",
    "SA": "Južná Amerika", "OC": "Oceánia", "AN": "Antarktída",
}

# Mestské kódy (Travelpayouts/Aviasales ich často vracia) → hlavné letisko
CITY_CODES = {
    "LON": "LHR", "PAR": "CDG", "NYC": "JFK", "ROM": "FCO", "MIL": "MXP", "TYO": "NRT",
    "BER": "BER", "MOW": "SVO", "STO": "ARN", "OSL": "OSL", "BUH": "OTP", "WAS": "IAD",
    "CHI": "ORD", "SEL": "ICN", "BJS": "PEK", "SHA": "PVG", "OSA": "KIX", "REK": "KEF",
    "IST": "IST", "BKK": "BKK", "DXB": "DXB", "SAO": "GRU", "RIO": "GIG", "BUE": "EZE",
    "TCI": "TFS", "YTO": "YYZ", "YMQ": "YUL", "JKT": "CGK", "VCE": "VCE", "BRU": "BRU",
}

# Malý záložný zoznam, ak by sa OurAirports nepodarilo stiahnuť
FALLBACK = {
    "BTS": ("Bratislava", "SK", "EU", 48.17, 17.21), "VIE": ("Vienna", "AT", "EU", 48.11, 16.57),
    "BUD": ("Budapest", "HU", "EU", 47.43, 19.26), "KSC": ("Košice", "SK", "EU", 48.66, 21.24),
    "PRG": ("Prague", "CZ", "EU", 50.10, 14.26), "KRK": ("Kraków", "PL", "EU", 50.08, 19.78),
    "STN": ("London", "GB", "EU", 51.88, 0.24), "BKK": ("Bangkok", "TH", "AS", 13.69, 100.75),
    "JFK": ("New York", "US", "NA", 40.64, -73.78), "DXB": ("Dubai", "AE", "AS", 25.25, 55.36),
}

_DB = None


def _build_from_ourairports():
    text = fetch(OURAIRPORTS, timeout=60)
    db = {}
    for row in csv.DictReader(io.StringIO(text)):
        code = (row.get("iata_code") or "").strip()
        if len(code) != 3 or row["type"] not in ("large_airport", "medium_airport", "small_airport"):
            continue
        prev = db.get(code)
        rank = {"large_airport": 3, "medium_airport": 2, "small_airport": 1}[row["type"]]
        if prev and prev[5] >= rank:
            continue
        db[code] = [row.get("municipality") or row["name"], row["iso_country"], row["continent"],
                    round(float(row["latitude_deg"]), 3), round(float(row["longitude_deg"]), 3), rank]
    return db


def load():
    global _DB
    if _DB is not None:
        return _DB
    if os.path.exists(CACHE):
        with open(CACHE, encoding="utf-8") as f:
            _DB = json.load(f)
        return _DB
    try:
        _DB = _build_from_ourairports()
        os.makedirs(os.path.dirname(CACHE), exist_ok=True)
        with open(CACHE, "w", encoding="utf-8") as f:
            json.dump(_DB, f, separators=(",", ":"), ensure_ascii=False)
    except Exception as e:  # noqa: BLE001
        print(f"[geo] OurAirports nedostupné ({e}), používam záložný zoznam")
        _DB = {k: list(v) + [3] for k, v in FALLBACK.items()}
    return _DB


def info(code):
    code = CITY_CODES.get(code, code) if code not in load() else code
    rec = load().get(code)
    if not rec:
        return {"code": code, "city": code, "country": "", "continent": "??", "lat": None, "lon": None}
    return {"code": code, "city": rec[0], "country": rec[1], "continent": rec[2], "lat": rec[3], "lon": rec[4]}


def distance_km(a, b):
    ia, ib = info(a), info(b)
    if ia["lat"] is None or ib["lat"] is None:
        return None
    p1, p2 = math.radians(ia["lat"]), math.radians(ib["lat"])
    dp = p2 - p1
    dl = math.radians(ib["lon"] - ia["lon"])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return round(2 * 6371 * math.asin(math.sqrt(h)))
