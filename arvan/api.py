"""Thin client for the Arvan Object Storage API (storage-1.0.0).

Only stdlib. Every call goes through `_get`, which handles auth, retries and
error mapping so callers deal with plain dicts/lists.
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
        date_filter_style: str = "bracket",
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
        self.date_filter_style = date_filter_style

    # ------------------------------------------------------------------ http

    def _get(self, path: str, params: dict | None = None, headers: dict | None = None):
        url = f"{self.base_url}{path}"
        if params:
            flat = {k: v for k, v in params.items() if v is not None}
            url = f"{url}?{urllib.parse.urlencode(flat)}"

        req_headers = {
            "authorization": self.api_key,
            "accept": "application/json",
            "user-agent": "arvan-usage-report/1.0",
        }
        if headers:
            req_headers.update(headers)

        last_error = None
        for attempt in range(self.retries):
            req = urllib.request.Request(url, headers=req_headers, method="GET")
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    raw = resp.read().decode("utf-8")
                    ctype = resp.headers.get("content-type", "")
                    if "json" not in ctype:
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

    def _date_params(self, start: str, end: str) -> dict:
        """Build the reportDate range params.

        The spec only says "supports gte, lte operators" without pinning the
        syntax, so the style is switchable and callers always re-filter the
        response client-side.
        """
        if self.date_filter_style == "bracket":
            return {"reportDate[gte]": start, "reportDate[lte]": end}
        if self.date_filter_style == "filter":
            return {"filter[reportDate][gte]": start, "filter[reportDate][lte]": end}
        if self.date_filter_style == "colon":
            return {"reportDate": f"gte:{start},lte:{end}"}
        if self.date_filter_style == "none":
            return {}
        raise ValueError(f"unknown date filter style: {self.date_filter_style}")

    # --------------------------------------------------------------- buckets

    def list_buckets(self, per_page: int = 100) -> list[dict]:
        out: list[dict] = []
        page = 1
        while True:
            payload = self._get("/v1/buckets", {"perPage": per_page, "page": page})
            data = payload.get("data") or []
            out.extend(data)
            pagination = (payload.get("meta") or {}).get("pagination") or {}
            last_page = pagination.get("lastPage")
            if last_page:
                if page >= last_page:
                    break
            elif len(data) < per_page:
                break
            page += 1
            if page > 200:  # safety valve against a server that never paginates
                break
        return out

    def bucket_metrics(self, bucket: str) -> dict:
        """Bucket snapshot: object count, size, per-type request counters.

        The spec declares X-AR-View-Type as a query parameter despite the
        header-ish name, so it is sent both ways.
        """
        payload = self._get(
            f"/v1/buckets/{urllib.parse.quote(bucket)}",
            {"X-AR-View-Type": "metrics"},
            {"X-AR-View-Type": "metrics"},
        )
        return payload.get("data") or {}

    # --------------------------------------------------------------- reports

    def usage_rate(self, start: str, end: str, bucket: str | None = None) -> list[dict]:
        params = self._date_params(start, end)
        if bucket:
            params["bucket"] = bucket
        payload = self._get("/v1/reports/usage-rate", params)
        return payload.get("data") or []

    def operations(self, start: str, end: str, bucket: str | None = None) -> list[dict]:
        params = self._date_params(start, end)
        if bucket:
            params["bucket"] = bucket
        payload = self._get("/v1/reports/operations", params)
        return payload.get("data") or []

    def storage_usage(self, bucket: str | None = None) -> dict:
        params = {}
        if bucket:
            params["bucket"] = bucket
        payload = self._get("/v1/reports/storage", params)
        return payload.get("data") or {}

    def traffic_usage(self, start: str, end: str, bucket: str | None = None) -> dict:
        params = self._date_params(start, end)
        if bucket:
            params["bucket"] = bucket
        payload = self._get("/v1/reports/traffic", params)
        return payload.get("data") or {}


def _extract_message(body: str) -> str:
    try:
        parsed = json.loads(body)
    except (ValueError, TypeError):
        return ""
    if not isinstance(parsed, dict):
        return ""
    message = parsed.get("message") or ""
    errors = parsed.get("errors") or []
    reasons = [e.get("reason", "") for e in errors if isinstance(e, dict)]
    reasons = [r for r in reasons if r]
    if reasons:
        return f"{message} ({', '.join(reasons)})".strip()
    return message
