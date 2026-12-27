import json
import os
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

RSS_FEEDS = [
    ("WORLD", "https://feeds.bbci.co.uk/news/world/rss.xml"),
    ("MIDDLE EAST", "https://www.aljazeera.com/xml/rss/all.xml"),
    ("CYBER", "https://www.cisa.gov/cybersecurity-advisories/all.xml"),
    ("HEALTH", "https://www.who.int/feeds/entity/csr/don/en/rss.xml"),
]

YAHOO_SYMBOLS = [
    ("EQUITIES", "SPX", "S&P 500", "^GSPC"),
    ("EQUITIES", "NDX", "Nasdaq 100", "^NDX"),
    ("EQUITIES", "RUT", "Russell 2000", "^RUT"),
    ("EQUITIES", "VIX", "Volatility Index", "^VIX"),
    ("RATES & FX", "US10Y", "US 10Y Yield", "^TNX"),
    ("RATES & FX", "US03M", "US 3M Yield", "^IRX"),
    ("RATES & FX", "DXY", "US Dollar Index", "DX-Y.NYB"),
    ("COMMODITIES", "BRENT", "Brent Crude", "BZ=F"),
    ("COMMODITIES", "WTI", "WTI Crude", "CL=F"),
    ("COMMODITIES", "XAU", "Gold Spot", "GC=F"),
    ("COMMODITIES", "XAG", "Silver Spot", "SI=F"),
]


def fetch_text(url: str, timeout: int = 15) -> str:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (compatible; GlobalRiskMonitor/1.0)"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def fetch_rss_items(limit_per_feed: int = 6) -> list[dict]:
    items = []
    for region, url in RSS_FEEDS:
        try:
            xml_text = fetch_text(url)
            root = ET.fromstring(xml_text)
            count = 0
            for elem in root.iter():
                if elem.tag.endswith("item"):
                    title = ""
                    pub_date = ""
                    for child in elem:
                        tag = child.tag.split("}")[-1]
                        if tag == "title" and child.text:
                            title = child.text.strip()
                        elif tag == "pubDate" and child.text:
                            pub_date = child.text.strip()
                    if title:
                        items.append(
                            {
                                "region": region,
                                "title": title,
                                "pub_date": pub_date,
                                "source": url.split("/")[2],
                            }
                        )
                        count += 1
                        if count >= limit_per_feed:
                            break
        except Exception as exc:
            items.append(
                {
                    "region": region,
                    "title": f"Feed fetch warning ({exc})",
                    "pub_date": "",
                    "source": url.split("/")[2],
                }
            )
    return items


def fetch_yahoo_markets() -> list[dict]:
    markets = []
    for group, symbol, name, ticker in YAHOO_SYMBOLS:
        try:
            url = (
                f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(ticker)}"
                "?range=5d&interval=1d"
            )
            raw = json.loads(fetch_text(url))
            result = raw["chart"]["result"][0]
            meta = result["meta"]
            closes = [c for c in result["indicators"]["quote"][0]["close"] if c is not None]
            last = meta.get("regularMarketPrice", closes[-1] if closes else 0.0)
            prev_close = meta.get("chartPreviousClose", closes[0] if closes else last)
            first_5d = closes[0] if closes else prev_close

            chg_1d = ((last - prev_close) / prev_close * 100) if prev_close else 0.0
            chg_5d = ((last - first_5d) / first_5d * 100) if first_5d else 0.0

            price_str = (
                f"{last:.3f}%"
                if symbol in ("US10Y", "US03M")
                else (f"${last:,.2f}" if symbol in ("BRENT", "WTI", "XAU", "XAG") else f"{last:,.2f}")
            )
            markets.append(
                {
                    "group": group,
                    "symbol": symbol,
                    "name": name,
                    "price": price_str,
                    "chg_1d": f"{chg_1d:+.2f}%",
                    "chg_5d": f"{chg_5d:+.2f}%",
                    "dir": "up" if chg_1d >= 0 else "down",
                }
            )
        except Exception:
            markets.append(
                {
                    "group": group,
                    "symbol": symbol,
                    "name": name,
                    "price": "N/A",
                    "chg_1d": "0.00%",
                    "chg_5d": "0.00%",
                    "dir": "flat",
                }
            )

    try:
        btc_raw = json.loads(
            fetch_text(
                "https://api.coingecko.com/api/v3/simple/price?ids=bitcoin&vs_currencies=usd&include_24hr_change=true"
            )
        )
        btc = btc_raw["bitcoin"]
        chg_24h = float(btc.get("usd_24h_change", 0.0))
        markets.append(
            {
                "group": "COMMODITIES",
                "symbol": "BTC",
                "name": "Bitcoin",
                "price": f"${float(btc['usd']):,.2f}",
                "chg_1d": f"{chg_24h:+.2f}%",
                "chg_5d": "N/A",
                "dir": "up" if chg_24h >= 0 else "down",
            }
        )
    except Exception:
        markets.append(
            {
                "group": "COMMODITIES",
                "symbol": "BTC",
                "name": "Bitcoin",
                "price": "N/A",
                "chg_1d": "0.00%",
                "chg_5d": "N/A",
                "dir": "flat",
            }
        )

    return markets


