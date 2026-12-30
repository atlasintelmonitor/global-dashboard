import json
import os
import re
import time
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

OUTPUT_FILE = "feed.json"
USER_AGENT = "Mozilla/5.0 (compatible; AtlasIntelMonitor/1.9)"
CLOUDFLARE_API_TOKEN = os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()

RSS_FEEDS = [
    ("BBC World", "https://feeds.bbci.co.uk/news/world/rss.xml"),
    ("BBC Europe", "https://feeds.bbci.co.uk/news/world/europe/rss.xml"),
    ("BBC UK", "https://feeds.bbci.co.uk/news/uk/rss.xml"),
    ("Guardian World", "https://www.theguardian.com/world/rss"),
    ("Al Jazeera", "https://www.aljazeera.com/xml/rss/all.xml"),
    ("CISA Alerts", "https://www.cisa.gov/cybersecurity-advisories/all.xml"),
    ("MARAD Advisories", "https://www.maritime.dot.gov/msci/rss.xml"),
]

GOV_FEEDS = [
    ("GDACS", "https://www.gdacs.org/xml/rss.xml", "GLOBAL"),
    ("CISA", "https://www.cisa.gov/cybersecurity-advisories/all.xml", "CYBER"),
    ("MARAD", "https://www.maritime.dot.gov/msci/rss.xml", "MARITIME"),
]

# Μορφή: (name, region, pattern, ignore_case)
COUNTRY_RULES = [
    ("United Kingdom", "Europe", r"\b(?:U\.?K\.?|United Kingdom|Great Britain|Britain|British|England|Scotland|Wales|Northern Ireland|London|Edinburgh|Belfast|Westminster|Downing Street)\b", True),
    ("Greece", "Europe", r"\b(greece|greek|athens|aegean|thessaloniki)\b", True),
    ("Ukraine", "Europe", r"\b(ukraine|ukrainian|kyiv|kiev|kharkiv|odessa|zelensky)\b", True),
    ("Russia", "Europe", r"\b(russia|russian|moscow|kremlin)\b", True),
    ("France", "Europe", r"\b(france|french|paris)\b", True),
    ("Germany", "Europe", r"\b(germany|german|berlin)\b", True),
    ("Italy", "Europe", r"\b(italy|italian|rome)\b", True),
    ("Spain", "Europe", r"\b(spain|spanish|madrid)\b", True),
    ("Poland", "Europe", r"\b(poland|polish|warsaw)\b", True),
    ("Finland", "Europe", r"\b(finland|finnish|helsinki)\b", True),
    ("Sweden", "Europe", r"\b(sweden|swedish|stockholm)\b", True),
    ("Israel", "Middle East", r"\b(israel|israeli|tel aviv|jerusalem|gaza|hezbollah)\b", True),
    ("Iran", "Middle East", r"\b(iran|iranian|tehran)\b", True),
    ("China", "Asia-Pacific", r"\b(china|chinese|beijing|taiwan|hong kong)\b", True),
    ("Japan", "Asia-Pacific", r"\b(japan|japanese|tokyo)\b", True),
    ("Congo", "Africa", r"\b(congo|drc|kinshasa)\b", True),
    ("United States", "Americas", r"\b(?:U\.?S\.?|United States|Washington|Pentagon|White House|America)\b", False),
    ("European Union", "Europe", r"\b(?:EU|European Union|Brussels|European Commission)\b", False),
]

NAVAL_KEYWORDS = re.compile(
    r"\b(maritime|naval|navy|vessel|ship|tanker|cargo|piracy|strait|hormuz|red sea|bab el-mandeb|suez|malacca|bosphorus|aegean|coast guard|subsea|cable)\b",
    re.I,
)

