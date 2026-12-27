import json
import os
import re
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

OUTPUT_FILE = "feed.json"
USER_AGENT = "MacroWireBot/1.0 (static-osint-dashboard)"

RSS_FEEDS = [
    ("BBC World", "https://feeds.bbci.co.uk/news/world/rss.xml"),
    ("Guardian World", "https://www.theguardian.com/world/rss"),
    ("Al Jazeera", "https://www.aljazeera.com/xml/rss/all.xml"),
    ("CISA Alerts", "https://www.cisa.gov/cybersecurity-advisories/all.xml"),
]

COUNTRY_RULES = [
    ("United States", "Americas", r"\b(u\.?s\.?|united states|washington|pentagon|white house|america)\b"),
    ("United Kingdom", "Europe", r"\b(u\.?k\.?|britain|british|london|downing street)\b"),
    ("Greece", "Europe", r"\b(greece|greek|athens|aegean)\b"),
    ("Ukraine", "Europe", r"\b(ukraine|kyiv|kiev|kharkiv|odessa)\b"),
    ("Russia", "Europe", r"\b(russia|russian|moscow|kremlin)\b"),
    ("Israel", "Middle East", r"\b(israel|israeli|tel aviv|jerusalem)\b"),
    ("Iran", "Middle East", r"\b(iran|iranian|tehran)\b"),
    ("China", "Asia-Pacific", r"\b(china|chinese|beijing|taiwan)\b"),
    ("Japan", "Asia-Pacific", r"\b(japan|japanese|tokyo)\b"),
    ("Congo", "Africa", r"\b(congo|drc|kinshasa)\b"),
]

STATUS_CHECKS = [
    ("Cloudflare", "https://www.cloudflarestatus.com/api/v2/status.json"),
    ("GitHub", "https://www.githubstatus.com/api/v2/status.json"),
    ("OpenAI", "https://status.openai.com/api/v2/status.json"),
]


