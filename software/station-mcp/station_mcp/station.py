"""Blocking client for the V3 station's local HTTP API (POST /api with JSON {op, ...})."""
import json
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener


class StationError(Exception):
    """The station refused the operation, or could not be reached."""

    def __init__(self, message, *, reached=True):
        super().__init__(message)
        self.reached = reached      # False: no reply, so the outcome of a motion is unknown


class Station:
    def __init__(self, url="http://127.0.0.1:8765", timeout_s=30.0):
        self.url = url.rstrip("/") + "/api"
        self.timeout_s = timeout_s
        self._opener = build_opener(ProxyHandler({}))     # the station only answers on loopback

    def call(self, op, http_timeout_s=None, **fields):
        body = json.dumps(dict(op=op, **{k: v for k, v in fields.items() if v is not None}), allow_nan=False).encode()
        request = Request(self.url, data=body, headers={"Content-Type": "application/json"})
        try:
            with self._opener.open(request, timeout=http_timeout_s or self.timeout_s) as response:
                reply = json.load(response)
        except HTTPError as exc:
            try: reply = json.load(exc)
            except Exception: raise StationError(f"Station returned HTTP {exc.code}") from None
        except (URLError, TimeoutError, OSError, HTTPException, ValueError) as exc:      # ValueError: broken JSON
            raise StationError(f"No usable reply from the station at {self.url}: {exc}", reached=False) from None
        if not isinstance(reply, dict):
            raise StationError(f"The station at {self.url} sent a reply this server cannot read", reached=False)
        if not reply.get("ok"):
            raise StationError(str(reply.get("error") or "Station refused the operation"))
        return reply.get("result")
