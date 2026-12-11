"""Read-only candidate probe. Never writes state or sends notifications."""
import json
from urllib.parse import urlsplit
from freshness import resolve, timestamp, verdict
from watcher import fetch, label_item
from watcher import expanded_sources, collect_completed, load_json, WATCHLIST_FILE

def main():
    cfg = load_json(WATCHLIST_FILE, None)
    candidates = [s for s in expanded_sources(cfg) if s[0].startswith("discovery:")
                  or (isinstance(s[2], dict) and s[2].get("verification_status") == "candidate_pending_GitHub_runtime")
                  or (s[0].startswith("official:") and "current-page=" in s[1])]
    # Disabled candidates are deliberately probed here, never by the live watcher.
    candidates += [("discovery:" + spec["id"], spec["url"], spec)
                   for spec in cfg.get("discovery_sources", [])
                   if not spec.get("enabled", True) and spec["id"] in {"cn-globenewswire", "iana-press"}]
    results = []
    for (sid, url, spec), (entries, error) in collect_completed(candidates):
        result = {"id": sid, "url": url, "error": str(error)[:300] if error else None,
                  "entries": len(entries or []),
                  "sample": [{"title": e.get("title"), "link": e.get("link"),
                              "published": e.get("published")} for e in (entries or [])[:2]]}
        if sid in {"discovery:cn-globenewswire", "discovery:iana-press"}:
            host = urlsplit(url).netloc.lower().removeprefix("www.")
            evidence = []
            for entry in (entries or [])[:5]:
                if not timestamp(entry.get("published")):
                    resolve(entry, fetch, {host})
                evidence.append({"title": entry.get("title"), "link": entry.get("link"),
                                 "published": entry.get("published"),
                                 "timestamp_verified": bool(timestamp(entry.get("published"))),
                                 "label": label_item(entry, cfg),
                                 "freshness": verdict(entry, cfg.get("max_alert_age_minutes", 120))})
            result["quality_evidence"] = evidence
            result["dated_entries"] = sum(e["timestamp_verified"] for e in evidence)
            result["dated_relevant_entries"] = sum(bool(e["timestamp_verified"] and e["label"]) for e in evidence)
        results.append(result)
        print(json.dumps(result, ensure_ascii=False), flush=True)
    print(f"Candidate probe: {sum(bool(r['entries']) and not r['error'] for r in results)}/{len(results)} returned entries. Inspect samples before enabling in production.")
    if not results:
        raise SystemExit("No candidates found")

if __name__ == "__main__":
    main()
