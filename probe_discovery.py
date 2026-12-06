"""Read-only candidate probe. Never writes state or sends notifications."""
import json
from watcher import expanded_sources, collect_completed, load_json, WATCHLIST_FILE

def main():
    cfg = load_json(WATCHLIST_FILE, None)
    candidates = [s for s in expanded_sources(cfg) if s[0].startswith("discovery:")
                  or (isinstance(s[2], dict) and s[2].get("verification_status") == "candidate_pending_GitHub_runtime")
                  or (s[0].startswith("official:") and "current-page=" in s[1])]
    results = []
    for (sid, url, spec), (entries, error) in collect_completed(candidates):
        result = {"id": sid, "url": url, "error": str(error)[:300] if error else None,
                  "entries": len(entries or []),
                  "sample": [{"title": e.get("title"), "link": e.get("link"),
                              "published": e.get("published")} for e in (entries or [])[:2]]}
        results.append(result)
        print(json.dumps(result, ensure_ascii=False), flush=True)
    print(f"Candidate probe: {sum(bool(r['entries']) and not r['error'] for r in results)}/{len(results)} returned entries. Inspect samples before enabling in production.")
    if not results:
        raise SystemExit("No candidates found")

if __name__ == "__main__":
    main()
