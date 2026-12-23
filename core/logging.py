"""Redact sensitive fields in console output, including formatted tracebacks."""

import logging
import re


class SensitiveDataFilter(logging.Filter):
    PATTERNS = (
        (
            re.compile(r"((?:set-)?cookie['\"]?\s*[:=]\s*)[^\r\n]+", re.IGNORECASE),
            r"\1[REDACTED]",
        ),
        (re.compile(r"(Bearer\s+)[\w.=+-]+", re.IGNORECASE), r"\1[REDACTED]"),
        (
            re.compile(r"((?:rediss?|mysql|mariadb)://)[^/\s@]+@", re.IGNORECASE),
            r"\1[REDACTED]@",
        ),
        (re.compile(r"sk-[\w-]{12,}|gAAAA[\w=-]{20,}"), "[REDACTED]"),
        (
            re.compile(
                r"""((?:password|secret|token|api_key|authorization|otp_code|refresh|access|rankpilot_session|rankpilot_csrf)"""
                r"""['"]?\s*[:=]\s*)(?:"[^"\n]*"|'[^'\n]*'|[^'",&\s;}]+)""",
                re.IGNORECASE,
            ),
            r"\1[REDACTED]",
        ),
    )

    @classmethod
    def redact(cls, message):
        for pattern, replacement in cls.PATTERNS:
            message = pattern.sub(replacement, message)
        return message

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = self.redact(record.getMessage())
        record.args = ()
        return True


class RedactingFormatter(logging.Formatter):
    def format(self, record):
        return SensitiveDataFilter.redact(super().format(record))
