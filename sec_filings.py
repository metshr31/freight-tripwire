"""Public issuer-specific EDGAR submissions, independent of the latest-filings feed."""
import json
import re
from urllib.parse import urlsplit

from freshness import timestamp

FORMS = {"8-K", "8-K/A", "10-K", "10-K/A", "10-Q", "10-Q/A", "NT 10-K", "NT 10-Q", "6-K", "6-K/A", "40-F", "40-F/A", "20-F", "20-F/A"}
CIK = re.compile(r"[0-9]{10}")
ACCESSION = re.compile(r"[0-9]{10}-[0-9]{2}-[0-9]{6}")


def sec_host(url):
    hostname = urlsplit(url).hostname or ""
    return hostname == "sec.gov" or hostname.endswith(".sec.gov")


def filing_cik(url):
    """Use the registrant CIK in an official filing-index path, not accession prefix."""
    u = urlsplit(url)
    if u.scheme != "https" or not sec_host(url):
        return None
    found = re.fullmatch(r"/Archives/edgar/data/([0-9]{1,10})/[0-9]{18}/[0-9]{10}-[0-9]{2}-[0-9]{6}-index\.html?", u.path, re.I)
    return found.group(1).zfill(10) if found else None


def issuer_sources(issuers):
    for issuer in issuers:
        cik, name = issuer.get("cik"), issuer.get("company")
        if not isinstance(cik, str) or not CIK.fullmatch(cik) or int(cik) == 0:
            raise ValueError("SEC issuer CIK must be ten digits and nonzero")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("SEC issuer needs a company name")
        url = f"https://data.sec.gov/submissions/CIK{cik}.json"
        yield f"sec:issuer:{cik}", url, {"company": name, "cik": cik, "role": "filings", "kind": "sec_submissions"}


def parse(payload, spec, url):
    doc = json.loads(payload)
    if str(doc.get("cik", "")).zfill(10) != spec["cik"]:
        raise ValueError("EDGAR submissions returned a different issuer CIK")
    recent = doc.get("filings", {}).get("recent", {})
    fields = ("form", "accessionNumber", "acceptanceDateTime")
    if not all(isinstance(recent.get(k), list) for k in fields) or len({len(recent[k]) for k in fields}) != 1:
        raise ValueError("EDGAR submissions fields missing or mismatched")
    entries = []
    for form, accession, accepted in zip(*(recent[k] for k in fields)):
        if form not in FORMS:
            continue
        published = timestamp(accepted)
        if not isinstance(accession, str) or not ACCESSION.fullmatch(accession) or not published:
            raise ValueError("EDGAR filing lacked a valid accession or acceptance timestamp")
        # Match the market-wide EDGAR Atom filing-index URL, so it keeps the
        # existing item key and is not alerted a second time from this feed.
        cik = int(spec["cik"])
        link = f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession.replace('-', '')}/{accession}-index.htm"
        entries.append({"title": f"{spec['company']}: SEC Form {form} filed",
                        "link": link, "published": published.isoformat(),
                        "source": url, "summary": "", "sec_issuer": spec["company"]})
    return entries
