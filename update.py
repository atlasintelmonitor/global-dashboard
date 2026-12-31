import csv
import io
import json
import math
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime, parsedate_to_datetime

OUTPUT_FILE = "feed.json"
RSS_OUTPUT_FILE = "rss.xml"
DASHBOARD_URL = "https://atlasintelmonitor.github.io/global-dashboard/index.html"
RSS_URL = "https://atlasintelmonitor.github.io/global-dashboard/rss.xml"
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
    r"\b(maritime|naval|navy|vessels?|ships?|tankers?|cargo|piracy|pirates?|hijack\w*|strait|hormuz|red sea|bab el-mandeb|suez|malacca|bosphorus|aegean|coast guard|subsea|cables?|shipping|merchant|carrier)\b",
    re.I,
)

# Maritime specialist feed used only for Naval Watch, not the general wire
# or threat score. MARAD's own RSS returns 403 to automated requests, and
# general news headlines rarely carry naval keywords, which left the panel
# permanently empty. gCaptain covers shipping security incidents directly.
NAVAL_FEEDS = [
    ("gCaptain", "https://gcaptain.com/feed/"),
]

# Specialist feed items must also look security related, so ordinary
# shipping business news stays out of Naval Watch.
NAVAL_SECURITY = re.compile(
    r"\b(attack\w*|threat\w*|security|piracy|pirates?|hijack\w*|warning|navy|naval|hormuz|red sea|bab el-mandeb|suez|malacca|strait|ablaze|seized|boarding|missile|drone|houthi|sanctions?)\b",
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

# (source name, URL). adsb.lol is a different aggregator with similar
# coverage and the same response format; it is used only when adsb.fi
# fails, and counts may differ slightly between the two.
# (The old https://api.adsb.fi/v2/mil endpoint now returns 404.)
MIL_ENDPOINTS = [
    ("adsb.fi", "https://opendata.adsb.fi/api/v2/mil"),
    ("adsb.lol", "https://api.adsb.lol/v2/mil"),
]

# Radiation is shown only for cities with a verified fresh source.
# Athens and London use Safecast crowdsourced sensors. Berlin uses the
# official BfS network and Paris uses the official ASNR Téléray network.
RAD_CITIES = [
    {"city": "athens", "station": "Athens", "source": "Safecast",
     "source_type": "crowdsourced", "attribution": "Safecast (CC0)",
     "lat": 37.9838, "lon": 23.7275},
    {"city": "london", "station": "London", "source": "Safecast",
     "source_type": "crowdsourced", "attribution": "Safecast (CC0)",
     "lat": 51.5074, "lon": -0.1278},
    {"city": "berlin", "station": "Berlin", "source": "BfS ODL-Info",
     "source_type": "official", "attribution": "BfS ODL-Info (dl-de/by-2-0)"},
    {"city": "paris", "station": "Paris", "source": "ASNR Téléray",
     "source_type": "official",
     "attribution": "ASNR Téléray (Licence Ouverte 2.0)"},
]
RAD_MAX_AGE = timedelta(hours=48)
RAD_MIN_NSVH = 5.0
RAD_MAX_NSVH = 10000.0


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
        parsed.append((title, link, pub_time, published_at, date_only, _rss_geo(item)))
    return parsed


def _rss_geo(item):
    """(lat, lon) from geo RSS elements (GDACS), or (None, None)."""
    lat = lon = None
    point = item.find("{http://www.georss.org/georss}point")
    if point is not None and point.text:
        parts = point.text.split()
        if len(parts) >= 2:
            try:
                lat, lon = float(parts[0]), float(parts[1])
            except ValueError:
                lat = lon = None
    if lat is None:
        lat_el = item.find("{http://www.w3.org/2003/01/geo/wgs84_pos#}lat")
        lon_el = item.find("{http://www.w3.org/2003/01/geo/wgs84_pos#}long")
        if lat_el is not None and lon_el is not None and lat_el.text and lon_el.text:
            try:
                lat, lon = float(lat_el.text), float(lon_el.text)
            except ValueError:
                lat = lon = None
    if lat is not None and lon is not None and -90 <= lat <= 90 and -180 <= lon <= 180:
        return round(lat, 4), round(lon, 4)
    return None, None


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

        for title, link, pub_time, published_at, date_only, _geo in items:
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

    # Specialist maritime feed, Naval Watch only.
    for source, url in NAVAL_FEEDS:
        try:
            items = parse_rss_items(fetch_text(url), limit=20)
        except Exception:
            continue
        for title, link, pub_time, published_at, date_only, _geo in items:
            title_key = title.strip().lower()
            if title_key in seen_titles or not (NAVAL_KEYWORDS.search(title) and NAVAL_SECURITY.search(title)):
                continue
            seen_titles.add(title_key)
            country, region = detect_country(title, source=source)
            naval.append({
                "title": title,
                "url": link,
                "zone": country if country != "World" else region,
                "source": source,
                "time": pub_time,
                "published_at": published_at,
                "date_only": date_only,
            })

    # Keep Naval Watch to the last 7 days so old items do not look current.
    cutoff = (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
    naval = [n for n in naval if not n.get("published_at") or n["published_at"] >= cutoff]

    # Newest first; undated items go last rather than looking current.
    wire.sort(key=lambda x: x.get("published_at") or "", reverse=True)
    naval.sort(key=lambda x: x.get("published_at") or "", reverse=True)
    naval = naval[:15]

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
            for title, link, pub_time, published_at, date_only, geo in parse_rss_items(xml_data, limit=6):
                if title in seen:
                    continue
                seen.add(title)
                entry = {
                    "title": title,
                    "url": link or "#",
                    "level": level,
                    "source": source,
                    "time": pub_time,
                    "published_at": published_at,
                    "date_only": date_only,
                }
                if geo[0] is not None:
                    entry["lat"], entry["lon"] = geo
                alerts.append(entry)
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


def _rad_datetime(raw):
    iso, _ = parse_datetime(str(raw or ""))
    if not iso:
        return None
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except Exception:
        return None


def _rad_median(values):
    vals = sorted(values)
    if not vals:
        return None
    mid = len(vals) // 2
    if len(vals) % 2:
        return vals[mid]
    return (vals[mid - 1] + vals[mid]) / 2.0


def _rad_number(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        num = float(value)
    except Exception:
        return None
    return num if math.isfinite(num) else None


def _rad_row(meta, value=None, captured_at=None, sample_count=0, now=None):
    now = now or datetime.now(timezone.utc)
    captured = _rad_datetime(captured_at) if isinstance(captured_at, str) else captured_at
    fresh = bool(
        value is not None
        and RAD_MIN_NSVH <= value <= RAD_MAX_NSVH
        and captured is not None
        and now - RAD_MAX_AGE <= captured <= now + timedelta(hours=1)
    )
    return {
        "city": meta["city"],
        "station": meta["station"],
        "value": round(float(value), 1) if fresh else None,
        "unit": "nSv/h",
        "source": meta["source"],
        "source_type": meta["source_type"],
        "attribution": meta["attribution"],
        "captured_at": (
            captured.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
            if captured else None
        ),
        "sample_count": int(sample_count or 0) if fresh else 0,
        "fresh": fresh,
    }


def _safecast_radiation(meta, now):
    # The order parameter is ignored by Safecast and old records come
    # first. A bounded captured_after/captured_before window is required;
    # captured_before also excludes future-dated junk records.
    start = now - timedelta(hours=2)
    query = urllib.parse.urlencode({
        "distance": 50000,
        "latitude": meta["lat"],
        "longitude": meta["lon"],
        "captured_after": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "captured_before": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "per_page": 500,
    })
    data = fetch_json(
        f"https://api.safecast.org/measurements.json?{query}", timeout=15
    )
    if not isinstance(data, list):
        return _rad_row(meta, now=now)
    samples = []
    for rec in data:
        if not isinstance(rec, dict):
            continue
        captured = _rad_datetime(rec.get("captured_at"))
        num = _rad_number(rec.get("value"))
        unit = str(rec.get("unit") or "").strip().lower()
        if captured is None or num is None:
            continue
        if unit == "cpm":
            # Safecast bGeigie conversion is about 334 cpm per µSv/h.
            nsvh = num * 1000.0 / 334.0
        elif unit in ("usv/h", "µsv/h", "μsv/h", "usv", "µsv", "μsv"):
            nsvh = num * 1000.0
        elif unit in ("nsv/h", "nsv"):
            nsvh = num
        else:
            continue
        if RAD_MIN_NSVH <= nsvh <= RAD_MAX_NSVH:
            samples.append((captured, nsvh))
    if len(samples) < 3:
        return _rad_row(meta, now=now)
    newest = max(captured for captured, _ in samples)
    recent = [value for captured, value in samples
              if captured >= newest - timedelta(hours=1)]
    if len(recent) < 3:
        recent = [value for _, value in samples]
    return _rad_row(meta, _rad_median(recent), newest, len(recent), now=now)


def _bfs_berlin_radiation(meta, now):
    query = urllib.parse.urlencode({
        "service": "WFS",
        "version": "1.1.0",
        "request": "GetFeature",
        "typeName": "opendata:odlinfo_odl_1h_latest",
        "outputFormat": "application/json",
        "bbox": "13.0,52.3,13.8,52.7,EPSG:4326",
    })
    data = fetch_json(f"https://www.imis.bfs.de/ogc/opendata/ows?{query}", timeout=15)
    features = data.get("features") if isinstance(data, dict) else None
    samples = []
    for feat in features or []:
        props = feat.get("properties") if isinstance(feat, dict) else None
        if not isinstance(props, dict):
            continue
        if not str(props.get("name") or "").startswith("Berlin"):
            continue
        if str(props.get("unit") or "").lower() not in ("µsv/h", "μsv/h", "usv/h"):
            continue
        value = _rad_number(props.get("value"))
        captured = _rad_datetime(props.get("end_measure") or props.get("start_measure"))
        if value is None or captured is None:
            continue
        nsvh = value * 1000.0
        if RAD_MIN_NSVH <= nsvh <= RAD_MAX_NSVH:
            samples.append((captured, nsvh))
    if not samples:
        return _rad_row(meta, now=now)
    newest = max(captured for captured, _ in samples)
    recent = [value for captured, value in samples
              if captured >= newest - timedelta(hours=2)]
    return _rad_row(meta, _rad_median(recent), newest, len(recent), now=now)


def _teleray_paris_radiation(meta, now):
    start = now - timedelta(hours=2)
    query = urllib.parse.urlencode({
        "bbox": "2.2,48.8,2.5,48.95",
        "datetime": (
            start.strftime("%Y-%m-%dT%H:%M:%SZ")
            + "/"
            + now.strftime("%Y-%m-%dT%H:%M:%SZ")
        ),
        "limit": 500,
    })
    data = fetch_json(
        f"https://api.teleray.asnr.fr/wfs/collections/measures/items?{query}",
        timeout=15,
    )
    features = data.get("features") if isinstance(data, dict) else None
    latest_by_station = {}
    for feat in features or []:
        props = feat.get("properties") if isinstance(feat, dict) else None
        if not isinstance(props, dict):
            continue
        if str(props.get("validation") or "").lower() not in ("valide", "valid"):
            continue
        value = _rad_number(props.get("doseRateRaw"))
        captured = _rad_datetime(props.get("measurementDate"))
        station = props.get("irsnId") or props.get("publicName")
        if value is None or captured is None or station is None:
            continue
        if not RAD_MIN_NSVH <= value <= RAD_MAX_NSVH:
            continue
        old = latest_by_station.get(station)
        if old is None or captured > old[0]:
            latest_by_station[station] = (captured, value)
    if not latest_by_station:
        return _rad_row(meta, now=now)
    samples = list(latest_by_station.values())
    newest = max(captured for captured, _ in samples)
    recent = [value for captured, value in samples
              if captured >= newest - timedelta(minutes=30)]
    return _rad_row(meta, _rad_median(recent), newest, len(recent), now=now)


def load_radiation(previous=None, now=None):
    """Return four city rows, or None if no city has a fresh value.

    Returning None lets main() use the previous section as stale fallback.
    The frontend applies the same 48 hour barrier, so a fallback value can
    never be presented as current after it ages out. A single failed source
    keeps its previous city row while that row is still within 48 hours.
    """
    now = now or datetime.now(timezone.utc)
    loaders = {
        "athens": _safecast_radiation,
        "london": _safecast_radiation,
        "berlin": _bfs_berlin_radiation,
        "paris": _teleray_paris_radiation,
    }
    previous_by_city = {}
    for row in previous or []:
        if not isinstance(row, dict):
            continue
        city = str(row.get("city") or "").lower()
        if not city:
            station = str(row.get("station") or "").lower()
            city = next((m["city"] for m in RAD_CITIES
                         if station.startswith(m["city"])), "")
        if city:
            previous_by_city[city] = row

    rows = []
    for meta in RAD_CITIES:
        try:
            row = loaders[meta["city"]](meta, now)
        except Exception:
            row = _rad_row(meta, now=now)
        if not row["fresh"]:
            old = previous_by_city.get(meta["city"]) or {}
            old_row = _rad_row(
                meta,
                _rad_number(old.get("value")),
                old.get("captured_at"),
                old.get("sample_count") or 0,
                now=now,
            )
            if old_row["fresh"]:
                row = old_row
        rows.append(row)
    return rows if any(row["fresh"] for row in rows) else None


def load_markets():
    # label, Yahoo symbol, Stooq fallback symbol, value format, kind.
    # Same free no-key sources as before (Yahoo Finance, Stooq fallback,
    # CoinGecko for Bitcoin), with source and time kept on every entry.
    items = [
        ("GOLD", "GC=F", "xauusd", "${:,.2f}", "market"),
        ("SILVER", "SI=F", "xagusd", "${:,.2f}", "market"),
        ("S&P 500", "^GSPC", "^spx", "{:,.2f}", "market"),
        ("NASDAQ 100", "^NDX", "^ndq", "{:,.2f}", "market"),
        ("OIL \u00b7 BRENT", "BZ=F", "cb.f", "${:,.2f}", "market"),
        ("OIL \u00b7 WTI", "CL=F", "cl.f", "${:,.2f}", "market"),
        ("NATURAL GAS", "NG=F", "ng.f", "${:,.3f}", "market"),
        ("VIX", "^VIX", "^vix", "{:,.2f}", "market"),
        ("FTSE 100", "^FTSE", "^ftse", "{:,.2f}", "market"),
        ("GBP/USD", "GBPUSD=X", "gbpusd", "\u00a31 = ${:,.4f}", "fx"),
        ("EUR/USD", "EURUSD=X", "eurusd", "\u20ac1 = ${:,.4f}", "fx"),
        ("EUR/GBP", "EURGBP=X", "eurgbp", "\u20ac1 = \u00a3{:,.4f}", "fx"),
        ("GBP/JPY", "GBPJPY=X", "gbpjpy", "\u00a31 = \u00a5{:,.2f}", "fx"),
    ]

    def entry(label, fmt, kind, val, source, prev=None, ts=None, basis=None):
        try:
            val = float(val)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(val) or val <= 0:
            return None
        out = {"label": label, "value": fmt.format(val), "source": source, "kind": kind}
        try:
            prev = float(prev)
        except (TypeError, ValueError):
            prev = None
        if prev and math.isfinite(prev) and prev > 0:
            out["change_pct"] = round((val - prev) / prev * 100, 2)
            if basis:
                out["change_basis"] = basis
        if isinstance(ts, (int, float)) and math.isfinite(ts):
            out["as_of"] = datetime.fromtimestamp(ts, timezone.utc).isoformat().replace("+00:00", "Z")
        return out

    def from_yahoo(item):
        label, sym, _stooq, fmt, kind = item
        try:
            url = ("https://query1.finance.yahoo.com/v8/finance/chart/"
                   f"{urllib.parse.quote(sym, safe='')}?interval=1d&range=1d")
            meta = fetch_json(url, timeout=8)["chart"]["result"][0]["meta"]
            return entry(label, fmt, kind, meta.get("regularMarketPrice"),
                         "Yahoo Finance",
                         meta.get("chartPreviousClose") or meta.get("previousClose"),
                         meta.get("regularMarketTime"), basis="1d")
        except Exception:
            return None

    # Parallel so 13 symbols do not slow the half-hourly run; order kept.
    with ThreadPoolExecutor(max_workers=7) as pool:
        found = list(pool.map(from_yahoo, items))
    by_label = {e["label"]: e for e in found if e}

    for label, _sym, stooq_sym, fmt, kind in items:
        if label in by_label:
            continue
        try:
            csv_text = fetch_text(
                f"https://stooq.com/q/l/?s={stooq_sym}&f=sd2t2ohlcv&h&e=csv", timeout=8)
            lines = [ln.strip() for ln in csv_text.splitlines() if ln.strip()]
            if len(lines) >= 2:
                parts = lines[1].split(",")
                if len(parts) >= 7 and parts[6] not in ("N/D", ""):
                    e = entry(label, fmt, kind, parts[6], "Stooq",
                              parts[3] if len(parts) >= 4 and parts[3] not in ("N/D", "") else None,
                              basis="vs open")
                    if e:
                        as_of, _ = parse_datetime(
                            f"{parts[1]}T{parts[2]}Z" if len(parts) > 2 else parts[1])
                        if as_of:
                            e["as_of"] = as_of
                        by_label[label] = e
        except Exception:
            continue

    markets = [by_label[label] for label, *_ in items if label in by_label]

    try:
        btc = fetch_json(
            "https://api.coingecko.com/api/v3/simple/price?ids=bitcoin&vs_currencies=usd"
            "&include_24hr_change=true&include_last_updated_at=true",
            timeout=10,
        )
        coin = btc.get("bitcoin", {})
        price = coin.get("usd")
        if price is not None and math.isfinite(float(price)) and float(price) > 0:
            e = {"label": "BITCOIN", "value": f"${float(price):,.0f}",
                 "source": "CoinGecko", "kind": "market"}
            if coin.get("usd_24h_change") is not None:
                e["change_pct"] = round(float(coin["usd_24h_change"]), 2)
                e["change_basis"] = "24h"
            if isinstance(coin.get("last_updated_at"), (int, float)):
                e["as_of"] = datetime.fromtimestamp(
                    coin["last_updated_at"], timezone.utc
                ).isoformat().replace("+00:00", "Z")
            # Bitcoin sits with the markets, before the exchange rates.
            fx_at = next((i for i, m in enumerate(markets) if m.get("kind") == "fx"),
                         len(markets))
            markets.insert(fx_at, e)
    except Exception:
        pass

    return markets


def load_shelf(naval=None):
    """Shelf Watch: few sourced supply indicators, calm and dated.

    Each source is independent; a failure drops only that indicator.
    Returns None only if nothing loaded, so main() can keep the
    previous shelf flagged stale instead of inventing values.
    """
    indicators = []

    def add(id_, value, unit, change, change_unit, basis, as_of,
            source, source_url, detail=None):
        try:
            value = float(value)
        except (TypeError, ValueError):
            return
        if not math.isfinite(value):
            return
        row = {"id": id_, "value": round(value, 2), "unit": unit,
               "as_of": as_of, "source": source, "source_url": source_url}
        try:
            change = float(change)
            if math.isfinite(change):
                row["change"] = round(change, 2)
                row["change_unit"] = change_unit
                row["change_basis"] = basis
        except (TypeError, ValueError):
            pass
        if detail:
            row["detail"] = detail
        indicators.append(row)

    # UK pump prices, weekly. Attachment link rotates, scrape the page.
    try:
        page = fetch_text(
            "https://www.gov.uk/government/statistics/weekly-road-fuel-prices",
            timeout=15)
        m = re.search(r'href="(https://assets\.publishing\.service\.gov\.uk/'
                      r'media/[^"]*CSV__2018[^"]*\.csv)"', page)
        if m:
            rows = [r for r in csv.reader(io.StringIO(fetch_text(m.group(1), timeout=15)))
                    if len(r) >= 3 and re.match(r"\d{2}/\d{2}/\d{4}", r[0].strip())]
            if len(rows) >= 2:
                last, prev = rows[-1], rows[-2]
                d = datetime.strptime(last[0].strip(), "%d/%m/%Y").date().isoformat()
                url = "https://www.gov.uk/government/statistics/weekly-road-fuel-prices"
                add("uk_petrol", last[1], "p/litre",
                    float(last[1]) - float(prev[1]), "p", "week", d,
                    "DESNZ weekly road fuel prices", url)
                add("uk_diesel", last[2], "p/litre",
                    float(last[2]) - float(prev[2]), "p", "week", d,
                    "DESNZ weekly road fuel prices", url)
    except Exception:
        pass

    # FAO Food Price Index, monthly.
    try:
        text = fetch_text(
            "https://www.fao.org/media/docs/worldfoodsituationlibraries/"
            "wfs-library/food_price_indices_data.csv?download=true", timeout=15)
        rows = []
        for r in csv.reader(io.StringIO(text)):
            if len(r) >= 7 and re.match(r"\d{4}-\d{2}$", (r[0] or "").strip()):
                try:
                    rows.append((r[0].strip(), [float(x) for x in r[1:7]]))
                except ValueError:
                    continue
        if len(rows) >= 2:
            (month, vals), (_, prev) = rows[-1], rows[-2]
            add("fao_food", vals[0], "index",
                (vals[0] - prev[0]) / prev[0] * 100, "%", "month", month,
                "FAO Food Price Index",
                "https://www.fao.org/worldfoodsituation/foodpricesindex/en/",
                detail={"meat": vals[1], "dairy": vals[2], "cereals": vals[3],
                        "oils": vals[4], "sugar": vals[5],
                        "base": "2014-2016=100"})
    except Exception:
        pass

    # Food futures, same Yahoo pattern as load_markets.
    for id_, sym in (("wheat", "ZW=F"), ("corn", "ZC=F"), ("coffee", "KC=F")):
        try:
            url = ("https://query1.finance.yahoo.com/v8/finance/chart/"
                   f"{urllib.parse.quote(sym, safe='')}?interval=1d&range=1d")
            meta = fetch_json(url, timeout=8)["chart"]["result"][0]["meta"]
            price = float(meta["regularMarketPrice"])
            prev = meta.get("chartPreviousClose") or meta.get("previousClose")
            change = (price - float(prev)) / float(prev) * 100 if prev else None
            ts = meta.get("regularMarketTime")
            as_of = (datetime.fromtimestamp(ts, timezone.utc)
                     .isoformat().replace("+00:00", "Z")) if ts else None
            add(id_, price, "US cents", change, "%", "1d", as_of,
                "Yahoo Finance", "https://finance.yahoo.com/")
        except Exception:
            continue

    # US drought, weekly. D2 or worse, percent of CONUS area.
    try:
        end = datetime.now(timezone.utc).date()
        start = end - timedelta(days=35)
        url = ("https://usdmdataservices.unl.edu/api/USStatistics/"
               "GetDroughtSeverityStatisticsByAreaPercent?aoi=us"
               f"&startdate={start:%m/%d/%Y}&enddate={end:%m/%d/%Y}"
               "&statisticsType=1")
        data = fetch_json(url, timeout=15,
                          extra_headers={"Accept": "application/json"})
        rows = [r for r in data if r.get("areaOfInterest") == "CONUS"]
        rows.sort(key=lambda r: r.get("mapDate") or "", reverse=True)
        if len(rows) >= 2:
            add("us_drought", rows[0]["d2"], "% of CONUS",
                float(rows[0]["d2"]) - float(rows[1]["d2"]), "points", "week",
                str(rows[0]["mapDate"])[:10],
                "US Drought Monitor", "https://droughtmonitor.unl.edu/")
    except Exception:
        pass

    # Shipping pressure from the existing naval snapshot, no new fetch.
    shipping = None
    try:
        keys = ("hormuz", "red sea", "suez", "bab el", "tanker")
        cutoff = datetime.now(timezone.utc) - timedelta(days=7)
        hits = []
        for n in (naval or []):
            if not any(k in str(n.get("title") or "").lower() for k in keys):
                continue
            iso, _ = parse_datetime(str(n.get("published_at") or ""))
            if iso:
                try:
                    when = datetime.fromisoformat(iso.replace("Z", "+00:00"))
                except ValueError:
                    when = None
                if when and when < cutoff:
                    continue
            hits.append(n)
        hits.sort(key=lambda n: str(n.get("published_at") or ""), reverse=True)
        shipping = {"count_7d": len(hits),
                    "latest_title": (hits[0].get("title") if hits else None),
                    "latest_url": (hits[0].get("url") if hits else None),
                    "latest_at": (hits[0].get("published_at") if hits else None)}
    except Exception:
        shipping = None

    if not indicators and not shipping:
        return None
    return {"generated_at": iso_now(), "indicators": indicators,
            "shipping": shipping}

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
            # GeoJSON order is [lon, lat, depth]; extra fields only, so
            # older frontends ignore them. Used by the Near Me panel.
            if len(coords) >= 2 and all(isinstance(c, (int, float)) for c in coords[:2]):
                lon, lat = float(coords[0]), float(coords[1])
                if -90 <= lat <= 90 and -180 <= lon <= 180:
                    entry["lat"] = round(lat, 4)
                    entry["lon"] = round(lon, 4)
            hazards.append(entry)
    except Exception:
        return None  # source failed; [] means "loaded, no M4.5+ quakes"
    return hazards


FIRMS_SENSORS = ("VIIRS_NOAA20_NRT", "VIIRS_NOAA21_NRT")
FIRMS_AREA_URL = (
    "https://firms.modaps.eosdis.nasa.gov/api/area/csv/"
    "{key}/{sensor}/world/1"
)


def _parse_firms_csv(text):
    """Parse one FIRMS area CSV response into kept detections.

    Returns None when the response is not a FIRMS CSV at all (e.g. the
    plain-text "Invalid MAP_KEY." error), else a list (possibly empty)
    of nominal/high-confidence detections.
    """
    if not text or "latitude" not in text[:512]:
        return None
    detections = []
    try:
        reader = csv.DictReader(io.StringIO(text))
        if not reader.fieldnames or "latitude" not in reader.fieldnames:
            return None
        for row in reader:
            confidence = (row.get("confidence") or "").strip().lower()
            if confidence not in ("n", "h", "nominal", "high"):
                continue
            try:
                lat = float(row["latitude"])
                lon = float(row["longitude"])
                frp = float(row.get("frp") or 0)
            except (TypeError, ValueError, KeyError):
                continue
            if not (-90 <= lat <= 90 and -180 <= lon <= 180) or frp < 0:
                continue
            acquired = None
            acq_date = (row.get("acq_date") or "").strip()
            # acq_time is HHMM with leading zeros dropped ("1", "631").
            acq_time = (row.get("acq_time") or "").strip().zfill(4)
            try:
                acquired = datetime.strptime(
                    f"{acq_date} {acq_time}", "%Y-%m-%d %H%M"
                ).replace(tzinfo=timezone.utc)
            except ValueError:
                acquired = None
            detections.append({
                "lat": lat, "lon": lon, "frp": frp, "acquired": acquired,
            })
    except Exception:
        return None
    return detections


def _cluster_fires(detections):
    """Aggregate detections into 0.5-degree grid clusters, strongest first."""
    cells = {}
    for det in detections:
        key = (math.floor(det["lat"] * 2) / 2, math.floor(det["lon"] * 2) / 2)
        cell = cells.setdefault(key, {
            "detections": 0, "frp_sum": 0.0, "frp_max": 0.0,
            "latest": None, "w_lat": 0.0, "w_lon": 0.0,
            "sum_lat": 0.0, "sum_lon": 0.0,
        })
        cell["detections"] += 1
        cell["frp_sum"] += det["frp"]
        cell["frp_max"] = max(cell["frp_max"], det["frp"])
        cell["w_lat"] += det["lat"] * det["frp"]
        cell["w_lon"] += det["lon"] * det["frp"]
        cell["sum_lat"] += det["lat"]
        cell["sum_lon"] += det["lon"]
        if det["acquired"] and (cell["latest"] is None or det["acquired"] > cell["latest"]):
            cell["latest"] = det["acquired"]

    clusters = []
    for cell in cells.values():
        if cell["frp_sum"] > 0:
            lat = cell["w_lat"] / cell["frp_sum"]
            lon = cell["w_lon"] / cell["frp_sum"]
        else:
            lat = cell["sum_lat"] / cell["detections"]
            lon = cell["sum_lon"] / cell["detections"]
        lat, lon = round(lat, 3), round(lon, 3)
        clusters.append({
            "lat": lat,
            "lon": lon,
            "detections": cell["detections"],
            "frp_sum": round(cell["frp_sum"], 1),
            "frp_max": round(cell["frp_max"], 1),
            "latest_at": (
                cell["latest"].isoformat().replace("+00:00", "Z")
                if cell["latest"] else None
            ),
            "map_url": (
                f"https://www.openstreetmap.org/?mlat={lat:.4f}&mlon={lon:.4f}"
                f"#map=8/{lat:.4f}/{lon:.4f}"
            ),
        })
    clusters.sort(key=lambda c: c["frp_sum"], reverse=True)
    return clusters[:10]


# Reverse geocoding for fire cluster place names via the public
# Nominatim service (OpenStreetMap data, no API key). Usage policy:
# at most 1 request per second, a User-Agent/Referer identifying this
# application, and attribution where the names are shown (the fires
# panel note, section meta and footer in index.html). Only the top 10
# clusters are looked up, once per 30-minute feed run, and results are
# cached in feed.json keyed by coordinates rounded to 2 decimals
# (about 1 km) so a cluster that stays put is not looked up again.
NOMINATIM_REVERSE_URL = "https://nominatim.openstreetmap.org/reverse"
NOMINATIM_USER_AGENT = (
    "AtlasIntelMonitor/1.9 "
    "(+https://atlasintelmonitor.github.io/global-dashboard/)"
)
NOMINATIM_MIN_INTERVAL_S = 1.1
NOMINATIM_TIMEOUT_S = 15
PLACE_CACHE_MAX = 60


def _place_cache_key(lat, lon):
    def _fmt(value):
        rounded = round(float(value), 2)
        return f"{abs(rounded) if rounded == 0 else rounded:.2f}"
    return f"{_fmt(lat)},{_fmt(lon)}"


def _place_from_address(address):
    """Concise place name from a Nominatim address dict, or ''.

    Prefers a settlement (city/town/village/hamlet/municipality),
    then county or state, always with the country when known, e.g.
    "Bida, Nigeria" or "Ifelodun, Kwara State, Nigeria". The word
    "near" is added by the frontend so it can be localised.
    """
    if not isinstance(address, dict):
        return ""

    def _field(name):
        value = address.get(name)
        return value.strip()[:60] if isinstance(value, str) else ""

    locality = ""
    for name in ("city", "town", "village", "hamlet", "municipality",
                 "county", "state_district"):
        locality = _field(name)
        if locality:
            break
    state = _field("state") or _field("region")
    country = _field("country")
    parts = []
    for part in (locality, state, country):
        if part and part.lower() not in [p.lower() for p in parts]:
            parts.append(part)
    # A settlement plus country is enough; keep the state only when
    # the locality is an administrative area that needs context.
    if len(parts) == 3 and any(
        _field(name) == locality
        for name in ("city", "town", "village", "hamlet", "municipality")
    ):
        parts = [parts[0], parts[2]]
    return ", ".join(parts)[:120]


def _reverse_geocode_place(lat, lon):
    """Place name for one coordinate pair via Nominatim.

    Returns a place string, or '' when Nominatim answered but has no
    address there (e.g. open ocean). Raises on network/HTTP errors so
    the caller can tell a transient failure from a real no-result and
    avoid caching the failure.
    """
    query = urllib.parse.urlencode({
        "format": "jsonv2",
        "lat": f"{lat:.5f}",
        "lon": f"{lon:.5f}",
        "zoom": 10,
        "addressdetails": 1,
        "accept-language": "en",
    })
    text = fetch_text(
        f"{NOMINATIM_REVERSE_URL}?{query}",
        timeout=NOMINATIM_TIMEOUT_S,
        extra_headers={
            "User-Agent": NOMINATIM_USER_AGENT,
            "Referer": DASHBOARD_URL,
            "Accept": "application/json",
        },
    )
    data = json.loads(text)
    if not isinstance(data, dict) or data.get("error"):
        return ""
    return _place_from_address(data.get("address"))


def _add_fire_places(clusters, previous_fires):
    """Add a `place` name to clusters where one can be found.

    Reuses the previous feed's place_cache, looks up only uncached
    clusters (at most 10, spaced to respect the 1 req/s policy), and
    returns the cache to carry into the new feed. Any failure leaves
    the cluster with coordinates only; this never raises.
    """
    previous_cache = {}
    if isinstance(previous_fires, dict):
        raw_cache = previous_fires.get("place_cache")
        if isinstance(raw_cache, dict):
            previous_cache = {
                key: value[:120]
                for key, value in raw_cache.items()
                if isinstance(key, str) and isinstance(value, str)
            }
    cache = {}
    last_lookup_at = None
    consecutive_failures = 0
    for cluster in clusters[:10]:
        lat, lon = cluster.get("lat"), cluster.get("lon")
        if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
            continue
        key = _place_cache_key(lat, lon)
        if key in cache:
            pass  # another cluster this run rounded to the same key
        elif key in previous_cache:
            cache[key] = previous_cache[key]
        elif consecutive_failures < 2:
            if last_lookup_at is not None:
                wait = NOMINATIM_MIN_INTERVAL_S - (time.monotonic() - last_lookup_at)
                if wait > 0:
                    time.sleep(wait)
            last_lookup_at = time.monotonic()
            try:
                cache[key] = _reverse_geocode_place(lat, lon)
                consecutive_failures = 0
            except urllib.error.HTTPError as exc:
                consecutive_failures += 1
                if exc.code in (403, 429):
                    # Rate limited or blocked: stop asking this run.
                    consecutive_failures = 2
            except Exception:
                consecutive_failures += 1
        if cache.get(key):
            cluster["place"] = cache[key]
    # Carry the cache forward, current clusters first, capped so the
    # feed does not grow without bound as clusters move.
    for key, value in previous_cache.items():
        if len(cache) >= PLACE_CACHE_MAX:
            break
        cache.setdefault(key, value)
    return cache


def load_fires(previous_fires=None):
    """NASA FIRMS active-fire clusters for the last 24h, or None.

    Returns None when no FIRMS_MAP_KEY is configured or every sensor
    failed; one working sensor is enough. Raw detections (tens of
    thousands worldwide) are aggregated here and never written to the
    feed. The key travels in the URL path, so URLs are never logged.
    Cluster place names come from OpenStreetMap Nominatim, reusing
    the previous feed's cache; see _add_fire_places.
    """
    key = os.environ.get("FIRMS_MAP_KEY", "").strip()
    if not key:
        return None
    detections = []
    sensors_ok = []
    for sensor in FIRMS_SENSORS:
        try:
            text = fetch_text(
                FIRMS_AREA_URL.format(key=key, sensor=sensor), timeout=60
            )
        except Exception:
            continue
        parsed = _parse_firms_csv(text)
        if parsed is None:
            continue
        sensors_ok.append(sensor)
        detections.extend(parsed)
    if not sensors_ok:
        return None
    clusters = _cluster_fires(detections)
    return {
        "source": "NASA FIRMS (VIIRS NOAA-20/21)",
        "sensors": sensors_ok,
        "window_hours": 24,
        "total_detections": len(detections),
        "clusters": clusters,
        "place_source": "OpenStreetMap contributors via Nominatim",
        "place_cache": _add_fire_places(clusters, previous_fires),
        "generated_at": iso_now(),
    }


SWPC_KP_1M_URL = "https://services.swpc.noaa.gov/json/planetary_k_index_1m.json"
SWPC_KP_3H_URL = "https://services.swpc.noaa.gov/products/noaa-planetary-k-index.json"
SWPC_SCALES_URL = "https://services.swpc.noaa.gov/products/noaa-scales.json"
SWPC_ALERTS_URL = "https://services.swpc.noaa.gov/products/alerts.json"
SWPC_FLARE_URL = (
    "https://services.swpc.noaa.gov/json/goes/primary/xray-flares-latest.json"
)


def _sw_num(value):
    """Finite float from a SWPC field, or None (bools/NaN rejected)."""
    if isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _sw_time(raw):
    """SWPC timestamp -> aware UTC datetime, or None.

    Handles ISO ("2026-12-30T17:18:00", optional Z) and the alerts
    format ("2026-12-30 17:01:16.260"). All SWPC times are UTC.
    """
    if not isinstance(raw, str) or not raw.strip():
        return None
    text = raw.strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _sw_iso(dt):
    return dt.isoformat().replace("+00:00", "Z") if dt else None


def _parse_kp_1m(data):
    """(kp, time) from the 1-minute estimated Kp feed, or (None, None)."""
    if not isinstance(data, list):
        return None, None
    best = None
    for row in data:
        if not isinstance(row, dict):
            continue
        kp = _sw_num(row.get("estimated_kp"))
        when = _sw_time(row.get("time_tag"))
        if kp is None or when is None or not 0 <= kp <= 9:
            continue
        if best is None or when > best[1]:
            best = (round(kp, 2), when)
    return best if best else (None, None)


def _parse_kp_3h(data, reference):
    """(kp, time, max_24h) from the 3-hourly Kp feed.

    max_24h covers entries in the 24h before `reference` (bin starts);
    it is None when no entry falls in that window, so a stale feed
    never presents an old maximum as "last 24h".
    """
    if not isinstance(data, list):
        return None, None, None
    entries = []
    for row in data:
        if not isinstance(row, dict):
            continue
        kp = _sw_num(row.get("Kp"))
        when = _sw_time(row.get("time_tag"))
        if kp is None or when is None or not 0 <= kp <= 9:
            continue
        entries.append((round(kp, 2), when))
    if not entries:
        return None, None, None
    entries.sort(key=lambda e: e[1])
    kp, when = entries[-1]
    recent = [k for k, t in entries
              if reference - timedelta(hours=24) <= t <= reference + timedelta(hours=3)]
    return kp, when, (max(recent) if recent else None)


def _parse_scale_entry(entry):
    if not isinstance(entry, dict):
        return None
    scale = _sw_num(entry.get("Scale"))
    if scale is None or not 0 <= scale <= 5:
        return None
    text = entry.get("Text")
    return {
        "scale": int(scale),
        "text": text.strip().lower() if isinstance(text, str) and text.strip() else None,
    }


def _parse_scales(data):
    """Current G/S/R scales + G forecast from noaa-scales.json.

    Keys: "0" current, "1" rest of today, "2"/"3" next two days,
    "-1" yesterday (ignored). Forecast entries carry only G scale
    (R/S are probabilities), so the forecast is G-only.
    """
    if not isinstance(data, dict):
        return None
    current = data.get("0") if isinstance(data.get("0"), dict) else {}
    result = {
        "g_scale": _parse_scale_entry(current.get("G")),
        "s_scale": _parse_scale_entry(current.get("S")),
        "r_scale": _parse_scale_entry(current.get("R")),
        "forecast": [],
        "forecast_g_max": None,
    }
    for key in ("1", "2", "3"):
        day = data.get(key)
        if not isinstance(day, dict):
            continue
        g = _parse_scale_entry(day.get("G"))
        if g is None:
            continue
        date = day.get("DateStamp")
        result["forecast"].append({
            "date": date if isinstance(date, str) else None,
            "g": g["scale"],
            "text": g["text"],
        })
    if result["forecast"]:
        result["forecast_g_max"] = max(f["g"] for f in result["forecast"])
    if not any(result[k] for k in ("g_scale", "s_scale", "r_scale", "forecast")):
        return None
    return result


_SW_ALERT_TITLE = re.compile(
    r"^(EXTENDED WARNING|CONTINUED ALERT|ALERT|WARNING|WATCH|SUMMARY|"
    r"EXTENDED WATCH|CONTINUED WARNING)\s*:\s*(.+)$", re.I)
_SW_VALID_UNTIL = re.compile(
    r"^(?:Now Valid Until|Valid To|Valid Until)\s*:\s*"
    r"(\d{4} [A-Za-z]{3} \d{1,2} \d{4}) UTC", re.M)


def _parse_sw_alerts(data, reference, limit=3):
    """Most recent SWPC alerts/warnings from the last 48h, compact.

    The alerts file spans about a month; only recent items are kept.
    Title is the ALERT/WARNING/WATCH line; excerpt is the next
    meaningful lines, truncated. valid_until is parsed when present
    so the UI can tell a live warning from an expired one.
    """
    if not isinstance(data, list):
        return []
    parsed = []
    for row in data:
        if not isinstance(row, dict):
            continue
        issued = _sw_time(row.get("issue_datetime"))
        message = row.get("message")
        if issued is None or not isinstance(message, str):
            continue
        if not (reference - timedelta(hours=48) <= issued
                <= reference + timedelta(hours=1)):
            continue
        lines = [ln.strip() for ln in message.replace("\r", "").split("\n")]
        title = kind = None
        title_idx = None
        for i, line in enumerate(lines):
            m = _SW_ALERT_TITLE.match(line)
            if m:
                kind = m.group(1).upper()
                title = f"{kind}: {m.group(2).strip()}"
                title_idx = i
                break
        if not title:
            continue
        excerpt_lines = []
        for line in lines[title_idx + 1:]:
            if not line or line.startswith(("Serial Number", "Issue Time",
                                             "Space Weather Message Code",
                                             "NOAA Space Weather Scale",
                                             "www.swpc.noaa.gov")):
                continue
            excerpt_lines.append(line)
            if sum(len(x) for x in excerpt_lines) > 200:
                break
        excerpt = " ".join(excerpt_lines)[:240].strip()
        valid_until = None
        vm = _SW_VALID_UNTIL.search(message)
        if vm:
            try:
                valid_until = datetime.strptime(
                    vm.group(1), "%Y %b %d %H%M").replace(tzinfo=timezone.utc)
            except ValueError:
                valid_until = None
        parsed.append({
            "title": title[:180],
            "kind": kind,
            "issued_at": _sw_iso(issued),
            "valid_until": _sw_iso(valid_until),
            "excerpt": excerpt or None,
            "_issued": issued,
        })
    parsed.sort(key=lambda a: a["_issued"], reverse=True)
    for alert in parsed:
        del alert["_issued"]
    return parsed[:limit]


def _parse_flare(data):
    """Latest GOES X-ray flare classes, or None."""
    if not isinstance(data, list) or not data or not isinstance(data[0], dict):
        return None
    row = data[0]
    current = row.get("current_class")
    maximum = row.get("max_class")
    if not isinstance(current, str) and not isinstance(maximum, str):
        return None
    return {
        "current_class": current if isinstance(current, str) else None,
        "max_class": maximum if isinstance(maximum, str) else None,
        "max_at": _sw_iso(_sw_time(row.get("max_time"))),
    }


def load_space_weather():
    """NOAA SWPC space weather snapshot, or None if nothing loaded.

    Each endpoint is independent: a partial result (e.g. Kp but no
    alerts) is returned as-is with the missing parts None/empty, so
    the caller only falls back to stale data when everything failed.
    Informational only — space weather does not feed the composite
    threat score.
    """
    reference = datetime.now(timezone.utc)

    def grab(url):
        try:
            return fetch_json(url, timeout=15)
        except Exception:
            return None

    kp_current, kp_time = _parse_kp_1m(grab(SWPC_KP_1M_URL))
    kp_3h, kp_3h_time, kp_max_24h = _parse_kp_3h(grab(SWPC_KP_3H_URL), reference)
    if kp_current is None:
        kp_current, kp_time = kp_3h, kp_3h_time
    scales = _parse_scales(grab(SWPC_SCALES_URL))
    alerts = _parse_sw_alerts(grab(SWPC_ALERTS_URL), reference)
    flare = _parse_flare(grab(SWPC_FLARE_URL))

    if kp_current is None and scales is None and not alerts and flare is None:
        return None
    return {
        "source": "NOAA Space Weather Prediction Center (SWPC)",
        "kp_current": kp_current,
        "kp_time": _sw_iso(kp_time),
        "kp_max_24h": kp_max_24h,
        "g_scale": scales["g_scale"] if scales else None,
        "s_scale": scales["s_scale"] if scales else None,
        "r_scale": scales["r_scale"] if scales else None,
        "forecast": scales["forecast"] if scales else [],
        "forecast_g_max": scales["forecast_g_max"] if scales else None,
        "alerts": alerts,
        "flare": flare,
        "generated_at": iso_now(),
    }

# Open-Meteo Air Quality (CAMS modelled data, free, no key). Preset
# cities mirror the Near Me presets in index.html; custom Near Me
# locations are not covered (the feed is generated server-side and
# user locations never leave their browser).
AIR_QUALITY_CITIES = [
    ("Athens", 37.984, 23.727),
    ("Thessaloniki", 40.64, 22.944),
    ("Nicosia", 35.186, 33.382),
    ("London", 51.507, -0.128),
    ("Berlin", 52.52, 13.405),
    ("Paris", 48.857, 2.352),
]


def _aq_num(value, lo, hi, digits=1):
    """Validated finite number in [lo, hi], rounded, or None."""
    if isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num) or not lo <= num <= hi:
        return None
    return int(round(num)) if digits == 0 else round(num, digits)


def _aq_time(raw):
    """Open-Meteo current.time (ISO, requested in UTC) -> ISO Z, or None."""
    if not isinstance(raw, str):
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_air_quality(data):
    """Per-city entries from an Open-Meteo multi-coordinate response.

    Returns None when the payload is unusable or every city is empty;
    individual cities keep null fields rather than dropping out, so
    the panel can show what is missing.
    """
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list):
        return None
    cities = []
    for i, (name, lat, lon) in enumerate(AIR_QUALITY_CITIES):
        entry = data[i] if i < len(data) else None
        current = entry.get("current") if isinstance(entry, dict) else None
        if not isinstance(current, dict):
            current = {}
        cities.append({
            "name": name,
            "lat": lat,
            "lon": lon,
            "us_aqi": _aq_num(current.get("us_aqi"), 0, 1000, 0),
            "eu_aqi": _aq_num(current.get("european_aqi"), 0, 1000, 0),
            "pm2_5": _aq_num(current.get("pm2_5"), 0, 2000),
            "pm10": _aq_num(current.get("pm10"), 0, 2000),
            "time": _aq_time(current.get("time")),
        })
    if all(c["us_aqi"] is None and c["eu_aqi"] is None
           and c["pm2_5"] is None and c["pm10"] is None for c in cities):
        return None
    return cities


def load_air_quality():
    """Open-Meteo air quality for preset cities, or None on failure.

    One request for all coordinates. Modelled CAMS data, not station
    measurements. Informational only — does not feed the composite
    threat score.
    """
    lats = ",".join(str(lat) for _, lat, _ in AIR_QUALITY_CITIES)
    lons = ",".join(str(lon) for _, _, lon in AIR_QUALITY_CITIES)
    url = (
        "https://air-quality-api.open-meteo.com/v1/air-quality"
        f"?latitude={lats}&longitude={lons}"
        "&current=us_aqi,european_aqi,pm2_5,pm10&timezone=UTC"
    )
    try:
        data = fetch_json(url, timeout=15)
    except Exception:
        return None
    cities = _parse_air_quality(data)
    if cities is None:
        return None
    return {
        "source": "Open-Meteo Air Quality (CAMS modelled)",
        "generated_at": iso_now(),
        "cities": cities,
    }


# WHO Disease Outbreak News has no working RSS any more (the old
# feeds/entity/csr/don URL returns an HTML page); the public OData
# API behind who.int/emergencies/disease-outbreak-news serves the
# same items as JSON, free and without a key. (ECDC's weekly
# threats-report feed went stale in Oct 2026, so WHO only.)
WHO_DON_URL = (
    "https://www.who.int/api/news/diseaseoutbreaknews"
    "?$top=8&$orderby=PublicationDate%20desc"
    "&$select=Title,PublicationDate,UrlName,Summary"
)


def _excerpt(text, limit=240):
    text = clean_html(text or "")
    return text[:limit - 1].rstrip() + "…" if len(text) > limit else text


def _parse_who_don(data):
    """Outbreak items from the WHO DON OData payload, [] if unusable."""
    values = data.get("value") if isinstance(data, dict) else None
    if not isinstance(values, list):
        return []
    items = []
    for v in values:
        if not isinstance(v, dict):
            continue
        title = clean_html(v.get("Title") or "")
        url_name = (v.get("UrlName") or "").strip()
        if not title or not re.fullmatch(r"[\w\-]+", url_name):
            continue
        published_at, _ = parse_datetime(v.get("PublicationDate") or "")
        items.append({
            "title": title,
            "url": f"https://www.who.int/emergencies/disease-outbreak-news/item/{url_name}",
            "published_at": published_at,
            "source": "WHO Disease Outbreak News",
            "summary": _excerpt(v.get("Summary")),
        })
    return items


def load_outbreaks():
    """Latest WHO Disease Outbreak News items, or None on failure.

    Informational only — does not feed the composite threat score.
    """
    try:
        items = _parse_who_don(fetch_json(WHO_DON_URL, timeout=20))[:8]
    except Exception:
        items = []
    seen = set()
    unique = []
    for item in items:
        key = item["title"].strip().lower()
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    if not unique:
        return None
    unique.sort(key=lambda i: i["published_at"] or "", reverse=True)
    return {
        "source": "WHO Disease Outbreak News",
        "generated_at": iso_now(),
        "items": unique[:8],
    }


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
    source = None

    # Up to 3 attempts total: adsb.fi, then the adsb.lol fallback, then
    # adsb.fi again — a single transient failure or rate limit should not
    # mark the whole aircraft component unavailable. Backoff 3s/8s and a
    # 10s per-attempt timeout bound the worst case to ~41s.
    attempts = [MIL_ENDPOINTS[0], MIL_ENDPOINTS[1], MIL_ENDPOINTS[0]]
    for attempt, (name, endpoint) in enumerate(attempts):
        if attempt:
            time.sleep(3 if attempt == 1 else 8)
        try:
            data = fetch_json(endpoint, timeout=10)
            candidate = data.get("ac") or []
            if candidate:
                ac_list = candidate
                source = name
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
        # Position for the map page, when the public feed carries it.
        lat, lon = ac.get("lat"), ac.get("lon")
        if (isinstance(lat, (int, float)) and isinstance(lon, (int, float))
                and -90 <= lat <= 90 and -180 <= lon <= 180):
            entry["lat"] = round(lat, 4)
            entry["lon"] = round(lon, 4)
        track = ac.get("track")
        if isinstance(track, (int, float)):
            entry["track"] = round(track)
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
            "source": source,
            "basis": (
                f"{source} military snapshot count + business/VIP jet count thresholds"
                if source else
                "adsb.fi/adsb.lol military snapshot unavailable"
            ),
        },
        "top_models": top_models,
        "aircraft": aircraft[:60],
    }
    return military, doomsday, len(ac_list) > 0


