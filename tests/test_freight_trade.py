import unittest
from unittest.mock import patch

import watcher


class FreightTradeTests(unittest.TestCase):
    def setUp(self):
        self.cfg = watcher.load_json(watcher.WATCHLIST_FILE, None)

    def test_december_eighteen_ignored_trailer_headline(self):
        # Immutable replay of the Dec. 18 ignored headline (record c258ab200a6d0a51252dd8a7).
        title = ("American Trailer Manufacturers Coalition: Strong Department of Commerce Duty Rates "
                 "Strengthen the Domestic Trailer Manufacturing for Years to Come")
        entry = {"title": title, "discovery_category": "reported", "published": ""}
        self.assertEqual(watcher.label_item(entry, self.cfg)[1], "Freight equipment trade")
        self.assertEqual(watcher.freshness_verdict(entry, 120), "unverified_publication_time")

    def test_no_general_tariff_equipment_or_community_promotion(self):
        for title in (
            "Commerce announces final antidumping duties on plastic balloons",
            "Van-type trailers see import demand rise",
            "Railroad publishes tariff for shipping containers",
        ):
            with self.subTest(title=title):
                entry = {"title": title, "source": "https://www.trade.gov/ec-adcvd-case-announcements",
                         "discovery_category": "official"}
                self.assertIsNone(watcher.label_item(entry, self.cfg))
        entry = {"title": "Commerce imposes countervailing duties on van-type trailers",
                 "community": True, "discovery_category": "community"}
        self.assertIsNone(watcher.label_item(entry, self.cfg))

    def test_registered_commerce_source_parses_date_only_without_promoting_to_fresh(self):
        row = "<div class='ita-static-cards'><div class='ita-static-cards__title'>"
        row += "Final affirmative determinations in antidumping and countervailing duty investigations of certain van-type trailers"
        row += "</div><div class='ita-static-cards__summary'>December 18, 2026</div>"
        row += "<a class='ita-cta-button' href='/final-affirmative-determinations-antidumping-duty-investigations-van-type-trailers-and'>Fact sheet</a></div>"
        spec = next(s for s in watcher.expanded_sources(self.cfg) if s[0] == "discovery:commerce-adcvd-case-announcements")
        with patch.object(watcher, "fetch", return_value=row):
            rows, err = watcher.collect_source(spec)
        self.assertIsNone(err)
        self.assertEqual(rows[0]["published"], "2026-12-18")
        self.assertEqual(watcher.label_item(rows[0], self.cfg)[2], "PRIMARY SOURCE — Commerce AD/CVD")
        self.assertEqual(watcher.freshness_verdict(rows[0], 120), "unverified_publication_time")
        with patch.object(watcher, "fetch", return_value="<html>empty</html>"):
            rows, err = watcher.collect_source(spec)
        self.assertIsNone(rows)
        self.assertIsInstance(err, ValueError)

    def test_baseline_retains_only_equipment_notices_without_push(self):
        cfg = dict(self.cfg, port_operations_enabled=False, ep724_enabled=False)
        spec = next(s for s in watcher.expanded_sources(cfg)
                    if s[0] == "discovery:commerce-adcvd-case-announcements")
        record = {"title": "Final antidumping duty determination on van-type trailers",
                  "link": "https://www.trade.gov/trailers", "published": "2026-12-18",
                  "source": spec[1], "discovery_category": "official"}
        unrelated = {**record, "title": "Final antidumping duty determination on candles",
                     "link": "https://www.trade.gov/candles"}
        with patch.object(watcher, "expanded_sources", return_value=[spec]), patch.object(
            watcher, "load_json", side_effect=lambda _path, fallback: fallback
        ), patch.object(watcher, "collect_completed", return_value=[(spec, ([record, unrelated], None))]), patch.object(
            watcher, "atomic_save"
        ) as save, patch.object(watcher, "publish") as push:
            self.assertEqual(watcher.run(cfg), 0)
            push.assert_not_called()
        health = next(call.args[1] for call in save.call_args_list if call.args[0] == watcher.HEALTH_FILE)
        observations = health["sources"][spec[0]]["observed_releases"]
        self.assertEqual([(o["link"], o["published"]) for o in observations],
                         [(record["link"], "2026-12-18")])
