from datetime import datetime,timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import copy
import freightfiles as ff
import watcher
CFG=watcher.load_json(watcher.WATCHLIST_FILE,None)
AT=datetime.fromisoformat("2026-12-30T15:20:00-05:00")
TITLE="Ohio Court: Carmack Act Doesn't Shield Carriers From Broker Contracts"
PRIMARY="https://www.supremecourt.ohio.gov/rod/docs/pdf/12/2026/2026-Ohio-5274.pdf"
ARTICLE="https://freightfiles.com/news/ohio-court-carmack/"
SOURCE=(ff.SOURCE_ID,ff.URL,False)
def card(title=TITLE,dek="Carriers & brokers: broker-carrier agreements with fee-shifting",url="/news/ohio-court-carmack/",author="FreightFiles Desk"):
 return f'<li class="thumb"><h3><a href="{url}">{title}</a></h3><div class="byline">{author} | December 30, 2026</div><p class="dek">{dek}</p></li>'
def listing(*cards):
 return '<main><h1>Latest</h1><ul class="list-page">'+''.join(cards)+'</ul></main>'
def detail(title=TITLE,primary=PRIMARY):
 return f'<main><article><header><h1>{title}</h1><div class="byline">FreightFiles Desk | December 30, 2026</div><aside class="srcbox"><dl><div><dt>Number</dt><dd>2026-Ohio-5274</dd></div></dl><a class="srclink" href="{primary}">Read the source</a></aside></header></article></main>'
def result():
 return ff.collect(lambda url,**kw:listing(card()) if url==ff.URL else detail(),AT)[0]
class FreightFilesTests(TestCase):
 def test_official_desk_story_classification_and_credit(self):
  it=result()
  self.assertEqual(it["ff_primary_identity"],"court:ohio:2026-Ohio-5274")
  self.assertEqual(it["published"],"2026-12-30")
  self.assertEqual(it["link"],ARTICLE)
  self.assertEqual(watcher.label_item(it,CFG)[1],"FreightFiles")
  self.assertIn("REPORTED NEWS",watcher.label_item(it,CFG)[2])
  self.assertIn(PRIMARY,it["summary"])
  self.assertIn(SOURCE,watcher.expanded_sources(CFG))
 def test_filters_shippers_and_rejects_recycled_or_minor(self):
  for title,dek in [
    ("FMCSA Corrects Contact Email in Broker Transparency SNPRM","Brokers & carriers: use corrected email."),
    ("FMCSA Rejects Carrier Tied to Undisclosed Affiliate's Revocation","Carrier application denied"),
    ("Virginia Waives Hours-of-Service Rules for Storm Power Crews","Carriers & drivers: moving utility gear only"),
    ("Man arrested while driving truck","One driver convicted"),
    ("FMCSA Finalizes 5-Year Mirror-Camera Exemption","Fleets and carriers must inspect new mirrors"),
  ]:self.assertFalse(ff.material(title,dek))
  for title,dek in [
    ("FRA Finalizes English-Proficiency Rule for Rail Crews","Railroads must review interchange"),
    ("PHMSA Sets Dec. 2027 Deadline for Hazmat Harmonization Rule","Carriers & Shippers: update packaging"),
    ("S.C. Trucking Owner Pleads Guilty to $4.75M Invoice Fraud","Shippers verify invoice records")
  ]:self.assertTrue(ff.material(title,dek))
  rows=ff.collect(lambda url,**kw:listing(card(),card(url="/news/guest/",author="Guest Column")) if url==ff.URL else detail(),AT)
  self.assertEqual(len(rows),1)
 def test_exact_federal_register_and_court_identity(self):
  self.assertEqual(ff.primary_identity("https://www.federalregister.gov/d/2026-26340",""),(None,"2026-26340"))
  u="https://www.govinfo.gov/app/details/USCOURTS-caDC-25-07141/USCOURTS-caDC-25-07141-0"
  meta='<mods xmlns="http://www.loc.gov/mods/v3"><relatedItem><extension><docketText>JUDGMENT [2210497]</docketText></extension></relatedItem></mods>'
  self.assertEqual(ff.primary_identity(u,"25-7141",lambda *a,**k:meta),("court:dc:25-7141:2210497",None))
  self.assertEqual(ff.primary_identity(u,"25-7141"),(None,None))
 def test_no_undated_or_fake_freshness(self):
  r=result()
  self.assertEqual(watcher.alert_freshness(r,120,AT),"unverified_publication_time")
  r.update(ff_observed_after=(AT-timedelta(minutes=20)).isoformat(),ff_observed_at=AT.isoformat())
  self.assertEqual(watcher.alert_freshness(r,120,AT),"fresh")
  self.assertEqual(watcher.alert_freshness(r,120,AT+timedelta(hours=2)),"unverified_publication_time")
  r['ff_observed_at']=(AT+timedelta(days=1)).isoformat()
  self.assertEqual(watcher.alert_freshness(r,120,AT+timedelta(days=1)),"stale")
 def test_duplicate_document_siblings_and_nonprimary_hold(self):
  rows=ff.collect(lambda url,**kw:listing(card(),card(url="/news/carmack-duplicate/")) if url==ff.URL else detail(),AT)
  self.assertEqual(sum(x["ff_material"] for x in rows),1)
  self.assertFalse(ff.collect(lambda url,**kw:listing(card()) if url==ff.URL else detail(primary="https://example.com/rumor"),AT)[0]["ff_material"])
 def test_quiet_seed_and_cross_source_duplicate(self):
  old=dict(result(),link="https://freightfiles.com/news/old-carmack/",ff_primary_identity="court:ohio:2026-Ohio-123")
  actual=result()
  primary={"title":"TQL v. All Pro","source":"https://www.supremecourt.ohio.gov/rod/docs/?source=12","link":PRIMARY,"primary_item_id":"court:ohio:2026-Ohio-5274","court_time_kind":"date_only","court_material":True,"court_company":"TQL","court_file_date":"2026-12-30","court_posted_date":"2026-12-30","published":"2026-12-30","summary":""}
  ps=watcher.court.ohio_source()
  cfg=dict(CFG,ep724_enabled=False,port_operations_enabled=False,federal_register_reconciliation=False)
  with TemporaryDirectory() as tmp,patch.object(watcher,"STATE_FILE",Path(tmp,"seen.json")),patch.object(watcher,"HEALTH_FILE",Path(tmp,"health.json")),patch.object(watcher,"expanded_sources",return_value=[SOURCE,ps]),patch.object(watcher,"publish") as publish,patch.object(watcher,"prepare_record",return_value=True),patch.object(watcher,"log_delivery"),patch.object(watcher,"remember_research_item"):
   real=watcher.alert_freshness
   for i in range(3):
    at=AT+timedelta(minutes=20*i)
    rr=[(SOURCE,(copy.deepcopy([old] if i==0 else [old,actual]),None)),(ps,(copy.deepcopy([] if i==0 else [primary]),None))]
    with patch.object(watcher,"now",return_value=at.isoformat()),patch.object(watcher,"collect_completed",return_value=rr),patch.object(watcher,"alert_freshness",side_effect=lambda item,age:real(item,age,at)):
     self.assertEqual(watcher.run(cfg),0)
    self.assertEqual(publish.call_count,0 if i==0 else 1)
