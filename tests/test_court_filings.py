from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from xml.sax.saxutils import escape
import copy
import court_filings as f
import watcher

CFG=watcher.load_json(watcher.WATCHLIST_FILE,None)
CAP="Steam Logistics LLC v. Twin-Star International, Inc."
LINK="https://www.courtlistener.com/docket/75577494/1/steam-logistics-llc-v-twin-star-international-inc/"
AT=datetime.fromisoformat("2026-12-28T14:00:00-05:00")
def native_row(caption=CAP, event="Complaint",doc=1,num="1:26-cv-00422"):
    # Synthetic official-RSS format replay; case number and caption are observed
    # from the public docket index, but original RSS timestamp was not recovered.
    return f'<item><title>{num} {escape(caption)}</title><link>https://ecf.tned.uscourts.gov/cgi-bin/DktRpt.pl?12345</link><description>{escape(f"[{event}] (<a href=\"https://ecf.tned.uscourts.gov/doc1/123\">{doc}</a>)")}</description><pubDate>Mon, 28 Dec 2026 18:55:00 GMT</pubDate></item>'
def rss(*rows):
    return '<rss><channel><title>U.S. District Court - Eastern District of Tennessee - Recent Entries</title><link>https://ecf.tned.uscourts.gov</link>'+''.join(rows)+'</channel></rss>'
def atom_row(link=LINK,caption=CAP):
    # Observed first document and date from CourtListener's actual public feed;
    # omit full source text from the test fixture.
    return f'<entry><title>{escape(caption)}</title><link href="{link}" rel="alternate"/><published>2026-12-28T00:00:00-05:00</published><author><name>District Court, E.D. Tennessee</name></author><summary type="html">Original document</summary></entry>'
def atom(*rows):
    return '<feed xmlns="http://www.w3.org/2005/Atom"><title>CourtListener.com Custom Search Feed</title>'+''.join(rows)+'</feed>'

class NewCourtFilings(TestCase):
    def test_native_complaint_and_non_complaint(self):
        rows=f.parse_native(rss(native_row(),native_row(event="Summons Issued",doc=7),native_row("Kyle Schneider v. City of Phoenix"),native_row("Jane Doe v. Steam Logistics LLC")), "tned", CFG)
        self.assertEqual([r['court_material'] for r in rows],[True,False,False,False])
        r=rows[0]
        self.assertEqual(watcher.label_item(r,CFG)[:2],("TIP","Steam Logistics"))
        self.assertEqual(watcher.alert_freshness(r,120,AT),"fresh")
        self.assertEqual(watcher.alert_freshness(r,120,AT+timedelta(days=1)),"stale")
        self.assertTrue(f.safe_link(r))
        self.assertFalse(f.safe_link(dict(r,link="https://example.com/cgi-bin/DktRpt.pl?12345")))
    def test_recap_document_one_not_exhibits_or_later_filings(self):
        entries=f.parse_recap(atom(atom_row(),atom_row(LINK.replace('/1/','/1/2/')),atom_row(LINK.replace('/1/','/7/')),atom_row(caption="CN Healthy Food Inc. v. Smith")), "brokers",CFG)
        self.assertEqual([r['court_material'] for r in entries],[True,False,False,False])
        r=entries[0]
        self.assertEqual(r['published'],"2026-12-28")
        self.assertEqual(watcher.alert_freshness(r,120,AT),"unverified_publication_time")
        r.update(court_observed_after=(AT-timedelta(minutes=20)).isoformat(),court_observed_at=AT.isoformat())
        self.assertEqual(watcher.alert_freshness(r,120,AT),"fresh")
        self.assertEqual(watcher.alert_freshness(r,120,AT+timedelta(days=1)),"unverified_publication_time")
        self.assertTrue(f.safe_link(r))
        native=f.parse_native(rss(native_row()),"tned",CFG)[0]
        self.assertEqual(watcher.issuer_title_key(native),watcher.issuer_title_key(r))
    def test_no_surname_or_misleading_links(self):
        self.assertIsNone(f.candidate("Kyle Schneider v. Acme LLC","breach of contract",CFG))
        self.assertIsNone(f.candidate("CN Healthy Food Inc. v. Example Inc.","breach of contract",CFG))
        self.assertEqual(f.candidate("Schneider National Inc. v. Acme LLC","",CFG),"Schneider")
        self.assertIsNone(f.candidate("Jane Doe v. Steam Logistics LLC","personal injury",CFG))
        with self.assertRaises(ValueError):
            f.parse_native(rss(native_row()).replace("Eastern District of Tennessee","Some Other Court"),"tned",CFG)
        with self.assertRaises(ValueError):f.parse_recap("<html/>","brokers",CFG)
        self.assertEqual(f.parse_recap(atom(),"brokers",CFG),[])
    def test_feed_supplied_links_no_automatic_paid_request(self):
        item=f.parse_native(rss(native_row()),"tned",CFG)[0]
        with patch.object(watcher,"final_destination",side_effect=AssertionError("No paid docket visits")):
            record={"entry":item}
            self.assertTrue(watcher.prepare_record(record))
            self.assertEqual(record["entry"]["resolved_url"],item["link"])
            self.assertFalse(watcher.prepare_record({"entry":dict(item,link="https://example.com/")}))
    def test_quiet_seed_then_one_cross_source_tip(self):
        a=f.parse_native(rss(native_row()),"tned",CFG)[0]
        b=f.parse_recap(atom(atom_row()),"brokers",CFG)[0]
        direct=f.sources()[0]; recap=f.sources()[len(f.COURTS)]
        cfg=dict(CFG,ep724_enabled=False,port_operations_enabled=False,federal_register_reconciliation=False)
        with TemporaryDirectory() as tmp, patch.object(watcher,"STATE_FILE",Path(tmp,"seen.json")),patch.object(watcher,"HEALTH_FILE",Path(tmp,"health.json")),patch.object(watcher,"expanded_sources",return_value=[direct,recap]),patch.object(watcher,"publish") as pub,patch.object(watcher,"log_delivery"),patch.object(watcher,"remember_research_item"):
            real=watcher.alert_freshness
            for i,entries in enumerate((([],[]),([a],[b]),([a],[b]))):
                at=AT+timedelta(minutes=20*i)
                with patch.object(watcher,"now",return_value=at.isoformat()),patch.object(watcher,"collect_completed",return_value=[(direct,(copy.deepcopy(entries[0]),None)),(recap,(copy.deepcopy(entries[1]),None))]),patch.object(watcher,"alert_freshness",side_effect=lambda e,age:real(e,age,at)):
                    self.assertEqual(watcher.run(cfg),0)
                self.assertEqual(pub.call_count,0 if i==0 else 1)
