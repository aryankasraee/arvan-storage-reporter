"""Thin client for the public Arvan Object Storage API (storage-1.0.0).

Only stdlib. Every call goes through `_get`, which handles auth, retries and
error mapping so callers deal with plain dicts/lists.

Everything here is account-wide. The report endpoints accept a `bucket`
parameter per the spec but ignore it — measured against the live API on
2026-08-09, `usage-rate`, `operations` and `storage` return byte-identical
payloads for a real bucket, a different real bucket, and one that does not
exist. Per-bucket figures come from arvan/panel.py.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_BASE_URL = "https://storage.arvanapis.ir"


class ApiError(Exception):
    def __init__(self, status: int, message: str, body: str = ""):
        super().__init__(f"HTTP {status}: {message}")
        self.status = status
        self.message = message
        self.body = body


class AuthError(ApiError):
    pass


class Client:
    def __init__(
        self,
        api_key: str,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = 30.0,
        retries: int = 3,
    ):
        if not api_key:
            raise ValueError("api key is empty")
        # Arvan expects "Apikey <key>"; accept a bare key too.
        key = api_key.strip()
        if not key.lower().startswith(("apikey ", "bearer ")):
            key = f"Apikey {key}"
        self.api_key = key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.retries = retries

    # ------------------------------------------------------------------ http

    def _get(self, path: str, params=None):
        """GET a path. `params` is a list of (key, value) pairs, because the
        date filter needs the same key twice."""
        url = f"{self.base_url}{path}"
        if params:
            flat = [(k, v) for k, v in params if v is not None]
            if flat:
                url = f"{url}?{urllib.parse.urlencode(flat)}"

        headers = {
            "authorization": self.api_key,
            "accept": "application/json",
            "user-agent": "arvan-usage-report/1.0",
        }

        last_error = None
        for attempt in range(self.retries):
            req = urllib.request.Request(url, headers=headers, method="GET")
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    raw = resp.read().decode("utf-8")
                    if "json" not in resp.headers.get("content-type", ""):
                        return {"raw": raw}
                    return json.loads(raw) if raw.strip() else {}
            except urllib.error.HTTPError as exc:
                body = exc.read().decode("utf-8", "replace")
                message = _extract_message(body) or exc.reason or ""
                if exc.code == 401:
                    raise AuthError(401, message or "token is invalid", body) from None
                # Retry only on rate limit / server errors.
                if exc.code == 429 or exc.code >= 500:
                    last_error = ApiError(exc.code, message, body)
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise ApiError(exc.code, message, body) from None
            except urllib.error.URLError as exc:
                last_error = ApiError(0, f"network error: {exc.reason}")
                time.sleep(1.5 * (attempt + 1))

        raise last_error or ApiError(0, "request failed")

    @staticmethod
    def _date_params(start: str, end: str) -> list:
        """The one date-range form the API honours.

        Measured on 2026-08-09: repeating the key works and returns exactly
        the range asked for, while `reportDate[gte]=` and
        `filter[reportDate][gte]=` are ignored (full history comes back) and
        `reportDate=gte:X,lte:Y` returns an HTML error page. Callers re-filter
        the response anyway, since none of this is in the spec.
        """
        return [("reportDate", f"gte:{start}"), ("reportDate", f"lte:{end}")]

    # --------------------------------------------------------------- reports

    def usage_rate(self, start: str, end: str) -> list[dict]:
        """Daily traffic and storage for the whole account."""
        payload = self._get("/v1/reports/usage-rate", self._date_params(start, end))
        return payload.get("data") or []

    def operations(self, start: str, end: str) -> list[dict]:
        payload = self._get("/v1/reports/operations", self._date_params(start, end))
        return payload.get("data") or []

    def storage_usage(self) -> dict:
        payload = self._get("/v1/reports/storage")
        return payload.get("data") or {}

    def traffic_usage(self, start: str, end: str) -> dict:
        payload = self._get("/v1/reports/traffic", self._date_params(start, end))
        return payload.get("data") or {}


def _extract_message(body: str) -> str:
    try:
        parsed = json.loads(body)
    except (ValueError, TypeError):
        return ""
    if not isinstance(parsed, dict):
        return ""
    message = parsed.get("message") or ""
    reasons = [
        e.get("reason", "")
        for e in (parsed.get("errors") or [])
        if isinstance(e, dict) and e.get("reason")
    ]
    if reasons:
        return f"{message} ({', '.join(reasons)})".strip()
    return message