STATUS_CHECKS = [
    ("Cloudflare", "https://www.cloudflarestatus.com/api/v2/status.json", "statuspage"),
    ("GitHub", "https://www.githubstatus.com/api/v2/status.json", "statuspage"),
    ("OpenAI", "https://status.openai.com/api/v2/status.json", "statuspage"),
    ("Discord", "https://discordstatus.com/api/v2/status.json", "statuspage"),
    ("Reddit", "https://www.redditstatus.com/api/v2/status.json", "statuspage"),
    ("DigitalOcean", "https://status.digitalocean.com/api/v2/status.json", "statuspage"),
    ("Atlassian", "https://status.atlassian.com/api/v2/status.json", "statuspage"),
    ("Zoom", "https://status.zoom.us/api/v2/status.json", "statuspage"),
    ("Vercel", "https://www.vercel-status.com/api/v2/status.json", "statuspage"),
    ("Microsoft 365", "https://status.cloud.microsoft/", "http"),
    ("Microsoft Azure", "https://azure.status.microsoft/", "http"),
    ("Meta", "https://metastatus.com/", "http"),
    ("Google Workspace", "https://www.google.com/appsstatus/dashboard/", "http"),
    ("AWS", "https://health.aws.amazon.com/health/status", "http"),
    ("USGS Quakes", "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/4.5_day.geojson", "http"),
    ("ADSB.fi", "https://opendata.adsb.fi/api/v2/mil", "http"),
]

MIL_ENDPOINTS = [
    "https://opendata.adsb.fi/api/v2/mil",
    "https://api.adsb.fi/v2/mil",
]

RAD_TARGETS = [
    ("Athens (Safecast)", 37.9838, 23.7275, 50000),
    ("Edinburgh (Safecast)", 55.9533, -3.1883, 60000),
    ("Vienna (Safecast)", 48.2082, 16.3738, 50000),
]


def fetch_text(url: str, timeout: int = 15, extra_headers=None) -> str:
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json, application/xml, text/xml, text/csv, */*",
    }
    if extra_headers:
        headers.update(extra_headers)
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def check_http_ok(url: str, timeout: int = 15) -> bool:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "*/*",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        code = getattr(resp, "status", 200)
        return 200 <= code < 400


def fetch_json(url: str, timeout: int = 15, extra_headers=None):
    return json.loads(fetch_text(url, timeout=timeout, extra_headers=extra_headers))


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


def parse_datetime(raw: str):
    """Return (iso_utc, date_only) for RSS/Atom dates, or (None, False)."""
    if not raw:
        return None, False
    raw = raw.strip()
    # Date-only values must not be presented as a precise time of day.
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        try:
            dt = datetime.fromisoformat(raw).replace(tzinfo=timezone.utc)
            return dt.isoformat().replace("+00:00", "Z"), True
        except ValueError:
            return None, False
    try:
        dt = parsedate_to_datetime(raw)
    except Exception:
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except Exception:
            return None, False
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"), False


def iso_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def detect_country(text: str, source: str = ""):
    for name, region, pattern, ignore_case in COUNTRY_RULES:
        flags = re.I if ignore_case else 0
        if re.search(pattern, text, flags):
            return name, region
    if source == "BBC UK":
        return "United Kingdom", "Europe"
    if source == "BBC Europe":
        return "Europe", "Europe"
    return "World", "Global"


def parse_rss_items(xml_data: str, limit: int = 20):
    root = ET.fromstring(xml_data)
    items = root.findall(".//item") or root.findall(".//{http://www.w3.org/2005/Atom}entry")
    parsed = []
    for item in items[:limit]:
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

        pub_el = None
        for tag in ("pubDate", "published", "updated", "date",
                    "{http://www.w3.org/2005/Atom}published",
                    "{http://www.w3.org/2005/Atom}updated",
                    "{http://purl.org/dc/elements/1.1/}date"):
            pub_el = item.find(tag)
            if pub_el is not None and pub_el.text:
                break
        raw_date = pub_el.text.strip() if pub_el is not None and pub_el.text else ""
        published_at, date_only = parse_datetime(raw_date)
        pub_time = "" if date_only else format_time(raw_date)
        parsed.append((title, link, pub_time, published_at, date_only))
    return parsed


