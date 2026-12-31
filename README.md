<p align="center">
  <img src="logo.svg" alt="Atlas Intel Monitor logo" width="96" height="96">
</p>

<h1 align="center">Atlas Intel Monitor</h1>

<p align="center">
  A calm, free world dashboard and preparedness toolkit. No account, no subscription, no fear selling.
</p>

<p align="center">
  <a href="https://atlasintelmonitor.github.io/global-dashboard/index.html"><strong>Open the live site</strong></a>
  ·
  <a href="https://atlasintelmonitor.github.io/global-dashboard/map.html">Map</a>
  ·
  <a href="https://atlasintelmonitor.github.io/global-dashboard/readiness.html">Home readiness</a>
  ·
  <a href="https://atlasintelmonitor.github.io/global-dashboard/guides.html">Guides</a>
  ·
  <a href="https://atlasintelmonitor.github.io/global-dashboard/rss.xml">RSS alerts</a>
</p>

Atlas brings public information together in one place and explains it in plain language, in English and Greek. It is here to help people prepare and understand what is happening in the world, not to scare them.

Much of this information is already public. Other services often lock the useful parts behind a subscription: a daily summary, saved locations, a map, score history, local alerts and preparedness guidance. Atlas gives those away free.

> **Important:** Atlas is an informal information tool, not an official warning service. For emergencies call **112** where it works, or your local emergency number. Always follow your local authorities.

<!-- TODO: add a real screenshot of the live dashboard here when one is available. -->

## What you can do with Atlas

### Understand the world at a glance

- **World Threat Level:** one informal score from 0 to 100, with a clear breakdown of what pushed it up or down. News counts for 30%, aircraft activity for 30%, government alerts for 20%, earthquakes and satellite fire detections for 10%, and critical systems for 10%.
- **Score history:** the last 30 days of the score, with the change since yesterday when enough measurements exist.
- **Daily Brief:** a short automatic summary you can read or copy. It stays quiet about routine items and only adds space weather, air quality or disease news when they are genuinely notable.
- **Latest news and country brief:** recent headlines, newest first, with sources and times.
- **Markets and exchange rates:** gold, silver, major stock indexes, oil, natural gas, VIX, Bitcoin, and pound, euro and yen exchange rates, with source and time shown.

### See what is near you

- **Near Me:** save up to five places on your own device and see nearby earthquakes, satellite heat spots and official alerts, with distances.
- **In your area today:** one calm card that combines your saved area, local air quality, your home readiness and your next preparedness step.
- **Atlas Map:** earthquakes, satellite heat spots, official alerts, military aircraft, radiation cities, air quality cities, public cameras and your saved areas on one map. Place names follow the site language, Greek or English, where the map data has them.
- **Air quality:** preset cities plus your selected area, explained for a normal person, not only for scientists.

### Prepare your home

- **Home readiness check:** how many days your home can manage for water and food, a simple score, and what is missing first.
- **Four-week plan:** five small steps a week for four weeks, with a short test at the end of each week. Progress stays on your device.
- **Our Household Plan:** household members, important phone numbers, meeting points and an alternative place, plus a printable four-page pack for every member of the home.
- **Preparedness guides:** calm, practical guidance for earthquake, wildfire, flood, heatwave, power outage and a 72-hour kit. Printable.
- **Gear:** equipment suggestions tied to the guides. Some links are affiliate links to Amazon and AliExpress, clearly disclosed at the top of the page. There is no obligation to use them, and everything else on Atlas stays free either way.

### Follow the specialist panels, in plain words

Every panel explains what its numbers mean. You do not need to be a scientist to read Atlas.

