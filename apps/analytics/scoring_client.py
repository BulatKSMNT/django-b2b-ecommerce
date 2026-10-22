"""Bounded HTTP adapter. No retries here: the persisted queue owns retry scheduling."""
import json
import socket
from http.client import HTTPException
from urllib import error, request
from urllib.parse import urlsplit

from django.conf import settings
from shared.lead_scoring.validation import ScoringValidationError, clean_features, validate_result


class ScoringBackendError(Exception):
    def __init__(self, code, *, retryable=False):
        self.code = code
        self.retryable = retryable
        super().__init__(code)


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # Never forward the service credential to a redirected endpoint.


def calculate_remote(features, *, request_id=None):
    url = settings.SCORING_API_URL.rstrip('/')
    parsed = urlsplit(url)
    if (parsed.scheme not in {'http', 'https'} or not parsed.netloc or parsed.username
            or parsed.password or parsed.query or parsed.fragment or not settings.SCORING_API_TOKEN
            or not 0 < settings.SCORING_TIMEOUT_SECONDS < settings.LEAD_SCORING_LEASE_SECONDS):
        raise ScoringBackendError('configuration_error')
    payload = {**clean_features(features), 'features_schema_version': 1}
    req = request.Request(url + '/api/v1/score', data=json.dumps(payload, allow_nan=False).encode(), headers={
        'Content-Type': 'application/json', 'Accept': 'application/json',
        'Authorization': 'Bearer ' + settings.SCORING_API_TOKEN,
    }, method='POST')
    if request_id:
        req.add_header('X-Request-ID', str(request_id))
    # Internal service calls must not inherit proxy credentials/settings from the process.
    opener = request.build_opener(request.ProxyHandler({}), NoRedirect())
    try:
        with opener.open(req, timeout=settings.SCORING_TIMEOUT_SECONDS) as response:
            if response.status != 200:
                raise ScoringBackendError('invalid_response')
            content = response.read(262145)
            if len(content) > 262144:
                raise ScoringBackendError('invalid_response')
            result = json.loads(content)
            return validate_result(result)
    except error.HTTPError as exc:
        status = exc.code
        exc.close()
        raise ScoringBackendError('authentication_failed' if status in (401, 403) else 'upstream_unavailable' if status >= 500 or status == 429 else 'request_rejected', retryable=status >= 500 or status == 429) from None
    except (TimeoutError, socket.timeout):
        raise ScoringBackendError('timeout', retryable=True) from None
    except (error.URLError, ConnectionError, OSError, HTTPException):
        raise ScoringBackendError('network_error', retryable=True) from None
    except (ValueError, TypeError, UnicodeError, ScoringValidationError):
        raise ScoringBackendError('invalid_response') from None
