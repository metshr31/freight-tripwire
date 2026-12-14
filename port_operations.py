"""Daily operational signals from The Dwell; original port reports remain authoritative."""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
import json, re, math

SOURCES = {
    "rail": "https://the-dwell.com/api/v1/series/boxdwell/rail-dwell-la-long-beach.json",
    "imports": "https://the-dwell.com/api/v1/series/boxdwell/los-angeles-import-containers.json",
}
TZ = ZoneInfo("America/Los_Angeles")
MAX_REPORT_AGE = 5

def count(value):
    m = re.fullmatch(r"\s*([0-9][0-9,]*)(?:\s+boxes)?\s*", str(value))
    if not m:
        raise ValueError("Unrecognized container count")
    return int(m.group(1).replace(",", ""))

def pct(value):
    n = float(str(value).strip().removesuffix("%"))
    if not math.isfinite(n) or not 0 <= n <= 100:
        raise ValueError("Invalid percentage")
    return n

REQUIRED = {"rail": ("Los Angeles", "Long Beach"), "imports": ("Los Angeles / all imports",)}
REFERENCES = {
    "rail": {
        "Los Angeles": "https://portoflosangeles.org/business/operations",
        "Long Beach": "https://polb.com/cargo-nav/port-operations#rail-dwell-data",
    },
    "imports": {"Los Angeles": "https://portoflosangeles.org/business/operations"},
}


def add(out, day, name, total, aged, share=None, share_basis=None):
    if not 0 <= aged <= total or total <= 0:
        raise ValueError("Invalid container counts for " + name)
    metrics = {"waiting": total, "aged": aged, "share": 100 * aged / total}
    if share is not None and abs(metrics["share"] - pct(share)) > 0.15:
        raise ValueError("Count/share mismatch for " + name)
    if share_basis:
        metrics["share_basis"] = share_basis
    current = out.setdefault(day, {}).setdefault(name, {})
    if any(key in current and current[key] != value for key, value in metrics.items()
           if key in ("waiting", "aged")):
        raise ValueError("Conflicting counts for " + name + " on " + day)
    current.update(metrics)


def report_date(value):
    return datetime.strptime(value, "%b %d, %Y").date().isoformat()


def iso_date(value):
    return date.fromisoformat(value).isoformat()


def heading(value):
    return " ".join(value.strip().casefold().replace("–", "-").split())


def position(table, *names, required=True):
    accepted = {heading(name) for name in names}
    columns = [i for i, value in enumerate(table["columns"]) if heading(value) in accepted]
    if len(columns) == 1:
        return columns[0]
    if not columns and not required:
        return None
    raise ValueError("Missing or ambiguous column: " + " / ".join(names))


def cell(row, index):
    if index is None or index >= len(row) or row[index] is None or str(row[index]).strip() == "":
        raise ValueError("Missing value in dated port report")
    return row[index]


def count_columns(t, total_names, share_names=("9+ share",)):
    return (position(t, *total_names), position(t, "9+ days", "At 9+ days"),
            position(t, *share_names))


def read_counts(out, day, name, row, columns, share_basis=None):
    total, aged, share = (cell(row, i) for i in columns)
    add(out, day, name, count(total), count(aged), share, share_basis)


def rail_tables(d, out):
    for t in d.get("tables", []):
        caption = t.get("caption") or ""
        total_names = ("Waiting for rail", "Waiting for on-dock rail", "Awaiting on-dock rail")
        history = re.match(r"Last four weeks, Port of (Los Angeles|Long Beach):", caption)
        detailed = re.match(r"By (terminal|railroad), Port of (Los Angeles|Long Beach) \(report of ([^)]+)\)", caption)
        if caption == "Each port's latest report":
            port_i, day_i = position(t, "Port"), position(t, "Report date")
            columns = count_columns(t, total_names)
            for row in t["rows"]:
                name = cell(row, port_i)
                if name not in REQUIRED["rail"]:
                    continue
                # The feed envelope and the other port's date never date this row.
                read_counts(out, report_date(cell(row, day_i)), name, row, columns)
        elif history:
            port = history[1]
            day_i = position(t, "Report date")
            columns = count_columns(t, total_names)
            carriers = [
                (carrier, position(t, current, legacy, required=False), heading(current))
                for carrier, current, legacy in (
                    ("BNSF", "BNSF at 9+ (share of BNSF)", "BNSF 9+ days"),
                    ("Union Pacific", "Union Pacific at 9+ (share of UP)", "Union Pacific 9+ days"),
                )
            ]
            for row in t["rows"]:
                day = report_date(cell(row, day_i))
                read_counts(out, day, port, row, columns)
                for carrier, i, explicit in carriers:
                    if i is None or i >= len(row) or not isinstance(row[i], str):
                        continue
                    match = re.fullmatch(r"([\d,]+)\s+\(([\d.]+)%\)", row[i].strip())
                    if not match:
                        continue
                    metric = {"aged": count(match[1]), "share": pct(match[2])}
                    if heading(t["columns"][i]) == explicit:
                        metric["share_basis"] = "railroad"
                    out[day].setdefault(port + " / " + carrier, {}).update(metric)
        elif detailed:
            kind, port, raw_day = detailed.groups()
            day = report_date(raw_day)
            name_i = position(t, kind)
            shares = ("9+ share",) if kind == "terminal" else ("9+ share of that railroad's containers",)
            columns = count_columns(t, total_names, shares)
            for row in t["rows"]:
                name = cell(row, name_i).strip()
                if name.casefold() in {"total", "all terminals"}:
                    continue
                total, aged = count(cell(row, columns[0])), count(cell(row, columns[1]))
                if total == aged == 0:
                    continue
                entity = port + " / " + ("terminal " if kind == "terminal" else "") + name
                read_counts(out, day, entity, row, columns, "railroad" if kind == "railroad" else None)
        # The same-date comparison and railroad-wide terminal-hours tables
        # are distinct products, not additional port observations.