- **Earthquakes and hazards** from USGS, with magnitude and depth explained.
- **Active fires** from NASA FIRMS satellite heat detections, grouped by area, with honest notes about farm burning and gas flares.
- **Government alerts** from public sources such as GDACS, NWS and CISA.
- **Critical systems** status, with degraded and down explained.
- **Radiation** for Athens, London, Berlin and Paris, only when the measurement is recent. Old readings are never shown as if they were new.
- **Space weather** from NOAA SWPC: Kp, storm scales and solar flares, explained calmly.
- **Disease outbreaks** from WHO Disease Outbreak News, presented as information, not as a warning for your area.
- **Military aircraft** from public ADS-B data, plus the separate aircraft-only Doomsday page.
- **Naval Watch** for shipping security news, filtered to the last seven days.
- **Public cameras, travel, communications and my-area pages** for everyday checking.

### Stay informed without an account

- **RSS alerts:** only notable changes, such as a threat level change, a very strong earthquake or a red official alert. Not a message every 30 minutes.
- **English and Greek:** the whole site, written in plain everyday language in both.
- **No account:** nothing to sign up for, and no paywall.

## Privacy

Atlas is a static site. There is no Atlas account and no Atlas server collecting your details.

- Your saved areas, readiness answers, four-week progress and household plan are stored only in your browser, on your device.
- Hazard filtering for Near Me happens on your device.
- A few features need an outside service to work. City name search and air quality for your selected area send the search text or coordinates to Open-Meteo. The map loads map data from OpenFreeMap. The household plan route button, only when you press it, sends the two points to OSRM to calculate a walking route. Each page says this where it applies.
- The Gear page contains affiliate links, disclosed at the top of that page. Clicking one takes you to Amazon or AliExpress under their own terms.

## How it works

Atlas has no backend server to run or pay for.

1. A Python script, [`update.py`](update.py), collects public data from the sources below.
2. GitHub Actions runs it about every 30 minutes.
3. The script writes [`feed.json`](feed.json) and [`rss.xml`](rss.xml) back to this repository.
4. GitHub Pages serves the static HTML pages. The pages read `feed.json` in your browser and draw everything locally.

If a source does not answer, Atlas says so. It keeps the last good values clearly marked as old, or shows an honest empty state. It does not invent numbers to fill a panel.

The composite score is documented on the dashboard itself, under "How this score is made", including which parts were missing. Missing parts are left out and the remaining weights are shared out again, instead of pretending a missing source means zero risk.

## Data sources

Data belongs to its sources and stays under their own terms. The code license below does not change that.

| Area | Sources |
| --- | --- |
| Earthquakes and hazards | USGS, GDACS |
| Satellite heat spots | NASA FIRMS (VIIRS), place names from OpenStreetMap through Nominatim |
| Government alerts | GDACS, NWS, CISA, MARAD when it answers |
| News | Public RSS feeds |
| Aircraft | adsb.fi, with adsb.lol as a fallback |
| Naval Watch | gCaptain shipping security feed, MARAD when it answers |
| Radiation | Safecast, BfS ODL-Info, ASNR Téléray |
| Space weather | NOAA SWPC |
| Air quality and city search | Open-Meteo, using CAMS model data |
| Disease outbreaks | WHO Disease Outbreak News |
| Markets and exchange rates | Yahoo Finance, Stooq fallback, CoinGecko for Bitcoin |
| Map | OpenFreeMap and MapLibre GL, data from OpenStreetMap |
| Walking route in the household plan | OSRM, only when the visitor presses the button |
| Critical systems | Public status checks, including Cloudflare Radar |

## Run it locally

You only need Python 3 and a browser. There is nothing to install for the website itself.

```bash
git clone https://github.com/atlasintelmonitor/global-dashboard.git
cd global-dashboard
python3 -m http.server 8000
```

Then open <http://localhost:8000/index.html>.

To rebuild the data feed yourself:

```bash
python3 update.py
```

That rewrites `feed.json` and `rss.xml`. Some sources need keys, see below. Without them those sections simply report that their data is unavailable, and the rest still works.

## Secrets

Never commit keys to this repository. The GitHub Actions workflow reads these repository secrets by name:

- `FIRMS_MAP_KEY`: a free NASA FIRMS map key, used only inside the workflow to fetch satellite heat detections. It never appears in the website code.
- `CLOUDFLARE_API_TOKEN`: used by the workflow for the critical systems checks.

