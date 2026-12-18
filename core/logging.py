"""Logging filters to prevent secrets, JWTs, and API keys from leaking to logs."""

import logging
import re


class SensitiveDataFilter(logging.Filter):
    """Masks bearer tokens, Fernet ciphertexts, and common API key/password patterns."""

    PATTERNS = (
        (re.compile(r"(Bearer\s+)[A-Za-z0-9\-_\.=]+", re.IGNORECASE), r"\1[REDACTED]"),
        (re.compile(r"(sk-[A-Za-z0-9\-_]{12,})"), "[REDACTED_API_KEY]"),
        (re.compile(r"(sk-ant-[A-Za-z0-9\-_]{12,})"), "[REDACTED_API_KEY]"),
        (re.compile(r"(gAAAAA[A-Za-z0-9\-_=]{20,})"), "[REDACTED_ENCRYPTED_SECRET]"),
        (
            re.compile(
                r"((?:password|secret|token|api_key|webhook_secret)\s*[:=]\s*['\"]?)([^'\",\s}]+)",
                re.IGNORECASE,
            ),
            r"\1[REDACTED]",
        ),
    )

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        for pattern, replacement in self.PATTERNS:
            msg = pattern.sub(replacement, msg)
        record.msg = msg
        record.args = ()
        return True
