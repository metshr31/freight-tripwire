"""Evidence labels and discovery source isolation."""
import unittest
from unittest.mock import patch
import watcher

class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.cfg = watcher.load_json(watcher.WATCHLIST_FILE, None)
        self.spec = {"id":"test","company":"Example Forum","kind":"rss","role":"news",
                     "url":"https://example.com/feed","discovery_category":"community"}
    def test_community_is_not_primary(self):
        rss = "<rss><channel><item><title>CSX rail service disruption</title><link>https://example.com/post</link><description>Rail service suspended</description><pubDate>Mon, 07 Dec 2026 15:00:00 GMT</pubDate></item></channel></rss>"
        with patch.object(watcher, "fetch", return_value=rss):
            entries, error = watcher.collect_source(("discovery:test", self.spec["url"], self.spec))
        self.assertIsNone(error)
        self.assertNotIn("primary_company", entries[0])
        self.assertEqual(watcher.label_item(entries[0], self.cfg)[0], "TIP")
        self.assertIn("UNCONFIRMED", watcher.label_item(entries[0], self.cfg)[2])
        entries[0]["summary"] = ""
        self.assertIsNone(watcher.label_item(entries[0], self.cfg))
    def test_reported_news_not_primary(self):
        entry = {"title":"CSX rail service suspended","summary":"","link":"https://www.railwayage.com/news/example",
                 "discovery_category":"reported","discovery_name":"Railway Age"}
        self.assertIn("REPORTED NEWS", watcher.label_item(entry, self.cfg)[2])
    def test_excluded_reported_news_cannot_bypass_policy(self):
        entry = {"title":"CSX rail service suspended","summary":"",
                 "link":"https://www.freightwaves.com/news/example",
                 "discovery_category":"reported","discovery_name":"FreightWaves"}
        self.assertIsNone(watcher.label_item(entry, self.cfg))

    def test_irrelevant_news_filtered(self):
        entry = {"title":"Local restaurant opens","summary":"","discovery_category":"reported","discovery_name":"Example"}
        self.assertIsNone(watcher.label_item(entry, self.cfg))
    def test_aar_official_rss_archives_have_dated_entries(self):
        sources = [s for s in watcher.expanded_sources(self.cfg) if s[0].startswith("discovery:aar")]
        self.assertEqual({s[0] for s in sources},
                         {"discovery:aar-press-releases", "discovery:aar-weekly-traffic"})
        rss = '<rss><channel><item><title>AAR Reports Weekly Rail Traffic</title><link>https://www.aar.org/news/example/</link><pubDate>Wed, 23 Dec 2026 17:06:04 +0000</pubDate></item></channel></rss>'
        for source in sources:
            self.assertEqual(source[2]["kind"], "rss")
            with patch.object(watcher, "fetch", return_value=rss) as get:
                entries, error = watcher.collect_source(source)
            self.assertIsNone(error)
            self.assertEqual(entries[0]["published"], "Wed, 23 Dec 2026 17:06:04 +0000")
            self.assertEqual(entries[0]["discovery_category"], "official")
            self.assertEqual(get.call_args.kwargs["request_headers"]["User-Agent"], watcher.USER_AGENT)

    def test_unique_discovery_sources(self):
        sources = watcher.expanded_sources(self.cfg)
        self.assertEqual(len(sources), len({s[0] for s in sources}))
        self.assertTrue(any(s[0].startswith("discovery:") for s in sources))

if __name__ == "__main__":
    unittest.main()
