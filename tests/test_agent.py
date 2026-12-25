import json
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from agent import deals as D  # noqa: E402
from agent import notify  # noqa: E402
from agent.model import Offer, today  # noqa: E402
from agent.run import load_config, process  # noqa: E402
from agent.sources import rss, ryanair, travelpayouts, wizzair  # noqa: E402

CFG = load_config()
day = lambda n: (today() + timedelta(days=n)).isoformat()  # noqa: E731


def ap(code):
    return {"iataCode": code, "name": code, "city": {"name": code}}


class Sources(unittest.TestCase):
    def test_ryanair_oneway_and_return(self):
        js = {"fares": [{"outbound": {"departureAirport": ap("BTS"), "arrivalAirport": ap("STN"),
                                      "departureDate": day(20) + "T06:00:00", "flightNumber": "FR1",
                                      "price": {"value": 14.99, "currencyCode": "EUR"}}}]}
        o = ryanair.parse_oneway(js)[0]
        self.assertEqual((o.origin, o.dest, o.price, o.trip_type), ("BTS", "STN", 14.99, "oneway"))
        self.assertIn("originIata=BTS", o.link)
        js = {"fares": [{"outbound": {"departureAirport": ap("BTS"), "arrivalAirport": ap("BGY"),
                                      "departureDate": day(20) + "T06:00:00", "price": {"value": 10}},
                         "inbound": {"departureDate": day(24) + "T09:00:00", "price": {"value": 12}},
                         "summary": {"price": {"value": 22}}}]}
        r = ryanair.parse_return(js)[0]
        self.assertEqual((r.price, r.nights), (22.0, 4))

    def test_wizz_converts_currency(self):
        js = {"outboundFlights": [{"departureStation": "BUD", "arrivalStation": "LTN",
                                   "departureDate": day(30) + "T00:00:00",
                                   "price": {"amount": 8000, "currencyCode": "HUF"}}]}
        o = wizzair.parse_timetable(js)[0]
        self.assertTrue(10 < o.price < 40)

    def test_travelpayouts(self):
        js = {"data": [{"origin": "VIE", "destination": "BKK", "origin_airport": "VIE", "destination_airport": "BKK",
                        "price": 389, "airline": "QR", "departure_at": day(60) + "T10:00:00+01:00",
                        "return_at": day(72) + "T10:00:00+07:00", "transfers": 1, "return_transfers": 1,
                        "link": "/search/VIE1212BKK2412"}]}
        o = travelpayouts.parse(js, "return")[0]
        self.assertEqual((o.dest, o.stops, o.nights), ("BKK", 1, 12))
        self.assertTrue(o.link.startswith("https://www.aviasales.com/"))

    def test_rss(self):
        xml = """<rss><channel><item><title>ERROR FARE: Vienna to New York from €199 roundtrip</title>
        <link>https://x/1</link><description>Book fast</description></item>
        <item><title>Lisbon to Tokyo from €450</title><link>https://x/2</link></item></channel></rss>"""
        items = rss.parse_feed(xml, "test")
        self.assertTrue(items[0]["error_fare"])
        self.assertEqual(items[0]["price_eur"], 199)
        self.assertFalse(items[1]["error_fare"])


