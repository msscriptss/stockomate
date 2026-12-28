import logging
import re

_secrets = set()
_TOKEN_FIELD = re.compile(r"((?:request_token|access_token)['\"]?\s*[=:]\s*['\"]?)[^\s&'\",}]+")


def hide_from_logs(secret: str):
    """Blank out this value wherever it appears in later log lines."""
    if secret:
        _secrets.add(secret)


class RedactingFormatter(logging.Formatter):
    """Removes tokens from the finished line, including error text and tracebacks."""

    def format(self, record):
        line = super().format(record)
        for secret in _secrets:
            line = line.replace(secret, "[hidden]")
        return _TOKEN_FIELD.sub(r"\1[hidden]", line)
