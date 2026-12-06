"""Spoločný formát ponuky – všetky zdroje vracajú zoznam Offer."""
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from urllib.parse import quote


@dataclass
class Offer:
    source: str
    origin: str
    dest: str
    depart: str                 # YYYY-MM-DD
    price: float                # EUR, celková cena za osobu
    trip_type: str = "oneway"   # oneway | return
    ret: str | None = None      # YYYY-MM-DD
    airline: str = ""
    stops: int = 0
    link: str = ""
    tags: list = field(default_factory=list)
    note: str = ""
    alt_dates: list = field(default_factory=list)

    @property
    def key(self):
        """Kľúč trasy pre históriu cien (bez dátumu)."""
        return f"{self.origin}-{self.dest}-{self.trip_type}"

    @property
    def uid(self):
        return f"{self.key}-{self.depart}-{self.ret or ''}"

    @property
    def nights(self):
        if not self.ret:
            return None
        return (date.fromisoformat(self.ret) - date.fromisoformat(self.depart)).days

    def to_dict(self):
        d = asdict(self)
        d["key"], d["uid"], d["nights"] = self.key, self.uid, self.nights
        return d


def iso_day(s):
    """'2026-12-10T06:25:00' alebo podobné → '2026-12-10'."""
    if not s:
        return None
    return str(s)[:10]


def google_link(origin, dest, depart, ret=None):
    q = f"Flights from {origin} to {dest} on {depart}"
    if ret:
        q += f" through {ret}"
    return "https://www.google.com/travel/flights?q=" + quote(q)


def today():
    return datetime.utcnow().date()


def skyscanner_link(origin, dest, depart, ret=None):
    f = lambda d: d[2:4] + d[5:7] + d[8:10]  # YYMMDD
    url = f"https://www.skyscanner.net/transport/flights/{origin.lower()}/{dest.lower()}/{f(depart)}/"
    if ret:
        url += f"{f(ret)}/"
    return url + "?adultsv2=1&cabinclass=economy"


def kiwi_link(origin, dest, depart, ret=None):
    return f"https://www.kiwi.com/en/search/results/{origin}/{dest}/{depart}/{ret or 'no-return'}"


def buy_links(o):
    """Kde letenku kúpiť: najprv priamo (aerolinka / zdroj ceny), potom porovnávače."""
    links = []
    if o.link and "google.com" not in o.link:
        name = {"ryanair": "Ryanair.com", "wizzair": "Wizzair.com", "travelpayouts": "Aviasales",
                "combo": "Diaľkový let (Aviasales)"}.get(o.source, o.source)
        links.append({"name": name, "url": o.link})
    links.append({"name": "Google Flights", "url": google_link(o.origin, o.dest, o.depart, o.ret)})
    links.append({"name": "Skyscanner", "url": skyscanner_link(o.origin, o.dest, o.depart, o.ret)})
    links.append({"name": "Kiwi.com", "url": kiwi_link(o.origin, o.dest, o.depart, o.ret)})
    return links
