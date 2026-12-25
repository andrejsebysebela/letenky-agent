# ✈ Letenkový strážca

Agent, ktorý každé 3 hodiny prehľadá verejné zdroje leteniek z tvojich letísk,
zostaví **rebríček najlacnejších leteniek** na webe a pošle ti **upozornenie na mobil**,
keď nájde zaujímavú ponuku – zvlášť pre každý kontinent.

Beží zadarmo na GitHube (GitHub Actions + GitHub Pages), nepotrebuje server.

## Odkiaľ berie ceny

| Zdroj | Čo dáva | Treba kľúč? |
|---|---|---|
| **Ryanair Fare Finder** (`services-api.ryanair.com/farfnd`) | najlacnejší let do *každej* destinácie, jednosmerné aj spiatočné, mesiac po mesiaci | nie |
| **Wizz Air timetable** | najlacnejší deň v mesiaci pre každú linku z letiska (ceny prepočítané kurzom ECB) | nie (best-effort, Wizz občas blokuje roboty) |
| **Travelpayouts / Aviasales Data API** | celý svet, aj prestupové a diaľkové lety, ceny nájdené za posledné dni | áno, **zadarmo** |
| **Google Flights** (knižnica `fast-flights`) | sledovanie konkrétnych diaľkových trás z `watchlist` | nie (voliteľné, štandardne vypnuté) |
| **Google Hotels** (SerpApi) | hotely s hodnotením, počtom recenzií a cenou na presné dátumy | áno, 250/mesiac zadarmo |
| **Claude + web search** | prieskum recenzií vybraného hotela | áno (platené, pár centov za prieskum) |
| **RSS deal-webov** (Secret Flying, Fly4free, r/TravelDeals…) | akcie a **chybné ceny** (error fares) pre tvoje mestá | nie |

## Triky z praxe, ktoré agent používa

* **Hľadanie „kamkoľvek“** – nepýta sa na konkrétnu destináciu, ale na najlacnejší let kamkoľvek (ako Explore v Google Flights).
* **Flexibilné dátumy** – prehľadáva celé mesiace a ku každej trase ukáže až 5 ďalších lacných termínov.
* **Okolité letiská** – Bratislava, Viedeň, Česko (a čokoľvek pridáš) naraz, porovnanie skupín jedným klikom.
* **Positioning cez huby** – lacný Ryanair do BGY/MXP/FCO/STN… + diaľkový let odtiaľ. Ak vyjde aspoň o 15 % lacnejšie ako priamo, ukáže ho so štítkom `self-transfer`.
* **História cien** – 120 dní na trasu. Upozorní aj vtedy, keď cena padne o 35 % pod bežný medián.
* **€ / 100 km** – pri diaľkových letoch porovná cenu so vzdialenosťou, takže nájde aj „lacné na pomery“ destinácie.
* **Chybné ceny** – kľúčové slová „error fare / mistake fare“ v RSS → okamžité urgentné upozornenie.
* **Bez spamu** – max. 2 ponuky na kontinent v jednom behu, v noci ticho (okrem skóre ≥ 95), opakovanie až keď zlacnie o 10 % alebo po 5 dňoch.

## Skupiny letísk, odkazy na kúpu a odporúčanie kedy kúpiť

* **Skupiny letísk** (`config.json → origin_groups`): predvolene *Bratislava* (BTS), *Viedeň* (VIE)
  a *Česko* (PRG, BRQ, OSR). Pridať môžeš akékoľvek letisko na svete (IATA kód) aj vlastné skupiny.
  Na webe sa medzi skupinami prepína vpravo v úvodnej časti.
* **Kde kúpiť:** každá ponuka má tlačidlo *Kúpiť* s odkazmi: priamo zdroj ceny (Ryanair.com,
  Wizzair.com, Aviasales) + Google Flights, Skyscanner a Kiwi.com s vyplnenou trasou a dátumom.
* **Zmena ceny:** agent si pamätá cenu každej trasy. Pri ponuke vidíš *zlacnela o X € (Y %)*
  od posledného merania, graf vývoja ceny a bežnú (mediánovú) cenu. Pokles o 20 % a viac
  sám o sebe spustí upozornenie na mobil.
* **Kedy kúpiť:** *Kúpiť hneď* (historické minimum, ≥ 20 % pod bežnou cenou, chybná cena),
  *Kúpiť čoskoro* (málo dní do odletu), *Počkať* (priskoro, ukáže dátum, odkedy kupovať),
  *Sledovať* (cena nad priemerom alebo klesá). Ideálne okná sú v `booking_windows`
  (napr. Európa 21–90 dní, Ázia 60–200 dní pred odletom).