def load_wire_and_countries():
    wire = []
    naval = []
    seen_titles = set()
    country_counts = Counter()
    country_regions = {}
    country_alerts = Counter()

    for source, url in RSS_FEEDS:
        try:
            xml_data = fetch_text(url)
            items = parse_rss_items(xml_data, limit=20)
        except Exception:
            continue

        for title, link, pub_time, published_at, date_only in items:
            title_key = title.strip().lower()
            if title_key in seen_titles:
                continue
            seen_titles.add(title_key)

            country, region = detect_country(title, source=source)
            is_alert = bool(re.search(r"\b(alert|advisory|warning|emergency|evacuat|cve|critical|sanction|strike|attack)\b", title.lower()))
            tags = ["alerts"] if is_alert else []

            if country != "World":
                country_counts[country] += 1
                country_regions[country] = region
                if is_alert:
                    country_alerts[country] += 1

            is_naval = bool(NAVAL_KEYWORDS.search(title) or source == "MARAD Advisories")
            entry = {
                "title": title,
                "url": link,
                "source": source,
                "time": pub_time,
                "published_at": published_at,
                "date_only": date_only,
                "country": country,
                "region": region,
                "category": "Naval" if is_naval else ("Alert" if is_alert else "Wire"),
                "tags": tags,
                "critical": is_alert,
            }
            wire.append(entry)

            if is_naval and len(naval) < 15:
                naval.append({
                    "title": title,
                    "url": link,
                    "zone": country if country != "World" else region,
                    "source": source,
                    "time": pub_time,
                    "published_at": published_at,
                    "date_only": date_only,
                })

    # Newest first; undated items go last rather than looking current.
    wire.sort(key=lambda x: x.get("published_at") or "", reverse=True)
    naval.sort(key=lambda x: x.get("published_at") or "", reverse=True)

    countries = [
        {
            "name": name,
            "region": country_regions.get(name, "Global"),
            "count": count,
            "alert": country_alerts[name] > 0,
        }
        for name, count in country_counts.most_common(40)
    ]
    return wire[:140], countries, naval


def load_cloudflare_radar_outages():
    if not CLOUDFLARE_API_TOKEN:
        return []
    outages = []
    try:
        url = "https://api.cloudflare.com/client/v4/radar/annotations/outages?limit=5&dateRange=7d"
        data = fetch_json(
            url,
            timeout=12,
            extra_headers={"Authorization": f"Bearer {CLOUDFLARE_API_TOKEN}"},
        )
        annotations = (data.get("result") or {}).get("annotations") or []
        for ann in annotations:
            desc = (ann.get("description") or "").strip()
            locs = ann.get("locations") or []
            loc_str = ", ".join(locs[:2]) if locs else "Global"
            outage_type = ((ann.get("outage") or {}).get("outageType") or "OUTAGE").upper()
            title = f"Internet Outage ({loc_str}): {desc[:90]}" if desc else f"Internet Outage ({loc_str}) · {outage_type}"
            published_at, date_only = parse_datetime(ann.get("startDate") or ann.get("start_date") or "")
            outages.append({
                "title": title,
                "url": ann.get("linkedUrl") or "https://radar.cloudflare.com/outage-center",
                "level": "RADAR",
                "source": "Cloudflare Radar",
                "published_at": published_at,
                "date_only": date_only,
            })
    except Exception:
        pass
    return outages


