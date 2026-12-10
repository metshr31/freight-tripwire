"""Conservative push eligibility for global maritime discovery feeds.

A publisher, a watched carrier, or a U.S. dateline is not a freight nexus.
Check article text, never the URL or publisher identity as geographic evidence.
"""
import re
from urllib.parse import urlsplit

GLOBAL_PUBLISHERS = {"gcaptain.com", "maritime-executive.com", "theloadstar.com"}
GLOBAL_NAMES = {"gcaptain", "maritime executive", "the loadstar", "loadstar"}
NORTH_AMERICA = re.compile(
    r"(?<!\w)(?:north america(?:n)?|united states|u\.s\.?|u\.?s\.?a\.?|(?-i:US)|canad(?:a|ian)|"
    r"m[eé]xic(?:o|an)|usmca|transpacific\s+(?:eastbound|westbound)|"
    r"los angeles|long beach|oakland|tacoma|seattle|houston|mobile bay|"
    r"new orleans|galveston|savannah|charleston|norfolk|hampton roads|"
    r"baltimore|philadelphia|new york|new jersey|newark|jacksonville|miami|"
    r"port everglades|tampa(?: bay)?|boston|portland,?\s+(?:oregon|maine)|"
    r"vancouver|prince rupert|montr[eé]al|halifax|saint john|qu[eé]bec|"
    r"l[aá]zaro c[aá]rdenas|manzanillo|altamira|veracruz|ensenada|"
    r"coatzacoalcos|salina cruz|port of (?:wilmington|mobile|hilo|honolulu)|"
    r"(?:u\.?s\.?|canadian|mexican)\s+(?:east|west|gulf)\s+coast)(?!\w)", re.I,
)
# An agency name alone is not evidence that its action changes regional freight.
AGENCY_NAME = re.compile(
    r"\b(?:u\.?s\.?|united states)\s+(?:treasury|navy|coast guard|state department)\b",
    re.I,
)

COMMERCIAL = re.compile(
    r"\b(?:container(?:ized|ised|s)?|teus?|freight|cargo|carloads?|"
    r"intermodal|drayage|shippers?|shipments?|port calls?|berths?|"
    r"marine terminals?|container terminals?|gate hours?|port operations|"
    r"ocean carriers?|shipping lanes?|vessel calls?|longshore|dockworkers?|"
    r"import(?:er|s|ed)?|export(?:er|s|ed)?|trade lanes?|rail ramps?)\b",
    re.I,
)
CHANGE = re.compile(
    r"\b(?:clos(?:e[sd]?|ing|ure[s]?)|reopen\w*|halt\w*|suspend\w*|"
    r"suspension\w*|resum\w*|divert\w*|rerout\w*|"
    r"cancel\w*|blank sailings?|disrupt\w*|congest\w*|"
    r"backlogs?|delay\w*|dwell|strike\w*|lockout\w*|stoppages?|"
    r"embargo\w*|tariffs?|surcharges?|sanctions?|"
    r"(?:spot|ocean|freight|shipping) rates?|rate (?:cuts?|hikes?|increases?|decreases?)|"
    r"(?:cargo|freight|container|rail|port) volumes?|throughput|"
    r"capacity|new (?:(?:container|ocean|shipping|rail) )?(?:service|lane|route|terminal|berth|port call)|"
    r"(?:adds?|drops?|skips?|loses?|restores?) [^.?!;]{0,45}(?:service|call|sailing|berth|rail|lane)s?|"
    r"terminal expansion|(?:terminal|port|rail) (?:lease|concession|acquisition)|"
    r"gate (?:changes?|restrictions?|closures?)|"
    r"(?:proposed|final|new) (?:rule|regulation|inspection requirement)s?)\b",
    re.I,
)
PROMOTION = re.compile(
    r"\b(?:dry[ -]dock(?:ing)?|saas|(?:app|software|platform|product) (?:launch|release)|"
    r"(?:launches|unveils|introduces|new)\b[^.?!;]{0,65}\b(?:app|software|platform|tool)|"
    r"(?:launch(?:es)?|releases?|publishes?|unveils?)\b[^.?!;]{0,60}\b(?:report|study|white paper))\b",
    re.I,
)
HARD_IMPACT = re.compile(
    r"\b(?:(?:service|terminal|port|berth|gate|sailings?|vessel calls?)\s+"
    r"(?:were? |was |is |will be )?(?:closed|suspended|canceled|cancelled|rerouted|diverted)|"
    r"(?:vessels?|cargo|ships?|sailings?|containers?)\s+(?:were? |was |will be )?(?:diverted|rerouted|delayed|canceled|cancelled)|"
    r"(?:new|adds?|begins?) [^.?!;]{0,30}(?:container service|port calls?|shipping lane)|"
    r"(?:freight|spot|ocean|shipping) rates?\s+(?:rose|fell|jumped|doubled|increased|decreased)|"
    r"(?:cargo|container|freight) volumes?\s+(?:rose|fell|doubled|increased|decreased)|"
    r"(?:imposed|imposes|adopts|adopted) [^.?!;]{0,30}(?:tariff|surcharge|restrictions?|inspection requirements?))\b",
    re.I,
)


def is_global_maritime_report(entry):
    """Scope this rule to global maritime news discovery, not official sources."""
    if entry.get("discovery_category") != "reported":
        return False
    domains = {
        (urlsplit(entry.get(key) or "").hostname or "").removeprefix("www.")
        for key in ("source", "link")
    }
    return bool(domains & GLOBAL_PUBLISHERS or
                (entry.get("discovery_name") or "").casefold() in GLOBAL_NAMES)


def has_global_maritime_nexus(entry):
    """Does the supplied article text show a concrete regional freight change?"""
    title = entry.get("title") or ""
    summary = entry.get("summary") or ""
    promotion = bool(PROMOTION.search(title) or PROMOTION.search(summary[:350]))
    # Split at sentence boundaries, but not internal periods in abbreviations
    # like U.S. Combine geography, freight and change within the same sentence;
    # adjacent stories, unrelated background and publisher locations don't count.
    excerpts = (title, *re.split(r"(?<=[!?;])\s+|(?<!\b[A-Z])(?<=\.)\s+", summary))
    for excerpt in excerpts:
        if (NORTH_AMERICA.search(AGENCY_NAME.sub("", excerpt)) and COMMERCIAL.search(excerpt)
                and (HARD_IMPACT if promotion else CHANGE).search(excerpt)):
            return True
    return False
