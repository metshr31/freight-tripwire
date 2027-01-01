from datetime import datetime,timedelta
from unittest import TestCase
from unittest.mock import patch
import freightfiles as ff
import freightfiles_review as rev
import watcher

AT=datetime.fromisoformat("2027-01-04T08:00:00-05:00")
TITLE="Maryland Trailer Owners Now Liable for Unpaid Video Tolls"
LOW="San Bernardino DUI/CDL Checkpoint Nets 45 Citations"
PRIMARY="https://mgaleg.maryland.gov/2026RS/Chapters_noln/CH_482_hb0246t.pdf"
BODY="<main><p>Effective January 1, the registered owner of a trailer is liable for unpaid video tolls where the owner of the towing motor vehicle cannot be identified.</p><p>Liability may be transferred upon submission of the required evidence, including records identifying the motor vehicle or driver of the relevant combination.</p></main>"
def card(title=TITLE,slug="tolls",day="January 1, 2027"):
    return f'<li class="thumb"><h3><a href="/news/{slug}/">{title}</a></h3><div class="byline">FreightFiles Desk | {day}</div><p class="dek">FreightFiles reporting; not primary evidence</p></li>'
def listing(*cards):
    return '<main><h1>Latest</h1><ul class="list-page">'+''.join(cards)+'</ul></main>'
def detail(title=TITLE,primary=PRIMARY):
    return f'<main><article><header><h1>{title}</h1><div class="byline">FreightFiles Desk | January 1, 2027</div><aside class="srcbox"><a class="srclink" href="{primary}">Read the source</a></aside></header></article></main>'