def load_gov_alerts(wire):
    alerts = []
    seen = set()

    for item in load_cloudflare_radar_outages():
        if item["title"] not in seen:
            seen.add(item["title"])
            alerts.append(item)

    for source, url, level in GOV_FEEDS:
        try:
            xml_data = fetch_text(url, timeout=12)
            for title, link, pub_time, published_at, date_only in parse_rss_items(xml_data, limit=6):
                if title in seen:
                    continue
                seen.add(title)
                alerts.append({
                    "title": title,
                    "url": link or "#",
                    "level": level,
                    "source": source,
                    "time": pub_time,
                    "published_at": published_at,
                    "date_only": date_only,
                })
        except Exception:
            continue

    try:
        nws = fetch_json("https://api.weather.gov/alerts/active?severity=Severe,Extreme&limit=5", timeout=10)
        for feat in (nws.get("features") or [])[:5]:
            props = feat.get("properties") or {}
            headline = props.get("headline") or props.get("event") or ""
            if headline and headline not in seen:
                seen.add(headline)
                published_at, date_only = parse_datetime(props.get("sent") or props.get("effective") or "")
                alerts.append({
                    "title": headline,
                    "url": props.get("@id") or "https://www.weather.gov/",
                    "level": "NWS",
                    "source": "NWS",
                    "published_at": published_at,
                    "date_only": date_only,
                    "expires_at": parse_datetime(props.get("expires") or "")[0],
                })
    except Exception:
        pass

    if len(alerts) < 5:
        for item in wire:
            if (item.get("source") == "CISA Alerts" or item.get("critical")) and item["title"] not in seen:
                seen.add(item["title"])
                alerts.append({
                    "title": item["title"],
                    "url": item["url"] or "#",
                    "level": "OFFICIAL",
                    "source": item.get("source"),
                    "published_at": item.get("published_at"),
                    "date_only": item.get("date_only", False),
                })
            if len(alerts) >= 12:
                break

    alerts.sort(key=lambda x: x.get("published_at") or "", reverse=True)
    return alerts[:15]


def load_radiation():
    stations = []

    for label, lat, lon, dist in RAD_TARGETS:
        try:
            url = (
                f"https://api.safecast.org/measurements.json"
                f"?distance={dist}&latitude={lat}&longitude={lon}&order=captured_at+desc&per_page=5"
            )
            data = fetch_json(url, timeout=12)
            if not isinstance(data, list):
                continue
            for rec in data:
                val = rec.get("value")
                unit = (rec.get("unit") or "").lower()
                if val is None:
                    continue
                num = float(val)
                if num <= 0:
                    continue
                if unit == "cpm":
                    nsvh = round(num * 3.0, 1)
                elif "usv" in unit or "µsv" in unit or "μsv" in unit:
                    nsvh = round(num * 1000.0, 1)
                else:
                    nsvh = round(num, 1)
                captured_at, _ = parse_datetime(rec.get("captured_at") or "")
                stations.append({
                    "station": label,
                    "value": nsvh,
                    "source": "Safecast",
                    "captured_at": captured_at,
                    "device_id": rec.get("device_id"),
                })
                break
        except Exception:
            continue

    if len(stations) < 3:
        try:
            bfs_url = (
                "https://www.imis.bfs.de/ogc/opendata/ows"
                "?service=WFS&version=1.1.0&request=GetFeature"
                "&typeName=opendata:odlinfo_odl_1h_latest"
                "&outputFormat=application/json&maxFeatures=3"
            )
            data = fetch_json(bfs_url, timeout=12)
            for feat in (data.get("features") or []):
                props = feat.get("properties") or {}
                name = props.get("name") or props.get("id") or "EU Station"
                val = props.get("value")
                if val is None:
                    continue
                nsvh = round(float(val) * 1000.0, 1)
                captured_at, _ = parse_datetime(
                    props.get("end_measure") or props.get("start_measure") or props.get("date") or ""
                )
                stations.append({
                    "station": f"{name} (BfS EU)",
                    "value": nsvh,
                    "source": "BfS ODL-Info",
                    "captured_at": captured_at,
                })
                if len(stations) >= 6:
                    break
        except Exception:
            pass

    return stations


