# SPDX-FileCopyrightText: 2026 kakabus125
# SPDX-License-Identifier: AGPL-3.0-only
# See NOTICE in the project root for additional terms under AGPLv3 section 7.

"""Chronological account tracing and outpoint-based Bitcoin tracing."""

from collections import defaultdict, deque
from dataclasses import dataclass
from heapq import heappop, heappush
from itertools import count

from .edition import MAX_TRACE_DEPTH, MAX_TRACE_WALLETS
from .local import setting
from .model import ASSETS, Budget, D, Gap, Invalid, fmt, iso
from .wire import STOP

KNOWN = {
    "tron": {
        "TJqwA7SoZnERE4zW5uDEiPkbz4B66h9TFj": "Binance Hot 11",
        "TWd4WrZ9wn84f5x1hZhL4DHvk738ns5jwb": "Binance Cold 2",
        "TLaGjwhvA8XQYSxFAcAXy7Dvuue9eGYitv": "OKX Hot 8",
    },
    "eth": {
        "0x28c6c06298d514db089934071355e5743bf21d60": "Binance 14",
        "0x21a31ee1afc51d94c2efccaa2092ad1028285549": "Binance 15",
        "0xda9dfa130df4de4673b89022ee50ff26f6ea73cf": "Kraken 13",
    },
    "bsc": {"0x28c6c06298d514db089934071355e5743bf21d60": "Binance 14"},
}


def labels(store, n):
    out = {a: (name, True, "explorer") for a, name in KNOWN.get(n, {}).items()}
    for r in store.rows(
        "SELECT ident,name,exchange FROM records WHERE kind='wallet' AND net=?", (n,)
    ):
        out[r["ident"]] = (r["name"], bool(r["exchange"]), "local")
    return out


def event_choice(receipt, c, event):
    if not receipt.success or not receipt.final or receipt.confirmations < 1:
        raise Invalid("Trace requires a successful confirmed transaction")
    token = ASSETS[receipt.network][c][0]
    options = [
        m
        for m in receipt.moves
        if m.coin == c and m.contract == token and m.value > 0 and not m.extra.get("unverified")
    ]
    if event is not None:
        options = [m for m in options if m.event == str(event)]
    if not options:
        raise Invalid("No confirmed transfer for this coin/event. Inspect --txid")
    if len(options) > 1:
        raise Invalid("Choose --event from " + ", ".join(m.event for m in options[:30]))
    return options[0]


def order(m):
    if m.network == "ton":
        return m.ms, m.position, 0
    return m.order


def validate_trace_limits(depth, maximum, lang="en"):
    """Check both entry points before any network read and protect direct Flow calls."""
    if type(depth) is not int or not 1 <= depth <= MAX_TRACE_DEPTH:
        raise Invalid(
            f"Community · --depth: глубина от 1 до {MAX_TRACE_DEPTH}"
            if lang == "ru"
            else f"Community · --depth: choose 1 to {MAX_TRACE_DEPTH} hops"
        )
    if type(maximum) is not int or not 1 <= maximum <= MAX_TRACE_WALLETS:
        raise Invalid(
            f"Community · --max-wallets: от 1 до {MAX_TRACE_WALLETS} кошельков, включая стартовый"
            if lang == "ru"
            else f"Community · --max-wallets: choose 1 to {MAX_TRACE_WALLETS} wallets including the root"
        )


@dataclass
class Credit:
    parent: str
    amount: D
    level: int
    via: object


