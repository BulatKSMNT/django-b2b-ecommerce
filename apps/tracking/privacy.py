"""One URL policy for page visits, product views, events and lead attribution."""
import re
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit, urlunsplit


SENSITIVE_PARAM = re.compile(r"email|phone|token|password|passwd|secret|key|session|auth", re.I)
RESET_PATH = re.compile(r"(/accounts/reset/)[^/]+/[^/]+(?=/|$)", re.I)
PRIVATE_PATHS = ("/accounts/reset/", "/accounts/password_reset/", "/accounts/password_change/")


def is_private_path(path):
    return unquote(path or "").lower().startswith(PRIVATE_PATHS)


def sanitize_query_string(query, *, _depth=0):
    try:
        pairs = parse_qsl(query or "", keep_blank_values=True, max_num_fields=1000)
    except ValueError:
        return ""
    cleaned = []
    for key, value in pairs:
        if SENSITIVE_PARAM.search(key) or RESET_PATH.search(unquote(value)):
            value = "[redacted]"
        elif value.startswith(("/", "http://", "https://")):
            value = sanitize_url(value, _depth=_depth + 1) if _depth < 3 else "[redacted]"
        cleaned.append((key, value))
    return urlencode(cleaned)


def sanitize_url(value, *, _depth=0):
    try:
        parts = urlsplit(value or "")
        # Drop credentials and fragments; neither is useful for attribution.
        host = parts.netloc.rsplit("@", 1)[-1]
        path = RESET_PATH.sub(r"\1[redacted]", unquote(parts.path))
        return urlunsplit((parts.scheme, host, path, sanitize_query_string(parts.query, _depth=_depth), ""))
    except (ValueError, TypeError):
        return ""


def sanitize_metadata(value):
    if isinstance(value, dict):
        return {key: ("[redacted]" if SENSITIVE_PARAM.search(key) else sanitize_metadata(item))
                for key, item in value.items()}
    if isinstance(value, list):
        return [sanitize_metadata(item) for item in value]
    if isinstance(value, str) and (value.startswith(("/", "http://", "https://"))):
        return sanitize_url(value)
    return value
