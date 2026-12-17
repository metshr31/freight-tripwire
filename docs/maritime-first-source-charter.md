# North American maritime first-source intelligence — engineering charter
Status: proposed implementation on isolated branch; production remains unchanged.
Owner objective: discover commercially material North American maritime developments before competing press, without sacrificing evidence quality.

## Scope and editorial rules
US (including Alaska/Hawaii), Canada, Mexico and commercially relevant North American container gateways; exclude overseas-only events. Cover all relevant ocean carriers (MSC, Maersk, Hapag-Lloyd, CMA CGM, COSCO, OOCL, Evergreen, ONE, HMM, Yang Ming, ZIM, Wan Hai, SM Line, Matson, Seaboard, Crowley, TOTE and others), alliances, port authorities (including board agendas/minutes/leases), individual terminals, NVOCCs, forwarders (including myKN), labor, and relevant regulators. Inspect regional advisories, original documents, PDFs, schedules, rotations, operational bulletins, English/French/Spanish. Exclude FreightWaves/SONAR including leads. Prioritize original sources; do not wait for rival press. Never claim exclusivity from incomplete searches.

## P0: repair and validate readers
Audit current main watchlist, primary sources, health, quarantine, alerts, research export and scheduler; pin baseline commit. Seven carrier discovery endpoints previously recorded quarantined (MSC, CMA CGM, COSCO, Hapag-Lloyd, HMM, Yang Ming, Evergreen); Maersk/ZIM intermittent; validate all alternatives including ONE/OOCL. Candidate URLs (not proven):
- MSC https://www.msc.com/Newsroom/Customer%20advisories
- CMA CGM https://www.cma-cgm.com/local/united-states/all-news
- COSCO https://support.cosco-usa.com/support/home
- Hapag-Lloyd https://www.hapag-lloyd.com/en/services-information/offices-localinfo/north-america/usa/local-info/local-news.html
- Yang Ming https://e-solution.yangming.com/News/press_release/PressRelease.aspx?BulletinType=Notice
- Evergreen https://www.evergreen-shipping.us/jsp/newsarchive.jsp
- HMM https://www.hmm21.com/company/newsList.do
- OOCL https://www.oocl.com/usa/eng/Pages/default.aspx
- ONE https://www.one-line.com/en/local-information/us
- Kuehne+Nagel https://mykn.kuehne-nagel.com/news/seanews
- DHL https://www.dhl.com/us-en/home/global-forwarding/help-center/global-service-alerts.html
- PNCT https://www.pnct.net/
Prefer documented public structured feeds, then dedicated HTML extraction, browser rendering if necessary and permitted, alternate official sources. Verify actual individual dated records, canonical links and content in production-equivalent environment, not homepage status. Preserve quarantine protections until successful repeated probes.

## P0: FMC
Locate and validate official public docket/reading room, agreements and enforcement indexes, starting https://www.fmc.gov/ , https://www2.fmc.gov/readingroom/ , https://www.fmc.gov/proceedings/ , https://www.federalregister.gov/agencies/federal-maritime-commission . Track new docket/agreement IDs, new or materially revised documents within existing proceedings, public complaints, substantive responses/exhibits/decisions, settlements, enforcement and carrier/terminal agreement amendments. Retrieve underlying PDFs and direct URLs; record dates and first observed separately, parties, allegations vs findings, amounts where disclosed, port nexus, page-specific supporting quotes in editorial analysis. No confidential complaint access claims. Do not wait for Federal Register when original public document available. Exclude routine procedure unless material.

## P0: geography and freshness
Extend North American material nexus screening to official maritime sources, not merely global press. Use actual article/notice body or relevant document evidence, not publisher identity. Do not suppress legitimate cross-border cases or unrelated nonmaritime modes. Existing verified-news two-hour exact timestamp rule remains intact until explicitly approved changes; design separate auditable newly observed date-only material lead lane, baseline quietly, dedup by canonical document ID/content fingerprint; first observation is not publication time. Recover meaningful late-indexed notices using rolling 24h overlap where possible.

## P1: expansion and silent changes
Build source inventory by carrier/port/terminal/forwarder/NVOCC and local geography; test original advisory archive extraction and PDF handling. Store normalized ordered port calls, service/alias, terminals, frequency, vessel capacity/deployment and effective dates; compare snapshots, detect added/dropped/reordered calls, frequency and terminal changes; distinguish routine substitutions, renaming and formatting. Quantify nominal TEU only with evidence, not port throughput. Identify gross versus net changes, winners/losers and commercial implications in downstream research.

## Feedback and QA
Every known material miss from Gemini, ChatGPT or Dorothy becomes a tracked case with evidence: missing source, parser/access failure, freshness, geographic/materiality filtering, scheduling, dedup or unknown. Maintain first publication/observation/delivery/earliest located competing coverage times only as evidenced. Compare detection latency and lead time; never fabricate. Record source coverage and health by endpoint, access method, actual records and repeated probes. Preserve current working trucking, intermodal, regulatory, SEC, EP724, port-data, scheduler and notification paths. Target all 11 major carriers, all three alliances, all seven quarantined sources repaired/replaced, zero known overseas-only false alerts and no regressions in tests; report gaps honestly. Do not claim operational until repeated production-equivalent evidence. Test fixtures for FMC new/updated docket, date-only lead, quiet baseline, duplicate and revised advisories, North America/overseas negatives, rotations, parser failures, existing exclusions, all current unit tests and scheduler tests. Isolate implementation in branches; independent review and explicit approval before merging/deploying, no live push tests or credentials/schedule changes without authorization.
