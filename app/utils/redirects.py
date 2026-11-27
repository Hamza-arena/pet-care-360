from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from flask import request


def is_safe_next_url(target: str | None) -> bool:
    """Allow only same-site relative paths (no scheme, no host, no //)."""
    if not target or not isinstance(target, str):
        return False
    cleaned = target.strip()
    if not cleaned.startswith('/') or cleaned.startswith('//') or '\\' in cleaned:
        return False
    parsed = urlparse(cleaned)
    if parsed.scheme or parsed.netloc:
        return False
    return True


def get_safe_next_url() -> str | None:
    """Extract and validate ?next= from query args or form payload."""
    candidate = request.form.get('next') if request.method == 'POST' else request.args.get('next')
    if not candidate:
        candidate = request.args.get('next')
    return candidate.strip() if is_safe_next_url(candidate) else None


def append_query_param(url: str, **params) -> str:
    """Append or replace query parameters on a relative URL."""
    parsed = urlparse(url)
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    for k, v in params.items():
        if v is not None:
            query[k] = str(v)
    return urlunparse(parsed._replace(query=urlencode(query)))
