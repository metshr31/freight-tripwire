from datetime import datetime,timedelta
from unittest import TestCase
import watcher
import court_freight as c

CFG=watcher.load_json(watcher.WATCHLIST_FILE,None)
AT=datetime.fromisoformat("2026-12-30T15:20:00-05:00")
CAP="Total Quality Logistics v. All Pro Logistics, L.L.C."
BODY="Court affirms judgment. The Carmack Amendment does not preempt the freight broker's breach-of-contract claim under the broker-carrier agreement."
SUMMARY="Trial court did not err in holding that the Carmack Amendment did not preempt freight broker's breach-of-contract claim against motor carrier for cargo loss."
def row(cap=CAP,code="2026-Ohio-5274",filed="12/30/2026",posted="12/30/2026"):
 return f'<tr><td><a href="https://www.supremecourt.ohio.gov/rod/docs/pdf/12/2026/{code}.pdf">{cap}</a></td><td>CA2026-02-010</td><td>{SUMMARY}</td><td>M. Powell</td><td>Clermont</td><td>{filed}</td><td>{posted}</td><td>{code}</td></tr>'
def page(rows,total=None,size="50"):
 selects="".join(f'<select id="MainContent_{k}"><option value="{v}" selected="selected">{v}</option></select>' for k,v in [("ddlCourt","12"),("ddlRowsPerPage",size),("ddlDecidedYearMin","2026"),("ddlDecidedYearMax","2026")])
 return selects+f"This search returned {len(rows) if total is None else total} rows"+'<table id="MainContent_gvResults">'+''.join(rows)+"</table>"
class OhioTests(TestCase):
 def test_exact_tql_carmack_and_target_after_default_page(self):
  items=[row(f"State v. Person {i}",f"2026-Ohio-{5260+i}") for i in range(6)]+[row()]
  calls=[]
  result=c.parse_ohio(page(items),CFG,AT,read_pdf=lambda url:calls.append(url) or BODY)
  self.assertEqual(len(result),7)
  self.assertEqual(len(calls),1)
  x=result[-1]
  self.assertEqual(x["primary_item_id"],"court:ohio:2026-Ohio-5274")
  self.assertEqual(x["published"],"2026-12-30")
  self.assertEqual(watcher.label_item(x,CFG)[1],"Total Quality Logistics")
  self.assertEqual(watcher.label_item(x,CFG)[0],"P2")
  self.assertIn("Ohio appellate",watcher.label_item(x,CFG)[2])
  self.assertTrue(all(watcher.label_item(other,CFG) is None for other in result[:-1]))
  self.assertIn(c.ohio_source(),watcher.expanded_sources(CFG))
 def test_posted_date_not_decided_date(self):
  x=c.parse_ohio(page([row(filed="12/29/2026")]),CFG,AT,read_pdf=lambda u:BODY)[0]
  self.assertEqual(x["court_file_date"],"2026-12-29")
  self.assertEqual(x["court_posted_date"],"2026-12-30")
  self.assertEqual(watcher.alert_freshness(x,120,AT),"unverified_publication_time")
  x.update(court_observed_after=(AT-timedelta(minutes=20)).isoformat(),court_observed_at=AT.isoformat())
  self.assertEqual(watcher.alert_freshness(x,120,AT),"fresh")
  self.assertEqual(watcher.alert_freshness(x,120,AT+timedelta(hours=2)),"unverified_publication_time")
 def test_incomplete_page_must_not_seed(self):
  with self.assertRaisesRegex(ValueError,"row count"):
   c.parse_ohio(page([row()],total=51),CFG,AT,read_pdf=lambda u:BODY)
  with self.assertRaisesRegex(ValueError,"scope/row count"):
   c.parse_ohio(page([row()],size="5"),CFG,AT,read_pdf=lambda u:BODY)
  rows=[row(f"State v. Person {i}",f"2026-Ohio-{5100+i}") for i in range(50)]
  with self.assertRaisesRegex(ValueError,"bound"):
   c.parse_ohio(page(rows,total=51),CFG,AT,read_pdf=lambda u:BODY)
 def test_other_district_pdf_and_duplicate_rejected(self):
  with self.assertRaises(ValueError):c.verify_pdf("https://www.supremecourt.ohio.gov/rod/docs/pdf/8/2026/2026-Ohio-5274.pdf")
  with self.assertRaisesRegex(ValueError,"Duplicate"):
   c.parse_ohio(page([row(),row()]),CFG,AT,read_pdf=lambda u:BODY)