def synthesize_with_gemini(markets: list[dict], headlines: list[dict], existing: dict) -> dict:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    if not api_key:
        existing["meta"] = {
            "updated_utc": now_utc,
            "source_mode": "LIVE MARKETS + FALLBACK",
            "region_focus": "GLOBAL",
        }
        existing["markets"] = markets
        return existing

    prompt = (
        "You are a concise bilingual OSINT & macro analyst. Return ONLY valid JSON (no markdown fences) "
        "matching this exact schema:\n"
        "{\n"
        '  "threat": {\n'
        '    "level": 1-5,\n'
        '    "label": "LOW|GUARDED|ELEVATED|HIGH|SEVERE",\n'
        '    "drivers": ["..."],\n'
        '    "drivers_el": ["..."]\n'
        "  },\n"
        '  "brief": "concise 2-sentence macro/geopolitical summary in English",\n'
        '  "brief_el": "concise 2-sentence macro/geopolitical summary in natural Greek",\n'
        '  "flash": [\n'
        '    {"time": "HH:MM UTC", "region": "MIDDLE EAST|EUROPE|AFRICA|CYBER|HEALTH|WORLD", '
        '"severity": "STABLE|TIGHTENING|DISRUPTED", "title": "...", "title_el": "...", "source": "..."}\n'
        "  ],\n"
        '  "chokepoints": [{"name": "...", "status": "STABLE|TIGHTENING|DISRUPTED", "note": "...", "note_el": "..."}],\n'
        '  "ports": [{"name": "...", "status": "STABLE|TIGHTENING|DISRUPTED", "note": "...", "note_el": "..."}],\n'
        '  "health": [{"name": "...", "status": "STABLE|TIGHTENING|DISRUPTED", "cases": "...", "note": "...", "note_el": "..."}],\n'
        '  "essentials": [{"name": "...", "status": "STABLE|TIGHTENING|DISRUPTED"}]\n'
        "}\n"
        "Base your assessment strictly on the provided headlines and markets. Do not invent exact case counts "
        "if not in headlines; use 'N/A' or reported figures. Keep Greek translations concise and natural.\n\n"
        f"MARKETS: {json.dumps(markets)}\n"
        f"HEADLINES: {json.dumps(headlines[:20])}"
    )

    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2},
    }

    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-2.5-flash:generateContent?key={urllib.parse.quote(api_key)}"
    )
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        text = body["candidates"][0]["content"]["parts"][0]["text"]
        parsed = json.loads(text)

        threat = parsed.get("threat", existing.get("threat", {}))
        if not threat.get("drivers_el") and existing.get("threat", {}).get("drivers_el"):
            threat["drivers_el"] = existing["threat"]["drivers_el"]

        return {
            "meta": {
                "updated_utc": now_utc,
                "source_mode": "LIVE OSINT",
                "region_focus": "GLOBAL",
            },
            "threat": threat,
            "brief": parsed.get("brief", existing.get("brief", "")),
            "brief_el": parsed.get("brief_el", existing.get("brief_el", "")),
            "markets": markets,
            "flash": parsed.get("flash", existing.get("flash", []))[:8],
            "chokepoints": parsed.get("chokepoints", existing.get("chokepoints", [])),
            "ports": parsed.get("ports", existing.get("ports", [])),
            "health": parsed.get("health", existing.get("health", [])),
            "essentials": parsed.get("essentials", existing.get("essentials", [])),
        }
    except Exception:
        existing["meta"] = {
            "updated_utc": now_utc,
            "source_mode": "LIVE MARKETS + CACHED BRIEF",
            "region_focus": "GLOBAL",
        }
        existing["markets"] = markets
        return existing


def main() -> None:
    existing = {}
    if os.path.exists("feed.json"):
        with open("feed.json", "r", encoding="utf-8") as f:
            existing = json.load(f)

    markets = fetch_yahoo_markets()
    headlines = fetch_rss_items()
    updated = synthesize_with_gemini(markets, headlines, existing)

    with open("feed.json", "w", encoding="utf-8") as f:
        json.dump(updated, f, ensure_ascii=False, indent=2)
        f.write("\n")


if __name__ == "__main__":
    main()
