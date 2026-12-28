# SPDX-FileCopyrightText: 2026 kakabus125
# SPDX-License-Identifier: AGPL-3.0-only
# See NOTICE in the project root for additional terms under AGPLv3 section 7.

"""Contract log inspection, validated EVM endpoints and solid TRON receipts."""

from collections import Counter

from .local import setting
from .model import (
    ASSETS,
    EVM,
    Budget,
    Gap,
    Move,
    Receipt,
    identify,
    integer,
    tronaddr,
    un58,
    units,
)
from .wire import Source, routes

SIGNATURE = "ddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"


def logmove(n, r, tx, ms, h, i):
    a = r.get("topics") or []
    if (
        len(a) != 3
        or a[0].lower().removeprefix("0x") != SIGNATURE
        or r.get("removed")
        or len(r.get("data", "").removeprefix("0x")) != 64
    ):
        return

    def address(x):
        return tronaddr(x) if n == "tron" else x.lower()

    token = address(r["address"])
    c, d = identify(n, token)
    src, dst = (address("0x" + v[-40:]) for v in a[1:])
    pos = integer(r.get("logIndex", i))
    return Move(
        n,
        tx,
        str(pos) if n == "tron" else hex(pos),
        src,
        dst,
        c,
        units(int(r["data"], 16), d),
        ms,
        h,
        pos,
        contract=token,
        extra={"raw_units": str(int(r["data"], 16))},
    )