def fetch_text(url: str, timeout: int = 12) -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json, application/xml, text/xml, */*",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def fetch_json(url: str, timeout: int = 12):
    return json.loads(fetch_text(url, timeout=timeout))


def clean_html(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text or "")).strip()


def format_time(raw: str) -> str:
    if not raw:
        return ""
    try:
        dt = parsedate_to_datetime(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).strftime("%H:%M UTC")
    except Exception:
        return raw[:16]


def detect_country(text: str):
    low = text.lower()
    for name, region, pattern in COUNTRY_RULES:
        if re.search(pattern, low):
            return name, region
    return "World", "Europe"


def load_wire_and_countries():
    wire = []
    country_counts = Counter()
    country_regions = {}
    country_alerts = Counter()

    for source, url in RSS_FEEDS:
        try:
            xml_data = fetch_text(url)
            root = ET.fromstring(xml_data)
        except Exception:
            continue

        items = root.findall(".//item")
        if not items:
            items = root.findall(".//{http://www.w3.org/2005/Atom}entry")

        for item in items[:15]:
            title_el = item.find("title")
            if title_el is None:
                title_el = item.find("{http://www.w3.org/2005/Atom}title")
            title = clean_html(title_el.text if title_el is not None and title_el.text else "")
            if not title:
                continue

            link = ""
            link_el = item.find("link")
            if link_el is not None:
                link = (link_el.text or link_el.attrib.get("href") or "").strip()
            if not link:
                atom_link = item.find("{http://www.w3.org/2005/Atom}link")
                if atom_link is not None:
                    link = (atom_link.attrib.get("href") or "").strip()

            pub_el = item.find("pubDate")
            if pub_el is None:
                pub_el = item.find("updated")
            pub_time = format_time(pub_el.text if pub_el is not None and pub_el.text else "")

            country, region = detect_country(title)
            is_alert = bool(re.search(r"\b(alert|advisory|warning|emergency|evacuat|cve|critical)\b", title.lower()))
            tags = ["alerts"] if is_alert else []

            if country != "World":
                country_counts[country] += 1
                country_regions[country] = region
                if is_alert:
                    country_alerts[country] += 1

            wire.append({
                "title": title,
                "url": link,
                "source": source,
                "time": pub_time,
                "country": country,
                "region": region,
                "category": "Alert" if is_alert else "Wire",
                "tags": tags,
                "critical": is_alert,
            })

    countries = [
        {
            "name": name,
            "region": country_regions.get(name, "Europe"),
            "count": count,
            "alert": country_alerts[name] > 0,
        }
        for name, count in country_counts.most_common(40)
    ]
    return wire[:60], countries


def load_markets():
    markets = []
    symbols = [
        ("GOLD", "GC=F", "$"),
        ("S&P 500", "%5EGSPC", ""),
        ("OIL · BRENT", "BZ=F", "$"),
    ]
    for label, sym, prefix in symbols:
        try:
            data = fetch_json(f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range=1d&interval=1d")
            meta = data["chart"]["result"][0]["meta"]
            price = meta.get("regularMarketPrice")
            if price is not None:
                markets.append({"label": label, "value": f"{prefix}{price:,.2f}"})
        except Exception:
            continue

    try:
        btc = fetch_json("https://api.coingecko.com/api/v3/simple/price?ids=bitcoin&vs_currencies=usd")
        price = btc.get("bitcoin", {}).get("usd")
        if price is not None:
            markets.append({"label": "BITCOIN", "value": f"${price:,.0f}"})
    except Exception:
        pass

    return markets


def load_hazards():
    hazards = []
    try:
        data = fetch_json("https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/4.5_day.geojson")
        for feat in (data.get("features") or [])[:10]:
            props = feat.get("properties") or {}
            mag = props.get("mag")
            place = props.get("place") or "Quake"
            hazards.append({
                "title": f"M{mag} · {place}",
                "severity": "HIGH" if (mag or 0) >= 6.0 else "MOD",
            })
    except Exception:
        pass
    return hazards


def load_systems():
    systems = []
    for name, url in STATUS_CHECKS:
        status = "operational"
        try:
            data = fetch_json(url, timeout=8)
            ind = ((data.get("status") or {}).get("indicator") or "").lower()
            if ind in ("major", "critical"):
                status = "down"
            elif ind in ("minor", "maintenance"):
                status = "degraded"
        except Exception:
            status = "degraded"
        systems.append({"name": name, "status": status})
    return systems


def load_aircraft_and_doomsday():
    military = []
    aircraft = []
    model_counts = Counter()
    jets_count = 0
    untracked_count = 0

    try:
        data = fetch_json("https://api.adsb.fi/v2/mil", timeout=15)
        ac_list = data.get("ac") or []
    except Exception:
        ac_list = []

    jet_prefixes = ("GLF", "GLEX", "G280", "G550", "G650", "G700", "CL35", "CL60", "BD70", "FA7X", "FA8X", "E55P", "C56X", "C68A", "C700")

    for ac in ac_list:
        hex_code = (ac.get("hex") or "").strip().upper()
        callsign = (ac.get("flight") or "").strip()
        ac_type = (ac.get("t") or "").strip().upper()
        alt_baro = ac.get("alt_baro")
        alt_fl = round(alt_baro / 100) if isinstance(alt_baro, (int, float)) else None
        speed = ac.get("gs")

        is_jet = ac_type.startswith(jet_prefixes)
        is_untracked = not callsign and not ac_type
        category = "Business/VIP" if is_jet else ("Untracked" if is_untracked else "Military")

        if is_jet:
            jets_count += 1
        if is_untracked:
            untracked_count += 1
        if ac_type:
            model_counts[ac_type] += 1

        entry = {
            "hex": hex_code,
            "callsign": callsign,
            "type": ac_type,
            "category": category,
            "alt": alt_fl,
            "speed": round(speed) if isinstance(speed, (int, float)) else None,
        }
        aircraft.append(entry)
        if len(military) < 15:
            military.append(entry)

    mil_count = len(ac_list)
    if mil_count >= 250 or jets_count >= 15:
        level = "LEVEL 4 · HIGH"
    elif mil_count >= 120 or jets_count >= 5:
        level = "LEVEL 3 · GUARDED"
    elif mil_count > 0:
        level = "LEVEL 2 · ELEVATED"
    else:
        level = "LEVEL 1 · NORMAL"

    top_models = [{"model": m, "count": c} for m, c in model_counts.most_common(8)]

    doomsday = {
        "level": level,
        "business_jets": jets_count,
        "military": mil_count,
        "untracked": untracked_count,
        "delta": f"{mil_count} mil live",
        "top_models": top_models,
        "aircraft": aircraft[:60],
    }
    return military, doomsday


def main():
    previous = {}
    if os.path.exists(OUTPUT_FILE):
        try:
            with open(OUTPUT_FILE, "r", encoding="utf-8") as f:
                previous = json.load(f)
        except Exception:
            previous = {}

    wire, countries = load_wire_and_countries()
    markets = load_markets() or previous.get("markets") or []
    hazards = load_hazards() or previous.get("hazards") or []
    systems = load_systems() or previous.get("systems") or []
    military, doomsday = load_aircraft_and_doomsday()

    if not wire and not markets and not military and previous:
        return

    gov_alerts = [
        {"title": item["title"], "url": item["url"], "level": "OFFICIAL"}
        for item in wire
        if item.get("source") == "CISA Alerts" or item.get("critical")
    ][:10]

    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    payload = {
        "updated_at": now_str,
        "threat_level": doomsday["level"],
        "markets": markets,
        "briefs": [
            {"code": "UK", "summary": f"Wire items: {sum(1 for x in wire if x['country']=='United Kingdom')}"},
            {"code": "US", "summary": f"Wire items: {sum(1 for x in wire if x['country']=='United States')}"},
            {"code": "EU", "summary": f"Wire items: {sum(1 for x in wire if x['region']=='Europe')}"},
            {"code": "RU", "summary": f"Wire items: {sum(1 for x in wire if x['country']=='Russia')}"},
        ],
        "wire": wire,
        "countries": countries or previous.get("countries") or [],
        "systems": systems,
        "radiation": previous.get("radiation") or [],
        "military": military,
        "gov_alerts": gov_alerts,
        "hazards": hazards,
        "doomsday": doomsday,
    }

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