# ---------------------------------------------------------------------------
# Composite World Threat Level (dashboard headline)
#
# The Doomsday page level stays aircraft-only with its original thresholds.
# The dashboard headline is a weighted composite of five components, each
# scored 0-100: News 30%, Doomsday/aircraft 30%, Government alerts 20%,
# Hazards 10% (earthquakes + NASA FIRMS active fires), Critical systems
# 10%. Radiation is deliberately not
# part of the composite. Missing/stale components are excluded and the
# remaining weights renormalised, with coverage reported — missing data is
# never silently scored as zero.
# ---------------------------------------------------------------------------

THREAT_WEIGHTS = {
    "news": 30,
    "aircraft": 30,
    "alerts": 20,
    "hazards": 10,
    "systems": 10,
}

THREAT_LEVELS = [
    (80, 5, "LEVEL 5 · SEVERE"),
    (60, 4, "LEVEL 4 · HIGH"),
    (40, 3, "LEVEL 3 · GUARDED"),
    (20, 2, "LEVEL 2 · ELEVATED"),
    (0, 1, "LEVEL 1 · NORMAL"),
]

# News severity tiers: (points, pattern). Highest matching tier wins per
# headline, plus a small bonus for additional distinct severe terms.
# Word boundaries throughout to avoid substring false positives; ambiguous
# words ("strike", "dead") only count in clearly violent contexts.
NEWS_TIERS = [
    (20, re.compile(
        r"\b(nuclear|atomic bomb|invasion|invades|invaded|declaration of war|"
        r"war declared|missile (?:strike|attack|launch)|air ?strikes?|airstrikes?|"
        r"bombing|bombed|mass casualt\w*|chemical weapons?|biological weapons?|"
        r"coup d'etat|military coup|martial law|ethnic cleansing|genocide)\b", re.I)),
    (12, re.compile(
        r"\b(war|warfare|deadly (?:strikes?|attacks?|clashes|violence)|"
        r"(?:drone|rocket|artillery|missile) attacks?|attacks? (?:on|against)|"
        r"shelling|offensive|hostages?|terrorists?|"
        r"terror (?:attack|threat)|troops? (?:deployed|deploying)|mobilisation|"
        r"mobilization|strikes? (?:on|against)|launched (?:strikes?|attacks?|missiles?)|"
        r"missiles? (?:entered|violated|shot down|downed))\b", re.I)),
    # Deaths/shootings/explosions without a geopolitical frame are often
    # local crime or accidents, so they sit in the medium tier, not high.
    (7, re.compile(
        r"\b(tensions?|warnings?|warns|threatens?|threats?|military (?:exercises?|drills?|buildup|build-up)|"
        r"border (?:clash|tensions?)|unrest|protests?|emergency|evacuat\w*|"
        r"cyber ?attacks?|sanctions?|blockade|standoff|stand-off|alert|"
        r"killed|killing|deaths?|casualties|explosions?|blasts?|shooting|"
        r"gunman|gunmen|attacked|missiles?)\b", re.I)),
    (3, re.compile(
        r"\b(crisis|dispute|ceasefire|talks|summit|naval|drones?)\b", re.I)),
]

