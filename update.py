        return {
            "meta": {
                "updated_utc": now_utc,
                "source_mode": "AUTOMATED OSINT",
                "region_focus": "GLOBAL",
            },
            "threat": parsed.get("threat", existing.get("threat")),
            "brief": parsed.get("brief", existing.get("brief")),
            "brief_el": parsed.get("brief_el", existing.get("brief_el", "")),
            "markets": markets,
            "flash": parsed.get("flash", existing.get("flash", []))[:8],
            "chokepoints": parsed.get("chokepoints", existing.get("chokepoints", [])),
            "ports": parsed.get("ports", existing.get("ports", [])),
            "health": parsed.get("health", existing.get("health", [])),
            "essentials": parsed.get("essentials", existing.get("essentials", [])),
        }
