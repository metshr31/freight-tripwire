"""FMC upstream regression tests; all source content in these tests is offline."""
import datetime
import json
import unittest
from unittest.mock import patch
from pathlib import Path
import watcher

CFG = json.loads(Path(watcher.WATCHLIST_FILE).read_text())

class FMCInspectionTests(unittest.TestCase):
    def test_pierpass_filing_before_publication(self):
        row = {"agencies":[{"slug":"federal-maritime-commission"}],
               "document_number":"2026-26369",
               "title":"West Coast Marine Terminal Operators Agreement",
               "filed_at":"2026-12-28T08:45:00-05:00",
               "publication_date":"2026-12-29",
               "pdf_url":"https://public-inspection.federalregister.gov/2026-26369.pdf",
               "raw_text_url":"https://www.federalregister.gov/public-inspection/raw_text/202/626/369.txt"}
        with patch.object(watcher, "fetch", return_value="Investigation into terminal gate access and traffic mitigation policies at the Ports of Los Angeles and Long Beach."):
            items = watcher.fmc_inspection_items(json.dumps({"count":1,"results":[row]}))
        item = items[0]
        self.assertEqual(watcher.label_item(item,CFG)[0],"P2")
        self.assertEqual(watcher.item_key(item),"fmc:2026-26369")
        origin = datetime.datetime.fromisoformat("2026-12-28T09:00:00-05:00")
        self.assertEqual(watcher.freshness_verdict(item,120,origin),"fresh")
        self.assertEqual(watcher.freshness_verdict(item,120,origin+datetime.timedelta(days=1)),"stale")
        rss = """<rss version="2.0"><channel><item><title>West Coast Marine Terminal Operators Agreement</title><link>https://www.federalregister.gov/documents/2026/12/29/2026-26369/west-coast-marine-terminal-operators-agreement</link><pubDate>Tue, 29 Dec 2026 05:00:00 GMT</pubDate></item></channel></rss>"""
        later = watcher.fmc_rss_items(rss)[0]
        self.assertEqual(watcher.item_key(item),watcher.item_key(later))
        self.assertEqual(watcher.freshness_verdict(later),"unverified_publication_time")

    def test_valid_empty_and_incomplete_feed(self):
        self.assertEqual(watcher.fmc_inspection_items('{"count":0}'),[])
        self.assertEqual(watcher.fmc_inspection_items('{"count":1,"results":[{"agencies":[{"slug":"other"}]}]}'),[])
        with self.assertRaises(ValueError):
            watcher.fmc_inspection_items('{"count":2,"results":[]}')

    def test_ignore_routine_fmc_administration(self):
        self.assertIsNone(watcher.label_item({"title":"Performance Review Board","source":watcher.FMC_PI_URL,"fmc_regulatory":True},CFG))

    def test_active_fmc_sources(self):
        ids = {entry[0] for entry in watcher.expanded_sources(CFG)}
        self.assertTrue({"official:fmc-public-inspection", "discovery:fmc-newsroom",watcher.FMC_RSS_URL} <= ids)
        self.assertNotIn("discovery:fmc",ids)
