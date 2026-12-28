# SPDX-FileCopyrightText: 2026 kakabus125
# SPDX-License-Identifier: AGPL-3.0-only
# See NOTICE in the project root for additional terms under AGPLv3 section 7.

"""Read finalized System/SPL instructions. Token accounts are mapped to their owners."""

from collections import Counter
from urllib.parse import quote

from .local import setting
from .model import ASSETS, Budget, Gap, Move, Receipt, identify, units
from .wire import Source

FINAL = {"commitment": "finalized"}
FORMAT = {**FINAL, "encoding": "jsonParsed", "maxSupportedTransactionVersion": 1}
SYSTEM = "11111111111111111111111111111111"
SPL = ("TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA", "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb")


class Solana(Source):
    def __init__(self, w):
        super().__init__(w)
        key = w.store.key("HELIUS_API_KEY")
        self.url = self.option(
            "SOL_RPC_URL",
            "https://mainnet.helius-rpc.com/?api-key=" + quote(key, safe="")
            if key
            else "https://api.mainnet-beta.solana.com",
        )
        self.accounts = {}

    def call(self, op, *args, fresh=False):
        return self.w.rpc(self.url, op, list(args), fresh)

    def probe(self):
        return int(self.call("getSlot", FINAL, fresh=True))

    def tokens(self, a, c):
        if (a, c) not in self.accounts:
            self.accounts[a, c] = self.call(
                "getTokenAccountsByOwner",
                a,
                {"mint": ASSETS["sol"][c][0]},
                {**FINAL, "encoding": "jsonParsed"},
            )["value"]
        return self.accounts[a, c]

    def balance(self, a, c):
        if c == "SOL":
            return units(self.call("getBalance", a, FINAL)["value"], 9)
        return units(
            sum(
                int(t["account"]["data"]["parsed"]["info"]["tokenAmount"]["amount"])
                for t in self.tokens(a, c)
            ),
            ASSETS["sol"][c][1],
        )

    def parse(self, data, slot, ts, order=-1, selected=None):
        tx = data["transaction"]
        meta = data.get("meta")
        if not meta or meta.get("err", True) is not None:
            return []
        msg = tx["message"]
        sig = tx["signatures"][0]
        keys = [v["pubkey"] if isinstance(v, dict) else v for v in msg["accountKeys"]]
        owners = {}
        for group in ("preTokenBalances", "postTokenBalances"):
            for r in meta.get(group) or []:
                owners[keys[r["accountIndex"]]] = (r.get("owner"), r["mint"])
        inner = {x["index"]: x["instructions"] for x in (meta.get("innerInstructions") or [])}
        parts = []
        for i, op in enumerate(msg["instructions"]):
            parts.append((str(i), op))
            parts.extend((f"{i}.{j}", sub) for j, sub in enumerate(inner.get(i, [])))
        memo = " | ".join(
            p["parsed"]
            for _, p in parts
            if p.get("program") == "spl-memo" and isinstance(p.get("parsed"), str)
        )
        out = []
        for idx, (eid, op) in enumerate(parts):
            p = op.get("parsed")
            if not isinstance(p, dict) or p.get("type") not in (
                "transfer",
                "transferChecked",
                "transferWithSeed",
            ):
                continue
            x = p["info"]
            src = x.get("source")
            dst = x.get("destination")
            if not src or not dst:
                continue
            extra = {"instruction": idx, "tx_index": order}
            if op.get("programId") == SYSTEM:
                value = x.get("lamports", 0)
                token = None
            elif op.get("programId") in SPL:
                left, sm = owners.get(src, (None, None))
                right, dm = owners.get(dst, (None, None))
                token = x.get("mint") or sm or dm
                if not token or any(t and t != token for t in (sm, dm)):
                    if selected != "SOL":
                        self.w.warn("Missing or inconsistent SPL mint")
                    continue
                value = x.get("amount") or (x.get("tokenAmount") or {}).get("amount")
                extra.update(source_account=src, destination_account=dst)
                if not left or not right:
                    extra["unverified"] = True
                    if identify("sol", token)[0] != "UNKNOWN" and selected in (
                        None,
                        identify("sol", token)[0],
                    ):
                        self.w.warn("Unresolved SPL account owner")
                src = left or src
                dst = right or dst
            else:
                continue
            c, d = identify("sol", token)
            if int(value) > 0:
                out.append(
                    Move(
                        "sol",
                        sig,
                        eid,
                        src,
                        dst,
                        c,
                        units(value, d),
                        int(ts) * 1000,
                        int(slot),
                        order * 1000000 + idx if order >= 0 else idx,
                        memo,
                        token,
                        extra,
                    )
                )
        return out

    def load(self, tx, fresh):
        data = self.call("getTransaction", tx, FORMAT, fresh=fresh)
        if (
            not data
            or data["transaction"]["signatures"][0] != tx
            or not data.get("meta")
            or data.get("blockTime") is None
        ):
            raise Gap("Finalized transaction unavailable")
        return data

    def receipt(self, tx):
        data = self.load(tx, True)
        slot = data["slot"]
        ts = data["blockTime"]
        meta = data["meta"]
        # A skipped slot is not a confirmation. Count block heights instead.
        tip = self.call("getBlockHeight", FINAL, fresh=True)
        b = self.call(
            "getBlock",
            slot,
            {**FINAL, "transactionDetails": "signatures", "rewards": False},
            fresh=True,
        )
        if not b or tx not in b["signatures"] or b.get("blockHeight") is None:
            raise Gap("Cannot confirm slot inclusion")
        confirmations = max(0, tip - b["blockHeight"] + 1)
        return Receipt(
            "sol",
            tx,
            meta["err"] is None,
            ts * 1000,
            slot,
            confirmations,
            units(meta["fee"], 9),
            self.parse(data, slot, ts, b["signatures"].index(tx)),
            confirmations > 0,
            dict(block_height=b["blockHeight"], commitment="finalized"),
        )

    def signatures(self, a, start, end):
        params = {**FINAL, "limit": min(1000, setting("PAGE_LIMIT"))}
        for _ in range(setting("HISTORY_PAGES")):
            batch = self.call("getSignaturesForAddress", a, params)
            oldest = False
            for r in batch:
                if r.get("err"):
                    continue
                if r.get("blockTime") is None:
                    self.w.warn("Signature timestamp unavailable")
                    continue
                t = r["blockTime"] * 1000
                if t < start:
                    oldest = True
                if start <= t < end:
                    yield r["signature"], r["slot"]
            if oldest or len(batch) < params["limit"]:
                return
            params["before"] = batch[-1]["signature"]
        self.w.warn("Solana signature page limit reached")

    def history(self, a, c, start, end):
        if not a:
            yield from self.blocks(c, start, end)
            return
        addresses = [a] + ([r["pubkey"] for r in self.tokens(a, c)] if c != "SOL" else [])
        signatures = {}
        for addr in addresses:
            signatures.update(self.signatures(addr, start, end))
        if (
            not signatures
            and "Solana signature page limit reached" in self.w.warnings
            and end - start <= setting("SOL_MAX_BLOCKS") * 300
        ):
            for m in self.blocks(c, start, end):
                if a in (m.sender, m.recipient):
                    yield m
            return
        indexes = {}
        counts = Counter(signatures.values())
        for tx, slot in sorted(signatures.items(), key=lambda x: x[1]):
            try:
                data = self.load(tx, False)
                if counts[slot] > 1:
                    if slot not in indexes:
                        b = self.call(
                            "getBlock",
                            slot,
                            {**FINAL, "transactionDetails": "signatures", "rewards": False},
                        )
                        indexes[slot] = {sig: i for i, sig in enumerate(b["signatures"])}
                for m in self.parse(
                    data, slot, data["blockTime"], indexes.get(slot, {}).get(tx, -1), c
                ):
                    if m.coin == c and a in (m.sender, m.recipient):
                        yield m
            except Budget:
                raise
            except Gap as e:
                self.w.warn(str(e))

    def blocks(self, c, start, end):
        last = self.probe()
        first = self.call("getFirstAvailableBlock")
        times = {}

        def stamp(slot):
            if slot not in times:
                try:
                    t = self.call("getBlockTime", slot)
                except Budget:
                    raise
                except Gap:
                    t = None
                if t is None:
                    xs = self.call("getBlocksWithLimit", slot, 1, FINAL)
                    if not xs:
                        raise Gap("Slot outside archive")
                    t = self.call("getBlockTime", xs[0])
                if t is None:
                    raise Gap("Slot timestamp missing")
                times[slot] = t * 1000
            return times[slot]

        tiptime = stamp(last)
        if tiptime < end - 1000:
            self.w.warn("Window extends beyond finalized Solana data")
        if tiptime < start:
            return
        # Interpolate between sampled timestamps, with a binary fallback for uneven progress.
        lo, hi = first, last
        target = max(first, last - max(1, (tiptime - start) // 300))
        prev, pt = last, tiptime
        for _ in range(10):
            if lo >= hi:
                break
            target = max(lo, min(hi - 1, target))
            t = stamp(target)
            if t < start:
                lo = target + 1
            else:
                hi = target
            slope = (t - pt) / (target - prev) if target != prev else 0
            prev, pt = target, t
            if slope < 100 or slope > 1200:
                slope = 270
            target += int((start - t) / slope) if t != start else -1
        lo = self.lower(lo, hi, start, stamp)
        if lo == first and start < stamp(first):
            self.w.warn("Start precedes available Solana archive")
        cap = setting("SOL_MAX_BLOCKS")
        blocks = (
            self.call("getBlocksWithLimit", lo, min(500000, cap + 1), FINAL) if lo <= last else []
        )
        for i, h in enumerate(blocks):
            if i >= cap:
                if stamp(h) < end:
                    self.w.warn("SOL_MAX_BLOCKS reached")
                break
            block = self.call(
                "getBlock", h, {**FORMAT, "rewards": False, "transactionDetails": "full"}
            )
            if not block or block["blockTime"] is None:
                self.w.warn("Missing finalized block")
                continue
            ts = block["blockTime"]
            if ts * 1000 >= end:
                break
            for j, data in enumerate(block["transactions"]):
                for m in self.parse(data, h, ts, j, c):
                    if m.coin == c:
                        yield m
