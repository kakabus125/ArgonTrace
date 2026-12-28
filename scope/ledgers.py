# SPDX-FileCopyrightText: 2026 kakabus125
# SPDX-License-Identifier: AGPL-3.0-only
# See NOTICE in the project root for additional terms under AGPLv3 section 7.

"""Time-indexed reads of validated XRP and Stellar ledgers."""

from datetime import datetime

from .local import setting
from .model import D, Gap, Move, units
from .wire import Source


class Ledger(Source):
    def __init__(self, w):
        super().__init__(w)
        self.xrp = self.n == "xrp"
        self.url = (
            self.option("XRP_RPC_URL", "https://xrplcluster.com")
            if self.xrp
            else self.option("XLM_HORIZON_URL", "https://horizon.stellar.org")
        )
        self.times = {}

    def xledger(self, h, expanded=False):
        result = self.w.fetch(
            self.url,
            body={
                "method": "ledger",
                "params": [dict(ledger_index=h, transactions=expanded, expand=expanded)],
            },
            fresh=h == "validated",
        )["result"]
        if not result.get("validated") or "ledger" not in result:
            raise Gap("XRP ledger not validated or unavailable")
        r = result["ledger"]
        self.times[int(r["ledger_index"])] = (946684800 + int(r["close_time"])) * 1000
        return r

    def stellar(self, h):
        if not h:
            r = self.w.fetch(self.url + "/ledgers", dict(order="desc", limit=1), fresh=True)[
                "_embedded"
            ]["records"][0]
        else:
            r = self.w.fetch(self.url + "/ledgers/" + str(h))
        self.times[int(r["sequence"])] = (
            int(datetime.fromisoformat(r["closed_at"]).timestamp()) * 1000
        )
        return int(r["sequence"])

    def probe(self):
        return int(self.xledger("validated")["ledger_index"]) if self.xrp else self.stellar(None)

    def stamp(self, h):
        if h not in self.times:
            if self.xrp:
                self.xledger(h)
            else:
                self.stellar(h)
        return self.times[h]

    def history(self, addr, c, start, end):
        tip = self.probe()
        if end > self.stamp(tip) + 1000:
            self.w.warn("Window beyond last ledger")
        if self.stamp(tip) < start:
            return
        floor = 32570 if self.xrp else 2
        step = max(8, (self.stamp(tip) - start) // (3500 if self.xrp else 4500))
        left = max(floor, tip - step)
        while left > floor and self.stamp(left) >= start:
            step *= 2
            left = max(floor, tip - step)
        lo = self.lower(left, tip + 1, start, self.stamp)
        for h in self.bounded(
            lo, min(tip + 1, lo + setting("MAX_LEDGERS") + 1), setting("MAX_LEDGERS") + 1
        ):
            t = self.stamp(h)
            if t >= end:
                return
            if h - lo >= setting("MAX_LEDGERS"):
                self.w.warn("MAX_LEDGERS reached")
                return
            if self.xrp:
                for i, tx in enumerate(self.xledger(h, True)["transactions"]):
                    r = tx.get("tx_json", tx)
                    meta = tx.get("metaData", tx.get("meta", {}))
                    if (
                        r.get("TransactionType") != "Payment"
                        or meta.get("TransactionResult") != "tesSUCCESS"
                    ):
                        continue
                    drops = meta.get("delivered_amount", meta.get("DeliveredAmount"))
                    if drops is None and not int(r.get("Flags", 0)) & 131072:
                        drops = r.get("Amount", r.get("DeliverMax"))
                    if isinstance(drops, str) and drops.isdigit():
                        yield Move(
                            "xrp",
                            tx.get("hash") or r["hash"],
                            str(meta.get("TransactionIndex", i)),
                            r["Account"],
                            r["Destination"],
                            "XRP",
                            units(drops, 6),
                            t,
                            h,
                            i,
                            str(r.get("DestinationTag", "")),
                        )
                    elif drops in (None, "unavailable"):
                        self.w.warn("Delivered XRP amount unavailable")
            else:
                q = dict(order="asc", limit=min(200, setting("PAGE_LIMIT")), join="transactions")
                for _ in range(setting("MAX_PAGES")):
                    rows = self.w.fetch(self.url + f"/ledgers/{h}/payments", q)["_embedded"][
                        "records"
                    ]
                    for i, x in enumerate(rows):
                        if (
                            x.get("transaction_successful")
                            and x.get("asset_type") == "native"
                            and x["type"]
                            in (
                                "payment",
                                "path_payment_strict_receive",
                                "path_payment_strict_send",
                            )
                        ):
                            yield Move(
                                "xlm",
                                x["transaction_hash"],
                                str(x["id"]),
                                x["from"],
                                x["to"],
                                "XLM",
                                D(x["amount"]),
                                t,
                                h,
                                i,
                                str((x.get("transaction") or {}).get("memo", "")),
                            )
                    if len(rows) < q["limit"]:
                        break
                    q["cursor"] = rows[-1]["paging_token"]
                else:
                    self.w.warn("Horizon page limit reached")
