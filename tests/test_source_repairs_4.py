import unittest
from unittest.mock import patch
import watcher
import doj_freight as doj
from freshness import timestamp

class SourceRepairBatch4(unittest.TestCase):
    def test_transport_canada_official_atom_only(self):
        raw='<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>New freight hub investment</title><author><name>Transport Canada</name></author><updated>2026-12-24T10:01:25-05:00</updated><link href="https://www.canada.ca/en/transport-canada/news/2026/12/news.html"/></entry></feed>'
        self.assertTrue(timestamp(watcher.rss_items(raw,watcher.TRANSPORT_CANADA_ATOM)[0]['published']))
        self.assertFalse(watcher.rss_items(raw,'https://example.com/feed')[0]['published'])
        self.assertFalse(watcher.rss_items(raw.replace('Transport Canada','Other'),watcher.TRANSPORT_CANADA_ATOM)[0]['published'])
    def test_bounded_dated_cards(self):
        byid={s[0]:s for s in watcher.expanded_sources(watcher.load_json(watcher.WATCHLIST_FILE,None))}
        examples=[
          ('primary:roadone-news-v2','<div id="newsList"><div class="listItem"><a href="/news/new-terminal"><h6>April 30, 2026</h6><h4>RoadOne expands intermodal services</h4></a></div><a href="/news/undated">Undated news navigation</a></div>','April 30, 2026'),
          ('primary:ps-logistics-news-v2','<article class="newsColumn__content"><h3><a href="/acquisition">PS Logistics Acquires Roane Transportation</a></h3><span class="newsColumn__content__date">11.5.2026</span></article>','11.5.2026')]
        for id,raw,date in examples:
            with self.subTest(id=id),patch.object(watcher,'fetch',return_value=raw):
                rows,err=watcher.collect_source(byid[id])
                self.assertIsNone(err)
                self.assertEqual(len(rows),1)
                self.assertEqual(rows[0]['published'],date)
                self.assertIsNone(timestamp(date))
    def test_doj_shipment_theft_and_non_json(self):
        self.assertTrue(doj.is_material('Suburban Chicago Man Sentenced to Five Years in Prison for Stealing More Than $10 Million in Interstate Shipments','Defendant impersonated logistics companies to steal cargo.'))
        self.assertFalse(doj.is_material('Man Sentenced for Stealing a Car','The defendant was driving a pickup truck.'))
        with self.assertRaisesRegex(ValueError,'HTML/XML response'):
            doj.collect(lambda *a,**kw:'<html>Unavailable</html>')
        with self.assertRaisesRegex(ValueError,'empty response'):
            doj.collect(lambda *a,**kw:'')
