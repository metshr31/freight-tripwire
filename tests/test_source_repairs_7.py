import unittest
from unittest.mock import patch
from freshness import timestamp
import watcher

class SourceRepairBatch7(unittest.TestCase):
    def setUp(self):
        self.sources={s[0]:s for s in watcher.expanded_sources(watcher.load_json(watcher.WATCHLIST_FILE,None))}
    def test_verified_publisher_rss_discovery_only(self):
        for id,url in [('truck-news-official-rss-v2','https://www.trucknews.com/business-management/freight/1001/'),('ccj-business-rss-v2','https://www.ccjdigital.com/business/article/1/freight'),('overdrive-business-rss-v2','https://www.overdriveonline.com/business/article/2/freight')]:
            with self.subTest(source=id),patch.object(watcher,'fetch',return_value=f'<rss><channel><item><title>Freight business news announcement</title><link>{url}</link><pubDate>Thu, 31 Dec 2026 16:00:04 -0600</pubDate></item></channel></rss>'):
                rows,err=watcher.collect_source(self.sources['discovery:'+id])
                self.assertIsNone(err)
                self.assertEqual(len(rows),1)
                self.assertEqual(rows[0]['discovery_category'],'reported')
                self.assertIsNotNone(timestamp(rows[0]['published']))
        self.assertNotIn('discovery:truck-news',self.sources)
        for sid in ['discovery:ccj','discovery:overdrive','discovery:air-cargo-news','https://www.eia.gov/rss/todayinenergy.xml']:
            self.assertIn(sid,self.sources)
    def test_aircargo_anchor_owned_dates_only(self):
        raw='<div><a href="/cargo-airport/2026/12/first/"><article class="summary"><span class="post-title">Airport announces freight terminal expansion</span><time class="pubdate" datetime="2026-12-30T09:00:44+00:00">30 December 2026</time></article></a><a href="/cargo-airport/2026/12/undated/"><article class="summary"><span class="post-title">Undated freight terminal expansion</span></article></a></div>'
        with patch.object(watcher,'fetch',return_value=raw):
            rows,err=watcher.collect_source(self.sources['discovery:air-cargo-news-dated-v2'])
        self.assertIsNone(err)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['published'],'2026-12-30T09:00:44+00:00')
        self.assertEqual(rows[0]['discovery_category'],'reported')
    def test_eia_calendar_date_not_clock(self):
        raw='<div class="tie-article"><span class="date">Dec 30, 2026</span><h1><a href="detail.php?id=68684">Global seaborne diesel exports recovered in October</a></h1><a href="detail.php?id=68684">Read more</a></div><div class="tie-article"><h1><a href="detail.php?id=123">Undated fuel volume release</a></h1></div>'
        with patch.object(watcher,'fetch',return_value=raw):
            rows,err=watcher.collect_source(self.sources['discovery:eia-today-dated-v2'])
        self.assertIsNone(err)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['published'],'Dec 30, 2026')
        self.assertIsNone(timestamp(rows[0]['published']))
