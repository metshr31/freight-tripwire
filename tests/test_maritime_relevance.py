"""Replay alerts through the production watcher with network and push mocked."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import watcher

FIXTURES = Path(__file__).with_name("fixtures")


def reported(title, summary="", *, name="gCaptain", source="https://gcaptain.com/feed/"):
    return {"title": title, "summary": summary, "source": source,
            "link": source.rstrip("/") + "/example", "discovery_category": "reported",
            "discovery_name": name, "published": watcher.now()}


class MaritimeRelevanceTests(unittest.TestCase):
    def setUp(self):
        self.cfg = watcher.load_json(watcher.WATCHLIST_FILE, None)
        self.off_topic = json.loads((FIXTURES / "maritime_false_alerts.json").read_text())

    def test_rejects_all_three_production_alerts(self):
        self.assertEqual(len(self.off_topic), 3)
        for item in self.off_topic:
            with self.subTest(title=item["title"]):
                self.assertIsNone(watcher.label_item(item, self.cfg))

    def test_not_a_nexus(self):
        cases = [
            reported("Maersk opens new container service", "The new route connects India and Jeddah. The company also serves Canada."),
            reported("Iranian shipping network faces new sanctions", "The U.S. Treasury expands sanctions affecting Iranian oil exports to China."),
            reported("Port opens new container service", "The company told us its new Asia-Europe container service starts Monday."),
            reported("Software vendor launches app for North American shippers", "The platform simplifies port operations and helps optimize capacity."),
            reported("Report launches with survey of North American freight", "The study discusses port capacity, cargo delays and possible changes."),
        ]
        for case in cases:
            with self.subTest(title=case["title"]):
                self.assertIsNone(watcher.label_item(case, self.cfg))

    def test_preserves_concrete_north_american_impact(self):
        cases = [
            reported("Port of Baltimore terminal closure halts cargo handling"),
            reported("Canadian port resumes container cargo operations in Vancouver"),
            reported("New container service links Manzanillo and Asia"),
            reported("Red Sea rerouting expands", "Ocean carriers canceled container sailings bound for U.S. East Coast ports."),
            reported("Researchers publish report; freight rates rose on U.S. import lanes",
                     "Spot freight rates rose 19% on North American import routes with reduced capacity."),
            reported("Port strike disrupts container operations in Montréal"),
        ]
        for case in cases:
            with self.subTest(title=case["title"]):
                self.assertIsNotNone(watcher.label_item(case, self.cfg))

    def test_official_and_regional_sources_unchanged(self):
        official = {"title":"Norfolk Southern new intermodal lane", "link":"https://nscorp.com/example",
                    "primary_company":"Norfolk Southern", "primary_role":"service"}
        self.assertIsNotNone(watcher.label_item(official, self.cfg))
        rail = reported("CSX rail service suspended", name="Railway Age", source="https://railwayage.com/")
        self.assertIsNotNone(watcher.label_item(rail, self.cfg))

    def test_full_watcher_rechecks_pending_and_pushes_only_eligible_items(self):
        source = ("discovery:maritime-executive", "https://maritime-executive.com/", False)
        passing = reported("Port of Baltimore terminal closure halts cargo handling")
        entries = [{**i, "published": watcher.now()} for i in self.off_topic]
        old_pending, *fresh_entries = entries
        label = ["P2", "gCaptain", "REPORTED NEWS — gCaptain"]
        cfg = {**self.cfg, "ep724_enabled":False, "port_operations_enabled":False}
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            state_file = path / "state.json"
            watcher.atomic_save(state_file, {"version":2, "seen":{
                watcher.item_key(old_pending): {"first_seen":watcher.now(), "status":"pending",
                                                "entry":old_pending, "label":label},
            }, "sources":{source[0]:{"seeded":True, "failures":0}}})
            with (patch.object(watcher, "STATE_FILE", state_file),
                  patch.object(watcher, "HEALTH_FILE", path / "health.json"),
                  patch.object(watcher, "LOG_FILE", path / "alerts.jsonl"),
                  patch.object(watcher, "expanded_sources", return_value=[source]),
                  patch.object(watcher, "collect_completed", return_value=iter([
                      (source, (fresh_entries + [passing], None))
                  ])),
                  patch.object(watcher, "final_destination", side_effect=lambda url, agent: url),
                  patch.object(watcher, "publish") as push):
                self.assertEqual(watcher.run(cfg), 0)
                push.assert_called_once()
                self.assertIn(passing["title"], push.call_args.args[1])
                self.assertEqual(len((path / "alerts.jsonl").read_text().splitlines()), 1)
                state = watcher.load_json(state_file, {})
                for item in entries:
                    self.assertEqual(state["seen"][watcher.item_key(item)]["status"], "ignored")
                self.assertFalse(state.get("research_items"), "Reported news must not enter the primary-source export")
