# SPDX-FileCopyrightText: 2026 kakabus125
# SPDX-License-Identifier: AGPL-3.0-only
# See NOTICE in the project root for additional terms under AGPLv3 section 7.

"""Bounded read-only HTTP transport with per-network observations."""

import gzip
import hashlib
import http.client
import json
import os
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .local import setting
from .model import Budget, D, Gap, Invalid

STOP = threading.Event()

# Public mainnet endpoints with equivalent read contracts. An explicit primary
# never falls back to public infrastructure unless configured to do so.
BACKUPS = {
    "BTC_API_URL": ("https://blockstream.info/api",),
    "SOL_RPC_URL": (
        "https://api.mainnet-beta.solana.com",
        "https://solana-rpc.publicnode.com",
    ),
    "XRP_RPC_URL": ("https://s1.ripple.com:51234",),
}


def routes(name, defaults):
    primary = os.getenv(name)
    fallback = os.getenv(name.removesuffix("_URL") + "_FALLBACKS")
    base = [primary] if primary else list(defaults)
    if fallback is not None:
        base = base[:1] + fallback.split(",")
    return list(dict.fromkeys(x.strip().rstrip("/") for x in base if x.strip()))


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *a):
        return None


class Wire:
    def __init__(self, net, store, cache=True):
        self.net = net
        self.store = store
        self.cache = cache and bool(setting("CACHE_TTL"))
        self.calls = self.hits = 0
        self.last = 0
        self.start = time.monotonic()
        self.warnings = []
        self.quota = {}
        self.routes = {}
        self.switches = 0
        self.opener = build_opener(NoRedirect)

    def warn(self, s):
        if s not in self.warnings and len(self.warnings) < 100:
            self.warnings.append(s)

    def stats(self, failed=False):
        return dict(
            network=self.net,
            requests=self.calls,
            cache_hits=self.hits,
            elapsed=round(time.monotonic() - self.start, 3),
            status="error" if failed else "partial" if self.warnings else "ok",
            warnings=self.warnings.copy(),
            quota=self.quota,
            failovers=self.switches,
        )

    def fetch(self, url, params=None, body=None, headers=None, raw=False, fresh=False):
        for original, pool in self.routes.items():
            if len(pool) < 2 or not (url == original or url.startswith(original + "/")):
                continue
            suffix = url[len(original) :]
            last = None
            for i, base in enumerate(tuple(pool)):
                if i:
                    self.switches += 1
                try:
                    # Rebuild from the alternate base, not from the original query
                    # string. Never send provider keys to a fallback endpoint.
                    result = self._fetch(
                        base + suffix,
                        params,
                        body,
                        headers if base == original else None,
                        raw,
                        fresh,
                    )
                    if (
                        isinstance(body, dict)
                        and body.get("jsonrpc")
                        and not (isinstance(result, dict) and "result" in result)
                    ):
                        raise Gap("Malformed RPC response")
                    if raw and suffix.endswith("/height") and not result.isdigit():
                        raise Gap("Malformed height")
                    if i:
                        pool.remove(base)
                        pool.insert(0, base)
                    return result
                except Budget:
                    raise
                except Gap as e:
                    last = e
            raise last
        return self._fetch(url, params, body, headers, raw, fresh)

    def _fetch(self, url, params=None, body=None, headers=None, raw=False, fresh=False):
        parts = urlsplit(url)
        if not parts.hostname or parts.username is not None or parts.fragment:
            raise Invalid("Invalid provider URL")
        self.endpoint = parts.hostname
        if parts.scheme != "https" and not (
            parts.scheme == "http"
            and parts.hostname in ("localhost", "127.0.0.1", "::1")
        ):
            raise Invalid("HTTPS or local RPC required")
        if params:
            args = {k: v for k, v in params.items() if v is not None}
            if args:
                url += ("&" if "?" in url else "?") + urlencode(args, doseq=True)
        payload = (
            json.dumps(body, separators=(",", ":")).encode()
            if body is not None
            else None
        )
        h = {
            "Accept": "application/json, text/plain",
            "Accept-Encoding": "gzip",
            "User-Agent": "ArgonTrace/0.4.2",
            **(headers or {}),
        }
        if payload is not None:
            h["Content-Type"] = "application/json"
        key = hashlib.sha256(
            url.encode()
            + b"\0"
            + (payload or b"")
            + json.dumps(h, sort_keys=True).encode()
        ).hexdigest()
        cached = self.cache and not fresh
        if cached and (buff := self.store.cache_get(key)) is not None:
            self.hits += 1
            return buff.decode().strip() if raw else json.loads(buff, parse_float=D)
        delay = 0
        for attempt in range(setting("RETRY_ATTEMPTS")):
            if self.calls >= setting("MAX_REQUESTS"):
                raise Budget("MAX_REQUESTS reached")
            pause = max(
                delay, self.last + setting("REQUEST_INTERVAL") - time.monotonic()
            )
            if STOP.wait(max(0, pause)):
                raise KeyboardInterrupt
            self.calls += 1
            if getattr(self, "feedback", None):
                self.feedback(self.net, "load", self.calls)
            self.last = time.monotonic()
            delay = 0.65 * 2 ** min(attempt, 4)
            try:
                with self.opener.open(
                    Request(url, data=payload, headers=h),
                    timeout=setting("REQUEST_TIMEOUT"),
                ) as r:
                    for k, v in r.headers.items():
                        if k.lower() in (
                            "x-ratelimit-remaining",
                            "ratelimit-remaining",
                            "x-ratelimit-limit",
                            "x-rate-limit-remaining",
                            "retry-after",
                        ):
                            self.quota[k] = v[:80]
                    f = (
                        gzip.GzipFile(fileobj=r)
                        if r.headers.get("Content-Encoding", "").lower() == "gzip"
                        else r
                    )
                    data = f.read(64 * 1024 * 1024 + 1)
                    if len(data) > 64 * 1024 * 1024:
                        raise Gap("Provider response too large")
                result = (
                    data.decode().strip() if raw else json.loads(data, parse_float=D)
                )
                if isinstance(result, dict) and (
                    result.get("error")
                    or result.get("success") is False
                    or result.get("Error")
                ):
                    err = result.get("error")
                    if "credit" in str(
                        result.get("Error", "")
                    ).lower() and attempt + 1 < setting("RETRY_ATTEMPTS"):
                        delay = 5.5
                        continue
                    code = err.get("code") if isinstance(err, dict) else None
                    if code in (429, -32005) and attempt + 1 < setting(
                        "RETRY_ATTEMPTS"
                    ):
                        continue
                    raise Gap(
                        "Provider error"
                        + (" " + str(code) if isinstance(code, int) else "")
                    )
                if cached and not (
                    isinstance(result, dict)
                    and (result.get("status") == "0" or result.get("result", 1) is None)
                ):
                    self.store.cache_set(key, data)
                return result
            except HTTPError as exc:
                error = "HTTP " + str(exc.code)
                exc.close()
                if exc.code not in (408, 425, 429, 500, 502, 503, 504):
                    break
                wait = exc.headers.get("Retry-After", "")
                if wait.isdigit():
                    delay = max(delay, min(12, int(wait)))
                if exc.code == 429:
                    delay = max(1.25, delay)
            except (
                URLError,
                TimeoutError,
                OSError,
                http.client.HTTPException,
                EOFError,
                ValueError,
            ) as exc:
                error = "Network/response error (" + type(exc).__name__ + ")"
        raise Gap(error)

    def rpc(self, url, method, params, fresh=False):
        d = self.fetch(
            url,
            body=dict(jsonrpc="2.0", method=method, params=params, id=1),
            fresh=fresh,
        )
        if "result" not in d:
            raise Gap(method + " returned no result")
        return d["result"]


class Source:
    def __init__(self, w):
        self.w = w
        self.n = w.net

    def option(self, name, fallback):
        urls = routes(name, [fallback, *BACKUPS.get(name, ())])
        if not urls:
            return ""
        if len(urls) > 1 and isinstance(self.w, Wire):
            self.w.routes[urls[0]] = urls
        return urls[0]

    def pages(self, read, size=None, history=False):
        size = size or setting("PAGE_LIMIT")
        for i in range(setting("HISTORY_PAGES" if history else "MAX_PAGES")):
            items = read(size, i * size)
            yield from items
            if len(items) < size:
                return
            if STOP.wait(setting("PAGE_DELAY")):
                raise KeyboardInterrupt
        self.w.warn("Pagination limit reached")

    def lower(self, first, last, when, stamp):
        while first < last:
            mid = (first + last) // 2
            if stamp(mid) < when:
                first = mid + 1
            else:
                last = mid
        return first

    def bounded(self, lo, hi, limit):
        if hi - lo > limit:
            self.w.warn("Block limit reached")
        return range(lo, min(hi, lo + limit))
