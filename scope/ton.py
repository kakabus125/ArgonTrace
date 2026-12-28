# SPDX-FileCopyrightText: 2026 kakabus125
# SPDX-License-Identifier: AGPL-3.0-only
# See NOTICE in the project root for additional terms under AGPLv3 section 7.

"""TON Center v3. Use account logical time for ordering and a canonical master per Jetton."""

import base64

from .local import setting
from .model import (
    ASSETS,
    Gap,
    Move,
    Receipt,
    friendly,
    identify,
    tonaddr,
    tonhash,
    units,
)
from .wire import Source


class Ton(Source):
    def __init__(self, w):
        super().__init__(w)
        self.url = self.option("TONCENTER_URL", "https://toncenter.com/api/v3")
        key = w.store.key("TONCENTER_API_KEY")
        self.h = {"X-API-Key": key} if key else {}

    def get(self, path, fresh=False, **args):
        return self.w.fetch(self.url + "/" + path, args, headers=self.h, fresh=fresh)

    def probe(self):
        return self.get("masterchainInfo", True)["last"]["seqno"]

    def balance(self, a, c):
        token, d = ASSETS["ton"][c]
        if token:
            ws = self.get("jetton/wallets", owner_address=a, jetton_address=token)["jetton_wallets"]
            return sum(
                (
                    units(x["balance"], d)
                    for x in ws
                    if tonaddr(x["jetton"]) == token and tonaddr(x["owner"]) == a
                ),
                units(0, d),
            )
        rows = self.get("accountStates", address=a, include_boc="false")["accounts"]
        return units(next((r["balance"] for r in rows if tonaddr(r["address"]) == a), 0), 9)

    def inbound(self, t):
        m = t.get("in_msg") or {}
        if (
            t["description"].get("aborted")
            or m.get("bounced")
            or not m.get("source")
            or not m.get("destination")
            or not int(m.get("value") or 0)
        ):
            return
        memo = ((m.get("message_content") or {}).get("decoded") or {}).get("comment") or ""
        return Move(
            "ton",
            tonhash(t["hash"]),
            tonhash(m["hash"]),
            tonaddr(m["source"]),
            tonaddr(m["destination"]),
            "TON",
            units(m["value"], 9),
            int(t["now"]) * 1000,
            int(t["mc_block_seqno"]),
            int(t["lt"]),
            memo,
            extra={"kind": "inbound message", "message": tonhash(m["hash"])},
        )

    def action(self, a, tx=None):
        if not a.get("success") or a.get("finality", "finalized") != "finalized":
            return
        details = a["details"]
        kind = a["type"]
        if kind == "jetton_transfer":
            token = tonaddr(details["asset"])
            src = details["sender"]
            dst = details["receiver"]
            value = details["amount"]
        elif kind == "ton_transfer":
            token = None
            src = details["source"]
            dst = details["destination"]
            value = details["value"]
        else:
            return
        if not src or not dst or not int(value):
            return
        coin, d = identify("ton", token)
        txs = [tonhash(t) for t in a.get("transactions", [])]
        if not txs or (tx and tx not in txs):
            return
        key = tonhash(a["action_id"])
        return Move(
            "ton",
            tx or txs[0],
            key,
            tonaddr(src),
            tonaddr(dst),
            coin,
            units(value, d),
            int(a["start_utime"]) * 1000,
            int(a.get("trace_mc_seqno_end") or 0),
            int(a["start_lt"]),
            details.get("comment") or "",
            token,
            {
                "kind": kind,
                "action": key,
                "transactions": txs,
                "end_lt": int(a["end_lt"]),
                "raw_units": str(value),
            },
        )

    def history(self, addr, c, start, end):
        # Successful actions associate one transfer with both owners, even across shards.
        q = dict(start_utime=start // 1000, end_utime=(end - 1) // 1000, sort="asc")
        if addr:

            def read(n, off):
                return self.get(
                    "actions",
                    account=addr,
                    action_type="ton_transfer" if c == "TON" else "jetton_transfer",
                    limit=n,
                    offset=off,
                    **q,
                )["actions"]

            for row in self.pages(read, min(256, setting("PAGE_LIMIT")), True):
                m = self.action(row)
                if m and m.coin == c and addr in (m.sender, m.recipient):
                    yield m
            return
        token, d = ASSETS["ton"][c]

        def read(n, off):
            if token:
                return self.get("jetton/transfers", jetton_master=token, limit=n, offset=off, **q)[
                    "jetton_transfers"
                ]
            return self.get("transactions", limit=n, offset=off, **q)["transactions"]

        for t in self.pages(read, min(256, setting("PAGE_LIMIT"))):
            if not token:
                m = self.inbound(t)
                if m:
                    yield m
            elif (
                not t["transaction_aborted"]
                and tonaddr(t["jetton_master"]) == token
                and t.get("source")
                and t.get("destination")
            ):
                memo = (t.get("decoded_forward_payload") or {}).get("comment") or ""
                yield Move(
                    "ton",
                    tonhash(t["transaction_hash"]),
                    str(t["transaction_lt"]),
                    tonaddr(t["source"]),
                    tonaddr(t["destination"]),
                    c,
                    units(t["amount"], d),
                    int(t["transaction_now"]) * 1000,
                    0,
                    int(t["transaction_lt"]),
                    memo,
                    token,
                )

    def receipt(self, tx):
        h = base64.b64encode(bytes.fromhex(tx)).decode()
        rows = self.get("transactions", True, hash=h)["transactions"]
        t = next((x for x in rows if tonhash(x["hash"]) == tx), None)
        if not t:
            rows = self.get("transactionsByMessage", True, msg_hash=h, direction="in")[
                "transactions"
            ]
            t = next(
                (
                    x
                    for x in rows
                    if (x.get("in_msg") or {}).get("hash") and tonhash(x["in_msg"]["hash"]) == tx
                ),
                None,
            )
            if not t:
                raise Gap("TON transaction not found")
            tx = tonhash(t["hash"])
            h = t["hash"]
        height = int(t["mc_block_seqno"])
        ok = t["description"].get("aborted") is False and not (t.get("in_msg") or {}).get("bounced")
        moves = []
        if ok:
            a = self.get("actions", True, tx_hash=h, limit=256)
            if len(a["actions"]) >= 256:
                self.w.warn("TON actions truncated")
            moves = [m for row in a["actions"] if (m := self.action(row, tx))]
            incoming = self.inbound(t)
            if incoming and not any(
                m.coin == "TON"
                and (m.sender, m.recipient, m.value)
                == (incoming.sender, incoming.recipient, incoming.value)
                for m in moves
            ):
                # Includes message value for contract calls, kept for inspection only.
                incoming.extra["unverified"] = True
                moves.append(incoming)
        tip = int(self.probe())
        return Receipt(
            "ton",
            tx,
            ok,
            int(t["now"]) * 1000,
            height,
            max(0, tip - height + 1),
            units(t["total_fees"], 9),
            moves,
            t.get("finality", "finalized") == "finalized"
            and height > 0
            and tip >= height
            and not t.get("emulated"),
            dict(
                account=tonaddr(t["account"]),
                friendly=friendly(t["account"]),
                lt=t["lt"],
                trace=t.get("trace_id"),
            ),
        )
