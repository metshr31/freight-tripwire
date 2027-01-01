from datetime import datetime,timedelta
from unittest import TestCase
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory
import copy,json
import os
import policy_watch as p
import watcher
import court_freight as court

AT=datetime.fromisoformat("2027-01-04T08:05:00-05:00")
CFG=watcher.load_json(watcher.WATCHLIST_FILE,None)
def bill(day="2026-12-22",action="Presented to President."):
    return f'<billStatus><bill><number>8730</number><congress>119</congress><type>HR</type><title>Connected Vehicle Security Act of 2026</title><legislationUrl>https://www.congress.gov/bill/119th-congress/house-bill/8730</legislationUrl><latestAction><actionDate>{day}</actionDate><text>{action}</text></latestAction></bill></billStatus>'
def fr_row(number="2026-26468",day="2027-03-01",docket="WHD-2026-0067"):
    return {"title":"Joint Employer Status Under the Fair Labor Standards Act","type":"Rule","abstract":"A joint employer rule concerning wage obligations","document_number":number,"publication_date":"2026-12-29","html_url":"https://www.federalregister.gov/documents/2026/12/29/"+number+"/joint-employer","agencies":[{"slug":"wage-and-hour-division"}],"comments_close_on":None,"effective_on":day,"docket_ids":[docket],"dates":"This rule takes effect on March 1, 2027."}

class PolicyWatchTests(TestCase):
    def test_bill_action_date_not_package_timestamp(self):
        old=p.bill_record("119hr8730",bill(),p.BILLS,AT)
        newer=p.bill_record("119hr8730",bill("2026-12-30","Signed by President."),p.BILLS,AT)
        self.assertEqual(old["published"],"2026-12-22")
        self.assertIn("Presented to President",old["summary"])
        self.assertEqual(newer["policy_entity"],old["policy_entity"])
        self.assertNotEqual(watcher.item_key(old),watcher.item_key(newer))
        self.assertIn("Signed by President",newer["summary"])
        with self.assertRaises(ValueError):p.bill_record("119hr5688",bill(),p.BILLS,AT)
        self.assertEqual(p.congresses(datetime(2027,1,2).date()),{119,118})
        self.assertEqual(p.congresses(datetime(2027,1,4).date()),{120,119})

    def test_calendar_same_docket_date_merge_not_other_deadline(self):
        rows=[fr_row(),fr_row("2026-26469"),fr_row("C1-2026-26468","2027-02-28")]
        result=p.parse_calendar(json.dumps({"count":len(rows),"results":rows}),AT)
        self.assertEqual(len(result),2)
        self.assertEqual(result[-1]["policy_documents"],["2026-26468","2026-26469"])
        self.assertFalse(result[-1]["policy_shipper_relevant"])
        self.assertFalse(result[-1]["policy_material"])
        with self.assertRaises(ValueError):p.parse_calendar(json.dumps({"count":10,"results":rows}),AT)

    def test_md_empty_current_header_and_real_status(self):
        import csv,io
        fields=["Bill Number","Chapter No. (nnnn)","Title","Synopsis","Current Status","First Reading Date - House of Origin","year_session"," status current as of"]
        f=io.StringIO();w=csv.writer(f);w.writerow(fields)
        self.assertEqual(p.parse_md(f.getvalue(),2027),[])
        w.writerow(["HB0246","CH0482","Video Tolls - Trailer Vehicles - Liability","Trailer owner liable for video toll","Approved by Governor","1/14/2026","2026 Regular Session","11/12/2026 11:27"])
        x=p.parse_md(f.getvalue(),2026)[0]
        self.assertEqual(x["policy_entity"],"MD:2026:HB0246")
        self.assertIn("snapshot",x["publication_time_basis"])

    def test_regulations_key_and_shipper_filter(self):
        item={"type":"documents","id":"FMCSA-2026-3928-0002","attributes":{"agencyId":"FMCSA","docketId":"FMCSA-2026-3928","postedDate":"2026-12-04T05:00:00Z","title":"Exemption Application: Qualification of Drivers; Hearing","documentType":"Notice","commentEndDate":"2027-01-05T04:59:59Z","withdrawn":False}}
        result=p.parse_regulations(json.dumps({"meta":{"totalElements":1},"data":[item]}))[0]
        self.assertFalse(result["policy_material"])
        self.assertNotIn("api_key",result["link"])
        with patch.dict(os.environ,{"REGULATIONS_GOV_API_KEY":"DEMO_KEY"}):
            self.assertNotIn(p.PREFIX+"regulations-fmcsa",[x[0] for x in p.sources(CFG)])
        with patch.dict(os.environ,{"REGULATIONS_GOV_API_KEY":"test_not_real"}):
            self.assertIn(p.PREFIX+"regulations-fmcsa",[x[0] for x in p.sources(CFG)])
        with self.assertRaises(ValueError):p.parse_regulations(json.dumps({"meta":{"totalElements":2},"data":[item]}))

    def test_govinfo_old_version_suffix_and_district(self):
        guid="BILLS-115hr1892eas2"
        raw=f'<rss><channel><item><guid>{guid}</guid><title>Budget Act</title><pubDate>Thu, 31 Dec 2026 23:25:22 +0000</pubDate><link>{p.GPO}/app/details/{guid}</link></item></channel></rss>'
        self.assertEqual(p.rss(raw,"bill")[0][0],guid)
        case="USCOURTS-nmd-2_25-cv-00366"
        raw=f'<rss><channel><item><guid>{case}</guid><title>25-366 - Wright v. Felher Transportation, Inc. et al</title><pubDate>Thu, 31 Dec 2026 23:43:56 +0000</pubDate><link>{p.GPO}/app/details/{case}/context</link></item></channel></rss>'
        self.assertEqual(court.parse_gpo_packages(raw,"nmd")[0][0],case)

    def test_actual_watcher_seeds_then_reports_new_bill_status(self):
        source=(p.PREFIX+"federal-bills",p.BILLS,False)
        old=p.bill_record("119hr8730",bill(),p.BILLS,AT)
        new=p.bill_record("119hr8730",bill("2026-12-30","Signed by President."),p.BILLS,AT)
        cfg=dict(CFG,ep724_enabled=False,port_operations_enabled=False,federal_register_reconciliation=False)
        with TemporaryDirectory() as tmp,patch.object(watcher,"STATE_FILE",Path(tmp,"seen.json")),patch.object(watcher,"HEALTH_FILE",Path(tmp,"health.json")),patch.object(watcher,"expanded_sources",return_value=[source]),patch.object(watcher,"publish") as publish,patch.object(watcher,"prepare_record",return_value=True),patch.object(watcher,"log_delivery"),patch.object(watcher,"remember_research_item"):
            real=watcher.alert_freshness
            for i in range(3):
                at=AT+timedelta(minutes=20*i);rows=copy.deepcopy([old] if i==0 else [new])
                with patch.object(watcher,"now",return_value=at.isoformat()),patch.object(watcher,"collect_completed",return_value=[(source,(rows,None))]),patch.object(watcher,"alert_freshness",side_effect=lambda item,age:real(item,age,at)):
                    self.assertEqual(watcher.run(cfg),0)
                self.assertEqual(publish.call_count,0 if i==0 else 1)
            health=watcher.load_json(Path(tmp,"seen.json"),{})["sources"][source[0]]
            self.assertIn("119hr8730",health["policy_tracked_bills"])
