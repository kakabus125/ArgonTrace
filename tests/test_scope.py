# SPDX-FileCopyrightText: 2026 kakabus125
# SPDX-License-Identifier: AGPL-3.0-only
# See NOTICE in the project root for additional terms under AGPLv3 section 7.

import base64
import os
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from unittest import TestCase
from unittest.mock import patch

from scope.criteria import Score, Window, matches, moment, window, zone
from scope.engine import check_payment
from scope.entry import dispatch, parser
from scope.flow import Flow, event_choice, labels
from scope.local import Store
from scope.model import (
    ASSETS,
    EVM,
    FULL,
    D,
    Invalid,
    Move,
    Receipt,
    account,
    fmt,
    friendly,
    select,
    tonaddr,
    transaction,
    tronaddr,
    un58,
    units,
)
from scope.sources import SOURCES, provider
from scope.wire import Wire

A = "0:" + "12" * 32
B = "0:" + "34" * 32
C = "0:" + "56" * 32
H = "01" * 32


def args(*xs):
    return parser().parse_args(list(xs))


def transfer(i, src, dst, val, t=None, n="ton", coin="TON"):
    return Move(
        n,
        str(i).zfill(64),
        str(i),
        src,
        dst,
        coin,
        D(str(val)),
        (i if t is None else t) * 1000,
        1,
        i,
        contract=ASSETS[n][coin][0],
    )


def receipt(m):
    return Receipt(m.network, m.txid, True, m.ms, 100, 6, D("0.01"), [m])