def series_points(s, parse_value):
    result = {}
    for p in s["points"]:
        day, value = iso_date(p["date"]), parse_value(p["value"])
        if day in result and result[day] != value:
            raise ValueError("Conflicting series values on " + day)
        result[day] = value
    return result


def imports_tables(d, out):
    name = REQUIRED["imports"][0]
    total_names = ("Import boxes on terminal", "All import containers")
    for t in d.get("tables", []):
        heads = {heading(k) for k in t["columns"]}
        if "report date" not in heads or not heads.intersection(map(heading, total_names)):
            continue
        day_i = position(t, "Report date")
        columns = count_columns(t, total_names)
        for row in t["rows"]:
            read_counts(out, report_date(cell(row, day_i)), name, row, columns)
    counts = {}
    for s in d.get("aux_series", []):
        label = s.get("label")
        if label not in ("All import containers", "At 9+ days"):
            continue
        if s.get("unit") != "containers" or label in counts:
            raise ValueError("Unexpected import count series")
        counts[label] = series_points(s, count)
    all_imports = counts.get("All import containers", {})
    aged = counts.get("At 9+ days", {})
    # Take exact date intersections only; a missing count is never zero.
    for day in all_imports.keys() & aged.keys():
        add(out, day, name, all_imports[day], aged[day])


def parse(kind, payload):
    d = json.loads(payload) if isinstance(payload, (str, bytes)) else payload
    if not isinstance(d.get("source"), str) or not d["source"].strip():
        raise ValueError("Missing source attribution")
    through = iso_date(d["data_through"])
    out = {}
    if kind == "rail":
        rail_tables(d, out)
    elif kind == "imports":
        imports_tables(d, out)
    else:
        raise ValueError("Unknown reader")
    for s in d.get("series", []):
        label = s.get("label")
        if kind == "rail" and label not in REQUIRED["rail"]:
            continue
        if kind == "imports" and label != "9+ day share":
            continue
        name = label if kind == "rail" else REQUIRED["imports"][0]
        if s.get("unit") != "percent":
            raise ValueError("Unexpected series unit")
        for day, share in series_points(s, pct).items():
            observation = out.setdefault(day, {}).setdefault(name, {})
            if "waiting" in observation and abs(observation["share"] - share) > 0.15:
                raise ValueError("Date-aligned count and share mismatch for " + name)
            observation.setdefault("share", share)
    for name in REQUIRED[kind]:
        if not any("waiting" in entities.get(name, {}) for entities in out.values()):
            raise ValueError("Missing counts for " + name)
    if any(day > through for day in out):
        raise ValueError("Observation newer than source data_through")
    return out, through, d["source"]


def latest_dates(history, metric):
    out = {}
    for day, observations in sorted(history.items()):
        for name, obs in observations.items():
            if metric in obs:
                out[name] = day
    return out


