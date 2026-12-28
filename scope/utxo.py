# SPDX-FileCopyrightText: 2026 kakabus125
# SPDX-License-Identifier: AGPL-3.0-only
# See NOTICE in the project root for additional terms under AGPLv3 section 7.

"""UTXO data. Every output has a unique vout and keeps all known input outpoints."""

from .local import setting
from .model import Budget, D, Gap, Move, Receipt, units
from .wire import Source


def dest(output):
    return output.get("scriptpubkey_address") or "script:" + output.get("scriptpubkey", "?")


class Esplora(Source):
    def __init__(self, w):
        super().__init__(w)
        self.url = self.option(
            self.n.upper() + "_API_URL",
            "https://mempool.space/api" if self.n == "btc" else "https://litecoinspace.org/api",
        )

    def get(self, path, **kw):
        return self.w.fetch(self.url + "/" + path, **kw)

    def probe(self):
        return int(self.get("blocks/tip/height", raw=True, fresh=True))

    def balance(self, a, c):
        st = self.get("address/" + a)["chain_stats"]
        return units(st["funded_txo_sum"] - st["spent_txo_sum"], 8)

    def parse(self, t):
        s = t["status"]
        if not s["confirmed"]:
            return []
        vin = [
            dict(
                txid=v["txid"],
                vout=v["vout"],
                address=dest(v["prevout"]),
                sats=int(v["prevout"]["value"]),
            )
            for v in t["vin"]
            if v.get("prevout")
        ]
        addrs = sorted({x["address"] for x in vin})
        if not vin and not t["vin"][0].get("is_coinbase"):
            self.w.warn("Missing input data")
        sender = addrs[0] if len(addrs) == 1 else "multiple inputs" if vin else "coinbase"
        return [
            Move(
                self.n,
                t["txid"],
                str(i),
                sender,
                dest(v),
                self.n.upper(),
                units(v["value"], 8),
                s["block_time"] * 1000,
                s["block_height"],
                i,
                extra={
                    "inputs": vin,
                    "vout": i,
                    "input_addresses": addrs,
                    "fee_sats": t.get("fee"),
                    "coinbase": bool(t["vin"][0].get("is_coinbase")),
                },
            )
            for i, v in enumerate(t["vout"])
            if int(v["value"]) > 0
        ]

    def receipt(self, tx):
        r = self.get("tx/" + tx, fresh=True)
        s = r["status"]
        if r["txid"] != tx:
            raise Gap("Unexpected TXID")
        height = s.get("block_height", 0)
        conf = max(0, self.probe() - height + 1) if s["confirmed"] else 0
        return Receipt(
            self.n,
            tx,
            s["confirmed"],
            s.get("block_time", 0) * 1000,
            height,
            conf,
            units(r["fee"], 8) if "fee" in r else None,
            self.parse(r),
            conf > 0,
            {"block_hash": s.get("block_hash")},
        )

    def spend(self, m):
        o = self.get(f"tx/{m.txid}/outspend/{m.event}")
        if not o["spent"] or not o["status"]["confirmed"]:
            return []
        r = self.get("tx/" + o["txid"])
        if r["txid"] != o["txid"] or not any(
            v["txid"] == m.txid and str(v["vout"]) == m.event for v in r["vin"]
        ):
            raise Gap("Unconfirmed outpoint linkage")
        return self.parse(r)

    def history(self, addr, c, start, end):
        if not addr:
            yield from self.blocks(start, end)
            return
        path = "address/" + addr + "/txs/chain"
        cursor = ""
        for _ in range(setting("HISTORY_PAGES")):
            batch = self.get(path + cursor)
            if not batch:
                return
            for t in batch:
                if not t["status"]["confirmed"]:
                    continue
                if start <= t["status"]["block_time"] * 1000 < end:
                    for m in self.parse(t):
                        if addr in m.extra["input_addresses"] or m.recipient == addr:
                            yield m
            cursor = "/" + batch[-1]["txid"]
            if (
                len(batch) < 25
                or batch[-1]["status"]["block_time"] * 1000
                < start - setting("UTXO_LOOKBACK_SECONDS") * 1000
            ):
                return
        self.w.warn("Address page limit reached")

    def blocks(self, start, end):
        last = self.probe()
        meta = {}

        def block(h):
            if h not in meta:
                for r in self.get(f"blocks/{h}"):
                    meta[int(r["height"])] = r
            if h not in meta:
                raise Gap("Height missing from block list")
            return meta[h]

        margin = setting("UTXO_LOOKBACK_SECONDS") * 1000

        def stamp(h):
            return block(h)["timestamp"] * 1000

        def near(t):
            try:
                return int(self.get("v1/mining/blocks/timestamp/" + str(t // 1000))["height"])
            except Budget:
                raise
            except (Gap, KeyError, ValueError, TypeError):
                return self.lower(0, last + 1, t, stamp)

        lo = max(0, near(start - margin) - 1)
        hi = min(last + 1, near(end + margin) + 2)
        if hi >= last and end > stamp(last) + 1000:
            self.w.warn("Window extends beyond chain tip")
        cap = setting("UTXO_MAX_BLOCKS")
        if hi - lo > cap:
            self.w.warn("UTXO_MAX_BLOCKS reached")
        hi = min(hi, lo + cap)
        for h in range(hi - 1, lo - 1, -1):
            b = block(h)
            if not start <= stamp(h) < end:
                continue
            for i in range(0, b["tx_count"], 25):
                batch = self.get("block/" + b["id"] + "/txs/" + str(i))
                if len(batch) < min(25, b["tx_count"] - i):
                    self.w.warn("Block page incomplete")
                for t in batch:
                    yield from self.parse(t)


class Core(Source):
    def __init__(self, w):
        super().__init__(w)
        self.url = self.option(
            self.n.upper() + "_RPC_URL",
            "https://doge-mainnet.gateway.tatum.io" if self.n == "doge" else "",
        )
        self.api = self.option("BCH_API_URL", "https://api.blockchain.info/haskoin-store/bch")

    def call(self, op, *p):
        r = self.w.fetch(self.url, body={"jsonrpc": "1.0", "id": 1, "method": op, "params": p})
        return r["result"]

    def probe(self):
        return (
            self.call("getblockcount")
            if self.url
            else self.w.fetch(self.api + "/block/best")["height"]
        )

    def history(self, a, c, start, end):
        if not self.url:
            yield from self.cash(start, end)
            return
        top = self.probe()
        blocks = {}

        def block(i):
            if i not in blocks:
                blocks[i] = self.call("getblock", self.call("getblockhash", i))
            return blocks[i]

        def stamp(i):
            return 1000 * block(i)["time"]

        margin = 1000 * setting("UTXO_LOOKBACK_SECONDS")
        lo = self.lower(0, top + 1, start - margin, stamp)
        hi = self.lower(lo, top + 1, end + margin, stamp)
        if hi > top and stamp(top) < end - 1000:
            self.w.warn("Window beyond chain tip")
        for h in self.bounded(lo, hi, setting("UTXO_MAX_BLOCKS")):
            if not start <= stamp(h) < end:
                continue
            for t in block(h)["tx"]:
                r = t if isinstance(t, dict) else self.call("getrawtransaction", t, 1)
                for i, x in enumerate(r["vout"]):
                    s = x["scriptPubKey"]
                    dst = (
                        s.get("address")
                        or (s.get("addresses") or ["script:" + s.get("hex", "?")])[0]
                    )
                    if D(x["value"]) > 0:
                        yield Move(
                            self.n, r["txid"], str(i), "", dst, c, D(x["value"]), stamp(h), h, i
                        )

    def cash(self, start, end):
        self.w.warn("Approximate BCH block window (Haskoin)")

        def height(t):
            return self.w.fetch(self.api + "/block/time/" + str(t // 1000))["height"]

        lo = height(start)
        hi = height(end)
        top = self.probe()
        for h in self.bounded(max(0, lo - 4), min(hi + 5, top + 1), setting("UTXO_MAX_BLOCKS")):
            r = self.w.fetch(self.api + "/block/height/" + str(h))
            for b in r:
                if not b["mainchain"] or not start <= b["time"] * 1000 < end:
                    continue
                for pos in range(0, len(b["tx"]), 20):
                    hashes = b["tx"][pos : pos + 20]
                    rows = self.w.fetch(self.api + "/transactions", dict(txids=",".join(hashes)))
                    if len(rows) != len(hashes):
                        self.w.warn("BCH transaction page incomplete")
                    for tx in rows:
                        for i, x in enumerate(tx["outputs"]):
                            if x["value"]:
                                yield Move(
                                    "bch",
                                    tx["txid"],
                                    str(i),
                                    tx["inputs"][0].get("address") or "",
                                    x.get("address") or "script:" + x["pkscript"],
                                    "BCH",
                                    units(x["value"], 8),
                                    b["time"] * 1000,
                                    h,
                                    i,
                                )
