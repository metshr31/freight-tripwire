"""Verified manual-source recovery, preserving strict historical freshness."""
import unittest
from unittest.mock import patch
import watcher
from freshness import verdict,timestamp

class SourceRepairBatch2(unittest.TestCase):
    def setUp(self):
        self.m={s[0]:s for s in watcher.expanded_sources(watcher.load_json(watcher.WATCHLIST_FILE,None))}
    def parse(self,k,raw):
        with patch.object(watcher,'fetch',return_value=raw):
            rows,err=watcher.collect_source(self.m[k])
        self.assertIsNone(err)
        return rows
    def test_fed_generic_rss_retains_original_url_and_time(self):
        old='https://www.federalreserve.gov/feeds/press_all.xml'
        self.assertNotIn(old,self.m)
        self.assertEqual(self.m['rss:fed-press-v2'][1:],(old,False))
        r=self.parse('rss:fed-press-v2','<rss><channel><item><title>Federal Reserve Board releases policy statement</title><link>https://www.federalreserve.gov/statement.htm</link><pubDate>Tue, 29 Dec 2026 19:00:00 GMT</pubDate></item></channel></rss>')[0]
        self.assertTrue(timestamp(r['published']))
        self.assertEqual(r['source'],old)
        self.assertNotIn('discovery_category',r)
    def test_lazaro_applies_public_api_same_host_and_does_not_infer_time(self):
        k='primary:na-lazaro-public-api-v2'
        self.assertEqual(self.m[k][2]['request_url'],'https://puertolazarocardenas.com.mx/api/noteListPublic?type=1&published=true&page=1')
        r=self.parse(k,'{"data":[{"id":304,"title":"Puerto Lázaro Cárdenas nuevo remolcador","published":"04-12-2026","content_text":"Aviso oficial"}]}')[0]
        self.assertEqual(r['link'],'https://puertolazarocardenas.com.mx/noticia/304')
        self.assertEqual(verdict(r),'unverified_publication_time')
    def test_crete_tmc_atsg_source_cards(self):
        examples=[
            ('primary:crete-carrier-news-v2','<main><article><h4 class="entry-title"><a href="/blog/company-news/example/">Freight company announces driver pay increase</a></h4><span class="published">Dec 15, 2026</span></article></main>'),
            ('primary:tmc-news-v2','<main><ul class="blog_feed"><li><p class="blog_title"><a href="/news/company-news/example/">TMC expands carrier network</a></p><p class="blog_date">December 8, 2026</p></li></ul></main>'),
            ('discovery:atsg-newsroom-v2','<main><table><tr><td><time>Dec 21 2026</time></td><td class="title"><div class="title"><a href="/news-and-media/newsroom/year/2026/example">ATSG expands European leasing operations</a></div></td></tr></table></main>')
        ]
        for k,raw in examples:
            with self.subTest(k=k):
                r=self.parse(k,raw)[0];self.assertTrue(r['published']);self.assertEqual(verdict(r),'unverified_publication_time')
    def test_mdot_only_port_releases_not_general_highway_news(self):
        raw='<main><table><tr><td><a title="Port of Baltimore expands rail operations" href="/tso/pages/newsroomdetails.aspx?newsId=1">12/18/2026</a></td><td>Port of Baltimore expands rail operations</td></tr><tr><td><a title="Bike path opens" href="/tso/pages/newsroomdetails.aspx?newsId=2">12/19/2026</a></td><td>Bike path opens</td></tr></table></main>'
        r=self.parse('discovery:port-baltimore-mdot-press',raw)
        self.assertEqual(len(r),1);self.assertEqual(r[0]['title'],'Port of Baltimore expands rail operations')
        self.assertIn('discovery:port-baltimore',self.m) # original coverage remains an unresolved source
    def test_peninsula_specific_article_not_navigation(self):
        raw='<main><article><h2 class="entry-title"><a href="/new-compliance-surcharge/">Peninsula announces compliance surcharge</a></h2></article><a href="/service-centers/">Service center locations</a></main>'
        r=self.parse('primary:peninsula-news-v2',raw);self.assertEqual(len(r),1)
        self.assertEqual(r[0]['published'],'')
