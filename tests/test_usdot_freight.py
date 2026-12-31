from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import copy
import usdot_freight as dot
import watcher

CFG=watcher.load_json(watcher.WATCHLIST_FILE,None)
SOURCE=(dot.SOURCE_ID,dot.URL,False)
AT=datetime.fromisoformat("2026-12-31T15:20:00-05:00")
TITLE="Secretary Duffy Invests $188 Million to Strengthen CDL Licensing Integrity and Increase Safety for American Truckers"

def card(title=TITLE,slug="strengthen-cdl",day="December 31, 2026",summary="CDL licensing compliance grants"):
    return f'<article class="node__content"><h1 class="node__title"><a rel="bookmark" href="/briefing-room/{slug}">{title}</a></h1><p class="date_format"><time datetime="2026-12-31T12:00:00Z">{day}</time></p><div class="node__body">{summary}</div></article>'

class USDOTTests(TestCase):
    def test_release_and_passenger_news(self):
        html=card()+card("Secretary Celebrates ROTOR Act into Law to Make America's Skies Safer","rotor",summary="Aviation safety bill")
        with patch.object(watcher,"fetch",return_value=html):
            rows,err=watcher.collect_source(SOURCE)
        self.assertIsNone(err)
        self.assertIn(SOURCE,watcher.expanded_sources(CFG))
        self.assertEqual(rows[0]["published"],"2026-12-31")
        self.assertIn("PRIMARY SOURCE",watcher.label_item(rows[0],CFG)[2])
        self.assertIsNone(watcher.label_item(rows[1],CFG))
        self.assertTrue(dot.material("DOT Moves to Combat Trucking Fraud with Increased Freight Broker Transparency",""))
        self.assertTrue(dot.material("DOT Announces Rail Safety Grants","Freight rail safety improvements"))
        self.assertFalse(dot.material("DOT Announces Conference of Transportation Officials",""))
    def test_no_fabricated_freshness(self):
        item=dot.parse(card())[0]
        self.assertEqual(watcher.alert_freshness(item,120,AT),"unverified_publication_time")
        item.update(usdot_observed_after=(AT-timedelta(minutes=20)).isoformat(),usdot_observed_at=AT.isoformat())
        self.assertEqual(watcher.alert_freshness(item,120,AT),"fresh")
        self.assertEqual(watcher.alert_freshness(item,120,AT+timedelta(hours=2)),"unverified_publication_time")
        item["published"]="2026-12-30"
        self.assertEqual(watcher.alert_freshness(item,120,AT),"stale")
    def test_baseline_then_new_and_duplicate(self):
        old=dot.parse(card("DOT Awards Truck Safety Grants","old","December 30, 2026"))[0]
        new=dot.parse(card())[0]
        cfg=dict(CFG,ep724_enabled=False,port_operations_enabled=False,federal_register_reconciliation=False)
        with TemporaryDirectory() as tmp,patch.object(watcher,"STATE_FILE",Path(tmp,"seen.json")),patch.object(watcher,"HEALTH_FILE",Path(tmp,"health.json")),patch.object(watcher,"expanded_sources",return_value=[SOURCE]),patch.object(watcher,"publish") as publish,patch.object(watcher,"prepare_record",return_value=True),patch.object(watcher,"log_delivery"),patch.object(watcher,"remember_research_item"):
            real=watcher.alert_freshness
            for i in range(3):
                at=AT+timedelta(minutes=20*i)
                entries=copy.deepcopy([old] if i==0 else [old,new])
                with patch.object(watcher,"now",return_value=at.isoformat()),patch.object(watcher,"collect_completed",return_value=[(SOURCE,(entries,None))]),patch.object(watcher,"alert_freshness",side_effect=lambda item,age:real(item,age,at)):
                    self.assertEqual(watcher.run(cfg),0)
                self.assertEqual(publish.call_count,0 if i==0 else 1)
    def test_incomplete_listing_fails(self):
        with self.assertRaises(ValueError):
            dot.parse("<html>Access denied</html>")