def load_markets():
    markets = []
    yahoo_items = [
        ("GOLD", "GC=F", "$"),
        ("S&P 500", "^GSPC", ""),
        ("OIL · BRENT", "BZ=F", "$"),
    ]
    for label, sym, prefix in yahoo_items:
        try:
            url = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?interval=1d&range=1d"
            data = fetch_json(url, timeout=10)
            meta = data["chart"]["result"][0]["meta"]
            val = meta.get("regularMarketPrice")
            if val is not None:
                entry = {"label": label, "value": f"{prefix}{float(val):,.2f}", "source": "Yahoo Finance"}
                prev = meta.get("chartPreviousClose") or meta.get("previousClose")
                if prev:
                    entry["change_pct"] = round((float(val) - float(prev)) / float(prev) * 100, 2)
                ts = meta.get("regularMarketTime")
                if isinstance(ts, (int, float)):
                    entry["as_of"] = datetime.fromtimestamp(ts, timezone.utc).isoformat().replace("+00:00", "Z")
                markets.append(entry)
        except Exception:
            continue

    have = {m["label"] for m in markets}
    stooq_items = [
        ("GOLD", "xauusd", "$"),
        ("S&P 500", "^spx", ""),
        ("OIL · BRENT", "cb.f", "$"),
    ]
    for label, sym, prefix in stooq_items:
        if label in have:
            continue
        try:
            csv_text = fetch_text(f"https://stooq.com/q/l/?s={sym}&f=sd2t2ohlcv&h&e=csv", timeout=10)
            lines = [ln.strip() for ln in csv_text.splitlines() if ln.strip()]
            if len(lines) >= 2:
                parts = lines[1].split(",")
                if len(parts) >= 7 and parts[6] not in ("N/D", ""):
                    val = float(parts[6])
                    entry = {"label": label, "value": f"{prefix}{val:,.2f}", "source": "Stooq"}
                    as_of, _ = parse_datetime(f"{parts[1]}T{parts[2]}Z" if len(parts) > 2 else parts[1])
                    if as_of:
                        entry["as_of"] = as_of
                    if len(parts) >= 4 and parts[3] not in ("N/D", "") and float(parts[3]):
                        entry["change_pct"] = round((val - float(parts[3])) / float(parts[3]) * 100, 2)
                        entry["change_basis"] = "vs open"
                    markets.append(entry)
        except Exception:
            continue

    try:
        btc = fetch_json(
            "https://api.coingecko.com/api/v3/simple/price?ids=bitcoin&vs_currencies=usd"
            "&include_24hr_change=true&include_last_updated_at=true",
            timeout=10,
        )
        coin = btc.get("bitcoin", {})
        price = coin.get("usd")
        if price is not None:
            entry = {"label": "BITCOIN", "value": f"${price:,.0f}", "source": "CoinGecko"}
            if coin.get("usd_24h_change") is not None:
                entry["change_pct"] = round(float(coin["usd_24h_change"]), 2)
                entry["change_basis"] = "24h"
            if isinstance(coin.get("last_updated_at"), (int, float)):
                entry["as_of"] = datetime.fromtimestamp(
                    coin["last_updated_at"], timezone.utc
                ).isoformat().replace("+00:00", "Z")
            markets.append(entry)
    except Exception:
        pass

    return markets


def load_hazards():
    hazards = []
    try:
        data = fetch_json("https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/4.5_day.geojson", timeout=12)
        features = sorted(
            data.get("features") or [],
            key=lambda f: (f.get("properties") or {}).get("time") or 0,
            reverse=True,
        )
        for feat in features[:10]:
            props = feat.get("properties") or {}
            mag = props.get("mag")
            place = props.get("place") or "Quake"
            coords = (feat.get("geometry") or {}).get("coordinates") or []
            entry = {
                "title": f"M{mag} · {place}",
                "severity": "HIGH" if (mag or 0) >= 6.0 else "MOD",
                "source": "USGS",
                "url": props.get("url"),
                "magnitude": mag,
            }
            if isinstance(props.get("time"), (int, float)):
                entry["published_at"] = datetime.fromtimestamp(
                    props["time"] / 1000, timezone.utc
                ).isoformat().replace("+00:00", "Z")
            if len(coords) >= 3 and isinstance(coords[2], (int, float)):
                entry["depth_km"] = round(float(coords[2]), 1)
            hazards.append(entry)
    except Exception:
        pass
    return hazards


