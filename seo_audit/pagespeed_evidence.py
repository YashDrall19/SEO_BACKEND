"""Keep bounded, typed evidence from Lighthouse without copying raw HTML or traces."""

import math
from urllib.parse import urlsplit


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def public_location(value):
    if not isinstance(value, str):
        return ""
    try:
        url = urlsplit(value)
        if (
            url.scheme not in ("https", "http")
            or not url.hostname
            or url.username is not None
        ):
            return ""
        return url._replace(query="", fragment="").geturl()[:500]
    except ValueError:
        return ""


def _text(value):
    if (
        isinstance(value, str)
        and not any(char in value for char in "<>?#")
        and "://" not in value
    ):
        return " ".join(value.split())[:100]
    return ""


# The report needs the measured fields of an audit, not the arbitrary contents
# of a DOM node, source location, screenshot or JavaScript stack.
MEASURES = {
    "duration": ("Duration", "ms"),
    "wastedMs": ("Potential saving", "ms"),
    "wastedBytes": ("Potential saving", "bytes"),
    "transferSize": ("Transfer", "bytes"),
    "totalBytes": ("Size", "bytes"),
    "total": ("CPU time", "ms"),
    "scripting": ("Script execution", "ms"),
    "scriptParseCompile": ("Parse and compile", "ms"),
    "blockingTime": ("Blocking time", "ms"),
    "mainThreadTime": ("Main thread", "ms"),
    "requestCount": ("Requests", ""),
    "startTime": ("Start", "ms"),
    "score": ("Score", ""),
    "count": ("Count", ""),
    "wastedPercent": ("Unused", "%"),
}


def _rows(items, depth=0):
    if depth > 3 or not isinstance(items, list):
        return
    for row in items[:50]:
        if not isinstance(row, dict):
            continue
        label = next(
            (
                value
                for key in (
                    "groupLabel",
                    "label",
                    "phase",
                    "subpart",
                    "resourceType",
                    "name",
                    "protocol",
                    "statistic",
                    "failureReason",
                )
                if (value := _text(row.get(key)))
            ),
            "",
        )
        url = public_location(row.get("url"))
        metrics = {key: row[key] for key in MEASURES if number(row.get(key))}
        value = row.get("value")
        if (
            isinstance(value, dict)
            and value.get("type") == "numeric"
            and number(value.get("value"))
        ):
            metrics["count"] = value["value"]
        if (
            (metrics and (label or url or "duration" in metrics))
            or (url and row.get("protocol"))
            or (label and row.get("failureReason"))
        ):
            yield {"label": label, "url": url, "metrics": metrics}
        for child in (row, row.get("value"), row.get("subItems")):
            if isinstance(child, dict):
                yield from _rows(child.get("items"), depth + 1)


def evidence(audit):
    result = {}
    savings = audit.get("metricSavings")
    if isinstance(savings, dict):
        result["metricSavings"] = {
            key: savings[key]
            for key in ("FCP", "LCP", "TBT", "CLS", "INP")
            if number(savings.get(key)) and savings[key] > 0
        }
    details = audit.get("details")
    if not isinstance(details, dict):
        return result
    for key in ("overallSavingsMs", "overallSavingsBytes"):
        if number(details.get(key)) and details[key] > 0:
            result[key] = details[key]
    rows = []
    items = details.get("items")
    if details.get("type") == "checklist" and isinstance(items, dict):
        rows.extend(
            {
                "label": _text(item["label"]),
                "url": "",
                "metrics": {},
                "passed": item["value"],
            }
            for item in list(items.values())[:12]
            if isinstance(item, dict)
            and _text(item.get("label"))
            and isinstance(item.get("value"), bool)
        )
    for row in _rows(items):
        rows.append(row)
        if len(rows) == 12:
            break
    if rows:
        result["evidence"] = rows
    return result
