import json
from copy import deepcopy
import unittest
from unittest.mock import patch

import watcher
from freshness import publication_from_page, verdict


class TQLSourceTests(unittest.TestCase):
    def setUp(self):
        self.cfg = dict(watcher.load_json(watcher.WATCHLIST_FILE, None),
                        ep724_enabled=False, port_operations_enabled=False,
                        aar_release_alerts_enabled=False)
        sources = watcher.load_json(watcher.BASE / self.cfg["primary_sources_file"], None)
        self.spec = next(r for r in sources["sources"] if r["id"] == "tql-press-releases")
        self.source = ("primary:" + self.spec["id"], self.spec["url"], self.spec)
        self.link = self.spec["url"] + "/freight-terminal"

    def test_collect_latest_with_explicit_detail_date_and_skip_spotlight(self):
        listing = """
        <main><section class="featured-articles">
        <div class="featured-article"><a href="/about-us/press-releases/old">Historical spotlight release</a></div>
        <div class="most-recent"><div class="recent-article-content"><strong>
          <a href="/about-us/press-releases/freight-terminal">TQL opens new freight terminal</a>
        </strong></div></div></section>
        <div class="post"><div class="text-holder"><time datetime="2026-10-01"></time>
        <strong class="title"><a href="/about-us/press-releases/archive">Archived freight announcement</a></strong>
        </div></div><div class="post"><div class="text-holder"><strong class="title">
        <a href="https://example.net/about-us/press-releases/fake">Not an official TQL press release</a>
        </strong></div></div></main>
        """
        detail = '<script type="application/ld+json">' + json.dumps({
            "@type": "BlogPosting", "url": self.link, "datePublished": "2026-12-09",
            "dateModified": "2026-12-11T12:30:00Z",
        }) + '</script>'
        with patch.object(watcher, "fetch", side_effect=[listing, detail]) as fetch:
            items, error = watcher.collect_source(self.source)
        self.assertIsNone(error)
        self.assertEqual(fetch.call_count, 2)
        self.assertEqual([item["link"] for item in items], [self.link, self.spec["url"] + "/archive"])
        self.assertEqual([item["published"] for item in items], ["2026-12-09", "2026-10-01"])
        self.assertIsNone(publication_from_page(detail, self.link))
        self.assertEqual(verdict(items[0]), "unverified_publication_time")

    def test_observed_date_only_release_is_retained_without_a_push(self):
        release = {"title": "TQL opens new freight terminal", "link": self.link,
                   "published": "2026-12-09", "source": self.spec["url"],
                   "primary_company": "Total Quality Logistics", "primary_role": "news",
                   "source_material_headline": True}
        state = {"version": 2, "seen": {}, "sources": {}}
        writes = {}
        def read(path, default):
            return state if path == watcher.STATE_FILE else default
        def save(path, data):
            writes[path] = deepcopy(data)
        scans = [[(self.source, ([], None))], [(self.source, ([release], None))],
                 [(self.source, ([], None))]]
        with patch.object(watcher, "load_json", side_effect=read), patch.object(
            watcher, "expanded_sources", return_value=[self.source]
        ), patch.object(watcher, "atomic_save", side_effect=save), patch.object(
            watcher, "collect_completed", side_effect=scans
        ), patch.object(watcher, "fetch", return_value=""), patch.object(watcher, "publish") as push:
            for _ in range(3):
                self.assertEqual(watcher.run(self.cfg), 0)
            push.assert_not_called()
        item = writes[watcher.HEALTH_FILE]["sources"][self.source[0]]["observed_releases"][0]
        self.assertEqual((item["title"], item["link"], item["published"]),
                         (release["title"], self.link, "2026-12-09"))