class Scoring(unittest.TestCase):
    def test_threshold_makes_deal(self):
        d = D.score_offer(Offer("ryanair", "BTS", "STN", day(30), 12), CFG, {})
        self.assertTrue(d["is_deal"])
        self.assertEqual(d["continent"], "EU")
        d = D.score_offer(Offer("ryanair", "BTS", "STN", day(30), 120), CFG, {})
        self.assertFalse(d["is_deal"])

    def test_drop_vs_history(self):
        hist = {"VIE-JFK-return": {(today() - timedelta(days=i)).isoformat(): 700 for i in range(1, 8)}}
        d = D.score_offer(Offer("travelpayouts", "VIE", "JFK", day(90), 420, "return", ret=day(97), stops=1), CFG, hist)
        self.assertEqual(d["median"], 700)
        self.assertTrue(d["is_deal"])
        self.assertTrue(any("lacnejšie" in r for r in d["reasons"]))

    def test_weekend_tag(self):
        start = today() + timedelta(days=30)
        fri = start + timedelta(days=(4 - start.weekday()) % 7)
        o = Offer("ryanair", "BTS", "BGY", fri.isoformat(), 30, "return", ret=(fri + timedelta(days=2)).isoformat())
        self.assertIn("víkend", D.score_offer(o, CFG, {})["tags"])

    def test_process_filters_and_dedupes(self):
        offers = [Offer("ryanair", "BTS", "STN", day(20), 20), Offer("wizzair", "BTS", "STN", day(20), 15),
                  Offer("ryanair", "BTS", "STN", day(1), 5),  # príliš skoro
                  Offer("ryanair", "BTS", "STN", day(40), 25)]
        hist = {}
        cfg = json.loads(json.dumps(CFG))
        cfg["search"]["trip_types"] = ["oneway", "return"]
        out = process(cfg, offers, [], [], hist)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["price"], 15)
        self.assertEqual(len(out[0]["alt_dates"]), 1)
        self.assertIn("BTS-STN-oneway", hist)

    def test_combo_cheaper_than_direct(self):
        dep, ret = today() + timedelta(days=60), today() + timedelta(days=70)
        hub = [Offer("travelpayouts", "BGY", "JFK", dep.isoformat(), 250, "return", ret=ret.isoformat(), airline="X")]
        direct = {"BTS-JFK-return": Offer("travelpayouts", "BTS", "JFK", dep.isoformat(), 600, "return", ret=ret.isoformat())}

        def per_day(o, d, month):
            return {(dep - timedelta(days=1)).isoformat(): 20, ret.isoformat(): 25}
        cfg = dict(CFG, origins=["BTS"])
        combos = D.build_combos(cfg, ["BTS"], hub, direct, per_day)
        self.assertEqual(len(combos), 1)
        self.assertEqual(combos[0].price, 295)
        self.assertIn("self-transfer", combos[0].tags)


class Advice(unittest.TestCase):
    def test_wait_when_too_early(self):
        o = Offer("travelpayouts", "VIE", "BKK", day(300), 600, "return", ret=day(312), stops=1)
        d = D.score_offer(o, CFG, {})
        self.assertEqual(d["advice"]["action"], "wait")
        self.assertIn("buy_from", d["advice"])

    def test_holiday_and_season_rules(self):
        from datetime import date
        self.assertEqual(D.holiday(date(2027, 12, 24)), "Vianoce a Silvester")
        self.assertEqual(D.holiday(date(2027, 8, 10)), "letné prázdniny")
        self.assertIsNone(D.holiday(date(2027, 5, 10)))
        self.assertIn(5, D.best_months("ES"))
        # letný odlet v okne, cena pod hranicou -> kúpiť hneď, nečakať
        n = next(i for i in range(30, 260) if (today() + timedelta(days=i)).month == 7)
        d = D.score_offer(Offer("ryanair", "BTS", "BCN", day(n), 30, "return", ret=day(n + 7)), CFG, {})
        self.assertEqual(d["advice"]["action"], "buy")
        self.assertIn("prázdniny", d["advice"]["reason"])
        self.assertIn("ideálna sezóna", d["tags"])
        self.assertIn("sviatky", d["tags"])

    def test_europe_too_early(self):
        d = D.score_offer(Offer("ryanair", "BTS", "BCN", day(300), 80, "return", ret=day(307)), CFG, {})
        self.assertEqual(d["advice"]["action"], "wait")
        self.assertIn("36 %", d["advice"]["reason"])

    def test_buy_at_historic_low_and_change(self):
        hist = {"BTS-BGY-oneway": {(today() - timedelta(days=i)).isoformat(): 60 - i for i in range(1, 8)}}
        d = D.score_offer(Offer("ryanair", "BTS", "BGY", day(40), 35), CFG, hist)
        self.assertEqual(d["advice"]["action"], "buy")
        self.assertEqual(d["prev_price"], 59)
        self.assertEqual(d["change_eur"], -24)
        self.assertIn("zlacnela", d["tags"])
        self.assertTrue(any(l["name"] == "Ryanair.com" for l in d["links"]) or d["links"][0]["name"] == "Google Flights")

    def test_links(self):
        d = D.score_offer(Offer("ryanair", "BTS", "STN", day(30), 12, link="https://www.ryanair.com/x"), CFG, {})
        names = [l["name"] for l in d["links"]]
        self.assertEqual(names[0], "Ryanair.com")
        self.assertIn("Skyscanner", names)


