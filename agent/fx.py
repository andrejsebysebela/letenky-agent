"""Kurzy mien z ECB (verejné, denne aktualizované) – všetko prepočítame na EUR."""
import re

from .http import fetch

ECB = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"
_RATES = None
FALLBACK = {"EUR": 1.0, "HUF": 400.0, "CZK": 25.0, "PLN": 4.3, "GBP": 0.85, "USD": 1.08,
            "RON": 4.97, "BGN": 1.956, "SEK": 11.3, "NOK": 11.6, "DKK": 7.46, "CHF": 0.95}


def rates():
    global _RATES
    if _RATES is None:
        try:
            xml = fetch(ECB)
            _RATES = {"EUR": 1.0}
            for cur, rate in re.findall(r"currency='([A-Z]{3})' rate='([\d.]+)'", xml):
                _RATES[cur] = float(rate)
        except Exception as e:  # noqa: BLE001
            print(f"[fx] ECB nedostupné ({e}), používam približné kurzy")
            _RATES = dict(FALLBACK)
    return _RATES


def to_eur(amount, currency):
    if amount is None:
        return None
    currency = (currency or "EUR").upper()
    r = rates().get(currency) or FALLBACK.get(currency)
    if not r:
        return None
    return round(float(amount) / r, 2)
