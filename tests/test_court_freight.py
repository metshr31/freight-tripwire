from datetime import datetime,timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import copy
import watcher
import court_freight as c

CFG=watcher.load_json(watcher.WATCHLIST_FILE,None)
AT=datetime.fromisoformat("2026-12-29T15:20:00-05:00")
CAP="Pink Cheetah Express, LLC v. Total Quality Logistics, LLC"
BODY="Court affirms dismissal. FMCSA broker transaction records are required under 49 CFR § 371.3. The order was not final."
def row(caption=CAP,doc="2210497",date="12/29/2026",docket="25-7141"):
 return f'<div class="mt-0 pt-0 pb-3 row"><div class="col-sm-3"><a href="/judgments/docs/2026/12/{docket}-{doc}.pdf">{docket}</a></div><div class="col-sm-9"><div class="row"><div>{caption}</div></div><div><span class="small">{date}</span></div></div></div>'
def html(*rows):return '<html>U.S. Court of Appeals for the D.C. Circuit'+''.join(rows)+'</html>'
GPO_PACKAGE="USCOURTS-caDC-25-07141"
GPO_RSS=f'<rss><channel><item><guid>{GPO_PACKAGE}</guid><title>25-7141 - {CAP}</title><pubDate>Wed, 30 Dec 2026 20:19:00 +0000</pubDate><link>https://www.govinfo.gov/app/details/{GPO_PACKAGE}/context</link></item></channel></rss>'
MODS=f'<mods xmlns="http://www.loc.gov/mods/v3"><relatedItem type="constituent"><originInfo><dateIssued>2026-12-29</dateIssued></originInfo><extension><accessId>{GPO_PACKAGE}-0</accessId><docketText>PER CURIAM JUDGMENT [2210497] filed</docketText></extension></relatedItem></mods>'
DC_SOURCE=c.sources()[1]
GPO_SOURCE=c.sources()[2]
def dc():
 return c.collect_dc(lambda *a,**k:html(row()),"judgments",DC_SOURCE[1],CFG,AT,read_pdf=lambda url:BODY)[0]
class Courts(TestCase):
 def test_exact_tql_case_and_duplicate_govinfo_document(self):
  first=dc()
  second=c.collect_gpo(lambda url,**k:MODS if '/metadata/' in url else GPO_RSS,"cadc",GPO_SOURCE[1],CFG,datetime.fromisoformat("2026-12-30T15:30:00-05:00"),read_pdf=lambda url:BODY)[0]
  self.assertEqual(first["court_company"],"Total Quality Logistics")
  self.assertEqual(first["published"],"2026-12-29")
  self.assertEqual(second["court_file_date"],"2026-12-29")
  self.assertEqual(second["published"],"Wed, 30 Dec 2026 20:19:00 +0000")
  self.assertEqual(watcher.item_key(first),watcher.item_key(second))
  self.assertEqual(watcher.label_item(first,CFG)[0],"P2")
  self.assertIn("GovInfo posting",watcher.label_item(second,CFG)[2])
  self.assertNotEqual(watcher.item_key(first),watcher.item_key(dict(first,primary_item_id="court:dc:25-7141:2210599")))
 def test_materiality_and_no_surname_match(self):
  self.assertIsNone(c.caption_matches("Kyle Schneider v. City of Phoenix",CFG))
  self.assertIsNone(c.caption_matches("Jane Doe v. John Smith",CFG))
  self.assertFalse(c.material("Appellate court affirms jury verdict for personal injury in a trucking accident."))
  self.assertFalse(c.material("Appellate court affirms a routine personal contract dispute."))
  self.assertTrue(c.material(BODY))
  self.assertEqual(c.caption_matches("Acme LLC v. Federal Motor Carrier Safety Administration",CFG),"Federal Motor Carrier Safety Administration")
 def test_date_only_has_bounded_observation_no_invented_clock(self):
  item=dc()
  self.assertEqual(watcher.alert_freshness(item,120,AT),"unverified_publication_time")
  item.update(court_observed_after=(AT-timedelta(minutes=20)).isoformat(),court_observed_at=AT.isoformat())
  self.assertEqual(watcher.alert_freshness(item,120,AT),"fresh")
  self.assertEqual(watcher.alert_freshness(item,120,AT+timedelta(hours=2)),"unverified_publication_time")
  item['court_observed_at']=(AT+timedelta(days=1)).isoformat()
  self.assertEqual(watcher.alert_freshness(item,120,AT+timedelta(days=1)),"stale")
 def test_list_layout_dedupe_and_targeted_pdf(self):
  calls=[]
  entries=c.collect_dc(lambda *a,**k:html(row(),row(),row("Mazen Mokhtar v. TSA",doc="2210502",docket="26-1081")),"judgments",DC_SOURCE[1],CFG,AT,read_pdf=lambda u:calls.append(u) or BODY)
  self.assertEqual(len(entries),2)
  self.assertEqual(len(calls),1)
  with self.assertRaises(ValueError):c.parse_dc("<html>Access denied</html>","judgments",DC_SOURCE[1])
  with self.assertRaises(ValueError):c.verify_pdf("https://example.org/fake.pdf")
 def test_quiet_init_then_one_new_material_document(self):
  a=dc();b=dict(a,primary_item_id="court:dc:25-7141:2210599",link=a['link'].replace('2210497','2210599'))
  not_material=dict(a,court_material=False,primary_item_id="court:dc:26-9999:2210599")
  cfg=dict(CFG,ep724_enabled=False,port_operations_enabled=False,federal_register_reconciliation=False)
  with TemporaryDirectory() as tmp, patch.object(watcher,"STATE_FILE",Path(tmp,"seen.json")),patch.object(watcher,"HEALTH_FILE",Path(tmp,"health.json")),patch.object(watcher,"expanded_sources",return_value=[DC_SOURCE]),patch.object(watcher,"publish") as publish,patch.object(watcher,"prepare_record",return_value=True),patch.object(watcher,"log_delivery"),patch.object(watcher,"remember_research_item"):
   real=watcher.alert_freshness
   for i,entries in enumerate(([a],[a,b,not_material],[a,b,not_material])):
    at=AT+timedelta(minutes=20*i)
    with patch.object(watcher,"now",return_value=at.isoformat()),patch.object(watcher,"collect_completed",return_value=[(DC_SOURCE,(copy.deepcopy(entries),None))]),patch.object(watcher,"alert_freshness",side_effect=lambda item,age:real(item,age,at)):
     self.assertEqual(watcher.run(cfg),0)
    self.assertEqual(publish.call_count,0 if i==0 else 1)
   state=watcher.load_json(watcher.STATE_FILE,{})
   self.assertEqual(len(state["seen"]),2)
   self.assertEqual(state["seen"][watcher.item_key(b)]["status"],"sent")
