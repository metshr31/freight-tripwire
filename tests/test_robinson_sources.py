import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import watcher
from primary import decorate, html_items


class RobinsonSourcesTests(unittest.TestCase):
    def setUp(self):
        self.cfg = dict(watcher.load_json(watcher.WATCHLIST_FILE, None),
                        ep724_enabled=False, port_operations_enabled=False)
        registry = watcher.load_json(watcher.BASE / self.cfg["primary_sources_file"], None)
        self.specs = {row["id"]: row for row in registry["sources"]
                      if row["company"] == "C.H. Robinson"}
        self.blog = self.specs["c-h-robinson-blog"]
        self.news = self.specs["c-h-robinson-global-newsroom"]
        self.ir = self.specs["c-h-robinson-df033a34"]

    def test_scoped_blog_cards_and_need_for_explicit_source_time(self):
        html = """<main><section class="chrBlogs_headerBlogs">
        <a href="/en-US/resources/blog/2027-consumer-trends/">
         <div class="chrBlogs_blogCard__title">2027 consumer trends will challenge the responsiveness of supply chains</div>
         <div class="chrBlogs_blogCard__author__timing">2026-12-08 | 14 min read</div>
        </a>
        <a href="/en-US/resources/blog/how-to-prepare/"><div class="chrBlogs_blogCard__title">
        How to prepare your supply chain for holiday shipping</div></a>
        <a href="/en-us/resources/blog/all-blogs/">View all blogs</a></section>
        <a href="/en-us/resources/blog/not-a-blog-card/">Not a blog card</a></main>"""
        posts = decorate(html_items(html, self.blog), self.blog)
        self.assertEqual(len(posts), 2)
        self.assertTrue(posts[0]["link"].endswith("/2027-consumer-trends"))
        self.assertEqual(posts[0]["published"], "2026-12-08")
        self.assertIsNone(watcher.publication_timestamp(posts[0]["published"]))
        self.assertEqual(watcher.label_item(posts[0], self.cfg)[0], "P2")
        self.assertIsNone(watcher.label_item(posts[1], self.cfg))

    def test_newsroom_excludes_featured_cross_links_and_third_party_coverage(self):
        html = """<main>
        <a href="/en-us/about-us/newsroom/news/2025/old-pinned-story/">Pinned old story</a>
        <section class="nwr-ln-cards-container">
        <a href="/en-us/resources/blog/2027-consumer-trends/"><h2 class="title">Duplicate blog story</h2></a>
        <a href="https://example.org/en-us/about-us/newsroom/news/2026/external-coverage/">
        <h2 class="title">External news coverage should not get ingested</h2></a>
        <a href="/en-us/about-us/newsroom/news/2026/december-edge/">
        <div class="metadata"><span class="date">December 7, 2026</span></div>
        <h2 class="title">C.H. Robinson releases Edge Report: December freight market insights</h2>
        </a></section></main>"""
        posts = decorate(html_items(html, self.news), self.news)
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0]["published"], "December 7, 2026")
        self.assertEqual(watcher.label_item(posts[0], self.cfg)[0], "P2")

    def test_issuer_release_cross_post_deduplicates_after_quiet_baseline(self):
        pairs = [("primary:" + spec["id"], spec["url"], spec) for spec in (self.news, self.ir)]
        fresh = watcher.now()
        item_news = decorate([{"title":"C.H. Robinson Opens New Freight Terminal",
                               "link":self.news["url"] + "news/2026/new-terminal/",
                               "source":self.news["url"], "published":fresh}], self.news)[0]
        item_ir = decorate([{"title":"C.H. Robinson opens new freight terminal!",
                             "link":"https://investor.chrobinson.com/news/new-terminal",
                             "source":self.ir["url"], "published":fresh}], self.ir)[0]
        self.assertEqual(watcher.issuer_title_key(item_news), watcher.issuer_title_key(item_ir))
        self.assertNotEqual(watcher.item_key(item_news), watcher.item_key(item_ir))
        baseline = {**item_news, "title":"C.H. Robinson Opens Existing Freight Terminal",
                    "link":self.news["url"] + "news/2026/existing-terminal/"}
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with patch.multiple(watcher, STATE_FILE=root / "seen.json", HEALTH_FILE=root / "health.json",
                                LOG_FILE=root / "alerts.jsonl"), patch.object(
                watcher, "expanded_sources", return_value=pairs
            ), patch.object(watcher, "publish") as push, patch.object(
                watcher, "final_destination", side_effect=lambda link, _ua: link
            ):
                with patch.object(watcher, "collect_completed", return_value=[
                    (pairs[0], ([baseline], None)), (pairs[1], ([], None))
                ]):
                    self.assertEqual(watcher.run(self.cfg), 0)
                    push.assert_not_called()
                    self.assertFalse(watcher.LOG_FILE.exists())
                with patch.object(watcher, "collect_completed", return_value=[
                    (pairs[0], ([item_news], None)), (pairs[1], ([item_ir], None))
                ]):
                    self.assertEqual(watcher.run(self.cfg), 0)
                    push.assert_called_once()
                    records = [json.loads(line) for line in watcher.LOG_FILE.read_text().splitlines()]
                    self.assertEqual(len(records), 1)
                    self.assertEqual(records[0]["source"], self.news["url"])
