"""One-off read-only live destination probe for draft PR #3; remove after review."""
from concurrent.futures import ThreadPoolExecutor
import os
import time
import unittest
from urllib.error import HTTPError
from urllib.parse import urlsplit

import watcher
from publisher_policy import final_destination

CASES = (
    ("Norfolk Southern Dec. 9 tariff", "https://www.norfolksouthern.com/en/customer-alerts/tariff-alerts/nsq40858-tariff-increase-announcement-01-01-2027", True),
    ("STB Dec. 9 official filing PDF", "https://dcms-external.s3.amazonaws.com/DCMS_External_PROD/1796838912076/313277.pdf", True),
    ("FD 36873 filing mirror", "https://docketyard.org/filing/313277", True),
    ("BLET Dec. 9 release", "https://blet.org/news/blet-says-up-ns-merger-is-not-in-the-public-interest-urges-stb-to-reject-it-in-formal-comments/", True),
    ("CN Dec. 3 gate advisory (known intermittent)", "https://www.cn.ca/en/newsroom/news/2026/12/intermodal-gate-hours-holiday-2026", False),
)


def probe(case):
    name, link, required = case
    start = time.monotonic()
    try:
        dest = final_destination(link, watcher.BROWSER_USER_AGENT)
        result = "pass " + (urlsplit(dest).hostname or "unknown host")
        ok = True
    except Exception as exc:
        result = "unresolved " + type(exc).__name__
        if isinstance(exc, HTTPError):
            result += " HTTP " + str(exc.code)
        ok = False
    return name, required, ok, result, time.monotonic() - start


@unittest.skipUnless(os.getenv("GITHUB_ACTIONS") == "true" and
                     os.getenv("GITHUB_EVENT_NAME") == "pull_request",
                     "live PR-only probe")
class LiveDestinationProbe(unittest.TestCase):
    def test_live_allowed_destinations(self):
        with ThreadPoolExecutor(max_workers=len(CASES)) as pool:
            results = list(pool.map(probe, CASES))
        for name, required, ok, result, elapsed in results:
            print(f"LIVE_DESTINATION | {name} | {'required' if required else 'diagnostic'} | {result} | {elapsed:.2f}s", flush=True)
        # Synthetic test confirms exclusions without making HTTP requests to them.
        for blocked in ("https://www.freightwaves.com/test", "https://www.gosonar.com/test"):
            self.assertFalse(watcher.prepare_record({"status": "pending", "entry": {"link": blocked}}))
        self.assertTrue(all(ok for _, required, ok, _, _ in results if required),
                        "At least one required allowed article did not resolve")