class Tron(Source):
    def __init__(self, w):
        super().__init__(w)
        self.url = self.option("TRONGRID_URL", "https://api.trongrid.io")
        key = w.store.key("TRONGRID_API_KEY")
        self.h = {"TRON-PRO-API-KEY": key} if key else {}

    def call(self, op, body=None, fresh=True):
        return self.w.fetch(
            self.url + "/walletsolidity/" + op, body=body, headers=self.h, fresh=fresh
        )

    def probe(self):
        return self.call("getnowblock")["block_header"]["raw_data"]["number"]

    def balance(self, a, c):
        rows = self.w.fetch(
            self.url + "/v1/accounts/" + a, {"only_confirmed": "true"}, headers=self.h
        )["data"]
        if not rows:
            return units(0, 6)
        r = rows[0]
        token, d = ASSETS["tron"][c]
        if not token:
            return units(r.get("balance", 0), 6)
        if "trc20" in r:
            return units(sum(int(x.get(token, 0)) for x in r["trc20"]), d)
        args = dict(
            owner_address=a,
            contract_address=token,
            function_selector="balanceOf(address)",
            parameter=un58(a)[1:21].hex().zfill(64),
            visible=True,
        )
        r = self.w.fetch(
            self.url + "/wallet/triggerconstantcontract", body=args, headers=self.h
        )
        return units(int(r["constant_result"][0], 16), d)

    def native(self, t, ms, h):
        for i, k in enumerate(t["raw_data"].get("contract", [])):
            if k["type"] != "TransferContract":
                continue
            val = k["parameter"]["value"]
            memo = t["raw_data"].get("data", "")
            try:
                memo = bytes.fromhex(memo).decode()
            except ValueError:
                pass
            yield Move(
                "tron",
                t["txID"],
                "trx:" + str(i),
                tronaddr(val["owner_address"]),
                tronaddr(val["to_address"]),
                "TRX",
                units(val["amount"], 6),
                ms,
                h,
                i,
                memo,
            )

    def receipt(self, tx):
        r = self.call("gettransactioninfobyid", dict(value=tx, visible=True))
        if r.get("id") != tx:
            raise Gap("Solid transaction not found")
        ms = r["blockTimeStamp"]
        h = r["blockNumber"]
        success = (
            r.get("result", "SUCCESS") == "SUCCESS"
            and r.get("receipt", {}).get("result", "SUCCESS") == "SUCCESS"
        )
        moves = []
        if success:
            for i, log in enumerate(r.get("log", [])):
                m = logmove("tron", log, tx, ms, h, i)
                if m:
                    moves.append(m)
            if not r.get("contract_address"):
                t = self.call("gettransactionbyid", dict(value=tx, visible=True))
                if t.get("txID") != tx:
                    raise Gap("TRON data mismatch")
                success = all(
                    op.get("contractRet") == "SUCCESS" for op in t.get("ret", [])
                )
                if success:
                    moves.extend(self.native(t, ms, h))
        tip = self.probe()
        return Receipt(
            "tron",
            tx,
            success,
            ms,
            h,
            max(0, tip - h + 1),
            units(r.get("fee", 0), 6),
            moves,
            tip >= h,
            dict(solid_height=tip),
        )

    def history(self, a, c, start, end):
        token, d = ASSETS["tron"][c]
        params = dict(
            only_confirmed="true",
            order_by="block_timestamp,asc",
            min_timestamp=start,
            max_timestamp=end - 1,
            limit=min(setting("PAGE_LIMIT"), 200),
        )
        if not a:
            if not token:
                raise Gap("TRX requires an address")
            path = "contracts/" + token + "/events"
            params["event_name"] = "Transfer"
        else:
            path = "accounts/" + a + "/transactions"
            if token:
                path += "/trc20"
                params["contract_address"] = token
        index = Counter()
        for _ in range(setting("HISTORY_PAGES" if a else "MAX_PAGES")):
            data = self.w.fetch(self.url + "/v1/" + path, params, headers=self.h)
            for x in data["data"]:
                ms = (
                    x.get("block_timestamp")
                    or x.get("blockTimeStamp")
                    or x["raw_data"]["timestamp"]
                )
                if not token:
                    if all(q.get("contractRet") == "SUCCESS" for q in x.get("ret", [])):
                        yield from self.native(x, ms, x.get("blockNumber", 0))
                    continue
                tx = x["transaction_id"]
                if a:
                    if (
                        x.get("type") != "Transfer"
                        or x["token_info"]["address"] != token
                    ):
                        continue
                    p = x
                    h = 0
                    event = "row:" + str(index[tx])
                    index[tx] += 1
                else:
                    if x.get("contract_address") != token:
                        continue
                    p = x["result"]
                    h = x["block_number"]
                    event = str(x.get("event_index", index[tx]))
                    index[tx] += 1
                src = p.get("from", p.get("_from", p.get("0")))
                dst = p.get("to", p.get("_to", p.get("1")))
                value = p.get("value", p.get("_value", p.get("2")))
                yield Move(
                    "tron",
                    tx,
                    event,
                    tronaddr(src),
                    tronaddr(dst),
                    c,
                    units(value, d),
                    ms,
                    h,
                    -1 if a else int(event),
                    contract=token,
                )
            after = data["meta"].get("fingerprint")
            if not after or not data["data"]:
                return
            if after == params.get("fingerprint"):
                break
            params["fingerprint"] = after
        self.w.warn("TronGrid page limit reached")