## Pravidlá „kedy kúpiť“

Podľa analýzy 1 953 akciových leteniek (2026) agent radí takto:
* **Európa** kupuj 3–8 týždňov pred odletom, **exotika** (Ázia, Amerika, Afrika, Oceánia) 2–4 mesiace.
* Viac ako 9 mesiacov (Európa) alebo 12 mesiacov (exotika) vopred = „Počkať“, vtedy je letenka v priemere o 36 % drahšia.
* **Vianoce/Silvester a leto:** dobrá cena = „Kúpiť hneď“, lepšia väčšinou nepríde.
* Štítky `ideálna sezóna` (podľa krajiny, `data/seasons.json`), `mimosezóna` (apríl, máj, september, október) a `sviatky`.
* V detaile ponuky na webe je sezóna destinácie a kontrolný zoznam pred kúpou.

## Ubytovanie: hotelový agent a prieskum recenzií

Na webe zapni prepínač **S ubytovaním**. Rebríček potom ukáže len balíky *let + hotel*
a cenu spolu pre zvolený počet osôb (predvolene 2).

**Ako agent hľadá hotely** (`agent/hotels.py`):
1. Pre výhodné spiatočné letenky (1–21 nocí) vyhľadá hotely v cieľovom meste na presné dátumy
   cez **Google Hotels** (služba SerpApi, kľúč `SERPAPI_KEY`, 250 vyhľadávaní mesačne zadarmo).
   Hľadá od najlacnejších, len s hodnotením 4,0 a viac.
2. Vyradí hotely pod 4,2/5 alebo s menej ako 150 recenziami (`hotels.min_rating`, `min_reviews`).
3. Vyberie 3 hotely: **najlepšia hodnota** (cena + kvalita + počet recenzií),
   **najlacnejší s dobrými recenziami** a **najlepšie hodnotený za rozumnú cenu**.
4. Porovná cenu s bežným dobrým hotelom v meste a s predchádzajúcim meraním. Pri poklese
   o 15 % a viac alebo pod hranicou `hotels.max_per_night` hotel označí ako výhodný.
5. Šetrí kvótu: najviac 8 vyhľadávaní denne a 3 v jednom behu (`daily_search_budget`,
   `max_searches_per_run`), výsledky platia 24 hodín.

**Prieskum recenzií** (`agent/research.py`): pre najlepší hotel z najlepších balíkov spustí
Claude s webovým vyhľadávaním (kľúč `ANTHROPIC_API_KEY`). Prečíta čerstvé recenzie (Google,
TripAdvisor, Booking, Reddit) a vráti verdikt 1–10, plusy, mínusy, varovné signály, dopravu
z letiska a tip na ušetrenie, so zdrojmi. Najviac 3 prieskumy za beh, výsledok platí 14 dní
(`research.*`). Je to platená služba Anthropic API, každý prieskum stojí približne pár centov.
Bez kľúča agent spraví rýchly prehľad z dát (hodnotenie, počet recenzií, poloha, cena voči mestu).

Bez kľúča `SERPAPI_KEY` dostaneš pri letenke aspoň odkaz na Booking.com s vyplnenými dátumami
a filtrom hodnotenia 8+.

## Spustenie (asi 10 minút)

1. **Vytvor repozitár na GitHube** (napr. `letenky-agent`) a nahraj doň celý tento priečinok.
2. **Notifikácie na mobil – ntfy (odporúčané, najjednoduchšie):**
   * nainštaluj appku **ntfy** (Android/iOS),
   * daj „Subscribe to topic“ a vymysli dlhý, ťažko uhádnuteľný názov, napr. `letenky-andrej-8f3k2x`
     (téma na ntfy.sh je verejná – kto pozná názov, vidí správy).
3. *(voliteľné)* **Telegram:** napíš `@BotFather` → `/newbot` → dostaneš token. Napíš svojmu botovi
   ľubovoľnú správu a otvor `https://api.telegram.org/bot<TOKEN>/getUpdates` – tam je `chat.id`.
4. *(odporúčané)* **Travelpayouts token:** registrácia na travelpayouts.com → pridaj program Aviasales →
   Profil → *API token*. Bez neho agent pozná iba Ryanair/Wizz (hlavne Európa).
5. V repozitári: **Settings → Secrets and variables → Actions → New repository secret**:
   `NTFY_TOPIC`, `TRAVELPAYOUTS_TOKEN`, prípadne `TELEGRAM_BOT_TOKEN` a `TELEGRAM_CHAT_ID`.
   Pre hotely: `SERPAPI_KEY` (serpapi.com, bezplatný účet) a pre prieskum recenzií
   `ANTHROPIC_API_KEY` (platform.claude.com → API Keys).
