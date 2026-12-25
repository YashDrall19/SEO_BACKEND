"""Separate provider diagnostics from successful measurements, including v1 snapshots."""


def record(details, source, code, message, *, part="", warning=False):
    entry = {"source": source, "code": code, "message": str(message)[:1500]}
    if part:
        entry["part"] = part
    details.setdefault("warnings" if warning else "errors", []).append(entry)


def measurements(value, details, source, path=""):
    """Remove diagnostic fields even when nested inside Lighthouse audit objects."""
    if isinstance(value, list):
        return [measurements(item, details, source, path) for item in value]
    if not isinstance(value, dict):
        return value
    result = {}
    for key, item in value.items():
        part = f"{path}.{key}" if path else key
        if key in {
            "warnings",
            "warning",
            "runWarnings",
            "error",
            "errors",
            "errorMessage",
            "runtimeError",
        }:
            if not item or (
                key == "runtimeError"
                and isinstance(item, dict)
                and item.get("code") == "NO_ERROR"
            ):
                continue
            warning = key.lower().endswith(("warning", "warnings"))
            if key == "errors" and isinstance(item, dict):
                for subpart, message in item.items():
                    record(details, source, "request_failed", message, part=subpart)
            else:
                for message in item if isinstance(item, list) else [item]:
                    record(details, source, key, message, part=path, warning=warning)
        else:
            result[key] = measurements(item, details, source, part)
    return result
