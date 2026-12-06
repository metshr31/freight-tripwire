"""Source quarantine policy. Recovery is deliberately conservative."""
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit
import re

DAY = 86400
GENERIC = re.compile(r"^(about |browse |read news|official testimony|reports and publications|labour relations|quick tour|customer updates|notices and news|guaranteed uplift|weekly rail traffic data)", re.I)

def retry_delay(error, now):
    code = getattr(error, "code", None)
    message = str(error)
    if code in (404, 410) or re.search(r"certificate verify failed|hostname mismatch|no address associated", message, re.I):
        return None
    delay = DAY if code in (403, 429) else 3600
    headers = getattr(error, "headers", None)
    value = headers.get("Retry-After") if headers else None
    if value:
        try:
            requested = int(value)
        except (ValueError, TypeError):
            try:
                stamp = parsedate_to_datetime(value)
                requested = stamp.timestamp() - now if stamp.tzinfo else 0
            except (ValueError, TypeError, OverflowError):
                requested = 0
        delay = max(delay, requested)
    return delay

def initialize(health, candidate, url, now):
    if not candidate or candidate.get("url") != url or candidate.get("status") == "candidate_pass":
        return
    if health.get("quarantine_initialized_url") == url:
        return
    health.update(quarantine_initialized_url=url, quarantined=True,
                  quarantine_reason=candidate.get("reason") or "Awaiting article quality review",
                  recovery_successes=0, retry_policy=candidate.get("retry", "daily"))
    health["next_check_epoch"] = now + DAY

def due(health, now):
    return health.get("retry_policy") != "manual" and health.get("next_check_epoch", 0) <= now

def usable_entries(entries, timestamp):
    for entry in entries or []:
        title = entry.get("title", "").strip()
        link = urlsplit(entry.get("link", ""))
        if len(title) >= 15 and not GENERIC.search(title) and link.scheme in ("http", "https") and link.netloc:
            try:
                if timestamp(entry.get("published", "")) is not None:
                    return True
            except (ValueError, TypeError, OverflowError, AttributeError):
                pass
    return False

def recovered(health, entries, timestamp, now):
    if not health.get("quarantined"):
        return True
    health["recovery_successes"] = health.get("recovery_successes", 0) + 1 if usable_entries(entries, timestamp) else 0
    if health["recovery_successes"] < 2:
        health.update(next_check_epoch=now + DAY, retry_policy="daily",
                      quarantine_reason="Awaiting two consecutive dated article probes")
        return False
    health.update(quarantined=False, retry_policy="normal", quarantine_reason="", recovery_successes=0)
    return True

def failure(health, error, now):
    health["recovery_successes"] = 0
    delay = retry_delay(error, now)
    if delay is None or health.get("failures", 0) >= 3 or health.get("quarantined"):
        health.update(quarantined=True, quarantine_reason=str(error)[:260],
                      retry_policy="manual" if delay is None else "daily",
                      next_check_epoch=now + max(DAY, delay or DAY))
    else:
        health.update(retry_policy="normal", next_check_epoch=now + delay)
