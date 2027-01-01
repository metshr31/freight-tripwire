import unittest
from unittest.mock import patch
from freshness import timestamp
import watcher

class SourceRepairBatch6(unittest.TestCase):
    def setUp(self):
        self.sources={s[0]:s for s in watcher.expanded_sources(watcher.load_json(watcher.WATCHLIST_FILE,None))}
    def test_exact_rss_sources_and_retained_scopes(self):
        for id,url in [('discovery:cbp-abi-govdelivery-rss-v2','https://content.govdelivery.com/accounts/USDHSCBP/bulletins/4383323'),('discovery:emirates-cargo-media-rss-v2','https://www.skycargo.com/media-centre/example/')] :
            raw=f'<rss><channel><item><title>Official freight release notice</title><link>{url}</link><pubDate>Thu, 31 Dec 2026 16:00:04 -0600</pubDate></item></channel></rss>'
            with patch.object(watcher,'fetch',return_value=raw):
                rows,err=watcher.collect_source(self.sources[id])
            self.assertIsNone(err)
            self.assertEqual(len(rows),1)
            self.assertIsNotNone(timestamp(rows[0]['published']))
        self.assertIn('discovery:cbp',self.sources)
        self.assertIn('discovery:maersk-advisories',self.sources)
    def test_dated_cards_no_nav_or_neighbor_date(self):
        cases=[
            ('discovery:maersk-dated-news-v2','<div class="p-section__news__teaser__content"><a class="p-section__news__teaser__title" href="/news/articles/2026/12/31/alert">Important freight network advisory</a><div class="p-section__news__teaser__timestamp">31 Dec 2026</div></div><div class="p-section__news__teaser__content"><a class="p-section__news__teaser__title" href="/news/articles/2026/12/31/undated">Undated freight announcement</a></div>','31 Dec 2026'),
            ('discovery:port-jax-dated-releases-v2','<div class="elementor-post__text"><h2 class="elementor-post__title"><a href="/port-crane-announcement/">Important port crane announcement</a></h2><span class="elementor-post-date">December 17, 2026</span></div><div class="elementor-post__text"><h2 class="elementor-post__title"><a href="/undated-news/">Undated release announcement</a></h2></div>','December 17, 2026'),
            ('primary:melton-press-v2','<article><h3 class="entry-title"><a href="/press/news-item/">Melton announces new freight service</a></h3><span class="published">Nov 22, 2026</span></article><article><h3 class="entry-title"><a href="/press/no-date/">Undated freight industry release</a></h3></article>','Nov 22, 2026'),
            ('primary:melton-blog-v2','<article><h3 class="entry-title"><a href="/blog/news-item/">Melton explains freight seasonality</a></h3><span class="published">Dec 23, 2026</span></article><article><h3 class="entry-title"><a href="/blog/no-date/">Undated freight industry release</a></h3></article>','Dec 23, 2026')]
        for id,raw,date in cases:
            with self.subTest(source=id),patch.object(watcher,'fetch',return_value=raw):
                rows,err=watcher.collect_source(self.sources[id])
                self.assertIsNone(err)
                self.assertEqual(len(rows),1)
                self.assertEqual(rows[0]['published'],date)
                self.assertIsNone(timestamp(date))
        for id in ['discovery:port-jax','primary:melton-truck-lines-1486f0dd','primary:melton-truck-lines-1c20b5a2']:
            self.assertNotIn(id,self.sources)