6. **Settings → Pages:** Source = *Deploy from a branch*, branch `main`, priečinok `/docs`.
   Web bude na `https://<tvoje-meno>.github.io/letenky-agent/`. Túto adresu vlož do
   `config.json → notifications.site_url`.
7. **Actions → Letenkový agent → Run workflow.** Ďalej beží sám každé 3 hodiny.
8. **Kontrola:** po 5–15 minútach otvor web. Oranžový pruh „UKÁŽKA“ musí zmiznúť a hore musí byť
   čas posledného behu. Ak beh v Actions zlyhá pri „Uložiť výsledky“, zapni
   *Settings → Actions → General → Workflow permissions → Read and write permissions*.
   V logu kroku „Spustiť agenta“ vidíš, koľko ponúk dal každý zdroj (napr. `ryanair: 120`).
   Ak je pri niektorom 0, ten zdroj na GitHube nefunguje; ostatné idú ďalej.

Repozitár daj **Public** – GitHub Pages zadarmo funguje len pre verejné repozitáre.
Tajné kľúče v *Secrets* zostanú skryté aj vo verejnom repozitári.

## Nastavenie letísk a hraníc

* **Na webe:** záložka *Nastavenia* → klikni letiská, krajiny kam chceš letieť, obojsmerné/ubytovanie,
  uprav hranice → *Uložiť nastavenia*. V rebríčku vieš krajiny aj typ letenky filtrovať hneď.
  Potrebuješ fine-grained token (GitHub → Settings → Developer settings → Fine-grained tokens)
  len pre tento repozitár s právami *Contents: Read and write* a *Actions: Read and write*.
  Token zostáva iba v tvojom prehliadači.
* **Alebo ručne** v `config.json`:
  * `origin_groups` – skupiny letísk odletu (názov + IATA kódy),
  * `booking_windows` – ideálne okno nákupu podľa kontinentu,
  * `thresholds` – cena v € pod ktorou je ponuka „výhodná“ pre kontinent (EU, AF, AS, NA, SA, OC),
  * `deal_rules` – pokles voči histórii, €/100 km, minimálne skóre na upozornenie,
  * `destinations` – cieľové krajiny (ISO kódy, napr. `["PT","JP","TH"]`); `mode: "only"` = iba tieto
    krajiny, `"prefer"` = ostatné ostanú, vybrané dostanú +10 bodov. Prázdne = celý svet,
  * `search.trip_types` – predvolene `["return"]`, teda len obojsmerné letenky
    (pre aj jednosmerné daj `["oneway","return"]`),
  * `hotels.enabled` – či agent hľadá aj ubytovanie,
  * `search` – koľko mesiacov dopredu, dĺžka pobytu, max. prestupov,
  * `positioning.hubs` – letiská na kombinované lety,
  * `sources.google_flights.watchlist` – konkrétne diaľkové trasy na sledovanie.

## Lokálne spustenie

```bash
python -m agent.run --dry-run      # nájde ceny, upozornenia iba vypíše
python -m agent.run --demo         # ukážkové dáta pre web, bez internetu
python -m unittest tests.test_agent
node tests/web_test.js             # test webu v prehliadači (Playwright)
cd docs && python -m http.server   # web na http://localhost:8000
```

## Ako sa počíta skóre (0–100)

Najvyššia z troch hodnôt; od 70 bodov je ponuka „výhodná“ a ide upozornenie:

* **hranica kontinentu:** cena = hranica → 70 b., polovica hranice → 100 b.,
* **pokles voči histórii:** pokles 35 % pod medián trasy → 70 b. (po aspoň 4 meraniach),
* **€ / 100 km** (lety nad 1 500 km): 1,6 € / 100 km → 70 b.

## Upozornenia a limity

* Ryanair a Wizz Air nemajú oficiálne verejné API – agent používa rovnaké rozhranie ako ich web.
  Môže sa zmeniť alebo dočasne blokovať; agent vtedy pokračuje s ostatnými zdrojmi. Používaj ho
  na osobné účely a s rozumnou frekvenciou (štandardne každé 3 hodiny).
* Ceny z Aviasales sú z cache (staré 2–7 dní). Pred kúpou vždy over cenu na stránke predajcu.
* Kombinácie cez huby sú samostatné letenky – pri meškaní ťa nikto nepresmeruje. Nechaj si rezervu.
* Ceny nízkonákladoviek sú bez batožiny.
