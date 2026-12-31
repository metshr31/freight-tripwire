import unittest
from unittest.mock import patch
from freshness import timestamp
import watcher

class SourceRepairBatch5(unittest.TestCase):
    def setUp(self):
        self.cfg=watcher.load_json(watcher.WATCHLIST_FILE,None)
        self.sources={s[0]:s for s in watcher.expanded_sources(self.cfg)}
    def test_pgt_dated_news_does_not_inherit_neighbor_date(self):
        raw='<main><div class="qodef-e-content"><a class="entry-date">June 10, 2026</a><h2 class="entry-title"><a class="qodef-e-title-link" href="/pgt-trucking-opens-new-terminal/">PGT Trucking opens new terminal</a></h2></div><div class="qodef-e-content"><h2 class="entry-title"><a class="qodef-e-title-link" href="/undated-news/">Undated article should not parse</a></h2></div></main>'
        with patch.object(watcher,'fetch',return_value=raw):
            entries,err=watcher.collect_source(self.sources['primary:pgt-dated-news-v2'])
        self.assertIsNone(err)
        self.assertEqual(len(entries),1)
        self.assertEqual(entries[0]['published'],'June 10, 2026')
        self.assertIsNone(timestamp(entries[0]['published']))
    def test_official_pma_and_weekly_market_feeds(self):
        for id,link in [('discovery:pma-official-press-rss-v2','https://www.pmanet.org/press_releases/statement/'),('discovery:worldacd-weekly-rss-v2','https://worldacd.com/weekly/report/'),('primary:neovia-official-rss-v2','https://neovialogistics.com/release/'),('primary:nolan-official-resources-rss-v2','https://ntgfreight.com/resources/release/')]:
            raw=f'<rss><channel><item><title>Official freight service news</title><link>{link}</link><pubDate>Fri, 11 Dec 2026 05:19:48 +0000</pubDate></item></channel></rss>'
            with patch.object(watcher,'fetch',return_value=raw):
                rows,err=watcher.collect_source(self.sources[id])
            self.assertIsNone(err)
            self.assertEqual(len(rows),1)
            self.assertTrue(timestamp(rows[0]['published']))
        self.assertNotIn('primary:nolan-transportation-999f2552',self.sources)
        self.assertIn('primary:nolan-parent-news',self.sources)
