"""Official feed replacements and partial dated archive recovery."""
import unittest
from unittest.mock import patch
import watcher
from freshness import timestamp,verdict

class SourceRepairBatch3(unittest.TestCase):
    def setUp(self):
        self.m={s[0]:s for s in watcher.expanded_sources(watcher.load_json(watcher.WATCHLIST_FILE,None))}
    def parse(self,k,raw):
        with patch.object(watcher,'fetch',return_value=raw):
            rows,err=watcher.collect_source(self.m[k])
        self.assertIsNone(err)
        return rows
    def test_rss_recovered_sources(self):
        for k,old in [
            ('discovery:bmwed-official-rss-v2','discovery:bmwed'),
            ('discovery:port-virginia-news-rss-v2','discovery:port-virginia'),
            ('primary:na-cta-official-rss-v2','primary:na-ff224a8d6557'),
            ('primary:na-trois-rivieres-fr-rss-v2','primary:na-489f08e2ece8')]:
            with self.subTest(k=k):
                self.assertNotIn(old,self.m)
                r=self.parse(k,'<rss><channel><item><title>Freight industry issues service advisory</title><link>https://example.com/release</link><pubDate>Tue, 29 Dec 2026 19:00:00 GMT</pubDate></item></channel></rss>')[0]
                self.assertTrue(timestamp(r['published']))
    def test_iana_list_does_not_use_date_as_timestamp(self):
        raw='<main><div class="pressrm-list"><a href="/article/service-news"><div class="pressrm-date"><span>09</span> <span>December</span> <span>2026</span></div><h3>Intermodal industry applauds cargo security act</h3></a></div><a href="/article/unrelated">Undated navigation excluded</a></main>'
        rows=self.parse('discovery:iana-press-room-v2',raw)
        self.assertEqual(len(rows),1)
        self.assertEqual(verdict(rows[0]),'unverified_publication_time')
    def test_msc_and_yang_advisories_remain_partial(self):
        for k,old,raw in [
          ('discovery:msc-newsroom-v2','discovery:msc','<main><a href="/en/newsroom/customer-advisories/2026/december/asia-usa"><p class="msc-slider__slide-date">23/12/2026</p><p class="msc-slider__slide-title">Schedule Update - Trade Asia to USA</p></a></main>'),
          ('discovery:yang-ming-customer-notices-v2','discovery:yang-ming','<main><div style="margin-top: 10px; border-bottom: 1px;"><div class="date">2026/12/11</div><div class="subject"><a href="PressContent.aspx?BulletinType=Notice&amp;uid=16120">Notice of YM America Houston Office Relocation</a></div></div></main>')]:
            with self.subTest(k=k):
                self.assertIn(old,self.m)
                r=self.parse(k,raw)[0]
                self.assertEqual(verdict(r),'unverified_publication_time')
    def test_gct_press_only_does_not_retire_broad_news(self):
        self.assertIn('discovery:gct',self.m)
        self.assertEqual(self.m['discovery:gct-press-rss-v2'][1],'https://globalterminals.com/category/press-releases/feed/')