class Ethereum(Source):
    def __init__(self, w):
        super().__init__(w)
        self.native, self.chain, first, second, _, _ = EVM[self.n]
        self.urls = routes(
            self.n.upper() + "_RPC_URL", ["https://" + first, "https://" + second]
        )
        self.ready = False
        self.headers = {}
        self.key = w.store.key("ETHERSCAN_API_KEY")

    def call(self, op, *params, fresh=False):
        while self.urls:
            url = self.urls[0]
            try:
                if not self.ready:
                    if integer(self.w.rpc(url, "eth_chainId", [], True)) != self.chain:
                        raise Gap("RPC chain ID mismatch")
                    self.ready = True
                return self.w.rpc(url, op, list(params), fresh)
            except Budget:
                raise
            except Gap:
                if len(self.urls) == 1:
                    raise
                self.ready = False
                self.urls.pop(0)
                self.w.switches = getattr(self.w, "switches", 0) + 1

    def probe(self):
        return integer(self.call("eth_blockNumber", fresh=True))

    def header(self, h):
        if h not in self.headers:
            x = self.call("eth_getBlockByNumber", hex(h), False)
            if not x or integer(x["number"]) != h:
                raise Gap("Block header unavailable")
            self.headers[h] = integer(x["timestamp"]) * 1000
        return self.headers[h]

    def height(self, t, tip):
        # Exponentially bracket the target near the tip, then refine by block timestamps.
        right = tip
        if self.header(right) < t:
            return right + 1
        span = max(
            2,
            int(
                (self.header(right) - t)
                / {"eth": 12000, "bsc": 450, "arbitrum": 250}.get(self.n, 2000)
            ),
        )
        left = max(0, tip - span)
        while left > 0 and self.header(left) >= t:
            right = left
            span *= 2
            left = max(0, tip - span)
        if self.header(left) >= t:
            return left
        for _ in range(5):
            if right - left <= 1:
                return right
            duration = max(1, self.header(right) - self.header(left))
            mid = min(
                right - 1,
                max(
                    left + 1,
                    left + (t - self.header(left)) * (right - left) // duration,
                ),
            )
            if self.header(mid) < t:
                left = mid
            else:
                right = mid
        return self.lower(left + 1, right, t, self.header)

    def balance(self, a, c):
        token, d = ASSETS[self.n][c]
        if token:
            v = self.call(
                "eth_call",
                dict(to=token, data="0x70a08231" + a[2:].zfill(64)),
                "latest",
            )
        else:
            v = self.call("eth_getBalance", a, "latest")
        return units(integer(v), d)

    def payment(self, x, ms, h):
        if not x.get("to") or not integer(x["value"]):
            return
        return Move(
            self.n,
            x["hash"].lower(),
            "native",
            x["from"].lower(),
            x["to"].lower(),
            self.native,
            units(integer(x["value"]), 18),
            ms,
            h,
            integer(x.get("transactionIndex", 0)),
        )

    def receipt(self, tx):
        r = self.call("eth_getTransactionReceipt", tx, fresh=True)
        if not r or r["transactionHash"].lower() != tx:
            raise Gap("Mined transaction not found")
        x = self.call("eth_getTransactionByHash", tx, fresh=True)
        if not x or x["hash"].lower() != tx or x["blockHash"] != r["blockHash"]:
            raise Gap("Receipt and transaction disagree")
        h = integer(r["blockNumber"])
        block = self.call("eth_getBlockByNumber", hex(h), False, fresh=True)
        if block["hash"] != r["blockHash"]:
            raise Gap("Block no longer canonical")
        ms = integer(block["timestamp"]) * 1000
        tip = self.probe()
        ok = integer(r["status"]) == 1
        moves = []
        if ok:
            native = self.payment(x, ms, h)
            if native:
                moves.append(native)
            for i, v in enumerate(r.get("logs", [])):
                m = logmove(self.n, v, tx, ms, h, i)
                if m:
                    moves.append(m)
        price = r.get("effectiveGasPrice") or x.get("gasPrice")
        fee = (
            units(integer(r["gasUsed"]) * integer(price), 18)
            if price is not None
            else None
        )
        return Receipt(
            self.n,
            tx,
            ok,
            ms,
            h,
            max(0, tip - h + 1),
            fee,
            moves,
            tip >= h,
            dict(block_hash=r["blockHash"], sender=x["from"], recipient=x.get("to")),
        )

    def scan(self, a, c, lo, hi):
        token, d = ASSETS[self.n][c]
        base = dict(
            apikey=self.key,
            chainid=self.chain,
            module="account" if a else "logs",
            action=("tokentx" if token else "txlist") if a else "getLogs",
            sort="asc",
        )
        if a:
            base.update(
                address=a, startblock=lo, endblock=hi - 1, contractaddress=token
            )
        else:
            base.update(
                address=token, fromBlock=lo, toBlock=hi - 1, topic0="0x" + SIGNATURE
            )

        def read(n, off):
            r = self.w.fetch(
                "https://api.etherscan.io/v2/api",
                {**base, "page": off // n + 1, "offset": n},
            )
            if isinstance(r["result"], list):
                return r["result"]
            raise Gap("Etherscan query unavailable")

        idx = Counter()
        for x in self.pages(read, min(1000, setting("PAGE_LIMIT")), bool(a)):
            h = integer(x["blockNumber"])
            ms = integer(x["timeStamp"]) * 1000
            if not a:
                m = logmove(self.n, x, x["transactionHash"], ms, h, 0)
                if m:
                    yield m
            elif token and x["contractAddress"].lower() == token:
                tx = x["hash"].lower()
                i = idx[tx]
                idx[tx] += 1
                yield Move(
                    self.n,
                    tx,
                    "seq:" + str(i),
                    x["from"].lower(),
                    x["to"].lower(),
                    c,
                    units(x["value"], d),
                    ms,
                    h,
                    integer(x["transactionIndex"]) * 10000 + i,
                    contract=token,
                )
            elif not token and x["isError"] == "0":
                m = self.payment(x, ms, h)
                if m:
                    yield m

    def logs(self, token, lo, hi, topics):
        try:
            rows = self.call(
                "eth_getLogs",
                dict(address=token, fromBlock=hex(lo), toBlock=hex(hi), topics=topics),
            )
        except Budget:
            raise
        except Gap:
            if hi <= lo:
                raise
            mid = (lo + hi) // 2
            yield from self.logs(token, lo, mid, topics)
            yield from self.logs(token, mid + 1, hi, topics)
            return
        if len(rows) >= 10000:
            self.w.warn("RPC log cap possible")
        for x in rows:
            h = integer(x["blockNumber"])
            ms = (
                integer(x["blockTimestamp"]) * 1000
                if x.get("blockTimestamp")
                else self.header(h)
            )
            if x["address"].lower() != token:
                continue
            m = logmove(self.n, x, x["transactionHash"].lower(), ms, h, 0)
            if m:
                yield m

    def history(self, a, c, start, end):
        token, _ = ASSETS[self.n][c]
        tip = self.probe()
        lo = self.height(start, tip)
        hi = self.height(end, tip)
        if end > self.header(tip) + 1000:
            self.w.warn("End beyond RPC tip")
        if hi <= lo:
            return
        if self.key and (a or token):
            try:
                yield from list(self.scan(a, c, lo, hi))
                return
            except Budget:
                raise
            except Gap:
                self.w.switches = getattr(self.w, "switches", 0) + 1
                # Never mix indexed page sequence IDs with RPC log IDs.
                # A failed indexed pass is discarded before reading RPC.

        if token:
            topic = "0x" + SIGNATURE
            selectors = [[topic]]
            if a:
                addr = "0x" + a[2:].zfill(64)
                selectors = [[topic, addr], [topic, None, addr]]
            step = setting("WALLET_LOG_BLOCKS")
            for x in range(lo, hi, step):
                for args in selectors:
                    yield from self.logs(token, x, min(hi, x + step) - 1, args)
        else:
            for h in self.bounded(
                lo,
                hi,
                setting("WALLET_NATIVE_BLOCKS" if a else "EVM_MAX_NATIVE_BLOCKS"),
            ):
                b = self.call("eth_getBlockByNumber", hex(h), True)
                ms = integer(b["timestamp"]) * 1000
                for x in b["transactions"]:
                    m = self.payment(x, ms, h)
                    if m and (not a or a in (m.sender, m.recipient)):
                        r = self.call("eth_getTransactionReceipt", m.txid)
                        if not r:
                            self.w.warn("Missing transaction receipt")
                        elif integer(r["status"]) == 1:
                            yield m