class Flow:
    def __init__(
        self,
        src,
        c,
        root,
        window,
        seed=None,
        *,
        depth=5,
        maximum=35,
        minimum=D(0),
        follow=False,
        book=None,
    ):
        validate_trace_limits(depth, maximum)
        self.p = src
        self.w = src.w
        self.c = c
        self.root = root
        self.window = window
        self.seed = seed
        self.depth = depth
        self.maximum = maximum
        self.minimum = minimum
        self.follow = follow
        self.book = book or {}
        self.limit = setting("TRACE_EVENTS")
        self.nodes = {}
        self.edges = []
        self.examined = self.below = self.overflow = 0
        self.expanded = set()
        self.serial = count()
        self.queue = []
        self.seen = set()
        self.node(root, 0)

    def node(self, a, depth):
        if a not in self.nodes:
            if len(self.nodes) >= self.maximum:
                self.w.warn("Wallet limit reached")
                self.overflow += 1
                return
            name, exchange, method = self.book.get(a, ("", False, ""))
            self.nodes[a] = dict(
                address=a,
                depth=depth,
                status="leaf",
                exchange=exchange,
                label=name,
                label_source=method,
                incomplete=False,
                warnings=[],
                branches=0,
            )
        q = self.nodes[a]
        q["depth"] = min(q["depth"], depth)
        if q["exchange"] and not self.follow and (a != self.root or self.seed):
            q["status"] = "exchange"
        elif q["depth"] >= self.depth:
            q["status"] = "depth"
        elif q["status"] == "depth":
            q["status"] = "leaf"
        return q

    def problem(self, a, msg):
        n = self.nodes[a]
        n["incomplete"] = True
        if msg not in n["warnings"]:
            n["warnings"].append(msg)
        self.w.warn(msg)

    def edge(self, m, source, share, level, parents):
        if m.value < self.minimum:
            self.below += 1
            return
        if len(self.edges) >= self.limit:
            raise Budget("TRACE_EVENTS reached")
        dst = self.node(m.recipient, level)
        if not dst:
            return
        entry = m.export()
        entry.update(
            sender=source,
            id="e" + str(len(self.edges) + 1),
            depth=level,
            model=fmt(share),
            parents=parents,
        )
        self.edges.append(entry)
        self.nodes[source]["status"] = "expanded"
        return entry["id"]

    def expand(self, a, since):
        if a in self.expanded or self.nodes[a]["status"] in ("exchange", "depth"):
            return
        self.expanded.add(a)
        before = len(self.w.warnings)
        try:
            for m in self.p.history(a, self.c, since, self.window.end):
                if (
                    m.coin != self.c
                    or m.contract != ASSETS[self.p.n][self.c][0]
                    or m.sender != a
                    or m.recipient == a
                    or not since <= m.ms < self.window.end
                    or m.value <= 0
                ):
                    continue
                if m.extra.get("unverified"):
                    self.problem(a, "Unresolved owner or contract event")
                    continue
                heappush(self.queue, (order(m), next(self.serial), m))
        except Budget:
            raise
        except Gap as e:
            self.problem(a, str(e))
        for note in self.w.warnings[before:]:
            self.problem(a, note)

    def after(self, incoming, m):
        if incoming.ms != m.ms:
            return incoming.ms < m.ms
        if self.p.n == "ton":
            return (
                incoming.extra.get("end_lt", incoming.position) <= m.position
                and incoming.position < m.position
            )
        if self.p.n == "sol":
            if incoming.height != m.height:
                return incoming.height < m.height
            if incoming.txid == m.txid:
                return incoming.extra["instruction"] < m.extra["instruction"]
            if min(incoming.extra.get("tx_index", -1), m.extra.get("tx_index", -1)) < 0:
                self.problem(m.sender, "Uncertain same-slot order")
                return False
        if min(incoming.position, m.position) < 0:
            self.problem(m.sender, "Uncertain within-block order")
            return False
        return order(incoming) < order(m)

    def accounts(self):
        lots = defaultdict(deque)
        if self.seed:
            lots[self.root].append(Credit("seed", self.seed.value, 0, self.seed))
        self.expand(self.root, self.window.start)
        while self.queue:
            if STOP.is_set():
                raise KeyboardInterrupt
            _, _, m = heappop(self.queue)
            key = m.event if m.network == "ton" else m.key
            if key in self.seen:
                continue
            self.seen.add(key)
            self.examined += 1
            if self.seed and (
                self.seed.key == m.key or (m.network == "ton" and self.seed.event == m.event)
            ):
                continue
            unlimited = not self.seed and m.sender == self.root
            parts = []
            if unlimited:
                parts = [("root", m.value, 0)]
            else:
                q = lots[m.sender]
                need = m.value
                while need and q:
                    lot = q[0]
                    if not self.after(lot.via, m):
                        break
                    take = min(need, lot.amount)
                    need -= take
                    lot.amount -= take
                    parts.append((lot.parent, take, lot.level))
                    if not lot.amount:
                        q.popleft()
            if not parts:
                continue
            # A hidden outflow still consumed its credits. Retain the depth of each lot separately.
            eid = self.edge(
                m,
                m.sender,
                sum(v for _, v, _ in parts),
                min(d for _, _, d in parts) + 1,
                [dict(id=k, value=fmt(v), depth=d) for k, v, d in parts],
            )
            if not eid:
                continue
            if not self.seed and m.recipient == self.root:
                continue
            for _, amount, level in parts:
                if level + 1 < self.depth:
                    lots[m.recipient].append(Credit(eid, amount, level + 1, m))
            if lots[m.recipient]:
                self.expand(m.recipient, m.ms)

    def bitcoin(self):
        # A given spending transaction may consume several reached outpoints.
        # Apply each input's proportional contribution exactly once, in integer satoshis.
        stored = {}
        known_spends = {}

        def enqueue(m, share, level, parent):
            if level >= self.depth or self.nodes[m.recipient]["status"] == "exchange":
                return
            if not self.seed and m.recipient == self.root:
                return
            heappush(self.queue, (m.height, level, next(self.serial), m, share, parent))

        def distribute(src, outputs, share, level, parent):
            if not outputs:
                return
            inputs = outputs[0].extra["inputs"]
            total = sum(x["sats"] for x in inputs)
            if total <= 0:
                self.problem(src, "Input values unavailable")
                return
            if sum(int(m.value * 100000000) for m in outputs) > total:
                self.problem(src, "Invalid input/output totals")
                return
            sats = int(share * 100000000)
            for m in outputs:
                if not self.window.start <= m.ms < self.window.end:
                    continue
                credited = D(sats * int(m.value * 100000000) // total).scaleb(-8)
                if credited <= 0:
                    continue
                self.examined += 1
                k = (src, m.key)
                row = stored.get(k)
                part = dict(id=parent, value=fmt(credited), depth=level)
                if row:
                    row["model"] = fmt(D(row["model"]) + credited)
                    row["parents"].append(part)
                    row["depth"] = min(row["depth"], level + 1)
                    self.node(m.recipient, level + 1)
                else:
                    if not self.edge(m, src, credited, level + 1, [part]):
                        continue
                    row = stored[k] = self.edges[-1]
                enqueue(m, credited, level + 1, row["id"])

        if self.seed:
            enqueue(self.seed, self.seed.value, 0, "seed")
        else:
            groups = defaultdict(list)
            for m in self.p.history(self.root, "BTC", self.window.start, self.window.end):
                if self.root in m.extra["input_addresses"]:
                    groups[m.txid].append(m)
            self.expanded.add(self.root)
            for rows in sorted(groups.values(), key=lambda g: g[0].height):
                sats = sum(x["sats"] for x in rows[0].extra["inputs"] if x["address"] == self.root)
                distribute(self.root, rows, D(sats).scaleb(-8), 0, "root")
        # Cache each observed spend. Attribute merged contributions separately.
        steps = 0
        while self.queue:
            if STOP.is_set():
                raise KeyboardInterrupt
            _, level, _, m, amount, parent = heappop(self.queue)
            steps += 1
            if steps > self.limit * 20:
                raise Budget("Outpoint contribution limit reached")
            self.expanded.add(m.recipient)
            try:
                if m.key not in known_spends:
                    known_spends[m.key] = self.p.spend(m)
                next_rows = known_spends[m.key]
                if not next_rows:
                    continue
                match = [
                    v
                    for v in next_rows[0].extra["inputs"]
                    if v["txid"] == m.txid and str(v["vout"]) == m.event
                ]
                if (
                    len(match) != 1
                    or match[0]["sats"] != int(m.value * 100000000)
                    or next_rows[0].height < m.height
                ):
                    raise Gap("Outpoint mismatch")
                distribute(m.recipient, next_rows, amount, level, parent)
            except Budget:
                raise
            except Gap as e:
                self.problem(m.recipient, str(e))

    def run(self):
        try:
            if self.p.n == "btc":
                self.bitcoin()
            else:
                self.accounts()
        except Budget as e:
            self.problem(self.root, str(e))
        children = defaultdict(set)
        for e in self.edges:
            children[e["sender"]].add(e["recipient"])
        for a, q in self.nodes.items():
            q["branches"] = len(children[a])
        return dict(
            schema="argontrace.trace.v3",
            mode="trace",
            network=self.p.n,
            coin=self.c,
            root=self.root,
            seed=self.seed.export() if self.seed else None,
            method="UTXO proportional per input, floor to satoshis"
            if self.p.n == "btc"
            else "FIFO per account and asset",
            options=dict(
                start=iso(self.window.start),
                end=iso(self.window.end),
                minimum=fmt(self.minimum),
                depth=self.depth,
                wallets=self.maximum,
                stop_exchange=not self.follow,
                max_events=self.limit,
            ),
            partial=bool(self.w.warnings),
            warnings=self.w.warnings.copy(),
            scanned=len(self.expanded),
            examined=self.examined,
            below_minimum=self.below,
            over_wallet_limit=self.overflow,
            nodes=list(self.nodes.values()),
            edges=self.edges,
            splits=sum(len(v) > 1 for v in children.values()),
            requests=self.w.calls,
            cache_hits=self.w.hits,
        )