class Fixture(TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.s = Store(self.temp.name)
        self.addCleanup(self.s.log.handlers[0].close)
        self.env = patch.dict(
            os.environ,
            {"LEDGERSCOPE_HOME": self.temp.name, "REQUEST_INTERVAL": "0", "PAGE_DELAY": "0"},
        )
        self.env.start()
        self.addCleanup(self.env.stop)

    def source(self, n):
        return provider(Wire(n, self.s, False))


class Contracts(Fixture):
    def test_inventory(self):
        self.assertEqual(len(ASSETS), 16)
        self.assertEqual(len(FULL), 11)
        self.assertEqual(set(SOURCES), set(ASSETS))
        for n in FULL:
            for fn in ("balance", "receipt", "history", "probe"):
                self.assertTrue(callable(getattr(self.source(n), fn)))

    def test_evm_assets(self):
        for n in EVM:
            for c, (addr, d) in ASSETS[n].items():
                if addr:
                    self.assertEqual(account(n, addr), addr)

    def test_aliases(self):
        for network, coin, n in [
            ("ton", "GRAM", "ton"),
            ("solana", "sol", "sol"),
            ("bitcoin", "BTC", "btc"),
            ("ethereum", "ETH", "eth"),
        ]:
            self.assertEqual(list(select(network, coin, True)), [n])

    def test_all_usdt(self):
        self.assertEqual(
            set(select("auto", "USDT")), set(("ton", "eth", "bsc", "sol", "avalanche", "tron"))
        )

    def test_explicit_alias(self):
        self.assertEqual(select("polygon", "USDT"), {"polygon": "USDT0"})

    def test_unsupported(self):
        for args0 in [("ltc", "LTC", True), ("eth", "BTC", False), ("auto", "USDT", True)]:
            with self.assertRaises(Invalid):
                select(*args0)

    def test_ton_shapes(self):
        for raw in [A, "-1:" + "FE" * 32, ASSETS["ton"]["NOT"][0]]:
            self.assertEqual(tonaddr(friendly(raw)), raw)
            self.assertEqual(tonaddr(friendly(raw, 81)), raw)
            self.assertTrue(matches("ton", raw, "=" + friendly(raw)))
            self.assertTrue(matches("ton", raw, friendly(raw)[-7:]))

    def test_ton_bad_crc(self):
        with self.assertRaises(Invalid):
            account("ton", friendly(A)[:-1] + "X")

    def test_ton_hash(self):
        for h in [H, "0x" + H, base64.urlsafe_b64encode(bytes.fromhex(H)).decode().rstrip("=")]:
            self.assertEqual(transaction("ton", h), H)

    def test_solana_mint_lengths(self):
        for m, d in ASSETS["sol"].values():
            if m:
                self.assertEqual(len(un58(m)), 32)

    def test_invalid_wallet(self):
        for n in FULL:
            with self.assertRaises(Invalid):
                account(n, "wrong")

    def test_bitcoin_checksum(self):
        for a in (
            "1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa",
            "bc1qll80mgfqpw2xer67fur2ar2amsd62mpgrygrzuvqlg4sya9tnfashujjhp",
        ):
            self.assertEqual(account("btc", a), a)
            with self.assertRaises(Invalid):
                account("btc", a[:-1] + "Q")

    def test_tron_checksum(self):
        self.assertEqual(tronaddr("0x" + "00" * 20), "T9yD14Nj9j7xAB4dbGeiX9h8unkKHxuWwb")
        for a, d in ASSETS["tron"].values():
            if a:
                self.assertEqual(tronaddr(a), a)

    def test_cli_no_examples(self):
        self.assertNotIn("demo", parser().format_help().lower())

    def test_precision(self):
        self.assertEqual(
            fmt(units(123456789123456789123456789, 18)), "123456789.123456789123456789"
        )

    def test_registry(self):
        self.assertEqual(len(dispatch(args("--list-networks"), self.s)["networks"]), 16)

    def test_self_check(self):
        self.assertEqual(dispatch(args("--check"), self.s)["status"], "OK")


class Filters(TestCase):
    def span(self, *ns):
        return window(args("-d", "2026-12-23", *ns))

    def test_second(self):
        v = self.span("-t", "17:54:36")
        self.assertEqual(v.end - v.start, 1000)
        self.assertEqual(v.start, 1798048476000)

    def test_minute(self):
        w = self.span("-t", "11:22")
        self.assertEqual(w.end - w.start, 60000)

    def test_midnight(self):
        w = self.span("-t", "23:59..00:01")
        self.assertEqual(w.end - w.start, 180000)

    def test_dates(self):
        w = window(args("-d", "23.12.2026..24.12.2026"))
        self.assertEqual(w.end - w.start, 172800000)

    def test_prague(self):
        self.assertEqual(
            self.span("-t", "17:54:36"), self.span("-t", "18:54:36", "--tz", "Europe/Prague")
        )

    def test_offset(self):
        self.assertEqual(self.span("-t", "17:54:36"), self.span("-t", "13:54:36", "--tz=-04:00"))

    def test_dst(self):
        for iso in ["2026-03-29T02:25", "2026-10-25T02:25"]:
            with self.assertRaises(Invalid):
                moment(iso, zone("Europe/Prague"))

    def test_radius(self):
        w = self.span("-t", "12:00:00", "-r", "1h")
        self.assertEqual(w.end - w.start, 7201000)

    def test_date_range_invalid(self):
        with self.assertRaises(Invalid):
            window(args("-d", "2026-12-23..2026-12-22"))

    def score(self, *ns, value=99, memo="Case"):
        m = replace(transfer(1, A, B, value), memo=memo)
        return Score(args(*ns), Window(0, 2000)).rate(m)

    def test_amount_fee(self):
        self.assertEqual(
            self.score("-a", "100", "--fee", "1", "--tolerance", "0")["matched_amount"], "99"
        )

    def test_exclude_fee(self):
        self.assertIsNone(self.score("-a", "100", "--tolerance", "0"))

    def test_tolerance_limit(self):
        self.assertEqual(self.score("-a", "100")["components"]["amount"], 0)

    def test_comma(self):
        self.assertEqual(self.score("-a", "99,0")["score"], 100)

    def test_interval(self):
        self.assertEqual(self.score("-a", "99-100")["score"], 100)

    def test_weights(self):
        self.assertEqual(self.score("--weights", "1,0,1", "--memo", "test")["score"], 50)

    def test_negative_amount(self):
        with self.assertRaises(Invalid):
            self.score("-a", "-1")

    def test_required_memo(self):
        self.assertIsNotNone(self.score("--memo", "ca", "--require-memo"))
        self.assertIsNone(self.score("--memo", "AA", "--require-memo"))

    def test_case(self):
        self.assertTrue(matches("eth", "0xAbC", "abc"))
        self.assertFalse(matches("sol", "AbCd", "abc"))

    def test_xrp_tag(self):
        self.assertIsNone(
            Score(args("--memo", "12", "--require-memo"), Window(0, 2000)).rate(
                replace(transfer(1, A, B, 1), network="xrp", memo="123")
            )
        )

    def test_time_exclusive(self):
        self.assertIsNone(Score(args(), Window(0, 1000)).rate(transfer(1, A, B, 1)))


class Routes(Fixture):
    def path(self, rows, seed=10, **kwargs):
        p = self.source("ton")
        p.history = lambda a, c, start, end: iter(rows)
        origin = transfer(1, "X", A, seed) if seed is not None else None
        return Flow(p, "TON", A, Window(1000, 30000), origin, **kwargs).run()

    def test_split_merge(self):
        r = self.path(
            [
                transfer(4, B, C, 6),
                transfer(5, C, A, 20),
                transfer(2, A, B, 6),
                transfer(3, A, C, 4),
            ]
        )
        self.assertEqual([x["model"] for x in r["edges"]], ["6", "4", "6", "10"])
        self.assertEqual(len(r["edges"][-1]["parents"]), 2)
        self.assertEqual(r["splits"], 1)

    def test_return(self):
        r = self.path([transfer(2, A, B, 10), transfer(3, B, A, 5), transfer(4, A, C, 6)])
        self.assertEqual(r["edges"][-1]["model"], "5")

    def test_minimum_consumes_credit(self):
        r = self.path([transfer(2, A, B, 3), transfer(3, A, C, 8)], minimum=D(4))
        self.assertEqual(r["below_minimum"], 1)
        self.assertEqual(r["edges"][0]["model"], "7")

    def test_dedup(self):
        m = transfer(2, A, B, 2)
        self.assertEqual(len(self.path([m, m, m])["edges"]), 1)

    def test_no_seed(self):
        self.assertEqual(self.path([transfer(2, A, B, 123)], None)["edges"][0]["model"], "123")

    def test_ignore_unrelated(self):
        self.assertFalse(self.path([transfer(2, B, C, 2), transfer(3, A, A, 2)])["edges"])

    def test_no_credit_before(self):
        self.assertFalse(self.path([transfer(2, A, B, 5, t=0)])["edges"])

    def test_depth(self):
        r = self.path([transfer(2, A, B, 5), transfer(3, B, C, 5)], depth=1)
        self.assertEqual(len(r["edges"]), 1)
        self.assertEqual(r["nodes"][-1]["status"], "depth")

    def test_wallet_limit(self):
        r = self.path([transfer(2, A, B, 5)], maximum=1)
        self.assertTrue(r["partial"])
        self.assertEqual(r["over_wallet_limit"], 1)

    def test_exchange(self):
        kw = dict(book={B: ("provider", True, "local")})
        rows = [transfer(2, A, B, 3), transfer(3, B, C, 3)]
        self.assertEqual(len(self.path(rows, **kw)["edges"]), 1)
        self.assertEqual(len(self.path(rows, follow=True, **kw)["edges"]), 2)

    def test_identity(self):
        self.s.bookmark("ton", "wallet", A, "name", "private note", True)
        self.assertNotIn("private note", str(labels(self.s, "ton")))

    def test_trace_limit_defaults_and_help(self):
        a = args()
        self.assertEqual((a.depth, a.max_wallets), (5, 35))
        help_text = " ".join(parser().format_help().split())
        self.assertIn("1 to 5 hops", help_text)
        self.assertIn("1 to 100 wallets", help_text)

    def test_trace_limit_engine(self):
        for depth, maximum in [(1, 1), (5, 100)]:
            opts = self.path([], depth=depth, maximum=maximum)["options"]
            self.assertEqual((opts["depth"], opts["wallets"]), (depth, maximum))
        for d, w in [(6, 100), (5, 101), (0, 100), (5, 0), (3.5, 99), (1, 99.5)]:
            with self.subTest(depth=d, maximum=w), self.assertRaises(Invalid):
                self.path([], depth=d, maximum=w)

    def test_trace_cli_rejects_before_network_reads(self):
        with patch("scope.engine.provider", side_effect=AssertionError) as create:
            for n in FULL:
                for start, value in [("--trace", A), ("--trace-tx", H)]:
                    for key, limit in [("--depth", "6"), ("--max-wallets", "101")]:
                        with (
                            self.subTest(network=n, start=start, key=key),
                            self.assertRaisesRegex(Invalid, key),
                        ):
                            dispatch(args("-n", n, start, value, key, limit), self.s)
            create.assert_not_called()

    def test_account_depth_at_five_hops(self):
        chain = [A, *["0:" + f"{i:064x}" for i in range(1, 7)]]
        for seed in [None, 10]:
            r = self.path(
                [
                    transfer(i + 2, u, v, 10)
                    for i, (u, v) in enumerate(zip(chain, chain[1:]))
                ],
                seed,
                depth=5,
                maximum=100,
            )
            self.assertEqual([x["depth"] for x in r["edges"]], [1, 2, 3, 4, 5])
            self.assertEqual(r["nodes"][-1]["status"], "depth")
            self.assertEqual(r["scanned"], 5)
            self.assertFalse(r["partial"])

    def test_bitcoin_depth_at_five_hops(self):
        p = self.source("btc")
        seed = transfer(1, "source", A, 1, n="btc", coin="BTC")
        seen = []

        def spend(prev):
            seen.append(prev.event)
            i = int(prev.event) + 1
            if i > 7:
                return []
            inp = dict(txid=prev.txid, vout=int(prev.event), sats=100000000)
            move = transfer(i, prev.recipient, "node" + str(i), 1, n="btc", coin="BTC")
            return [replace(move, height=i, extra={"inputs": [inp]})]

        p.spend = spend
        result = Flow(p, "BTC", A, Window(1000, 30000), seed, depth=5, maximum=100).run()
        self.assertEqual(len(result["edges"]), 5)
        self.assertEqual(seen, ["1", "2", "3", "4", "5"])

    def test_wallet_limit_includes_root_and_preserves_known_addresses(self):
        rows = [transfer(i, A, "0:" + f"{i:064x}", 1, t=2) for i in range(1, 101)]
        at_limit = self.path(rows[:99], None, depth=1, maximum=100)
        self.assertEqual(len(at_limit["nodes"]), 100)
        self.assertFalse(at_limit["partial"])
        r = self.path(
            [*rows, transfer(101, A, rows[0].recipient, 2, t=3)], None, depth=1, maximum=100
        )
        self.assertEqual(len(r["nodes"]), 100)
        self.assertEqual(len(r["edges"]), 100)
        self.assertEqual(r["over_wallet_limit"], 1)
        self.assertIn("Wallet limit reached", r["warnings"])
        self.assertTrue(r["partial"])
        self.assertEqual(r["edges"][-1]["recipient"], rows[0].recipient)
        self.assertNotIn(rows[-1].recipient, {x["address"] for x in r["nodes"]})

    def test_interactive_trace_retries_only_the_invalid_field(self):
        from scope.desk import Desk

        for lang in ["ru", "en"]:
            ui = Desk(lang, self.s)
            a = ui.args(trace=A, network="ton", coin="TON")
            with (
                patch.object(
                    ui, "ask", side_effect=["6", "5", "0", "101", "100", "0"]
                ) as read,
                patch.object(ui, "line") as note,
                patch.object(ui, "choose", return_value=0),
                patch.object(ui, "period"),
                patch.object(ui, "fetch") as send,
                patch.object(ui, "analyze"),
            ):
                ui.trace_options(a)
                send.assert_called_once_with(a)
                self.assertEqual((a.depth, a.max_wallets), (5, 100))
                self.assertEqual(note.call_count, 3)
                for i in (0, 1):
                    self.assertIn("1–5", read.call_args_list[i].args[0])
                for i in (2, 3, 4):
                    self.assertIn("1–100", read.call_args_list[i].args[0])

    def test_limit_partial_export(self):
        from pathlib import Path
        import json
        from scope.files import export

        r = self.path([transfer(2, A, B, 1), transfer(3, A, C, 1)], None, maximum=2)
        out = Path(self.temp.name) / "trace.json"
        files = [out.with_suffix(ext) for ext in (".json", ".html", ".csv", ".graphml")]
        export(r, files, lang="en")
        self.assertTrue(all(path.stat().st_size for path in files))
        data = json.loads(out.read_text(encoding="utf-8-sig"))
        self.assertTrue(data["partial"])
        self.assertEqual(len(data["nodes"]), 2)
        self.assertEqual(len(data["edges"]), 1)
        self.assertEqual(data["over_wallet_limit"], 1)

    def test_bad_depth(self):
        for d in (0, 21):
            with self.assertRaises(Invalid):
                self.path([], depth=d)

    def test_multi(self):
        r = receipt(transfer(2, A, B, 2))
        r.moves.append(transfer(3, A, C, 3))
        with self.assertRaises(Invalid):
            event_choice(r, "TON", None)
        self.assertEqual(event_choice(r, "TON", "3").recipient, C)

    def test_shared_contract(self):
        r = self.path([replace(transfer(2, A, B, 8), contract="forged")])
        self.assertEqual(len(r["edges"]), 0)

    def test_failed_seed(self):
        r = receipt(transfer(2, A, B, 3))
        r.success = False
        with self.assertRaises(Invalid):
            event_choice(r, "TON", None)

    def test_btc_branch(self):
        p = self.source("btc")
        h = transfer(1, "s", A, 4, n="btc", coin="BTC")
        raw = dict(
            txid="t",
            status=dict(confirmed=True, block_height=5, block_time=2),
            vin=[
                dict(txid=h.txid, vout=1, prevout=dict(scriptpubkey_address=A, value=400000000)),
                dict(txid="q", vout=3, prevout=dict(scriptpubkey_address="z", value=400000000)),
            ],
            vout=[
                dict(scriptpubkey_address=B, value=200000000),
                dict(scriptpubkey_address=C, value=599999990),
            ],
        )
        p.spend = lambda m: p.parse(raw)
        r = Flow(p, "BTC", A, Window(1000, 9999), h, depth=1).run()
        self.assertEqual([x["model"] for x in r["edges"]], ["1", "2.99999995"])

    def test_no_btc_address_shortcut(self):
        p = self.source("btc")
        p.spend = lambda m: []
        p.history = lambda *a: self.fail("Unexpected address lookup")
        self.assertEqual(
            Flow(p, "BTC", A, Window(0, 9999), transfer(1, B, A, 3, n="btc", coin="BTC")).run()[
                "edges"
            ],
            [],
        )

    def test_unknown_order(self):
        p = self.source("tron")
        origin = transfer(1, C, A, 4, n="tron", coin="TRX")
        p.history = lambda *a: [
            replace(transfer(2, A, B, 1, t=1, n="tron", coin="TRX"), position=-1)
        ]
        r = Flow(p, "TRX", A, Window(1000, 2000), origin).run()
        self.assertTrue(r["partial"])
        self.assertFalse(r["edges"])


class Payments(Fixture):
    def setUp(self):
        super().setUp()
        self.m = transfer(2, A, B, "1.000000001")
        self.a = args("-a", "1.000000001", "--recipient", friendly(B), "--sender", friendly(A))

    def check(self, r=None):
        return check_payment(self.a, r or receipt(self.m), "TON", self.s)

    def test_exact(self):
        self.assertTrue(self.check()["verified"])
        self.assertFalse(self.check()["recorded"])

    def test_one_nano(self):
        self.a.amount = "1"
        self.assertFalse(self.check()["verified"])

    def test_sender(self):
        self.a.sender = C
        self.assertFalse(self.check()["verified"])

    def test_recipient(self):
        self.a.recipient = C
        self.assertFalse(self.check()["verified"])

    def test_self(self):
        self.a.sender = B
        self.assertFalse(self.check(receipt(replace(self.m, sender=B)))["verified"])

    def test_confirmations(self):
        self.a.confirmations = 7
        self.assertFalse(self.check()["verified"])

    def test_final(self):
        self.assertFalse(self.check(replace(receipt(self.m), final=False))["verified"])

    def test_token_identity(self):
        self.assertFalse(self.check(receipt(replace(self.m, contract="a")))["verified"])

    def test_failed(self):
        self.assertFalse(self.check(replace(receipt(self.m), success=False))["verified"])

    def test_reuse(self):
        self.a.order = "INV-1"
        self.assertTrue(self.check()["verified"])
        self.a.order = "INV-2"
        self.s.clear()
        self.assertFalse(self.check()["verified"])

    def test_order(self):
        self.a.order = "Z"
        self.check()
        self.assertFalse(self.check(receipt(replace(self.m, txid=H)))["verified"])

    def test_duplicate_ton_action(self):
        self.a.order = "V"
        self.m.extra["action"] = "shared"
        self.check()
        self.a.order = "X"
        self.assertFalse(self.check(receipt(replace(self.m, txid=H)))["verified"])

    def test_atomic(self):
        with ThreadPoolExecutor(6) as pool:
            got = list(pool.map(lambda i: self.s.reserve("btc", "hash", str(i), {}), range(12)))
        self.assertEqual(got.count(""), 1)

    def test_failed_order_not_saved(self):
        self.a.order = "INV-2"
        self.a.confirmations = 100
        self.check()
        self.assertEqual(self.s.rows("select * from paid"), [])

    def test_no_sum(self):
        self.a.amount = "2.000000002"
        self.assertFalse(self.check(replace(receipt(self.m), moves=[self.m, self.m]))["verified"])
