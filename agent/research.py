"""Prieskum hotela cez Claude API s webovým vyhľadávaním.

Claude si sám vyhľadá čerstvé recenzie (Google, TripAdvisor, Booking, Reddit),
polohu a dopravu z letiska a vráti stručný verdikt v JSON. Spúšťa sa len pre
najlepší hotel z najlepších balíkov (config.json → research.max_per_run),
výsledok sa cachuje (research.cache_days)."""
import json
import os
import re

PROMPT = """Si skúsený cestovateľský poradca. Urob rýchly, faktický prieskum hotela pre klienta zo Slovenska.

Hotel: {name}
Mesto: {city}, {country}
Termín: {checkin} až {checkout} ({nights} nocí), {travelers} osoby
Cena podľa Google Hotels: {ppn:.0f} € za noc (spolu {total:.0f} €), hodnotenie {rating}/5 z {reviews} recenzií
Prílet: {dest_airport} z {origin_airport}

Vyhľadaj na webe recenzie z posledných ~12 mesiacov (Google, TripAdvisor, Booking, Reddit) a over:
- čo hostia opakovane chvália a čo im vadí (čistota, hluk, personál, raňajky, Wi-Fi),
- varovné signály (rekonštrukcia, skryté poplatky, nebezpečná štvrť, ploštice, zmena majiteľa),
- polohu: vzdialenosť od centra a pamiatok, MHD,
- ako sa dostať z letiska {dest_airport} do hotela a približne koľko to stojí,
- tip, ako ušetriť (napr. lacnejšie priamo na webe hotela, mestská daň, raňajky áno/nie).

Odpovedz IBA jedným JSON objektom (bez markdownu), po slovensky, stručne:
{{"score": číslo 1-10 (tvoje celkové hodnotenie pomeru cena/kvalita),
 "summary": "2-3 vety verdikt",
 "pros": ["max 4 body"], "cons": ["max 4 body"], "red_flags": ["len ak naozaj existujú"],
 "airport_transfer": "1 veta", "tip": "1 veta"}}
Ak niečo nevieš overiť, napíš to; nič si nevymýšľaj."""


def _extract_json(text):
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


def research_hotel(h, d, cfg):
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return None
    try:
        import anthropic  # pip install anthropic
    except ImportError:
        print("[research] balík anthropic nie je nainštalovaný – preskakujem")
        return None
    rcfg = cfg.get("research", {})
    client = anthropic.Anthropic()
    tools = [{"type": "web_search_20260318", "name": "web_search", "max_uses": rcfg.get("max_web_searches", 4)}]
    messages = [{"role": "user", "content": PROMPT.format(
        name=h["name"], city=d["dest_city"], country=d["country"], checkin=d["depart"], checkout=d["ret"],
        nights=d["nights"], travelers=cfg["hotels"].get("travelers", 2), ppn=h["price_per_night"],
        total=h["price_total"] or 0, rating=h["rating"], reviews=h["reviews"],
        dest_airport=d["dest"], origin_airport=d["origin"])}]
    kw = dict(model=rcfg.get("model", "claude-opus-5-5"), max_tokens=16000, tools=tools,
              output_config={"effort": rcfg.get("effort", "medium")},
              betas=["server-side-fallback-2026-07-01"], fallbacks="default")
    resp = client.beta.messages.create(messages=messages, **kw)
    for _ in range(4):  # dlhé vyhľadávanie môže skončiť pause_turn – pokračujeme
        if resp.stop_reason != "pause_turn":
            break
        messages.append({"role": "assistant", "content": resp.content})
        resp = client.beta.messages.create(messages=messages, **kw)
    if resp.stop_reason in ("refusal", "pause_turn"):
        print(f"[research] {h['name']}: {resp.stop_reason}")
        return None
    text = "".join(b.text for b in resp.content if b.type == "text")
    data = _extract_json(text)
    if not data:
        return None
    sources = []
    for b in resp.content:
        if b.type == "web_search_tool_result" and isinstance(b.content, list):
            for r in b.content:
                url = getattr(r, "url", None)
                if url and url not in [s["url"] for s in sources]:
                    sources.append({"title": getattr(r, "title", "") or url, "url": url})
    data["sources"] = sources[:5]
    data["source"] = "ai"
    for k in ("pros", "cons", "red_flags"):
        data[k] = [str(x) for x in (data.get(k) or [])][:4]
    return data