class Hotels(unittest.TestCase):
    SERP = {"properties": [
        {"name": "Good Cheap", "overall_rating": 4.4, "reviews": 900, "rate_per_night": {"extracted_lowest": 50},
         "total_rate": {"extracted_lowest": 250}, "link": "https://h1.example"},
        {"name": "Top", "overall_rating": 4.8, "reviews": 2500, "rate_per_night": {"extracted_lowest": 80}},
        {"name": "Few reviews", "overall_rating": 4.9, "reviews": 20, "rate_per_night": {"extracted_lowest": 30}},
        {"name": "Mid", "overall_rating": 4.3, "reviews": 400, "rate_per_night": {"extracted_lowest": 70}},
        {"name": "Bad", "overall_rating": 3.6, "reviews": 3000, "rate_per_night": {"extracted_lowest": 25}}]}

    def test_parse_and_pick(self):
        from agent import hotels
        hs = hotels.parse_serpapi(self.SERP)
        self.assertEqual(len(hs), 5)
        picks, med = hotels.pick(hs, CFG["hotels"], 5)
        names = [p["name"] for p in picks]
        self.assertNotIn("Few reviews", names)
        self.assertNotIn("Bad", names)
        self.assertIn("Good Cheap", names)
        self.assertEqual(picks[1]["label"], "Najlacnejší s dobrými recenziami")
        self.assertEqual(next(p for p in picks if p["name"] == "Top")["price_total"], 400)

    def test_attach_builds_package_and_research(self):
        from agent import hotels
        d = D.score_offer(Offer("ryanair", "BTS", "LIS", day(40), 60, "return", ret=day(45)), CFG, {})
        d["is_deal"] = True
        orig = hotels.search_serpapi
        hotels.search_serpapi = lambda *a, **k: hotels.parse_serpapi(self.SERP)
        os.environ["SERPAPI_KEY"] = "test"
        calls = []
        try:
            cache = {"searches": {}, "budget": {}, "prices": {}}
            n = hotels.attach([d], CFG, research_fn=lambda h, dd, c: calls.append(h["name"]) or {"source": "ai", "summary": "ok", "score": 8},
                              cache=cache, save=False)
        finally:
            hotels.search_serpapi = orig
            del os.environ["SERPAPI_KEY"]
        self.assertEqual(n, 1)
        self.assertEqual(len(calls), 1)  # AI prieskum len pre najlepší hotel
        self.assertEqual(d["package"]["flight_total"], 120)
        self.assertEqual(d["package"]["total"], 120 + d["hotels"][0]["price_total"])
        self.assertEqual(d["hotels"][0]["research"]["source"], "ai")
        self.assertEqual(d["hotels"][1]["research"]["source"], "auto")
        self.assertEqual(cache["budget"][datetime.now().date().isoformat()], 1)

    def test_no_key_gives_links_only(self):
        from agent import hotels
        d = D.score_offer(Offer("ryanair", "BTS", "LIS", day(40), 60, "return", ret=day(45)), CFG, {})
        d["is_deal"] = True
        os.environ.pop("SERPAPI_KEY", None)
        hotels.attach([d], CFG, cache={"searches": {}, "budget": {}, "prices": {}}, save=False)
        self.assertNotIn("hotels", d)
        self.assertIn("booking.com", d["hotel_links"][0]["url"])

    def test_research_parsing(self):
        import types
        from agent import research
        txt = types.SimpleNamespace(type="text", text='Výsledok: {"score": 8.5, "summary": "Dobrý", "pros": ["a"], "cons": [], "red_flags": [], "airport_transfer": "metro", "tip": "x"}')
        res = types.SimpleNamespace(type="web_search_tool_result",
                                    content=[types.SimpleNamespace(url="https://r.example", title="Recenzie")])
        resp = types.SimpleNamespace(stop_reason="end_turn", content=[res, txt])
        fake = types.ModuleType("anthropic")
        fake.Anthropic = lambda: types.SimpleNamespace(beta=types.SimpleNamespace(messages=types.SimpleNamespace(create=lambda **k: resp)))
        sys.modules["anthropic"] = fake
        os.environ["ANTHROPIC_API_KEY"] = "x"
        try:
            d = D.score_offer(Offer("ryanair", "BTS", "LIS", day(40), 60, "return", ret=day(45)), CFG, {})
            out = research.research_hotel({"name": "H", "price_per_night": 50, "price_total": 250, "rating": 4.5, "reviews": 900}, d, CFG)
        finally:
            del sys.modules["anthropic"]
            del os.environ["ANTHROPIC_API_KEY"]
        self.assertEqual(out["score"], 8.5)
        self.assertEqual(out["sources"][0]["url"], "https://r.example")