HTTP_ONLY_SYSTEMS = {
    "Microsoft 365", "Microsoft Azure", "Meta", "Google Workspace",
    "AWS", "USGS Quakes", "ADSB.fi",
}


def _clamp100(value):
    return max(0.0, min(100.0, float(value)))


def _piecewise(value, points):
    """Linear interpolation over sorted (x, y) points, clamped at the ends."""
    if value <= points[0][0]:
        return float(points[0][1])
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if value <= x1:
            if x1 == x0:
                return float(y1)
            return y0 + (y1 - y0) * (value - x0) / (x1 - x0)
    return float(points[-1][1])


def _parse_ref_time(raw):
    if isinstance(raw, datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
    if not raw:
        return datetime.now(timezone.utc)
    text = str(raw).replace(" UTC", "Z").replace(" ", "T")
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return datetime.now(timezone.utc)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _item_datetime(item, reference):
    """Best-effort item time for scoring, handling legacy feed fields."""
    for key in ("published_at", "captured_at", "as_of", "checked_at"):
        if item.get(key):
            return _parse_ref_time(item[key])
    # Legacy gov alerts embed DD/MM/YYYY in the title.
    m = re.search(r"\b(\d{2})/(\d{2})/(\d{4})(?:\s+(\d{2}):(\d{2}))?", item.get("title") or "")
    if m:
        try:
            return datetime(
                int(m.group(3)), int(m.group(2)), int(m.group(1)),
                int(m.group(4) or 0), int(m.group(5) or 0), tzinfo=timezone.utc,
            )
        except ValueError:
            pass
    # Legacy wire: only "HH:MM UTC", anchored to the reference date; a time
    # later than the reference belongs to the previous day.
    m = re.match(r"^(\d{2}):(\d{2})", item.get("time") or "")
    if m:
        dt = reference.replace(hour=int(m.group(1)), minute=int(m.group(2)), second=0, microsecond=0)
        if dt > reference:
            dt -= timedelta(days=1)
        return dt
    return None


def _age_decay(item, reference, half_life_hours, max_age_hours):
    dt = _item_datetime(item, reference)
    if dt is None:
        return 0.6  # undated: count it, but discounted
    age_h = (reference - dt).total_seconds() / 3600.0
    if age_h < 0:
        age_h = 0.0
    if age_h > max_age_hours:
        return 0.0
    factor = 0.5 ** (age_h / half_life_hours)
    if item.get("date_only"):
        factor *= 0.7
    return factor


def _diminishing_sum(values, rank_decay=0.88):
    return sum(v * (rank_decay ** i) for i, v in enumerate(sorted(values, reverse=True)))


def _saturating(raw, scale):
    """Map an unbounded raw sum to 0-100 with diminishing returns."""
    import math
    return _clamp100(100.0 * (1.0 - math.exp(-max(0.0, raw) / scale)))


def _title_tokens(title):
    stop = {"the", "a", "an", "of", "to", "in", "on", "for", "and", "after",
            "over", "with", "as", "at", "by", "says", "say"}
    return {w for w in re.findall(r"[a-z0-9]+", (title or "").lower())
            if len(w) > 2 and w not in stop}


def score_news(wire, reference):
    """Severity-tiered headline score with decay, dedupe and source caps."""
    scored = []
    for item in wire or []:
        source = item.get("source") or ""
        if source in ("CISA Alerts", "MARAD Advisories"):
            continue  # counted under government alerts, not news
        title = item.get("title") or ""
        points = 0
        matched_tiers = 0
        for tier_points, pattern in NEWS_TIERS:
            if pattern.search(title):
                matched_tiers += 1
                points = max(points, tier_points)
        if not points:
            continue
        if matched_tiers > 1:
            points += min(4, 2 * (matched_tiers - 1))
        decay = _age_decay(item, reference, half_life_hours=12, max_age_hours=72)
        if decay <= 0:
            continue
        scored.append({
            "title": title, "url": item.get("url"), "source": source,
            "points": points * decay, "tokens": _title_tokens(title),
        })

    # Dedupe near-identical stories: keep the strongest version only, so the
    # same event reported by many outlets cannot stack without limit.
    scored.sort(key=lambda x: x["points"], reverse=True)
    kept = []
    for cand in scored:
        duplicate = False
        for other in kept:
            union = cand["tokens"] | other["tokens"]
            if union and len(cand["tokens"] & other["tokens"]) / len(union) >= 0.6:
                duplicate = True
                break
        if not duplicate:
            kept.append(cand)

    # Per-source cap, then diminishing returns across stories.
    by_source = {}
    for entry in kept:
        by_source.setdefault(entry["source"], []).append(entry["points"])
    capped = []
    for values in by_source.values():
        total = _diminishing_sum(values)
        capped.append(min(total, 30.0))
    raw = _diminishing_sum(capped, rank_decay=0.8)
    score = _saturating(raw, scale=75.0)
    drivers = [
        {"title": e["title"], "url": e["url"], "source": e["source"],
         "points": round(e["points"], 1)}
        for e in kept[:3]
    ]
    return score, drivers, len(kept)


def seasonal_jet_factor(moment):
    """Christmas/New Year travel dampening for the private-jet signal.

    Around Christmas and New Year many business/VIP jets are expected
    holiday travel, so the same count is a weaker anomaly signal than on
    an ordinary day. This is a simple calendar rule, not a historical
    baseline — no jet-count history exists yet to compute a real deviation.
    Returns (factor, window_name_or_None).
    """
    month, day = moment.month, moment.day
    if (month == 12 and day >= 20) or (month == 1 and day <= 2):
        return 0.55, "christmas_new_year"
    return 1.0, None


def score_aircraft(doomsday, reference):
    """Doomsday component: tracked count + extra-weighted VIP jets."""
    d = doomsday or {}
    tracked = d.get("tracked_total")
    if tracked is None:
        # Legacy feed: "military" held the whole snapshot total.
        tracked = d.get("military") or 0
    jets = d.get("business_jets") or 0
    tracked_score = _piecewise(tracked, [
        (0, 0), (25, 18), (60, 32), (120, 50), (200, 65),
        (250, 75), (400, 90), (600, 100),
    ])
    jets_raw = _piecewise(jets, [
        (0, 0), (2, 25), (5, 50), (10, 75), (15, 90), (25, 100),
    ])
    factor, window = seasonal_jet_factor(reference)
    jets_score = jets_raw * factor
    # Jets carry almost half the component: unusual private-jet movement is
    # the novelty signal the user wants emphasised.
    score = _clamp100(0.55 * tracked_score + 0.45 * jets_score)
    detail = {
        "tracked_total": tracked,
        "business_jets": jets,
        "tracked_score": round(tracked_score, 1),
        "jets_score_raw": round(jets_raw, 1),
        "jets_score_adjusted": round(jets_score, 1),
        "seasonal_factor": factor,
        "seasonal_window": window,
        "doomsday_level": d.get("level"),
    }
    return score, detail


def _alert_base_points(item):
    title = (item.get("title") or "")
    low = title.lower()
    source = (item.get("source") or "").upper()
    level = (item.get("level") or "").upper()
    if low.startswith("red ") or "red alert" in low:
        return 80.0
    if low.startswith("orange ") or "orange alert" in low:
        return 40.0
    if low.startswith("green ") or "green alert" in low:
        return 3.0
    if source == "NWS" or level == "NWS":
        if "extreme" in low:
            return 70.0
        if "severe" in low:
            return 45.0
        return 30.0
    if source == "CISA" or level == "CYBER":
        if "emergency directive" in low or "actively exploited" in low:
            return 45.0
        if "known exploited" in low:
            return 12.0  # frequent catalog updates, not an emergency
        if "critical" in low:
            return 18.0
        return 5.0  # routine advisories
    if source == "MARAD" or level == "MARITIME":
        if re.search(r"\b(attack|piracy|hijack|warning)\b", low):
            return 40.0
        return 15.0
    if source == "CLOUDFLARE RADAR" or level == "RADAR":
        return 30.0
    return 12.0


def score_alerts(gov_alerts, reference):
    scored = []
    for item in gov_alerts or []:
        decay = _age_decay(item, reference, half_life_hours=24, max_age_hours=168)
        if decay <= 0:
            continue
        scored.append({
            "title": item.get("title") or "", "url": item.get("url"),
            "source": item.get("source") or item.get("level") or "",
            "points": _alert_base_points(item) * decay,
            "tokens": _title_tokens(item.get("title") or ""),
        })
    # Dedupe near-identical recurring alerts (e.g. repeated CISA catalog
    # updates) so routine repetition cannot stack into a high score.
    scored.sort(key=lambda x: x["points"], reverse=True)
    kept = []
    for cand in scored:
        if any(
            (cand["tokens"] | other["tokens"])
            and len(cand["tokens"] & other["tokens"]) / len(cand["tokens"] | other["tokens"]) >= 0.6
            for other in kept
        ):
            continue
        kept.append(cand)
    scored = kept
    raw = _diminishing_sum([s["points"] for s in scored])
    score = _saturating(raw, scale=60.0)
    drivers = [
        {"title": s["title"], "url": s["url"], "source": s["source"],
         "points": round(s["points"], 1)}
        for s in sorted(scored, key=lambda x: x["points"], reverse=True)[:3]
    ]
    return score, drivers, len(scored)


def score_fires(fires, reference):
    """0-100 fire score from FIRMS clusters, or (None, None, 0).

    Calibration (revised after the first real run, 2026-12-30):
    routine December African savanna/agricultural burning produced
    top-10 clusters of ~3,000-5,600 MW total FRP (67,672
    detections) on an ordinary day, which the original anchors
    scored 97.4/100. Seasonal burning at that scale is the
    baseline, not an emergency, so the score is now anchored on
    the single strongest cluster's FRP (MW):
    200 -> 3, 500 -> 7, 1000 -> 15, 3000 -> 28, 5565 -> 38,
    10000 -> 55, 20000 -> 75, 40000 -> 88, 80000 -> 96,
    plus a breadth bonus capped at +10 for additional strong
    clusters (each adds min(3, FRP/4000)), with a mild age decay
    (36h half-life) on each cluster's latest detection. That puts
    the 2026-12-30 ordinary burning day at ~47, a single
    exceptional 15,000-25,000 MW wildfire complex at ~65-78, and
    reserves 85+ for a 50,000+ MW complex or several 20,000+ MW
    clusters. Many small clusters stay low (ten 200 MW clusters
    score ~3). No historical FIRMS baseline exists yet; these
    anchors are judgement calls against one real day and should
    be recalibrated once stored history allows a seasonal norm.
    """
    if not fires:
        return None, None, 0
    clusters = fires.get("clusters") or []
    scored = []
    strong = 0
    for cluster in clusters:
        frp = cluster.get("frp_sum")
        if not isinstance(frp, (int, float)) or frp <= 0:
            continue
        if frp >= 500:
            strong += 1
        base = _piecewise(frp, [
            (0, 0), (200, 3), (500, 7), (1000, 15), (3000, 28),
            (5565, 38), (10000, 55), (20000, 75), (40000, 88),
            (80000, 96),
        ])
        latest = cluster.get("latest_at")
        if latest:
            age_h = (reference - _parse_ref_time(latest)).total_seconds() / 3600.0
            decay = 0.5 ** (max(0.0, age_h) / 36.0) if age_h <= 48 else 0.0
        else:
            decay = 0.8
        if decay > 0:
            scored.append((base * decay, frp, decay))
    if not scored:
        return 0.0, None, strong
    scored.sort(reverse=True)
    breadth = min(10.0, sum(
        min(3.0, frp / 4000.0) * decay for _, frp, decay in scored[1:]
    ))
    score = _clamp100(scored[0][0] + breadth)
    top = max(clusters, key=lambda c: c.get("frp_sum") or 0)
    place = top.get("place") if isinstance(top.get("place"), str) else ""
    driver = {
        "title": (
            f"Active fires (NASA FIRMS): top cluster "
            f"{top.get('frp_sum')} MW FRP, {top.get('detections')} detections "
            + (f"near {place} " if place else "")
            + f"at {top.get('lat')}, {top.get('lon')}"
        ),
        "url": top.get("map_url"),
        "source": "NASA FIRMS",
        "frp_sum": top.get("frp_sum"),
        "detections": top.get("detections"),
        "lat": top.get("lat"),
        "lon": top.get("lon"),
        "place": place or None,
        "points": round(score, 1),
    }
    return score, driver, strong


def score_hazards(hazards, reference, fires=None, quakes_available=True):
    scored = []
    for item in hazards or []:
        mag = item.get("magnitude")
        if not isinstance(mag, (int, float)):
            m = re.match(r"M(\d+(?:\.\d+)?)", item.get("title") or "")
            mag = float(m.group(1)) if m else None
        if mag is None:
            base = 12.0 if (item.get("severity") or "").upper() == "HIGH" else 5.0
        else:
            base = _piecewise(mag, [
                (4.5, 4), (5.0, 6), (5.5, 12), (6.0, 22),
                (6.5, 40), (7.0, 65), (7.5, 85), (8.0, 100),
            ])
        if "tsunami" in (item.get("title") or "").lower():
            base += 25.0
        decay = _age_decay(item, reference, half_life_hours=18, max_age_hours=72)
        if decay <= 0:
            continue
        scored.append({
            "title": item.get("title") or "", "url": item.get("url"),
            "magnitude": mag, "points": base * decay,
        })
    raw = _diminishing_sum([s["points"] for s in scored], rank_decay=0.7)
    quake_score = _saturating(raw, scale=50.0)
    drivers = [
        {"title": s["title"], "url": s["url"], "magnitude": s["magnitude"],
         "points": round(s["points"], 1)}
        for s in sorted(scored, key=lambda x: x["points"], reverse=True)[:3]
    ]

    # Fires live inside the existing Hazards 10%: 65% quakes, 35% fires
    # when FIRMS data is available. Without fires the score is exactly
    # the previous quake-only value; without quakes it is fires-only
    # rather than scoring the missing source as zero.
    fire_score, fire_driver, strong_clusters = score_fires(fires, reference)
    detail = {
        "quake_score": round(quake_score, 1) if quakes_available else None,
        "fire_score": round(fire_score, 1) if fire_score is not None else None,
        "fires_available": fire_score is not None,
        "strong_fire_clusters": strong_clusters,
    }
    if fire_score is None:
        return quake_score, drivers, len(scored), detail
    if not quakes_available:
        score = fire_score
    else:
        score = 0.65 * quake_score + 0.35 * fire_score
    if fire_driver:
        # Whichever side contributes more to the blend leads the drivers.
        if not quakes_available or 0.35 * fire_score >= 0.65 * quake_score:
            drivers = [fire_driver] + drivers[:2]
        else:
            drivers = drivers[:2] + [fire_driver]
    return score, drivers, len(scored), detail


def score_systems(systems, reference):
    scored = []
    for item in systems or []:
        status = (item.get("status") or "").lower()
        if status not in ("down", "degraded", "unknown"):
            continue
        detail = (item.get("detail") or "").lower()
        http_only = "http" in detail or item.get("name") in HTTP_ONLY_SYSTEMS
        if status == "down":
            points = 10.0 if http_only else 28.0
        elif status == "degraded":
            points = 6.0 if http_only else 14.0
        else:
            points = 5.0
        scored.append({
            "title": item.get("name") or "", "status": status,
            "http_only": http_only, "points": points,
        })
    score = _clamp100(_diminishing_sum([s["points"] for s in scored], rank_decay=0.75))
    drivers = [
        {"title": s["title"], "status": s["status"],
         "http_only": s["http_only"], "points": round(s["points"], 1)}
        for s in sorted(scored, key=lambda x: x["points"], reverse=True)[:3]
    ]
    return score, drivers, len(scored)


def compute_threat(wire, gov_alerts, hazards, systems, doomsday,
                   availability=None, reference=None, fires=None):
    """Composite threat score with renormalisation over available parts.

    availability maps component name -> bool. When omitted, a component is
    available if it has any data. Unavailable components are excluded and
    the remaining weights renormalised; coverage reports how much of the
    total weight was actually available.
    """
    reference = _parse_ref_time(reference)
    if availability is None:
        availability = {
            "news": bool(wire),
            "aircraft": bool((doomsday or {}).get("tracked_total")
                             or (doomsday or {}).get("military")),
            "alerts": bool(gov_alerts),
            "hazards": hazards is not None or fires is not None,
            "systems": bool(systems),
        }

    raw_scores = {}
    details = {}
    if availability.get("news"):
        score, drivers, count = score_news(wire, reference)
        raw_scores["news"] = score
        details["news"] = {"drivers": drivers, "stories_scored": count}
    if availability.get("aircraft"):
        score, detail = score_aircraft(doomsday, reference)
        raw_scores["aircraft"] = score
        details["aircraft"] = detail
    if availability.get("alerts"):
        score, drivers, count = score_alerts(gov_alerts, reference)
        raw_scores["alerts"] = score
        details["alerts"] = {"drivers": drivers, "alerts_scored": count}
    if availability.get("hazards"):
        score, drivers, count, hazard_detail = score_hazards(
            hazards, reference, fires=fires,
            quakes_available=hazards is not None,
        )
        raw_scores["hazards"] = score
        details["hazards"] = {
            "drivers": drivers, "hazards_scored": count, **hazard_detail,
        }
    if availability.get("systems"):
        score, drivers, count = score_systems(systems, reference)
        raw_scores["systems"] = score
        details["systems"] = {"drivers": drivers, "systems_affected": count}

    available_weight = sum(THREAT_WEIGHTS[k] for k in raw_scores)
    if not available_weight:
        return None

    total = sum(raw_scores[k] * THREAT_WEIGHTS[k] for k in raw_scores) / available_weight
    # Partial data must not manufacture a high level purely through
    # renormalisation: below 70% coverage the score cannot reach Level 4,
    # below 40% it cannot reach Level 3.
    coverage_cap = 100.0
    if available_weight < 40:
        coverage_cap = 39.0
    elif available_weight < 70:
        coverage_cap = 59.0
    capped_by_coverage = total > coverage_cap
    total = round(min(_clamp100(total), coverage_cap), 1)
    level_number, level_label = 1, THREAT_LEVELS[-1][2]
    for threshold, number, label in THREAT_LEVELS:
        if total >= threshold:
            level_number, level_label = number, label
            break

    components = {}
    for name, weight in THREAT_WEIGHTS.items():
        if name in raw_scores:
            components[name] = {
                "weight": weight,
                "available": True,
                "score": round(raw_scores[name], 1),
                "contribution": round(raw_scores[name] * weight / available_weight, 1),
                **details.get(name, {}),
            }
        else:
            components[name] = {
                "weight": weight, "available": False,
                "score": None, "contribution": 0.0,
            }

    coverage = round(available_weight)  # weights already sum to 100
    confidence = "high" if coverage >= 90 else ("medium" if coverage >= 60 else "low")

    drivers = []
    for name in sorted(raw_scores, key=lambda k: components[k]["contribution"], reverse=True):
        comp = components[name]
        entry = {
            "component": name,
            "contribution": comp["contribution"],
            "score": comp["score"],
        }
        if comp.get("drivers"):
            entry["top"] = comp["drivers"][0]
        drivers.append(entry)

    aircraft_detail = details.get("aircraft") or {}
    return {
        "score": total,
        "level_number": level_number,
        "level": level_label,
        "weights": dict(THREAT_WEIGHTS),
        "components": components,
        "drivers": drivers,
        "coverage_pct": coverage,
        "confidence": confidence,
        "capped_by_coverage": capped_by_coverage,
        "seasonal": {
            "window": aircraft_detail.get("seasonal_window"),
            "factor": aircraft_detail.get("seasonal_factor", 1.0),
            "business_jets": aircraft_detail.get("business_jets"),
            "jets_score_raw": aircraft_detail.get("jets_score_raw"),
            "jets_score_adjusted": aircraft_detail.get("jets_score_adjusted"),
            "note": ("Calendar adjustment only (Christmas/New Year travel "
                     "dampening); no historical jet-count baseline exists yet."),
        },
        "methodology": (
            "Composite of news severity (30%), Doomsday/aircraft incl. "
            "seasonally adjusted business/VIP jets (30%), government alerts "
            "(20%), hazards (10%: earthquakes 65% + NASA FIRMS active "
            "fires 35% when available) and critical systems (10%). "
            "Radiation is not included. Missing/stale components are "
            "excluded and weights renormalised, with the score capped "
            "below Level 4 under 70% coverage and below Level 3 under 40%. "
            "Informal indicator, not an official warning."
        ),
        "generated_at": reference.isoformat().replace("+00:00", "Z"),
    }


# ---------------------------------------------------------------------------
# Score history (30 days), carried inside feed.json itself.
#
# The workflow only commits feed.json, so history cannot live in a separate
# file: each run reads the previous feed, carries its `history` array
# forward, appends the current snapshot and prunes. Entries are compact
# ({t, score, level, coverage, jets, tracked, top_frp}); jets/tracked/
# top_frp are null when that source was unavailable, which also builds the
# raw material for future seasonal baselines (jet counts, fire FRP).
# ---------------------------------------------------------------------------

HISTORY_MAX_DAYS = 30
HISTORY_MAX_ENTRIES = 800
HISTORY_MIN_GAP = timedelta(minutes=55)


def _history_number(value, low, high, integer=False):
    """Validated number in [low, high], else None. Bools are not numbers."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value) or value < low or value > high:
        return None
    return int(value) if integer else round(float(value), 1)


def _history_time(raw):
    if not isinstance(raw, str):
        return None
    try:
        dt = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _level_for_score(score):
    for threshold, number, _label in THREAT_LEVELS:
        if score >= threshold:
            return number
    return 1


def clean_history(raw, reference):
    """Defensively validate carried-forward history; never raises.

    Anything malformed is dropped entry-by-entry; a wholly corrupt or
    missing history simply starts fresh. Result is sorted, deduped by
    timestamp, pruned to the last HISTORY_MAX_DAYS and capped.
    """
    if not isinstance(raw, list):
        return []
    cutoff = reference - timedelta(days=HISTORY_MAX_DAYS)
    by_time = {}
    for item in raw:
        if not isinstance(item, dict):
            continue
        dt = _history_time(item.get("t"))
        score = _history_number(item.get("score"), 0, 100)
        if dt is None or score is None:
            continue
        if dt < cutoff or dt > reference + timedelta(hours=1):
            continue
        level = _history_number(item.get("level"), 1, 5, integer=True)
        by_time[dt] = {
            "t": dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "score": score,
            "level": level if level is not None else _level_for_score(score),
            "coverage": _history_number(item.get("coverage"), 0, 100, integer=True),
            "jets": _history_number(item.get("jets"), 0, 100000, integer=True),
            "tracked": _history_number(item.get("tracked"), 0, 100000, integer=True),
            "top_frp": _history_number(item.get("top_frp"), 0, 10_000_000),
        }
    entries = [by_time[dt] for dt in sorted(by_time)]
    return entries[-HISTORY_MAX_ENTRIES:]


def update_history(previous, threat, generated_at, doomsday=None,
                   aircraft_ok=False, fires=None):
    """Carry history forward and append the current snapshot if due.

    Appends only when a fresh threat score exists and at least
    HISTORY_MIN_GAP has passed since the last entry, so the 30-minute
    schedule yields roughly hourly points and manual reruns do not flood
    the array. jets/tracked/top_frp are recorded only from fresh data;
    stale fallbacks would poison future baselines, so they stay null.
    """
    reference = _parse_ref_time(generated_at)
    history = clean_history((previous or {}).get("history"), reference)
    if not threat or _history_number(threat.get("score"), 0, 100) is None:
        return history
    if history:
        last = _history_time(history[-1]["t"])
        if last is not None and reference - last < HISTORY_MIN_GAP:
            return history
    jets = tracked = None
    if aircraft_ok and isinstance(doomsday, dict):
        jets = _history_number(doomsday.get("business_jets"), 0, 100000, integer=True)
        tracked = _history_number(doomsday.get("tracked_total"), 0, 100000, integer=True)
    top_frp = None
    if isinstance(fires, dict) and isinstance(fires.get("clusters"), list):
        frps = [f for f in (_history_number(c.get("frp_sum"), 0, 10_000_000)
                            for c in fires["clusters"] if isinstance(c, dict))
                if f is not None]
        top_frp = max(frps) if frps else 0.0
    score = _history_number(threat.get("score"), 0, 100)
    level = _history_number(threat.get("level_number"), 1, 5, integer=True)
    history.append({
        "t": reference.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "score": score,
        "level": level if level is not None else _level_for_score(score),
        "coverage": _history_number(threat.get("coverage_pct"), 0, 100, integer=True),
        "jets": jets,
        "tracked": tracked,
        "top_frp": top_frp,
    })
    return history[-HISTORY_MAX_ENTRIES:]


# ---------------------------------------------------------------------------
# RSS alerts feed (alerts only, carried inside feed.json).
#
# The dashboard updates every 30 minutes, but subscribers should only hear
# about notable changes. Items are carried in feed.json as `rss_items`, in
# the same way as score history, and rss.xml is rendered from that list on
# every run. GUIDs make repeated sightings of the same event harmless.
# ---------------------------------------------------------------------------

RSS_MAX_ITEMS = 50
RSS_MAX_DAYS = 30
RSS_LEVEL_NAMES = {
    1: "Normal",
    2: "Elevated",
    3: "Guarded",
    4: "High",
    5: "Severe",
}
RSS_PHEIC_RE = re.compile(
    r"\bPHEIC\b|public health emergency of international concern|"
    r"pandemic (?:declaration|declared|emergency)|declares? (?:a )?pandemic",
    re.I,
)


def _rss_text(value, limit):
    if not isinstance(value, str):
        return ""
    return clean_html(value)[:limit].strip()


def _rss_link(value):
    if isinstance(value, str) and re.match(r"https?://", value.strip(), re.I):
        return value.strip()[:1000]
    return DASHBOARD_URL


def _rss_datetime(value):
    """Parse an RSS or ISO timestamp, returning an aware UTC datetime."""
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str) and value.strip():
        text = value.strip()
        try:
            dt = parsedate_to_datetime(text)
        except Exception:
            try:
                dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
            except ValueError:
                return None
    else:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _rss_pubdate(value):
    dt = _rss_datetime(value)
    return format_datetime(dt, usegmt=True) if dt else ""


def clean_rss_items(raw, reference):
    """Validate carried RSS items. Malformed entries are dropped."""
    if not isinstance(raw, list):
        return []
    cutoff = reference - timedelta(days=RSS_MAX_DAYS)
    by_guid = {}
    for item in raw:
        if not isinstance(item, dict):
            continue
        guid = _rss_text(item.get("guid"), 500)
        title = _rss_text(item.get("title"), 300)
        description = _rss_text(item.get("description"), 1000)
        published = _rss_datetime(item.get("pubDate"))
        if not guid or not title or published is None:
            continue
        if published < cutoff or published > reference + timedelta(hours=1):
            continue
        by_guid[guid] = {
            "guid": guid,
            "title": title,
            "description": description,
            "link": _rss_link(item.get("link")),
            "pubDate": format_datetime(published, usegmt=True),
            "_published": published,
        }
    items = sorted(by_guid.values(), key=lambda x: x["_published"], reverse=True)
    for item in items:
        item.pop("_published", None)
    return items[:RSS_MAX_ITEMS]


def _rss_number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def _threat_level_number(threat, fallback_text=None):
    if isinstance(threat, dict):
        level = _rss_number(threat.get("level_number"))
        if level is not None and 1 <= level <= 5:
            return int(level)
        fallback_text = threat.get("level") or fallback_text
    if isinstance(fallback_text, str):
        match = re.search(r"\bLEVEL\s*([1-5])\b", fallback_text, re.I)
        if match:
            return int(match.group(1))
    return None


def _rss_bucket(reference, hours=6):
    bucket_hour = (reference.hour // hours) * hours
    return reference.replace(hour=bucket_hour, minute=0, second=0, microsecond=0)


def update_rss_items(previous, generated_at, threat=None, hazards=None,
                     gov_alerts=None, outbreaks=None, space_weather=None,
                     air_quality=None):
    """Carry RSS items forward and append only notable new events.

    Only fresh section data should be passed in. Stale fallbacks are useful
    on the dashboard, but they should not create fresh-looking alerts.
    This function is defensive and returns a valid list even if one source
    has an unexpected shape.
    """
    reference = _parse_ref_time(generated_at)
    items = clean_rss_items((previous or {}).get("rss_items"), reference)
    seen = {item["guid"] for item in items}
    pub_date = format_datetime(reference, usegmt=True)

    def add(guid, title, description, link=DASHBOARD_URL):
        guid = _rss_text(guid, 500)
        title = _rss_text(title, 300)
        if not guid or not title or guid in seen:
            return False
        seen.add(guid)
        items.append({
            "guid": guid,
            "title": title,
            "description": _rss_text(description, 1000),
            "link": _rss_link(link),
            "pubDate": pub_date,
        })
        return True

    try:
        current_level = _threat_level_number(threat)
        previous_level = _threat_level_number(
            (previous or {}).get("threat"), (previous or {}).get("threat_level")
        )
        score = _rss_number(threat.get("score")) if isinstance(threat, dict) else None
        level_changed = (
            current_level is not None and previous_level is not None
            and current_level != previous_level
        )
        if level_changed and score is not None:
            direction = "risen" if current_level > previous_level else "fallen"
            drivers = []
            if isinstance(threat, dict):
                for driver in threat.get("drivers") or []:
                    if isinstance(driver, dict) and driver.get("title"):
                        drivers.append(_rss_text(driver["title"], 180))
                    if len(drivers) >= 2:
                        break
            detail = f" Main drivers: {'; '.join(drivers)}." if drivers else ""
            add(
                f"threat-level:{previous_level}-to-{current_level}:{reference.strftime('%Y-%m-%dT%H:%M:%SZ')}",
                f"World Threat Level {current_level} ({RSS_LEVEL_NAMES[current_level]}), score {score:g}/100",
                f"The informal composite indicator has {direction} from Level "
                f"{previous_level} to Level {current_level}. This is not an "
                f"official warning.{detail}",
            )
        elif current_level is not None and current_level >= 4 and score is not None:
            bucket = _rss_bucket(reference, 6)
            add(
                f"threat-level-high:{bucket.strftime('%Y-%m-%dT%H:%M:%SZ')}",
                f"World Threat Level remains {current_level} ({RSS_LEVEL_NAMES[current_level]}), score {score:g}/100",
                "The informal composite indicator remains at a high level. "
                "This is a periodic reminder, not an official warning.",
            )
    except Exception:
        pass

    try:
        for quake in hazards or []:
            if not isinstance(quake, dict):
                continue
            magnitude = _rss_number(quake.get("magnitude"))
            if magnitude is None:
                match = re.match(r"M(\d+(?:\.\d+)?)", quake.get("title") or "")
                magnitude = float(match.group(1)) if match else None
            if magnitude is None or magnitude < 6.5:
                continue
            url = _rss_link(quake.get("url"))
            event_id = url.rstrip("/").rsplit("/", 1)[-1] if url != DASHBOARD_URL else ""
            title = _rss_text(quake.get("title"), 240) or f"M{magnitude:g} earthquake"
            add(
                f"usgs-quake:{event_id or url}",
                f"Earthquake reported: {title}",
                "USGS reported a magnitude 6.5 or stronger earthquake. "
                "Follow guidance from local authorities in the affected area.",
                url,
            )
    except Exception:
        pass

    try:
        for alert in gov_alerts or []:
            if not isinstance(alert, dict):
                continue
            source = (alert.get("source") or "").strip().upper()
            title = _rss_text(alert.get("title"), 300)
            low = title.lower()
            if source != "GDACS" or not (low.startswith("red ") or "red alert" in low):
                continue
            url = _rss_link(alert.get("url"))
            add(
                f"gdacs-red:{url}",
                f"GDACS red alert: {title}",
                "GDACS issued a red alert. Open the GDACS report and follow "
                "guidance from local authorities in the affected area.",
                url,
            )
    except Exception:
        pass

    try:
        outbreak_items = []
        if isinstance(outbreaks, dict):
            outbreak_items = outbreaks.get("items") or []
        elif isinstance(outbreaks, list):
            outbreak_items = outbreaks
        for item in outbreak_items:
            if not isinstance(item, dict):
                continue
            published = _rss_datetime(item.get("published_at"))
            if published is None or published < reference - timedelta(hours=48):
                continue
            if published > reference + timedelta(hours=1):
                continue
            text = f"{item.get('title') or ''} {item.get('summary') or ''}"
            if not RSS_PHEIC_RE.search(text):
                continue
            title = _rss_text(item.get("title"), 260)
            url = _rss_link(item.get("url"))
            add(
                f"who-pheic:{url}",
                f"WHO health emergency notice: {title}",
                "WHO published a notice referring to a public health "
                "emergency or pandemic declaration. Follow guidance from "
                "your local health authority.",
                url,
            )
    except Exception:
        pass

    try:
        if isinstance(space_weather, dict):
            kp = _rss_number(space_weather.get("kp_current"))
            g_scale = space_weather.get("g_scale")
            g_value = _rss_number(g_scale.get("scale")) if isinstance(g_scale, dict) else _rss_number(g_scale)
            if (kp is not None and kp >= 5) or (g_value is not None and g_value >= 2):
                bucket = _rss_bucket(reference, 6)
                readings = []
                if kp is not None:
                    readings.append(f"Kp {kp:g}")
                if g_value is not None:
                    readings.append(f"G{int(g_value)}")
                add(
                    f"space-weather:{bucket.strftime('%Y-%m-%dT%H:%M:%SZ')}",
                    f"Geomagnetic storm conditions: {', '.join(readings)}",
                    "NOAA SWPC reports geomagnetic storm conditions. Effects "
                    "can include aurora at lower latitudes and some radio or "
                    "navigation disruption.",
                )
    except Exception:
        pass

    try:
        cities = air_quality.get("cities") if isinstance(air_quality, dict) else None
        for city in cities or []:
            if not isinstance(city, dict):
                continue
            aqi = _rss_number(city.get("us_aqi"))
            name = _rss_text(city.get("name"), 80)
            if aqi is None or aqi < 151 or not name:
                continue
            add(
                f"air-quality:{name.lower()}:{reference.strftime('%Y-%m-%d')}",
                f"Poor air quality in {name}: US AQI {aqi:g}",
                "Open-Meteo modelled data puts air quality in the unhealthy "
                "range. Consider limiting prolonged outdoor exertion and "
                "check local measurements where available.",
            )
    except Exception:
        pass

    return clean_rss_items(items, reference)


def render_rss_xml(items, generated_at):
    """Render valid RSS 2.0 XML with an Atom self link."""
    reference = _parse_ref_time(generated_at)
    clean_items = clean_rss_items(items, reference)
    ET.register_namespace("atom", "http://www.w3.org/2005/Atom")
    rss = ET.Element("rss", {"version": "2.0"})
    channel = ET.SubElement(rss, "channel")
    ET.SubElement(channel, "title").text = "Atlas Intel Monitor Alerts"
    ET.SubElement(channel, "link").text = DASHBOARD_URL
    ET.SubElement(channel, "description").text = (
        "Free alerts for notable changes only. No account needed. "
        "Atlas Intel Monitor is an informal indicator, not an official warning."
    )
    ET.SubElement(channel, "language").text = "en"
    ET.SubElement(channel, "lastBuildDate").text = format_datetime(reference, usegmt=True)
    ET.SubElement(
        channel,
        "{http://www.w3.org/2005/Atom}link",
        {"href": RSS_URL, "rel": "self", "type": "application/rss+xml"},
    )
    for item in clean_items:
        node = ET.SubElement(channel, "item")
        ET.SubElement(node, "title").text = item["title"]
        ET.SubElement(node, "link").text = item["link"]
        ET.SubElement(node, "description").text = item["description"]
        ET.SubElement(node, "guid", {"isPermaLink": "false"}).text = item["guid"]
        ET.SubElement(node, "pubDate").text = item["pubDate"]
    ET.indent(rss, space="  ")
    return ET.tostring(rss, encoding="unicode", xml_declaration=True) + "\n"


def write_rss_xml(items, generated_at, path=RSS_OUTPUT_FILE):
    with open(path, "w", encoding="utf-8") as f:
        f.write(render_rss_xml(items, generated_at))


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
    shelf_raw = load_shelf(naval)
    if shelf_raw is not None:
        shelf = shelf_raw
        shelf_status = {"as_of": generated_at, "stale": False}
    elif previous.get("shelf"):
        shelf = previous["shelf"]
        shelf_status = {"as_of": prev_at, "stale": True}
    else:
        shelf, shelf_status = None, {"as_of": prev_at, "stale": True}
    hazards_raw = load_hazards()
    if hazards_raw is not None:
        hazards, hazards_status = hazards_raw, {"as_of": generated_at, "stale": False}
    else:
        hazards, hazards_status = choose(None, "hazards")
    fires_raw = load_fires(previous.get("fires"))
    if fires_raw is not None:
        fires, fires_status = fires_raw, {"as_of": generated_at, "stale": False}
    elif previous.get("fires"):
        fires = previous["fires"]
        fires_status = {"as_of": prev_at, "stale": True}
    else:
        fires, fires_status = None, {"as_of": prev_at, "stale": True}
    space_raw = load_space_weather()
    if space_raw is not None:
        space_weather = space_raw
        space_status = {"as_of": generated_at, "stale": False}
    elif previous.get("space_weather"):
        space_weather = previous["space_weather"]
        space_status = {"as_of": prev_at, "stale": True}
    else:
        space_weather, space_status = None, {"as_of": prev_at, "stale": True}
    air_raw = load_air_quality()
    if air_raw is not None:
        air_quality = air_raw
        air_status = {"as_of": generated_at, "stale": False}
    elif previous.get("air_quality"):
        air_quality = previous["air_quality"]
        air_status = {"as_of": prev_at, "stale": True}
    else:
        air_quality, air_status = None, {"as_of": prev_at, "stale": True}
    outbreaks_raw = load_outbreaks()
    if outbreaks_raw is not None:
        outbreaks = outbreaks_raw
        outbreaks_status = {"as_of": generated_at, "stale": False}
    elif previous.get("outbreaks"):
        outbreaks = previous["outbreaks"]
        outbreaks_status = {"as_of": prev_at, "stale": True}
    else:
        outbreaks, outbreaks_status = None, {"as_of": prev_at, "stale": True}
    systems_raw = load_systems()
    systems, systems_status = choose(systems_raw, "systems")
    radiation, radiation_status = choose(
        load_radiation(previous.get("radiation")), "radiation"
    )
    military_raw, doomsday, mil_ok = load_aircraft_and_doomsday()
    gov_raw = load_gov_alerts(wire_raw)
    gov_alerts, gov_status = choose(gov_raw, "gov_alerts")

    if mil_ok:
        military = military_raw
        mil_status = {"as_of": generated_at, "stale": False}
    else:
        military = previous.get("military") or []
        doomsday = previous.get("doomsday") or doomsday
        mil_status = {"as_of": prev_at, "stale": True}

    # Composite dashboard threat level. The Doomsday level inside
    # doomsday["level"] stays aircraft-only; only the headline composite
    # mixes in news, alerts, hazards and systems. Components whose source
    # failed this run are excluded (weights renormalised), not scored
    # from stale previous data.
    threat = compute_threat(
        wire, gov_alerts, hazards_raw, systems, doomsday,
        fires=fires_raw,
        availability={
            "news": bool(wire_raw),
            "aircraft": mil_ok,
            "alerts": bool(gov_raw),
            "hazards": hazards_raw is not None or fires_raw is not None,
            "systems": bool(systems_raw) and any(
                (s.get("status") or "").lower() != "unknown" for s in systems_raw
            ),
        },
        reference=generated_at,
    )
    fresh_threat = threat
    if threat:
        threat_level = threat["level"]
    else:
        threat = previous.get("threat")
        threat_level = previous.get("threat_level") or doomsday["level"]

    # Score history rides inside feed.json (the workflow commits nothing
    # else). Only a fresh score is appended; a stale fallback threat must
    # not masquerade as a new data point.
    history = update_history(
        previous, fresh_threat, generated_at,
        doomsday=doomsday, aircraft_ok=mil_ok, fires=fires_raw,
    )

    # RSS subscribers get notable changes only. Fresh section objects are
    # passed here so stale fallbacks do not look like new alerts.
    rss_items = update_rss_items(
        previous, generated_at, threat=fresh_threat, hazards=hazards_raw,
        gov_alerts=gov_raw, outbreaks=outbreaks_raw,
        space_weather=space_raw, air_quality=air_raw,
    )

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
        "threat": threat,
        "history": history,
        "rss_items": rss_items,
        "markets": markets,
        "shelf": shelf,
        "briefs": build_briefs(wire),
        "wire": wire,
        "countries": countries,
        "systems": systems,
        "radiation": radiation,
        "military": military,
        "naval": naval,
        "gov_alerts": gov_alerts,
        "hazards": hazards,
        "fires": fires,
        "space_weather": space_weather,
        "air_quality": air_quality,
        "outbreaks": outbreaks,
        "doomsday": doomsday,
        "section_status": {
            "wire": wire_status,
            "markets": markets_status,
            "shelf": shelf_status,
            "systems": systems_status,
            "radiation": radiation_status,
            "military": mil_status,
            "naval": naval_status,
            "gov_alerts": gov_status,
            "hazards": hazards_status,
            "fires": fires_status,
            "space_weather": space_status,
            "air_quality": air_status,
            "outbreaks": outbreaks_status,
        },
    }

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    try:
        write_rss_xml(rss_items, generated_at)
    except Exception:
        pass


if __name__ == "__main__":
    main()
