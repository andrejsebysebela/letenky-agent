"""Minimálny HTTP klient (iba stdlib) s retry a slušným User-Agentom."""
import json
import random
import time
import urllib.error
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")


def fetch(url, data=None, headers=None, method=None, timeout=25, retries=3):
    hdrs = {"User-Agent": UA, "Accept": "application/json, text/xml, */*",
            "Accept-Language": "en-GB,en;q=0.9"}
    hdrs.update(headers or {})
    body = None
    if data is not None:
        if isinstance(data, (dict, list)):
            body = json.dumps(data).encode()
            hdrs.setdefault("Content-Type", "application/json")
        elif isinstance(data, str):
            body = data.encode()
        else:
            body = data
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, data=body, headers=hdrs, method=method)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (400, 401, 403, 404):
                break  # nemá zmysel opakovať
        except Exception as e:  # noqa: BLE001
            last = e
        time.sleep(1.5 * (attempt + 1) + random.random())
    raise RuntimeError(f"HTTP zlyhalo: {url[:120]} -> {last}")


def fetch_json(url, **kw):
    return json.loads(fetch(url, **kw))


def polite_pause(a=0.4, b=1.2):
    """Krátka náhodná pauza medzi requestami – menšia šanca na zablokovanie."""
    time.sleep(random.uniform(a, b))