class Notifications(unittest.TestCase):
    def deal(self, price=15, uid="u1", key="k1", score=90, cont="EU"):
        return {"uid": uid, "key": key, "price": price, "score": score, "is_deal": True, "continent": cont,
                "origin": "BTS", "origin_city": "Bratislava", "dest": "STN", "dest_city": "London",
                "country": "GB", "depart": day(20), "ret": None, "nights": None, "reasons": [], "link": ""}

    def test_dedupe_and_cheaper_renotify(self):
        ncfg = CFG["notifications"]
        now = datetime.now(timezone.utc)
        state = {"u1": {"price": 15, "at": now.isoformat()}}
        self.assertFalse(notify.should_notify(self.deal(15), state, ncfg, now))
        self.assertTrue(notify.should_notify(self.deal(12), state, ncfg, now))
        old = {"u1": {"price": 15, "at": (now - timedelta(days=9)).isoformat()}}
        self.assertTrue(notify.should_notify(self.deal(15), old, ncfg, now))

    def test_max_two_per_continent(self):
        cfg = json.loads(json.dumps(CFG))
        cfg["notifications"]["quiet_hours"] = None
        deals = [self.deal(10 + i, f"u{i}", f"k{i}") for i in range(5)] + [self.deal(300, "a", "ka", cont="AS")]
        state = {}
        sent = notify.dispatch(deals, [], cfg, state, dry_run=True)
        self.assertEqual(sent, 3)

    def test_quiet_hours(self):
        q = {"quiet_hours": {"from": 23, "to": 7, "tz_offset_hours": 0}}
        self.assertTrue(notify.in_quiet_hours(q, datetime(2026, 1, 1, 2, tzinfo=timezone.utc)))
        self.assertFalse(notify.in_quiet_hours(q, datetime(2026, 1, 1, 12, tzinfo=timezone.utc)))


class DestinationsAndReturnTest(unittest.TestCase):
    def _offers(self):
        d = (today() + timedelta(days=30)).isoformat()
        r = (today() + timedelta(days=37)).isoformat()
        return [Offer("ryanair", "BTS", "LIS", d, 40, "return", ret=r),
                Offer("ryanair", "BTS", "BCN", d, 35, "return", ret=r),
                Offer("ryanair", "BTS", "LIS", d, 15, "oneway")]

    def test_return_only(self):
        cfg = load_config()
        cfg["search"]["trip_types"] = ["return"]
        cfg["destinations"] = {"countries": [], "mode": "only"}
        out = process(cfg, self._offers(), [], [], {})
        self.assertTrue(out)
        self.assertTrue(all(d["trip_type"] == "return" for d in out))

    def test_only_countries(self):
        cfg = load_config()
        cfg["search"]["trip_types"] = ["return"]
        cfg["destinations"] = {"countries": ["pt"], "mode": "only"}
        out = process(cfg, self._offers(), [], [], {})
        self.assertEqual({d["country"] for d in out}, {"PT"})

    def test_prefer_countries(self):
        cfg = load_config()
        cfg["search"]["trip_types"] = ["oneway", "return"]
        cfg["destinations"] = {"countries": ["ES"], "mode": "prefer"}
        out = process(cfg, self._offers(), [], [], {})
        self.assertEqual({d["country"] for d in out}, {"PT", "ES"})
        es = [d for d in out if d["country"] == "ES"][0]
        self.assertIn("tvoja krajina", es["tags"])


if __name__ == "__main__":
    unittest.main()
