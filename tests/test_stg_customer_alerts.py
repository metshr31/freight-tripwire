import json
from datetime import datetime, timezone
import unittest
from unittest.mock import patch

import freshness
import watcher

ARCHIVE = "https://www.stgusa.com/alerts/"
NOTICE = ARCHIVE + "notice-power-outage-at-yusen-and-trapac-terminals/"
TITLE = "NOTICE: Power Outage at Yusen and Trapac Terminals"
PUBLISHED = "2026-12-10T20:56:07+00:00"
AFTER = datetime(2026, 12, 10, 21, 10, tzinfo=timezone.utc)


def page(url, value=PUBLISHED, *, schema_type="WebPage", canonical=None, webpage_url=None):
    metadata = {"@graph": [
        {"@type": "Organization", "url": ARCHIVE, "datePublished": PUBLISHED},
        {"@type": schema_type, "url": webpage_url or url, "@id": webpage_url or url,
         "datePublished": value, "dateModified": AFTER.isoformat()},
    ]}
    return ('<link rel="canonical" href="' + (canonical or url) + '">'
            '<script type="application/ld+json">' + json.dumps(metadata) + '</script>')


def archive(*items):
    return "<main>" + "".join(
        '<article><h2><a href="' + url + '">' + title + '</a></h2>'
        '<p>Customer notice archive entry</p></article>' for url, title in items
    ) + "</main>"


class STGCustomerAlerts(unittest.TestCase):
    def setUp(self):
        self.cfg = dict(watcher.load_json(watcher.WATCHLIST_FILE, None),
                        port_operations_enabled=False, ep724_enabled=False)
        reg = watcher.load_json(watcher.BASE / self.cfg["primary_sources_file"], None)
        self.spec = next(s for s in reg["sources"] if s["id"] == "stg-logistics-customer-alerts")
        self.source = ("primary:" + self.spec["id"], ARCHIVE, self.spec)

    def test_webpage_timestamp_is_strictly_notice_scoped(self):
        self.assertEqual(freshness.stg_notice_time(page(NOTICE), NOTICE.rstrip("/")), PUBLISHED)
        self.assertIsNone(freshness.publication_from_page(page(NOTICE), NOTICE))
        self.assertIsNone(freshness.stg_notice_time(page(NOTICE, "2026-12-10"), NOTICE))
        self.assertIsNone(freshness.stg_notice_time(page(NOTICE, "2026-12-10T20:56:07"), NOTICE))
        self.assertIsNone(freshness.stg_notice_time(page(NOTICE, canonical=ARCHIVE), NOTICE))
        self.assertIsNone(freshness.stg_notice_time(page(NOTICE, webpage_url=ARCHIVE), NOTICE))
        related = ARCHIVE + "not-this-notice/"
        self.assertIsNone(freshness.stg_notice_time(page(NOTICE, webpage_url=related), NOTICE))
        self.assertIsNone(freshness.stg_notice_time(page(NOTICE, schema_type="NewsArticle"), NOTICE))

    def test_archive_only_accepts_same_host_one_segment_alerts(self):
        html = archive((NOTICE, TITLE),
                       ("https://stgusa.com/alerts/copy/", TITLE),
                       ("https://example.org/alerts/foreign/", TITLE),
                       (ARCHIVE + "archive/2026/outage/", TITLE),
                       ("https://www.stgusa.com/news-notices/marketing/", TITLE))
        with patch.object(watcher, "fetch", return_value=html):
            entries, error = watcher.collect_source(self.source)
        self.assertIsNone(error)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["link"], NOTICE.rstrip("/"))
        self.assertEqual(entries[0]["published"], "")
        self.assertEqual(watcher.label_item(entries[0], self.cfg)[0], "P2")

    def test_outage_replay_preserves_quiet_baseline_and_no_stale_or_marketing_alerts(self):
        old_url = ARCHIVE + "historic-port-gate-closure/"
        baseline_url = ARCHIVE + "old-terminal-service-disruption/"
        marketing_url = ARCHIVE + "company-wins-innovation-award/"
        state = {"version": 2, "seen": {}, "sources": {}}
        original_load = watcher.load_json
        html = archive((baseline_url, "Old terminal service disruption"))
        bodies = {
            NOTICE.rstrip("/"): page(NOTICE),
            old_url.rstrip("/"): page(old_url, "2026-12-08T16:00:00+00:00"),
        }

        def fake_fetch(url, **kwargs):
            if url == ARCHIVE:
                return html
            return bodies[url]

        def fake_load(path, fallback):
            return state if path == watcher.STATE_FILE else original_load(path, fallback)

        with patch.multiple(watcher, fetch=fake_fetch, load_json=fake_load), patch.object(
            watcher, "expanded_sources", return_value=[self.source]
        ), patch.object(watcher, "freshness_verdict", side_effect=lambda item, minutes:
            freshness.verdict(item, minutes, at=AFTER)
        ), patch.object(watcher, "now", return_value=AFTER.isoformat()), patch.object(
            watcher, "final_destination", side_effect=lambda url, _ua: url
        ), patch.object(watcher, "publish") as send, patch.object(watcher, "log_delivery") as log, patch.object(
            watcher, "atomic_save"
        ):
            self.assertEqual(watcher.run(self.cfg), 0)
            send.assert_not_called()
            html = archive((old_url, "Historical terminal gate closure"),
                           (marketing_url, "STG Logistics wins innovation award"), (NOTICE, TITLE))
            self.assertEqual(watcher.run(self.cfg), 0)
            send.assert_called_once()
            log.assert_called_once()
            self.assertIn(TITLE, send.call_args.args[1])
            self.assertIn("terminal impact not independently confirmed", send.call_args.args[1])
            self.assertEqual(log.call_args.args[0]["published"], PUBLISHED)
            self.assertEqual(log.call_args.args[0]["publication_time_basis"], "canonical STG WebPage.datePublished")
            self.assertEqual(watcher.run(self.cfg), 0)
            send.assert_called_once()
            self.assertEqual(sum(row["status"] == "sent" for row in state["seen"].values()), 1)
            self.assertEqual(sum(row.get("freshness_hold") == "stale" for row in state["seen"].values()), 1)


if __name__ == "__main__":
    unittest.main()
