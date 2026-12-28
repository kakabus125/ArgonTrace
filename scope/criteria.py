# SPDX-FileCopyrightText: 2026 kakabus125
# SPDX-License-Identifier: AGPL-3.0-only
# See NOTICE in the project root for additional terms under AGPLv3 section 7.

"""Interval resolution and scoring without rounding transfer values."""

import re
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal as D
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .model import ASSETS, EVM, Invalid, decimal, fmt, friendly, iso, tonaddr


def zone(s):
    if s.upper() in ("UTC", "Z", "GMT"):
        return timezone.utc
    if re.fullmatch(r"[+-]\d\d:?\d\d", s):
        v = s.replace(":", "")
        if int(v[3:]) >= 60 or int(v[1:3]) >= 24:
            raise Invalid("Invalid timezone offset")
        return timezone(
            timedelta(hours=int(v[1:3]), minutes=int(v[3:]))
            * (1 if s[0] == "+" else -1)
        )
    try:
        return ZoneInfo(s)
    except (ValueError, ZoneInfoNotFoundError):
        raise Invalid("Unknown timezone: " + s)


def stamp(dt, tz):
    if dt.tzinfo is not None:
        return round(dt.timestamp() * 1000)
    possible = set()
    for fold in (0, 1):
        a = dt.replace(fold=fold, tzinfo=tz)
        if datetime.fromtimestamp(a.timestamp(), tz).replace(tzinfo=None) == dt:
            possible.add(round(a.timestamp() * 1000))
    if len(possible) != 1:
        raise Invalid("Ambiguous or missing local time. Specify a UTC offset")
    return possible.pop()


def moment(text, tz):
    try:
        v = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    except ValueError:
        raise Invalid("Expected ISO date/time")
    return stamp(v, tz)