def check_statuspage(url: str):
    """Return (status, detail) from a Statuspage-style JSON endpoint."""
    last_err = None
    for attempt in range(2):
        try:
            data = fetch_json(url, timeout=15)
            status_obj = data.get("status") or {}
            ind = (status_obj.get("indicator") or "").lower()
            detail = (status_obj.get("description") or "").strip() or None
            if ind in ("major", "critical"):
                return "down", detail
            if ind in ("minor", "maintenance"):
                return "degraded", detail
            if ind in ("none", "operational", ""):
                return "operational", detail
            return "degraded", detail
        except Exception as exc:
            last_err = exc
            if attempt == 0:
                time.sleep(1)

    # Fallback: απλός HTTP έλεγχος στη βασική σελίδα status αν το JSON δεν απάντησε
    base_url = url.split("/api/v2/")[0]
    try:
        ok = check_http_ok(base_url, timeout=15)
        return ("operational" if ok else "down"), "status API unreachable; HTTP check only"
    except Exception:
        return "unknown", "status check failed"


def load_systems():
    systems = []
    for entry in STATUS_CHECKS:
        name = entry[0]
        url = entry[1]
        kind = entry[2] if len(entry) > 2 else "statuspage"

        detail = None
        try:
            if kind == "http":
                # A reachable status page is not proof the service is healthy;
                # say so instead of presenting this as a real status feed.
                status = "operational" if check_http_ok(url, timeout=15) else "down"
                detail = "HTTP reachability check only"
            else:
                status, detail = check_statuspage(url)
        except Exception:
            status = "unknown"
            detail = "status check failed"

        systems.append({
            "name": name,
            "status": status,
            "url": url.split("/api/v2/")[0] if kind == "statuspage" else url,
            "checked_at": iso_now(),
            "detail": detail,
        })
    return systems


def load_aircraft_and_doomsday():
    military = []
    aircraft = []
    model_counts = Counter()
    jets_count = 0
    untracked_count = 0
    military_count = 0
    ac_list = []

    for endpoint in MIL_ENDPOINTS:
        try:
            data = fetch_json(endpoint, timeout=15)
            candidate = data.get("ac") or []
            if candidate:
                ac_list = candidate
                break
        except Exception:
            continue

    jet_prefixes = ("GLF", "GLEX", "G280", "G550", "G650", "G700", "CL35", "CL60", "BD70", "FA7X", "FA8X", "E55P", "C56X", "C68A", "C700")

    for ac in ac_list:
        hex_code = (ac.get("hex") or "").strip().upper()
        callsign = (ac.get("flight") or "").strip()
        if re.fullmatch(r"[@_\-\s]+", callsign):
            callsign = ""
        ac_type = (ac.get("t") or "").strip().upper()
        alt_baro = ac.get("alt_baro")
        on_ground = alt_baro == "ground" or alt_baro == 0
        alt_fl = round(alt_baro / 100) if isinstance(alt_baro, (int, float)) and alt_baro else None
        speed = ac.get("gs")

        is_jet = ac_type.startswith(jet_prefixes)
        is_untracked = not callsign and not ac_type
        category = "Business/VIP" if is_jet else ("Untracked" if is_untracked else "Military")

        if is_jet:
            jets_count += 1
        elif is_untracked:
            untracked_count += 1
        else:
            military_count += 1
        if ac_type:
            model_counts[ac_type] += 1

        entry = {
            "hex": hex_code,
            "callsign": callsign,
            "type": ac_type,
            "category": category,
            "alt": alt_fl,
            "on_ground": on_ground,
            "speed": round(speed) if isinstance(speed, (int, float)) else None,
        }
        aircraft.append(entry)

    military = sorted(
        aircraft,
        key=lambda a: (not (a["callsign"] or a["type"]), a["category"] == "Untracked"),
    )[:15]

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
        # Category counts must add up to tracked_total; previously
        # "military" held the total, double-counting jets/untracked.
        "military": military_count,
        "untracked": untracked_count,
        "tracked_total": mil_count,
        "aircraft_shown": min(60, len(aircraft)),
        "delta": f"{mil_count} tracked live",
        "drivers": {
            "tracked_total": mil_count,
            "business_jets": jets_count,
            "military": military_count,
            "untracked": untracked_count,
            "basis": "adsb.fi military snapshot count + business/VIP jet count thresholds",
        },
        "top_models": top_models,
        "aircraft": aircraft[:60],
    }
    return military, doomsday, len(ac_list) > 0


