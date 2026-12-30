"""DOJ source and date-only observation gate; all fixtures are offline."""
from pathlib import Path
from datetime import datetime, timedelta, timezone
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import copy
import json
import doj_freight as doj
import watcher

CFG=watcher.load_json(watcher.WATCHLIST_FILE,None)
NOW=datetime.fromisoformat("2026-12-29T15:20:00-05:00")
FIXTURE={
 "uuid":"b82d41cb-71c2-4d3b-8301-02e8075aaf98",
 "url":"https://www.justice.gov/usao-sc/pr/lexington-trucking-company-owner-pleads-false-statements-and-475-million-shipping",
 "date":"1798545600",
 "title":"Lexington Trucking Company Owner Pleads to False Statements and $4.75 Million Shipping Invoice Fraud Scheme",
 "body":"BME Trucking submitted invoices for trips that did not happen and used factoring to obtain payment."
}
def result(rows):
    return json.dumps({"metadata":{"responseInfo":{"status":200}},"results":rows})

class DOJTests(TestCase):
    def test_exact_case_official_api_classification_and_source(self):
        self.assertIn(doj.SOURCE_ID,{x[0] for x in watcher.expanded_sources(CFG)})
        rows=doj.collect(lambda *a,**k:result([FIXTURE]),at=NOW)
        self.assertEqual(len(rows),1)
        r=rows[0]
        self.assertEqual(r["published"],"2026-12-29")
        self.assertIsNone(watcher.publication_timestamp(r["published"]))
        self.assertEqual(watcher.label_item(r,CFG)[0],"P2")
        self.assertEqual(r["link"],FIXTURE["url"])
    def test_nonfreight_false_positives(self):
        for title,body in [
            ("Man Pleads Guilty to Drug Trafficking","Police discovered drugs inside a truck."),
            ("Woman Sentenced for Medicare Fraud","A truck was bought with the proceeds."),
            ("Driver Charged with Illegal Firearm Possession","The driver was behind the wheel of a tractor trailer."),
            ("Man Pleads Guilty to Wire Fraud","He used money to buy a passenger vehicle."),
        ]:
            self.assertFalse(doj.is_material(title,body))
        self.assertTrue(doj.is_material("Three defendants charged in cargo theft scheme","The group stole commercial shipments."))
        self.assertTrue(doj.is_material("Company agrees to settle price-fixing charges","The freight broker was engaged in bid rigging."))
    def test_date_only_bounded_observation_no_fake_timestamp(self):
        r=doj.collect(lambda *a,**k:result([FIXTURE]),at=NOW)[0]
        self.assertEqual(watcher.alert_freshness(r,120,NOW),"unverified_publication_time")
        r.update(doj_observed_after=(NOW-timedelta(minutes=20)).isoformat(),doj_observed_at=NOW.isoformat())
        self.assertEqual(watcher.alert_freshness(r,120,NOW),"fresh")
        self.assertEqual(watcher.alert_freshness(r,120,NOW+timedelta(hours=2)),"unverified_publication_time")
        r["doj_observed_after"]=(NOW-timedelta(hours=3)).isoformat()
        self.assertEqual(watcher.alert_freshness(r,120,NOW),"unverified_publication_time")
        r["doj_observed_at"]=(NOW+timedelta(days=1)).isoformat()
        self.assertEqual(watcher.alert_freshness(r,120,NOW+timedelta(days=1)),"stale")
        normal={"source":"https://example.com","published":"2026-12-29"}
        self.assertEqual(watcher.alert_freshness(normal,120,NOW),"unverified_publication_time")
    def test_paging_bound_and_nonofficial_link(self):
        with patch.object(doj.time,"sleep"):
            rows=[dict(FIXTURE,url=FIXTURE["url"]+str(i),uuid=str(i)) for i in range(50)]
            with self.assertRaisesRegex(ValueError,"pagination incomplete"):
                doj.collect(lambda *a,**k:result(rows),at=NOW)
        with self.assertRaisesRegex(ValueError,"stable official identity"):
            doj.collect(lambda *a,**k:result([dict(FIXTURE,url="https://bad.example/pr/case")]),at=NOW)
    def test_new_source_seeds_then_new_case_and_duplicate(self):
        original=doj.collect(lambda *a,**k:result([FIXTURE]),at=NOW)[0]
        historical=dict(original,link="https://www.justice.gov/usao-sc/pr/older-case",doj_uuid="old",title="Trucking Company Owner Pleads Guilty to Freight Fraud")
        unrelated=dict(original,link="https://www.justice.gov/usao-sc/pr/unrelated",doj_material=False,doj_uuid="n")
        cfg=dict(CFG,ep724_enabled=False,port_operations_enabled=False,federal_register_reconciliation=False)
        source=(doj.SOURCE_ID,doj.API,False)
        with TemporaryDirectory() as tmp, patch.object(watcher,"STATE_FILE",Path(tmp,"seen.json")),patch.object(watcher,"HEALTH_FILE",Path(tmp,"health.json")),patch.object(watcher,"expanded_sources",return_value=[source]),patch.object(watcher,"publish") as publish,patch.object(watcher,"prepare_record",return_value=True),patch.object(watcher,"log_delivery"),patch.object(watcher,"remember_research_item"):
            times=[NOW-timedelta(minutes=20),NOW,NOW+timedelta(minutes=20)]
            real=watcher.alert_freshness
            for i,entries in enumerate(([historical],[historical,original,unrelated],[historical,original,unrelated])):
                at=times[i]
                with patch.object(watcher,"now",return_value=at.isoformat()),patch.object(watcher,"collect_completed",return_value=[(source,(copy.deepcopy(entries),None))]),patch.object(watcher,"alert_freshness",side_effect=lambda it,age:real(it,age,at)):
                    self.assertEqual(watcher.run(cfg),0)
                self.assertEqual(publish.call_count,0 if i==0 else 1)
            state=watcher.load_json(watcher.STATE_FILE,{})
            self.assertEqual(len(state["seen"]),2)
            self.assertEqual(state["seen"][watcher.item_key(original)]["status"],"sent")