def day(text):
    for form in ("%d.%m.%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text.strip(), form).date()
        except ValueError:
            pass
    raise Invalid("Date must be DD.MM.YYYY or YYYY-MM-DD")


def clock(text):
    if not re.fullmatch(r"\d{1,2}:\d\d(:\d\d)?", text):
        raise Invalid("Time must be HH:MM or HH:MM:SS")
    try:
        return time(*map(int, text.split(":")))
    except ValueError:
        raise Invalid("Clock value out of range")


@dataclass
class Window:
    start: int
    end: int
    anchor: int | None = None
    radius: int = 0

    def __post_init__(self):
        if self.end <= self.start or self.start < 0:
            raise Invalid("End must be after start")

    def export(self):
        return dict(
            start=iso(self.start),
            end=iso(self.end),
            anchor=iso(self.anchor) if self.anchor is not None else None,
            radius_ms=self.radius,
        )


def window(args):
    tz = zone(args.tz)
    if not args.date:
        if args.since and args.until:
            return Window(moment(args.since, tz), moment(args.until, tz))
        raise Invalid("Specify --date or --since and --until")
    ds = args.date.split("..")
    start = day(ds[0])
    if len(ds) > 2 or (len(ds) > 1 and (args.time or args.range)):
        raise Invalid("Use a date interval without time/range")
    if not args.time:
        if args.range:
            raise Invalid("A radius needs a clock time")
        return Window(
            stamp(datetime.combine(start, time()), tz),
            stamp(datetime.combine(day(ds[-1]) + timedelta(days=1), time()), tz),
        )
    ts = args.time.split("..")
    if len(ts) > 2 or (len(ts) == 2 and args.range):
        raise Invalid("Choose a time interval or a radius")
    first = datetime.combine(start, clock(ts[0]))
    last = datetime.combine(start, clock(ts[-1]))
    if last < first:
        last += timedelta(days=1)
    if len(ts) == 2 or not args.range:
        return Window(
            stamp(first, tz),
            stamp(last, tz) + (1000 if ts[-1].count(":") == 2 else 60000),
        )
    r = args.range.lower().strip()
    if r in ("second", "minute"):
        if r == "minute":
            first = first.replace(second=0)
        t = stamp(first, tz)
        return Window(t, t + (1000 if r == "second" else 60000))
    m = re.fullmatch(r"(\d+)(s|sec|m|min|h|d)?", r)
    if not m:
        raise Invalid("Expected 30s, 5min or 1h")
    radius = (
        int(m[1])
        * 1000
        * {"s": 1, "sec": 1, "m": 60, "min": 60, "h": 3600, "d": 86400, None: 1}[m[2]]
    )
    t = stamp(first, tz)
    return Window(t - radius, t + radius + 1000, t, radius)


def bounds(args, n, c, now, seed=None):
    tz = zone(args.tz)
    end = moment(args.until, tz) if args.until else now
    span = (
        60 if n in EVM and not ASSETS[n][c][0] else 3600 if n in EVM else 86400
    ) * 1000
    start = moment(args.since, tz) if args.since else seed.ms if seed else end - span
    w = Window(start, end)
    if seed and not start <= seed.ms < end:
        raise Invalid("Transfer outside selected interval")
    if seed:
        w.start = seed.ms
    return w


def matches(net, s, query):
    if not query:
        return True
    exact = query.startswith("=")
    q = query[1:] if exact else query
    if not q:
        raise Invalid("Empty address filter")
    try:
        if net == "ton" and s:
            raw = tonaddr(s)
            try:
                return raw == tonaddr(q)
            except Invalid:
                pass
            return not exact and (
                q.upper() in raw
                or any(
                    q in friendly(raw, tag)
                    or q in friendly(raw, tag).replace("-", "+").replace("_", "/")
                    for tag in (17, 81)
                )
            )
    except Invalid:
        pass
    if net in EVM or (net == "btc" and s.lower().startswith("bc1")):
        q = q.lower()
        s = s.lower()
    return s == q if exact else q in s


def weights(text):
    parts = [decimal(t) for t in text.split(",")]
    if len(parts) != 3 or not sum(parts):
        raise Invalid("Expected 3 relative weights")
    return parts


class Score:
    def __init__(self, a, w):
        self.a = a
        self.w = w
        self.fee = decimal(a.fee)
        self.tol = decimal(a.tolerance)
        self.weights = weights(a.weights)
        self.amount = [decimal(t) for t in a.amount.split("-")] if a.amount else []
        if len(self.amount) > 2 or self.amount != sorted(self.amount):
            raise Invalid("Invalid amount interval")
        if self.fee and (len(self.amount) != 1 or self.fee > self.amount[0]):
            raise Invalid("Fee requires one amount and must not exceed it.")
        if not (
            self.weights[0]
            or self.amount
            and self.weights[1]
            or a.memo
            and self.weights[2]
        ):
            raise Invalid("Give at least one active criterion a positive weight.")
        if a.require_memo and not a.memo:
            raise Invalid("--require-memo needs --memo")
        self.low = decimal(a.min_amount)
        self.high = decimal(a.max_amount) if a.max_amount else None
        if self.high is not None and self.high < self.low:
            raise Invalid("Reversed amount bounds")

    def rate(self, m):
        a = self.a
        w = self.w
        if not w.start <= m.ms < w.end:
            return
        src = m.extra.get("input_addresses") or [m.sender]
        if a.sender and not any(matches(m.network, x, a.sender) for x in src):
            return
        if not matches(m.network, m.recipient, a.recipient):
            return
        if a.address and not any(
            matches(m.network, x, a.address) for x in src + [m.recipient]
        ):
            return
        if m.value < self.low or (self.high is not None and m.value > self.high):
            return
        points = [D(1), None, None]
        target = None
        if w.radius:
            offset = abs(m.ms // 1000 * 1000 - w.anchor)
            points[0] = max(D(0), 1 - D(offset) / w.radius)
        if self.amount:
            if len(self.amount) == 2:
                if not self.amount[0] <= m.value <= self.amount[1]:
                    return
                points[1] = D(1)
            else:
                gross = self.amount[0]
                target = min(
                    (gross, gross - self.fee) if gross >= self.fee else (gross,),
                    key=lambda t: abs(t - m.value),
                )
                diff = abs(target - m.value)
                margin = target * self.tol
                if diff > margin:
                    return
                points[1] = 1 - diff / margin if margin else D(1)
        if a.memo:
            yes = (
                a.memo == m.memo
                if m.network == "xrp"
                else a.memo.casefold() in m.memo.casefold()
            )
            if a.require_memo and not yes:
                return
            points[2] = D(int(yes))
        active = [(k, v) for k, v in zip(self.weights, points) if v is not None]
        total = sum(k for k, v in active)
        score = 100 * sum(k * v for k, v in active) / total if total else D(0)
        return dict(
            **m.export(),
            score=float(round(score, 6)),
            components={
                key: float(round(100 * v, 6)) if v is not None else None
                for key, v in zip(("time", "amount", "memo"), points)
            },
            matched_amount=fmt(target) if target is not None else None,
        )