def build_briefs(wire):
    """Counts + top headlines per region from the current wire snapshot.

    EU excludes UK/Russia so the four boxes do not double-count each other.
    Counts cover the articles in this snapshot, not a fixed time window;
    the UI says so rather than implying "last 24h".
    """
    def matches(code, item):
        if code == "UK":
            return item["country"] == "United Kingdom"
        if code == "US":
            return item["country"] == "United States"
        if code == "RU":
            return item["country"] == "Russia"
        return item["region"] == "Europe" and item["country"] not in ("United Kingdom", "Russia")

    briefs = []
    for code in ("UK", "US", "EU", "RU"):
        items = [x for x in wire if matches(code, x)]
        briefs.append({
            "code": code,
            "count": len(items),
            "summary": f"Wire items: {len(items)}",
            "headlines": [
                {
                    "title": x["title"],
                    "url": x["url"],
                    "source": x["source"],
                    "published_at": x.get("published_at"),
                    "date_only": x.get("date_only", False),
                }
                for x in items[:3]
            ],
        })
    return briefs


def main():
    previous = {}
    if os.path.exists(OUTPUT_FILE):
        try:
            with open(OUTPUT_FILE, "r", encoding="utf-8") as f:
                previous = json.load(f)
        except Exception:
            previous = {}

    generated_at = iso_now()
    prev_at = previous.get("generated_at") or previous.get("updated_at")

    def choose(fresh, key):
        """Fresh data, else previous data flagged stale with its own time."""
        if fresh:
            return fresh, {"as_of": generated_at, "stale": False}
        return previous.get(key) or [], {"as_of": prev_at, "stale": True}

    wire_raw, countries_raw, naval = load_wire_and_countries()
    wire, wire_status = choose(wire_raw, "wire")
    countries, _ = choose(countries_raw, "countries")
    markets, markets_status = choose(load_markets(), "markets")
    hazards, hazards_status = choose(load_hazards(), "hazards")
    systems, systems_status = choose(load_systems(), "systems")
    radiation, radiation_status = choose(load_radiation(), "radiation")
    military_raw, doomsday, mil_ok = load_aircraft_and_doomsday()
    gov_alerts, gov_status = choose(load_gov_alerts(wire_raw), "gov_alerts")

    if mil_ok:
        military = military_raw
        threat_level = doomsday["level"]
        mil_status = {"as_of": generated_at, "stale": False}
    else:
        military = previous.get("military") or []
        doomsday = previous.get("doomsday") or doomsday
        threat_level = previous.get("threat_level") or doomsday["level"]
        mil_status = {"as_of": prev_at, "stale": True}

    # Naval comes from the same wire snapshot: if the wire loaded and no
    # naval items matched, that is a real empty state, not a reason to
    # resurrect an old headline as if it were current.
    if wire_raw:
        naval_status = {"as_of": generated_at, "stale": False}
    else:
        naval = previous.get("naval") or []
        naval_status = {"as_of": prev_at, "stale": True}

    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    payload = {
        "updated_at": now_str,
        "generated_at": generated_at,
        "threat_level": threat_level,
        "markets": markets,
        "briefs": build_briefs(wire),
        "wire": wire,
        "countries": countries,
        "systems": systems,
        "radiation": radiation,
        "military": military,
        "naval": naval,
        "gov_alerts": gov_alerts,
        "hazards": hazards,
        "doomsday": doomsday,
        "section_status": {
            "wire": wire_status,
            "markets": markets_status,
            "systems": systems_status,
            "radiation": radiation_status,
            "military": mil_status,
            "naval": naval_status,
            "gov_alerts": gov_status,
            "hazards": hazards_status,
        },
    }

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
