"""Build public-safe Freight Pulse research and quiet operational JSON snapshots."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from freshness import timestamp
from publisher_policy import excluded_entry, public_url
from schedule_control import ET, slots

UTC = timezone.utc
RETENTION = timedelta(days=7)
MAX_ITEMS = 500
COUNTS = ("source_count", "checked_sources", "successful_sources", "backoff_sources",
          "quarantined_sources", "manual_repair_sources", "source_errors", "queued_alerts", "unresolved_destinations")


def no_fragment(value):
    parts = urlsplit(value)
    return urlunsplit(parts._replace(fragment=""))


def host(value):
    return urlsplit(value).hostname or "" if public_url(value) else ""


def remember_research_item(state, entry, label, captured_at):
    """Store only public official/primary records with actual timestamp and resolved link."""
    orig = entry.get("link")
    resolved = entry.get("resolved_url")
    source = entry.get("source")
    published = timestamp(entry.get("published"))
    captured = timestamp(captured_at)
    if (excluded_entry(entry) or label[0] not in {"P1", "P2"}
            or not all(public_url(u) for u in (orig, resolved, source))
            or not published or not captured):
        return
    source_host = host(source).lower().rstrip(".")
    regulator = source_host in {"sec.gov", "stb.gov", "federalregister.gov"} or source_host.endswith(
        (".sec.gov", ".stb.gov", ".federalregister.gov"))
    if not (regulator or entry.get("primary_company") or entry.get("discovery_category") == "official"):
        return
    # The scan verifies source attribution, available timestamp and final URL only.
    # The producer must still read and independently validate claims.
    destination = no_fragment(resolved)
    key = hashlib.sha256(destination.encode()).hexdigest()[:24]
    state.setdefault("research_items", {})[key] = {
        "id": key, "title": " ".join(str(entry.get("title", "")).split())[:220],
        "url": destination, "original_url": no_fragment(orig), "source": no_fragment(source),
        "published_at": published.isoformat(), "captured_at": captured.isoformat(),
        "priority": label[0], "verification": "source_attribution_timestamp_and_destination",
    }


def research_items(state, current):
    cleaned = []
    for item in state.get("research_items", {}).values():
        seen = timestamp(item.get("captured_at"))
        if (seen and current - RETENTION <= seen <= current and timestamp(item.get("published_at"))
                and all(public_url(item.get(k)) for k in ("url", "original_url", "source"))
                and not excluded_entry({"link": item["url"], "resolved_url": item["original_url"],
                                        "source": item["source"]})):
            cleaned.append(item)
    cleaned.sort(key=lambda item: (item["captured_at"], item["id"]), reverse=True)
    return cleaned[:MAX_ITEMS]


def coverage(health, latest):
    checked_at = timestamp(health.get("last_run_utc"))
    started_at = timestamp(latest.get("started_at"))
    # watcher writes second precision; schedule_control writes microseconds.
    fresh = (checked_at is not None and started_at is not None
             and checked_at >= started_at.replace(microsecond=0))
    if not fresh:
        return {"state": "unknown", "last_health_at": health.get("last_run_utc")}
    sources = health.get("sources", {})
    excluded = sum(bool(s.get("excluded_by_policy")) for s in sources.values())
    checked = health.get("checked_sources")
    successful = health.get("successful_sources")
    registered = health.get("source_count")
    state = "incomplete"
    if successful is None or checked is None or registered is None:
        state = "unknown"
    elif registered > 0 and checked == successful == registered and not health.get("quarantined_sources") and not excluded and not health.get("unresolved_destinations"):
        state = "complete"
    failures = {}
    for sid, item in sources.items():
        failures_count = item.get("failures", 0)
        if failures_count < 3 or item.get("excluded_by_policy"):
            continue
        # Bounded aggregate skips exception strings and full URLs.
        name = item.get("company") or ("STB official" if sid.startswith("official:") else
                                       "Docket mirror" if sid.startswith("docket:") else "Other sources")
        failures[name] = failures.get(name, 0) + 1
    return {"state": state, "checked_at": health.get("last_run_utc"),
            "counts": {k: health.get(k) for k in COUNTS},
            "policy_exclusions": excluded,
            "repeat_failure_counts": dict(sorted(failures.items())),
            "freshness_holds": dict(health.get("freshness_holds", {})),
            "edgar_coverage": health.get("edgar_coverage")}


def schedule_report(history, latest, current):
    focus = timestamp(latest.get("slot")) or timestamp(latest.get("started_at")) or current
    day = focus.astimezone(ET).date()
    schedule = [x.astimezone(UTC) for x in slots(day)]
    memo = {}
    for record in history:
        slot = timestamp(record.get("slot"))
        status = record.get("status")
        if slot in schedule and status in {"running", "success", "failure"}:
            # Keep a verified completion over any duplicate start records.
            if slot not in memo or memo[slot] == "running" or status == "success":
                memo[slot] = status
    elapsed = [slot for slot in schedule if slot <= current]
    return {"date_et": day.isoformat(), "expected_slots_full_day": len(schedule),
            "expected_slots_so_far": len(elapsed),
            "successful_slots": sum(memo.get(s) == "success" for s in elapsed),
            "failed_slots": sum(memo.get(s) == "failure" for s in elapsed),
            "unfinished_slots": sum(memo.get(s) == "running" for s in elapsed),
            "unclaimed_slots": [s.astimezone(ET).strftime("%H:%M") for s in elapsed if s not in memo],
            "status": "not_scheduled" if not schedule else
                      ("final_slot_recorded" if memo.get(schedule[-1]) in {"success", "failure"}
                       else ("final_slot_unconfirmed" if current >= schedule[-1] + timedelta(minutes=8)
                             else "in_progress"))}


def read_json(path, fallback):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else fallback


def write_json(path, document):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temp.replace(path)


def main(base=Path("."), current=None):
    current = current or datetime.now(UTC)
    latest = read_json(base / "schedule_status.json", {}).get("last_scan", {})
    state = read_json(base / "seen_items.json", {})
    health = read_json(base / "health.json", {})
    log = base / "scan_history.jsonl"
    history = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines() if line] if log.exists() else []
    counts = coverage(health, latest)
    schedule = schedule_report(history, latest, current)
    report = {"schema_version": 1, "generated_at": current.isoformat(),
              "cadence": schedule, "source_coverage": counts,
              "last_scan_status": latest.get("status")}
    feed = {"schema_version": 1, "generated_at": current.isoformat(),
            "retention_days": RETENTION.days, "last_scan_status": latest.get("status"),
            "cadence": schedule, "source_coverage": {k: v for k, v in counts.items()
                                                     if k != "repeat_failure_counts"},
            "items": research_items(state, current),
            "scope": "Source-attributed Tripwire leads only; verify contents and novelty before publication."}
    write_json(base / "daily_operations.json", report)
    write_json(base / "research_feed.json", feed)


if __name__ == "__main__":
    main()
