"""HTTP client for the mashina.kg JSON API and its image CDN.

The API is public and not behind a bot challenge, so this is plain ``requests`` —
no browser, no cookie, no TLS impersonation.  What it does take seriously is being
a polite, robust client for a multi-hour crawl:

* one ``requests.Session`` per thread (a Session is not thread-safe), lazily built
  through a ``threading.local`` — keep-alive connections, no shared state;
* retries with exponential backoff on network errors and 5xx;
* **429 Too Many Requests** honours ``Retry-After`` (or backs off progressively),
  so a crawl that is too eager slows itself down instead of hammering;
* a 404 is an answer, not an error: ``get_json`` returns None and the caller
  decides (an ad removed between discovery and detail, an ad with no spec);
* an optional fixed ``delay`` after every success — the global politeness knob.
"""

from __future__ import annotations

import threading
import time
from typing import Any

import requests

from .constants import API_BASE, DEFAULT_USER_AGENT, Api
from .logging_utils import get_logger

logger = get_logger(__name__)

#: Status codes worth retrying.
_RETRY_STATUS = frozenset({408, 425, 429, 500, 502, 503, 504, 520, 521, 522, 524})


class MashinaClient:
    """Fetch JSON from the API and bytes from the image CDN."""

    def __init__(self, *, user_agent: str = DEFAULT_USER_AGENT, timeout: int = 30,
                 max_retries: int = 5, delay: float = 0.0, base_url: str = API_BASE) -> None:
        self.base_url = base_url.rstrip("/")
        self.headers = Api.headers(user_agent)
        self.timeout = timeout
        self.max_retries = max(1, max_retries)
        self.delay = delay
        self._local = threading.local()

    # -- session -----------------------------------------------------------

    def _session(self) -> requests.Session:
        s = getattr(self._local, "session", None)
        if s is None:
            s = requests.Session()
            s.headers.update(self.headers)
            self._local.session = s
        return s

    # -- requests ----------------------------------------------------------

    @property
    def last_status(self) -> int | None:
        """HTTP status of this thread's last ``get_json`` (None = network give-up).

        Lets a caller tell a definitive 404 ("this ad has no spec") from a transient
        failure it should retry on the next run.
        """
        return getattr(self._local, "status", None)

    def get_json(self, path: str, params: dict[str, Any] | None = None) -> Any | None:
        """GET a JSON endpoint. Returns the parsed body, or None for a 404 / give-up."""
        url = path if path.startswith("http") else f"{self.base_url}{path}"
        self._local.status = None
        for attempt in range(1, self.max_retries + 1):
            try:
                r = self._session().get(url, params=params, timeout=self.timeout)
            except requests.RequestException as exc:
                logger.debug("GET %s failed (attempt %d): %s", url, attempt, exc)
                self._backoff(attempt)
                continue

            self._local.status = r.status_code
            if r.status_code == 404:
                return None
            if r.status_code == 200:
                try:
                    data = r.json()
                except ValueError:
                    logger.debug("GET %s: non-JSON 200 body (attempt %d)", url, attempt)
                    self._backoff(attempt)
                    continue
                self._pause()
                return data
            if r.status_code in _RETRY_STATUS:
                wait = self._retry_after(r, attempt)
                logger.debug("GET %s -> %d, retrying in %.1fs", url, r.status_code, wait)
                time.sleep(wait)
                continue
            # 4xx other than 404/429: the request itself is wrong — retrying will not help
            logger.warning("GET %s -> %d %s", url, r.status_code, r.text[:200])
            return None
        logger.warning("giving up on %s after %d attempts", url, self.max_retries)
        return None

    def get_bytes(self, url: str) -> bytes | None:
        """GET raw bytes (images). None for 404 / give-up / an HTML error page."""
        for attempt in range(1, self.max_retries + 1):
            try:
                r = self._session().get(url, timeout=self.timeout)
            except requests.RequestException as exc:
                logger.debug("GET(bytes) %s failed (attempt %d): %s", url, attempt, exc)
                self._backoff(attempt)
                continue
            if r.status_code == 200 and r.content:
                if r.headers.get("content-type", "").startswith("text/html"):
                    return None  # the CDN answers missing files with an HTML page
                self._pause()
                return r.content
            if r.status_code == 404:
                return None
            if r.status_code in _RETRY_STATUS:
                time.sleep(self._retry_after(r, attempt))
                continue
            return None
        return None

    # -- pacing ------------------------------------------------------------

    def _pause(self) -> None:
        if self.delay:
            time.sleep(self.delay)

    @staticmethod
    def _backoff(attempt: int) -> None:
        time.sleep(min(30.0, 0.8 * 2 ** (attempt - 1)))

    @staticmethod
    def _retry_after(r: requests.Response, attempt: int) -> float:
        header = r.headers.get("Retry-After")
        if header:
            try:
                return min(120.0, float(header))
            except ValueError:
                pass
        base = 5.0 if r.status_code == 429 else 1.0
        return min(60.0, base * 2 ** (attempt - 1))
