"""Upozornenia na mobil: ntfy (appka ntfy pre Android/iOS, zadarmo, bez účtu)
a Telegram bot. Duplicitné upozornenia blokujeme cez data/notified.json."""
import json
import os
from datetime import datetime, timedelta, timezone

from .geo import CONTINENT_NAMES
from .http import fetch

STATE = os.path.join(os.path.dirname(__file__), "..", "data", "notified.json")
FLAGS = {"EU": "🇪🇺", "AF": "🌍", "AS": "🌏", "NA": "🗽", "SA": "🌎", "OC": "🦘"}


def load_state(path=STATE):
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return {}


def should_notify(deal, state, ncfg, now=None):
    now = now or datetime.now(timezone.utc)
    prev = state.get(deal["uid"]) or state.get(deal["key"])
    if not prev:
        return True
    age = now - datetime.fromisoformat(prev["at"])
    cheaper = deal["price"] <= prev["price"] * (1 - ncfg["renotify_if_cheaper_pct"] / 100)
    return cheaper or age > timedelta(days=ncfg["renotify_after_days"])


def in_quiet_hours(ncfg, now=None):
    q = ncfg.get("quiet_hours")
    if not q:
        return False
    now = now or datetime.now(timezone.utc)
    h = (now + timedelta(hours=q.get("tz_offset_hours", 0))).hour
    a, b = q["from"], q["to"]
    return (h >= a or h < b) if a > b else (a <= h < b)


def fmt_deal(d):
    trip = f"{d['depart']} → {d['ret']} ({d['nights']} nocí)" if d.get("ret") else f"{d['depart']} (jednosmerne)"
    why = "; ".join(d.get("reasons", [])) or f"skóre {d['score']}"
    extra = f"\n↪ {d['note']}" if d.get("source") == "combo" and d.get("note") else ""
    if d.get("change_eur") and d["change_eur"] < 0:
        extra += f"\n📉 Zlacnela o {abs(d['change_eur']):.0f} € ({d['change_pct']:.0f} %) od posledného merania"
    if d.get("package") and d.get("hotels"):
        h, pk = d["hotels"][0], d["package"]
        extra += (f"\n🏨 {h['name']} ★{h['rating']} ({h['reviews']} recenzií), {h['price_per_night']:.0f} €/noc"
                  f"\n🧳 Let + hotel pre {pk['travelers']}: {pk['total']:.0f} € ({pk['per_person']:.0f} €/os.)")
        r = h.get("research") or {}
        if r.get("source") == "ai" and r.get("summary"):
            extra += f"\n🔎 {r.get('score', '')}/10: {r['summary'][:220]}"
            if r.get("red_flags"):
                extra += f"\n⚠️ {'; '.join(r['red_flags'])[:160]}"
    if d.get("advice"):
        extra += f"\n🛒 {d['advice']['label']}: {d['advice']['reason']}"
    return (f"{d['origin_city']} ({d['origin']}) ✈ {d['dest_city']} ({d['dest']}), {d['country']}\n"
            f"💶 {d['price']:.0f} € · {trip}\n⭐ {why}{extra}")


def send_ntfy(ncfg, title, message, click=None, priority=4, tags=None):
    c = ncfg["ntfy"]
    topic = os.environ.get(c.get("topic_env", "NTFY_TOPIC"))
    if not c.get("enabled") or not topic:
        return False
    payload = {"topic": topic, "title": title, "message": message, "priority": priority,
               "tags": tags or ["airplane"]}
    if click:
        payload["click"] = click
        payload["actions"] = [{"action": "view", "label": "Rezervovať", "url": click}]
    fetch(c.get("server", "https://ntfy.sh").rstrip("/"), data=payload, method="POST", retries=2)
    return True


def send_telegram(ncfg, text):
    c = ncfg["telegram"]
    tok, chat = os.environ.get(c.get("token_env", "")), os.environ.get(c.get("chat_id_env", ""))
    if not c.get("enabled") or not tok or not chat:
        return False
    fetch(f"https://api.telegram.org/bot{tok}/sendMessage",
          data={"chat_id": chat, "text": text, "disable_web_page_preview": True}, method="POST", retries=2)
    return True


def dispatch(deals, rss_hits, cfg, state, dry_run=False):
    ncfg = cfg["notifications"]
    now = datetime.now(timezone.utc)
    quiet = in_quiet_hours(ncfg, now)
    picked = [d for d in deals if d["is_deal"] and should_notify(d, state, ncfg, now)]
    if quiet:
        picked = [d for d in picked if d["score"] >= 95]  # v noci len super ponuky
    picked.sort(key=lambda d: (-d["score"], d["price"]))

    # max. 2 ponuky na kontinent, aby si dostal prehľad z celého sveta
    per_cont, chosen = {}, []
    for d in picked:
        if per_cont.get(d["continent"], 0) < 2:
            chosen.append(d)
            per_cont[d["continent"]] = per_cont.get(d["continent"], 0) + 1
        if len(chosen) >= ncfg["max_per_run"]:
            break

    sent = 0
    for d in chosen:
        title = f"{FLAGS.get(d['continent'], '✈')} {CONTINENT_NAMES.get(d['continent'], d['continent'])}: {d['dest_city']} za {d['price']:.0f} €"
        body = fmt_deal(d)
        if dry_run:
            print(f"[notify:dry] {title}\n{body}\n")
        else:
            try:
                ok1 = send_ntfy(ncfg, title, body, click=d.get("link") or ncfg.get("site_url"),
                                priority=5 if d["score"] >= 95 else 4)
                ok2 = send_telegram(ncfg, f"{title}\n{body}\n{d.get('link', '')}")
                if not (ok1 or ok2):
                    print("[notify] žiadny kanál nie je nastavený (NTFY_TOPIC / TELEGRAM_*)")
            except Exception as e:  # noqa: BLE001
                print(f"[notify] chyba: {e}")
                continue
        state[d["uid"]] = state[d["key"]] = {"price": d["price"], "at": now.isoformat()}
        sent += 1

    for item in rss_hits:
        if not item.get("error_fare") or item["link"] in state:
            continue
        title = f"🚨 Chybná cena? {item['title'][:90]}"
        if dry_run:
            print(f"[notify:dry] {title} {item['link']}")
        else:
            try:
                send_ntfy(ncfg, title, f"Zdroj: {item['source']}\nRýchlo – chybné ceny miznú do hodín!",
                          click=item["link"], priority=5, tags=["rotating_light"])
                send_telegram(ncfg, f"{title}\n{item['link']}")
            except Exception as e:  # noqa: BLE001
                print(f"[notify] chyba: {e}")
                continue
        state[item["link"]] = {"price": item.get("price_eur") or 0, "at": now.isoformat()}
        sent += 1

    # upratanie starých záznamov
    cutoff = now - timedelta(days=60)
    for k in [k for k, v in state.items() if datetime.fromisoformat(v["at"]) < cutoff]:
        del state[k]
    return sent
