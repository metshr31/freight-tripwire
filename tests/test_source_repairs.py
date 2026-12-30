"""Regression checks for repaired CSX and publisher archive configurations."""
import unittest
from unittest.mock import patch
import watcher
from freshness import timestamp, verdict

class SourceRepairTests(unittest.TestCase):
    def setUp(self):
        self.sources={s[0]:s for s in watcher.expanded_sources(watcher.load_json(watcher.WATCHLIST_FILE,None))}
    def parse(self, id, html):
        with patch.object(watcher,'fetch',return_value=html):
            items,error=watcher.collect_source(self.sources[id])
        self.assertIsNone(error)
        return items
    def test_csx_cards_preserve_dates_and_service_revisions(self):
        html='<main><div class="PagePromo-content"><div class="PagePromo-title"><a href="/media/customers/notice">CSX Freight Service Advisory</a></div><div class="PagePromo-description">Delivery suspended at terminal</div><div class="PagePromo-date">December 29, 2026</div></div><div class="PagePromo-content"><div class="PagePromo-title"><a href="/media/customers/undated">Unverified navigation article link</a></div></div></main>'
        a=self.parse('primary:csx-customer-updates-v3',html)
        b=self.parse('primary:csx-customer-updates-v3',html.replace('Delivery suspended','Delivery restored'))
        self.assertEqual(len(a),1)
        self.assertNotEqual(a[0]['revision'],b[0]['revision'])
        self.assertIn('Delivery suspended',a[0]['summary'])
        self.assertEqual(a[0]['published'],'December 29, 2026')
        self.assertIsNone(timestamp(a[0]['published']))
        self.assertEqual(verdict(a[0]),'unverified_publication_time')
    def test_csx_cross_post_identity(self):
        headline='CSX Announces Fourth Quarter Earnings Date'
        news=f'<main><div class="PagePromo-content"><div class="PagePromo-title"><a href="/media/press-releases/earnings">{headline}</a></div><div class="PagePromo-date">December 29, 2026</div></div></main>'
        ir=f'<main><div data-label="Title"><div class="nir-widget--news--headline"><a href="/news-releases/news-release-details/earnings">{headline}</a></div><div class="nir-widget--news--date-time">December 29, 2026</div></div></main>'
        a=self.parse('primary:csx-press-releases-v3',news)[0]
        b=self.parse('primary:csx-investor-news-v3',ir)[0]
        self.assertEqual(watcher.issuer_title_key(a),watcher.issuer_title_key(b))
        self.assertTrue(watcher.issuer_title_key(a))
    def test_nmfta_real_timestamp_and_nlrb_rss(self):
        html='<main><div class="wp-block-group"><h2 class="wp-block-post-title"><a href="/news/new-standard/">NMFTA announces new freight standard</a></h2><time datetime="2026-12-29T10:00:00-05:00">December 29</time></div></main>'
        items=self.parse('discovery:nmfta-press-v2',html)
        self.assertIsNotNone(timestamp(items[0]['published']))
        self.assertEqual(items[0]['discovery_category'],'official')
        self.assertEqual(self.sources['discovery:nlrb-press-rss-v2'][2]['kind'],'rss')
    def test_port_date_only_is_not_precise_timestamp(self):
        la='<main><table><tr><td><a href="/references/2026-News-Releases/news_example">Port of Los Angeles reports cargo volumes</a></td><td>12/29/2026</td></tr></table></main>'
        houston='<main><table><tr><td>December 29, 2026</td><td><a href="/wp-content/uploads/2026/12/release.pdf">Port Houston reports cargo volumes</a></td></tr></table></main>'
        for id,html in [('discovery:port-la-archive-v2',la),('discovery:port-houston-releases-v2',houston)]:
            item=self.parse(id,html)[0]
            self.assertTrue(item['published'])
            self.assertEqual(verdict(item),'unverified_publication_time')
    def test_retire_dead_ids_without_removing_other_sources(self):
        for id in ['primary:csx-e3a2c40c','primary:csx-01c0a656','primary:csx-beee7146','primary:csx-2b244dcc','primary:csx-investor-news-v2','discovery:port-la','discovery:port-houston','discovery:nlrb','discovery:nmfta']:
            self.assertNotIn(id,self.sources)
        self.assertIn('primary:csx-3964eb71',self.sources)
