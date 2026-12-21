"""Narrow materiality check for freight-equipment trade actions."""
import re

_ACTION = re.compile(
    r"\b(?:anti[- ]?dumping(?: and countervailing)?|countervailing)\s+dut(?:y|ies)\b"
    r"|\b(?:commerce|customs|ustr|itc)\b.{0,45}\b(?:duty rates?|trade duties|import tariffs)\b"
    r"|\b(?:imposes?|raises?|lowers?|reinstates?|suspends?|removes?|extends?)\s+"
    r"(?:new\s+|additional\s+)?(?:import duties|import tariffs|customs duties)\b",
    re.I,
)
_EQUIPMENT = re.compile(
    r"\b(?:(?:van[- ]type|dry[- ]van|refrigerated|tractor[- ]|freight )\s*trailers?"
    r"|semi[- ]?trailers?|(?:domestic )?trailer manufacturing|intermodal chassis"
    r"|(?:shipping|intermodal|freight) containers?|railway tank cars?|railroad freight cars?)\b",
    re.I,
)


def is_freight_equipment_trade_action(headline):
    return bool(_ACTION.search(headline) and _EQUIPMENT.search(headline))


def commerce_case_items(payload, spec):
    """Read ITA's dated Recent Case Announcements cards, not link captions."""
    from datetime import datetime
    from urllib.parse import urljoin, urlsplit

    from bs4 import BeautifulSoup

    items = {}
    for card in BeautifulSoup(payload, "html.parser").select(".ita-static-cards"):
        heading = card.select_one(".ita-static-cards__title")
        date = card.select_one(".ita-static-cards__summary")
        link = card.select_one("a.ita-cta-button[href]")
        if not heading or not date or not link:
            continue
        source = spec["url"]
        url = urljoin(source, link["href"])
        parsed = urlsplit(url)
        if (parsed.scheme != "https" or parsed.netloc != urlsplit(source).netloc
                or not parsed.path or parsed.path == urlsplit(source).path):
            continue
        title = " ".join(heading.stripped_strings)
        if not title:
            continue
        try:
            published = datetime.strptime(date.get_text(" ", strip=True), "%B %d, %Y").date().isoformat()
        except ValueError:
            continue
        items[url] = {"title": title, "link": url, "source": source, "published": published}
    if not items:
        raise ValueError("No dated Commerce AD/CVD case announcements parsed")
    return list(items.values())[:100]
