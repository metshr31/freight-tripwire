"""Regression tests for dated releases on the three repaired official archives."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import quarantine
import watcher
from freshness import verdict as freshness_verdict


ROOT = Path(__file__).resolve().parents[1]
CONFIG = json.loads((ROOT / "watchlist.json").read_text())
LEGACY = json.loads((ROOT / "source_quarantine.json").read_text())["sources"]
HOUSTON = """
<main>
<table class="accordion-item">
<tr class="accordion-header"><td>2026</td></tr>
<tr class="accordion-content"><td class="text-right">December 21, 2026</td>
<td><a href="/wp-content/uploads/2026/12/December-HSC-trade-report.pdf#new_tab">
Houston Ship Channel Region Monthly Trade &amp; Market Report</a></td></tr>
<tr class="accordion-content"><td class="text-right">December 45, 2026</td>
<td><a href="/wp-content/uploads/date-broken.pdf">Broken date should not verify a feed</a></td></tr>
</table></main>
"""
LONG_BEACH = """
<main><nav><a href="/port-info/news-and-press/stale-12-16-2025/">Old Feature</a></nav>
<div class="quilt__panel"><a href="/port-info/news-and-press/sample-harbor-investment-12-20-2026/">
<p class="quilt__title">Harbor investment program approved this week</p>
<p class="quilt__txt">Local improvements funded.</p><p class="view-more">View More</p></a></div>
<div class="quilt__panel"><a href="/port-info/news-and-press/generic-stale-feature/">
<p class="quilt__title">Undated Feature Cannot Verify Feed</p></a></div>
</main>
"""
MSC = """
<main>
<a href="/en/newsroom/customer-advisories">View More</a>
<a href="/en/newsroom/customer-advisories/2026/december/schedule-update-trade-asia-to-usa">
<p class="msc-slider__slide-date">09/12/2026</p>
<p class="msc-slider__slide-title">Schedule Update - Trade Asia to USA</p>
<p class="msc-slider__slide-category">Schedule Update, Asia, United States</p>
</a></main>
"""


def source(source_id):
    return next(row for row in watcher.expanded_sources(CONFIG) if row[0] == "discovery:" + source_id)


class PatchedPortSources(unittest.TestCase):
    def test_dated_archive_cards_go_through_watcher_without_replay(self):
        for source_id, raw, wanted_date, link_suffix in (
            ("port-houston-press-releases", HOUSTON, "2026-12-21", "/December-HSC-trade-report.pdf"),
            ("port-lb-press-archive", LONG_BEACH, "2026-12-20", "/sample-harbor-investment-12-20-2026"),
            ("msc-news-advisories", MSC, "2026-12-09", "/schedule-update-trade-asia-to-usa"),
        ):
            with self.subTest(source_id=source_id), patch.object(watcher, "fetch", return_value=raw):
                entries, error = watcher.collect_source(source(source_id))
                self.assertIsNone(error)
                self.assertEqual(len(entries), 1)
                e = entries[0]
                self.assertEqual(e["published"], wanted_date)
                self.assertTrue(e["link"].endswith(link_suffix), e)
                self.assertEqual(freshness_verdict(e, 120), "unverified_publication_time")

    def test_empty_or_blocked_archive_is_a_collection_error(self):
        for source_id in ("port-houston-press-releases", "port-lb-press-archive", "msc-news-advisories"):
            for raw in ("<main>No cards loaded</main>", "<title>Access Denied</title>"):
                with self.subTest(source_id=source_id, raw=raw), patch.object(watcher, "fetch", return_value=raw):
                    entries, error = watcher.collect_source(source(source_id))
                    self.assertIsNone(entries)
                    self.assertIsInstance(error, ValueError)

    def test_superseded_manual_hold_does_not_block_repair(self):
        active_ids = {row[0] for row in watcher.expanded_sources(CONFIG)}
        for old, new in (
            ("port-houston", "port-houston-press-releases"),
            ("port-lb", "port-lb-press-archive"),
            ("msc", "msc-news-advisories"),
        ):
            old_id, url, _ = ("discovery:" + old, LEGACY["discovery:" + old]["url"], None)
            state = {old_id: {"seeded": True, "retry_policy": "manual", "quarantined": True,
                              "quarantine_initialized_url": url, "next_check_epoch": 999999}}
            sid, new_url, spec = source(new)
            self.assertNotIn(old_id, active_ids)
            self.assertIn(sid, active_ids)
            h = state.setdefault(sid, {"seeded": False, "failures": 0})
            quarantine.initialize(h, LEGACY.get(sid), new_url, 1000)
            self.assertFalse(h["seeded"])
            self.assertTrue(quarantine.due(h, 1000))
            self.assertFalse(quarantine.due(state[old_id], 1000))


if __name__ == "__main__":
    unittest.main()