If you fork Atlas, add your own values under your fork's **Settings, Secrets and variables, Actions**. Do not paste key values into issues, pull requests or chat.

## Contributing

Contributions are welcome, especially:

- Clearer plain-language explanations, in English or Greek.
- Corrections to translations.
- New free public data sources with terms that allow reuse, with attribution.
- Accessibility and mobile layout fixes.
- Honest empty states and freshness labels where a source can go stale.

Please keep the house rules:

1. **Calm, not scary.** Clear information and a practical next step. No fear bait.
2. **Plain language for everyone.** Explain every number where it appears. Avoid jargon. In Greek, use everyday words.
3. **Honest data.** Show the source and the time. Never invent fallback values. If data is old or missing, say so on the page.
4. **Free means free.** No accounts, no paywalls, no dark patterns. Affiliate links only on the Gear page, disclosed at the top.
5. **Privacy first.** Personal details stay on the visitor's device. If a feature sends anything to an outside service, say so on the page before it happens.
6. **Both languages.** New visitor-facing text needs English and Greek.
7. **Few em dashes.** They read as machine-written to many visitors. Use commas, periods, colons or brackets instead.

## Roadmap

- Finish the current round of corrections and content additions.
- Make Atlas installable from the browser, so the guides, readiness check, four-week plan and household plan work offline, with the last downloaded feed clearly dated.
- Then package the same site as an Android APK for people who prefer an app, or who want to share it without a store.
- Keep improving local information, always from free public sources.

Live data still needs an internet connection to refresh. Offline, Atlas will show the last information it downloaded, with its time, rather than pretending it is new.

## License

The code in this repository is free software under the **GNU AGPL v3**. See [`LICENSE`](LICENSE).

Anyone can read the code, check how the numbers are made, reuse it and improve it, as long as improvements stay open under the same license. The license covers the code. The data belongs to its respective sources under their own terms, and the affiliate disclosure on the Gear page still applies to that page's links.

---

## Στα ελληνικά, με λίγα λόγια

Το Atlas Intel Monitor είναι ένας ήρεμος, δωρεάν πίνακας για το τι συμβαίνει στον κόσμο, μαζί με εργαλεία προετοιμασίας για το σπίτι. Χωρίς λογαριασμό και χωρίς συνδρομή.

Δεν είναι εδώ για να σε φοβίσει. Είναι εδώ για να σε βοηθήσει να προετοιμαστείς και να ξέρεις τι συμβαίνει, με απλά λόγια, στα ελληνικά και στα αγγλικά.

Θα βρεις συνολικό δείκτη με εξήγηση πώς βγαίνει, ημερήσια σύνοψη, χάρτη με ελληνικά ονόματα, τι γίνεται κοντά στην περιοχή σου, έλεγχο ετοιμότητας σπιτιού, πλάνο τεσσάρων εβδομάδων, εκτυπώσιμο πλάνο για όλο το σπίτι, οδηγούς προετοιμασίας, σεισμούς, θερμά σημεία από δορυφόρο, ποιότητα αέρα, διαστημικό καιρό, ακτινοβολία μόνο με πρόσφατες μετρήσεις, ειδήσεις, αγορές και ισοτιμίες, και ειδοποιήσεις RSS μόνο για σημαντικές αλλαγές.

Τα στοιχεία σου, περιοχές, απαντήσεις και πλάνο σπιτιού, μένουν στη συσκευή σου. Ο κώδικας είναι ανοιχτός με άδεια GNU AGPL v3, ώστε όποιος θέλει να δει πώς βγαίνουν οι αριθμοί.

Στη συνέχεια θέλουμε να γίνεται εγκατάσταση από τον περιηγητή και μετά εφαρμογή Android, ώστε οι οδηγοί και τα πλάνα να δουλεύουν και χωρίς ίντερνετ.

Το Atlas δεν είναι επίσημη υπηρεσία προειδοποίησης. Σε έκτακτη ανάγκη κάλεσε το **112** ή τον τοπικό αριθμό έκτακτης ανάγκης και ακολούθησε τις οδηγίες των αρχών.