def signals(history, current_day, name):
    current=history[current_day][name]
    day=date.fromisoformat(current_day)
    results=[]
    for metric, days, threshold in [("waiting",1,15),("waiting",7,25),("aged",7,20),("share",7,5)]:
        # Allow comparison 6–10 days ago for weekly reports; never call it exactly 7 days.
        choices=[]
        for old, entities in history.items():
            delta=(day-date.fromisoformat(old)).days
            if (delta==1 if days==1 else 6<=delta<=10) and metric in entities.get(name,{}) and metric in current:
                if metric == "share" and current.get("share_basis") != entities[name].get("share_basis"):
                    continue
                choices.append((abs(delta-days),old,entities[name][metric]))
        if not choices: continue
        _, old, before=min(choices)
        after=current[metric]
        if metric!="share" and before<100: continue
        change=after-before if metric=="share" else 100*(after-before)/before
        if abs(change)>=threshold:
            results.append(f"{metric}: {before:,.1f} → {after:,.1f} ({change:+.1f}{' percentage points' if metric=='share' else '%'}) vs {old}")
    return results

def run(state, fetch, publish, log, dry_run=False, at=None):
    now = at or datetime.now(TZ)
    today = now.astimezone(TZ).date()
    root = state.setdefault("port_operations", {})
    for kind, url in SOURCES.items():
        h = root.setdefault(kind, {"history": {}, "alerted": {}})
        if h.get("last_attempt_day") == today.isoformat():
            continue
        # Retry fetch failures and partially stale reports on later scans.
        if h.get("retry_after", 0) > now.timestamp():
            continue
        h["reference_urls"] = REFERENCES[kind]
        try:
            observations, through, source = parse(kind, fetch(url, timeout=15, attempts=1))
            if date.fromisoformat(through) > today:
                raise ValueError("Source data stale or future-dated: " + through)

            counted = latest_dates(observations, "waiting")
            report_dates = {name: counted[name] for name in REQUIRED[kind]}
            stale = [name for name, day in report_dates.items()
                     if (today - date.fromisoformat(day)).days > MAX_REPORT_AGE]
            history = {day: entities.copy() for day, entities in h["history"].items()}
            initial = not history
            previous = latest_dates(history, "aged")
            for day, entities in observations.items():
                by_name = history.setdefault(day, {})
                for name, metrics in entities.items():
                    # A newer scrape's share-only historical series cannot
                    # overwrite the dated count/share trio from a port report.
                    if "waiting" in by_name.get(name, {}) and "waiting" not in metrics:
                        continue
                    by_name[name] = dict(metrics)
            cutoff = (today - timedelta(days=120)).isoformat()
            history = {day: entities for day, entities in history.items() if day >= cutoff}

            if not initial:
                lines, keys, alert_days, ports = [], [], [], set()
                for name, day in sorted(latest_dates(observations, "aged").items()):
                    parent = name.split(" / ", 1)[0] if kind == "rail" else name
                    if (parent in stale or day <= previous.get(name, "")
                            or (today - date.fromisoformat(day)).days > MAX_REPORT_AGE):
                        continue
                    key = name + "|" + day
                    if key in h["alerted"]:
                        continue
                    changes = signals(history, day, name)
                    if changes:
                        lines.append(name + " (" + day + "): " + "; ".join(changes))
                        keys.append(key)
                        alert_days.append(day)
                        ports.add(parent if kind == "rail" else "Los Angeles")
                if lines:
                    title = "DATA ALERT | " + ("LA/LB rail dwell" if kind == "rail" else "LA import dwell")
                    message = ("Operational change, not a confirmed cause. Source: " + source + " via The Dwell.\n"
                               + "\n".join(lines))
                    message += "\nOriginal port reports: " + " | ".join(REFERENCES[kind][port] for port in sorted(ports))
                    if not dry_run:
                        publish(title, message, url, priority=3)
                        log({"title": title, "source": url, "link": url,
                             "published": max(alert_days), "summary": message},
                            ("DATA", "Port operations", "The Dwell; verify original port reports"))
                    for key in keys:
                        h["alerted"][key] = today.isoformat()

            h["history"] = history
            h["alerted"] = {key: day for key, day in h["alerted"].items() if day >= cutoff}
            h.update(data_through=through, latest_count_report_dates=report_dates, stale_series=stale,
                     last_parse_success=now.isoformat(),
                     coverage="stale" if len(stale) == len(report_dates) else "partial" if stale else "current")
            if len(stale) < len(report_dates):
                h["last_success"] = now.isoformat()
            if stale:
                h.update(error="Source data stale: " + ", ".join(f"{name} {report_dates[name]}" for name in stale),
                         retry_after=now.timestamp() + 3600)
            else:
                h.update(last_attempt_day=today.isoformat(), error="", retry_after=0)
        except Exception as exc:
            h.update(coverage="unavailable", error=str(exc)[:260], retry_after=now.timestamp() + 3600)
    return {k: {x: v for x, v in h.items() if x not in ("history", "alerted")} for k, h in root.items()}