class FreightFilesReviewTests(TestCase):
    def test_review_all_including_low_and_primary_excerpt(self):
        def fetch(url,**kw):
            if url==ff.URL:return listing(card(),card(LOW,"checkpoint"))
            return detail(LOW if "checkpoint" in url else TITLE)
        rows=rev.collect(fetch,at=AT,reader=lambda u:(BODY.encode(),u))
        self.assertEqual(len(rows),2)
        self.assertEqual({x["ff_review_status"] for x in rows},{"read"})
        self.assertTrue(rows[0]["ff_material"])
        self.assertFalse(rows[1]["ff_material"])
        self.assertIn("registered owner",rows[0]["ff_primary_excerpt"])
        self.assertIn("trail",rows[0]["ff_shipper_action"].casefold())
        self.assertIn("PRIMARY DOCUMENT EXCERPT",ff.label(rows[0])[2])
    def test_unavailable_is_not_verified_and_cache_preserves(self):
        calls=[]
        def fetch(url,**kw):
            calls.append(url)
            return listing(card()) if url==ff.URL else detail()
        def failed(u):raise TimeoutError()
        x=rev.collect(fetch,at=AT,reader=failed)[0]
        self.assertEqual(x["ff_review_status"],"unavailable")
        self.assertFalse(x["ff_material"])
        calls.clear()
        x["ff_review_at"]=AT.isoformat()
        rev.collect(fetch,cached={x["link"]:x},at=AT+timedelta(minutes=20),reader=failed)
        self.assertEqual(calls,[ff.URL])
    def test_govinfo_exact_document_and_no_fake_date(self):
        seen=[]
        u="https://www.govinfo.gov/app/details/USCOURTS-nmd-2_25-cv-00366/USCOURTS-nmd-2_25-cv-00366-4"
        rev.primary_document(u,lambda link:(seen.append(link) or BODY.encode(),link))
        self.assertEqual(seen,["https://www.govinfo.gov/content/pkg/USCOURTS-nmd-2_25-cv-00366/pdf/USCOURTS-nmd-2_25-cv-00366-4.pdf"])
        item=dict(source=ff.URL,published="2027-01-01",ff_review_status="read",
                  ff_observed_after=(AT-timedelta(days=3)).isoformat(),ff_observed_at=AT.isoformat())
        self.assertEqual(ff.freshness(item,120,AT),"fresh")
        self.assertEqual(ff.freshness(item,120,AT+timedelta(hours=3)),"unverified_publication_time")
    def test_bound_and_no_high_claim_from_unread_source(self):
        with patch.object(rev,"MAX_REVIEWS",1):
            rows=rev.collect(lambda url,**kw:listing(card(),card(LOW,"checkpoint")) if url==ff.URL else detail(LOW if "checkpoint" in url else TITLE),at=AT,reader=lambda u:(BODY.encode(),u))
        self.assertEqual(sum(x["ff_review_status"]=="deferred" for x in rows),1)
        self.assertTrue(all(not x.get("ff_material") for x in rows if x["ff_review_status"]=="deferred"))

    def test_watcher_initial_review_quiet_then_new_verified_lead(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        import copy
        cfg=dict(watcher.load_json(watcher.WATCHLIST_FILE,None),ep724_enabled=False,port_operations_enabled=False,federal_register_reconciliation=False)
        source=(ff.SOURCE_ID,ff.URL,False)
        item=dict(title=TITLE,link="https://freightfiles.com/news/tolls/",source=ff.URL,published="2027-01-01",summary="Primary evidence",ff_review_status="read",ff_material=True,ff_impact="MODERATE",ff_shipper_action="Check affected trailers",ff_primary_excerpt="Registered trailer owner",ff_primary_resolved=PRIMARY)
        new=dict(item,title="New carrier insurance rule",link="https://freightfiles.com/news/new-rule/",published="2027-01-04")
        with TemporaryDirectory() as tmp,patch.object(watcher,"STATE_FILE",Path(tmp,"seen.json")),patch.object(watcher,"HEALTH_FILE",Path(tmp,"health.json")),patch.object(watcher,"expanded_sources",return_value=[source]),patch.object(watcher,"publish") as publish,patch.object(watcher,"prepare_record",return_value=True),patch.object(watcher,"log_delivery"),patch.object(watcher,"remember_research_item"):
            watcher.atomic_save(Path(tmp,"seen.json"),{"version":2,"seen":{},"sources":{ff.SOURCE_ID:{"seeded":True,"failures":0,"last_success":(AT-timedelta(days=3)).isoformat()}}})
            real=watcher.alert_freshness
            for i in range(3):
                at=AT+timedelta(minutes=20*i)
                rows=copy.deepcopy([item] if i==0 else [item,new])
                with patch.object(watcher,"now",return_value=at.isoformat()),patch.object(watcher,"collect_completed",return_value=[(source,(rows,None))]),patch.object(watcher,"alert_freshness",side_effect=lambda x,age:real(x,age,at)):
                    self.assertEqual(watcher.run(cfg),0)
                self.assertEqual(publish.call_count,0 if i==0 else 1)
            saved=watcher.load_json(Path(tmp,"seen.json"),{})["sources"][ff.SOURCE_ID]
            self.assertEqual(saved["freightfiles_review_counts"]["read"],2)
            self.assertEqual(len(saved["freightfiles_reviews"]),2)

    def test_joint_employer_not_high_impact_even_if_broad_rule(self):
        for title in ("DOL Restores Joint-Employer Test for Wage and Hour Claims",
                      "DOL Finalizes New Joint Employer Test for Wage Claims"):
            item={"title":title,"summary":"Final rule; nationwide. Retailer carrier workforce control.", "link":"https://freightfiles.com/news/dol-rule/","source":ff.URL,"published":"2027-01-01"}
            scope=rev.impact(item)[1]
            self.assertTrue(scope.startswith("LOW"))
            self.assertIn("MODERATE only",scope)
            cached=dict(item,ff_impact="HIGH",ff_material=True,ff_review_version="2",
                        ff_review_status="partial",ff_primary_resolved="https://www.govinfo.gov/content/pkg/FR-2026-12-29/pdf/2026-26468.pdf",ff_primary_excerpt="Original evidence")
            revised=rev.refresh_cached(item,cached)
            self.assertFalse(revised["ff_material"])
            self.assertIn("LOW",revised["ff_impact"])
            self.assertNotIn("HIGH",revised["summary"])
        self.assertFalse(rev.impact({"title":"New federal broker transparency rule","summary":"Nationwide final rule"})[1].startswith("HIGH"))
