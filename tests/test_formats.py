# SPDX-FileCopyrightText: 2026 kakabus125
# SPDX-License-Identifier: AGPL-3.0-only
# See NOTICE in the project root for additional terms under AGPLv3 section 7.

import io
import json
import os
import subprocess
import sys
import zipfile
from dataclasses import replace
from pathlib import Path
from unittest.mock import MagicMock, patch
from xml.etree import ElementTree as ET

from test_scope import A, B, C, Fixture, H, args, transfer

from scope import VERSION
from scope.contracts import SIGNATURE, logmove
from scope.criteria import Window
from scope.engine import code, wallet
from scope.entry import dispatch
from scope.files import csv_bytes, excel, export, graphml
from scope.flow import Flow
from scope.local import protect
from scope.model import ASSETS, Budget, D, Gap, Invalid
from scope.solana import SPL, SYSTEM
from scope.sources import provider
from scope.viewer import report_page


class Parse(Fixture):
    def ops(self, failed=None):
        mint = ASSETS["sol"]["USDC"][0]
        outer = {
            "programId": SYSTEM,
            "parsed": {"type": "transfer", "info": dict(source=A, destination=B, lamports=1)},
        }
        inner = {
            "programId": SPL[0],
            "parsed": {
                "type": "transferChecked",
                "info": dict(
                    source="aa", destination="bb", mint=mint, tokenAmount={"amount": "1234000"}
                ),
            },
        }
        message = dict(
            accountKeys=["aa", "bb"], instructions=[outer, dict(program="spl-memo", parsed="Hello")]
        )
        balances = [dict(owner=o, accountIndex=i, mint=mint) for i, o in enumerate([A, B])]
        data = dict(
            meta=dict(
                err=failed,
                innerInstructions=[dict(index=0, instructions=[inner])],
                postTokenBalances=balances,
            ),
            transaction=dict(signatures=["sig"], message=message),
        )
        return self.source("sol").parse(data, 2, 100, 3)

    def test_sol(self):
        self.assertEqual(self.ops()[0].value, D("0.000000001"))

    def test_spl(self):
        m = self.ops()[1]
        self.assertEqual(
            (m.sender, m.recipient, m.coin, m.value, m.event), (A, B, "USDC", D("1.234"), "0.0")
        )

    def test_solana_memo(self):
        self.assertEqual(self.ops()[0].memo, "Hello")

    def test_solana_failed(self):
        self.assertFalse(self.ops({"InstructionError": 1}))

    def test_ton_inbound(self):
        t = dict(
            hash=H,
            lt="11",
            now=1,
            mc_block_seqno=8,
            description=dict(aborted=False),
            in_msg=dict(source=A, destination=B, value="123", hash=H, bounced=False),
        )
        p = self.source("ton")
        self.assertEqual(p.inbound(t).value, D("0.000000123"))
        t["in_msg"]["bounced"] = True
        self.assertIsNone(p.inbound(t))

    def test_jetton(self):
        p = self.source("ton")
        a = dict(
            success=True,
            type="jetton_transfer",
            transactions=[H],
            action_id=H,
            details=dict(asset=ASSETS["ton"]["USDT"][0], sender=A, receiver=B, amount="1010000"),
            start_utime=1,
            start_lt="21",
            end_lt="23",
        )
        m = p.action(a, H)
        self.assertEqual((m.coin, m.value), ("USDT", D("1.01")))
        a["details"]["asset"] = C
        self.assertEqual(p.action(a, H).coin, "UNKNOWN")
        a["success"] = False
        self.assertIsNone(p.action(a, H))

    def test_pending_ton(self):
        self.assertIsNone(self.source("ton").action(dict(finality="pending", success=True)))

    def test_evm_log(self):
        for n in ("eth", "optimism", "polygon", "bsc", "avalanche", "arbitrum", "base", "tron"):
            a, d = ASSETS[n]["USDC"]
            r = dict(
                address=a,
                topics=["0x" + SIGNATURE, "0x" + "0" * 64, "0x" + "1" * 64],
                data=hex(10**d)[2:].zfill(64),
            )
            m = logmove(n, r, H, 1000, 3, 7)
            self.assertEqual(m.value, 1)
            self.assertEqual(m.coin, "USDC")
            r["removed"] = True
            self.assertIsNone(logmove(n, r, H, 1000, 3, 7))

    def test_wrong_chain_fail_closed(self):
        with patch.dict(os.environ, ETH_RPC_URL="https://invalid.invalid"):
            p = self.source("eth")
            p.w.rpc = MagicMock(return_value="0x89")
            with self.assertRaises(Gap):
                p.probe()
            self.assertEqual(p.w.rpc.call_count, 1)

    def test_failed_endpoints(self):
        p = self.source("eth")
        p.w.rpc = MagicMock(side_effect=[Gap("failed"), "0x1", "0xa"])
        self.assertEqual(p.probe(), 10)

    def test_tron_trx(self):
        t = {
            "txID": H,
            "raw_data": {
                "contract": [
                    {
                        "type": "TransferContract",
                        "parameter": {
                            "value": {
                                "owner_address": "41" + "00" * 20,
                                "to_address": "41" + "11" * 20,
                                "amount": 1,
                            }
                        },
                    }
                ]
            },
        }
        self.assertEqual(next(self.source("tron").native(t, 1000, 1)).value, D("0.000001"))

    def test_xrp_partial_payment(self):
        p = self.source("xrp")
        p.probe = lambda: 32570
        p.stamp = lambda h: 1000
        p.xledger = lambda *a: {
            "transactions": [
                dict(
                    TransactionType="Payment",
                    metaData={"TransactionResult": "tesSUCCESS", "delivered_amount": "1234567"},
                    Amount="888000000",
                    hash=H,
                    Account=A,
                    Destination=B,
                    DestinationTag=42,
                )
            ]
        }
        m = next(p.history(None, "XRP", 1000, 2000))
        self.assertEqual((m.value, m.memo), (D("1.234567"), "42"))

    def test_horizon(self):
        p = self.source("xlm")
        p.probe = lambda: 2
        p.stamp = lambda h: 1000
        p.w.fetch = lambda *args: dict(
            _embedded=dict(
                records=[
                    {
                        "id": 9,
                        "from": A,
                        "to": B,
                        "transaction_successful": True,
                        "asset_type": "native",
                        "transaction_hash": H,
                        "type": "payment",
                        "amount": "2",
                        "transaction": dict(memo="memo"),
                    }
                ]
            )
        )
        self.assertEqual(next(p.history(None, "XLM", 1000, 2000)).memo, "memo")

    def test_core(self):
        p = self.source("doge")
        p.call = lambda op, *args: dict(
            getblockcount=2,
            getblockhash=H,
            getblock={
                "time": 1,
                "tx": [dict(txid=H, vout=[{"value": 1, "scriptPubKey": {"address": "Q"}}])],
            },
        )[op]
        self.assertEqual(next(p.history(None, "DOGE", 1000, 2000)).recipient, "Q")

    def test_cash(self):
        p = self.source("bch")
        p.url = ""
        p.probe = lambda: 1

        def fetch(url, *a):
            if "time/" in url:
                return dict(height=1)
            if "height/" in url:
                return [{"time": 1, "mainchain": True, "tx": [H]}]
            return [dict(txid=H, inputs=[dict(address="s")], outputs=[dict(value=3, address="d")])]

        p.w.fetch = fetch
        self.assertEqual(next(p.history(None, "BCH", 1000, 2000)).value, D("0.00000003"))
        self.assertTrue(p.w.warnings)


class Integration(Fixture):
    def setUp(self):
        super().setUp()
        self.p = self.source("ton")
        self.m = replace(transfer(2, A, B, 1), memo="</script><img src=x onerror=alert()>")
        self.p.history = lambda *a: iter([self.m])
        self.r = Flow(
            self.p,
            "TON",
            A,
            Window(1000, 3000),
            depth=1,
            book={B: ('=HYPERLINK("x")', False, "local")},
        ).run()

    def test_graphml(self):
        x = ET.fromstring(graphml(self.r))
        self.assertEqual(len(x.findall(".//{*}node")), 2)
        self.assertEqual(len(x.findall(".//{*}edge")), 1)
        self.assertIn("parents", x.find('.//{*}edge/{*}data[@key="e"]').text)

    def test_xlsx(self):
        with zipfile.ZipFile(io.BytesIO(excel(self.r))) as z:
            self.assertIsNone(z.testzip())
            for path in z.namelist():
                ET.fromstring(z.read(path))
            self.assertNotIn(b"<f>", z.read("xl/worksheets/sheet4.xml"))

    def test_csv_safety(self):
        self.r["edges"][0]["memo"] = "=4+3"
        self.assertIn(b"'=4+3", csv_bytes(self.r))

    def test_html_safe(self):
        h = report_page(self.r, "en")
        self.assertNotIn("</script><img", h)
        self.assertNotIn("<script src=", h)
        self.assertIn("application/json", h)

    def test_export(self):
        names = [
            Path(self.temp.name) / ("t." + x) for x in ("html", "xlsx", "csv", "graphml", "json")
        ]
        export(self.r, names)
        self.assertEqual(json.loads(names[-1].read_text(encoding="utf-8")), self.r)
        with self.assertRaises(Invalid):
            export(self.r, names)
        export(self.r, names, True)

    def test_cache(self):
        w = self.p.w
        w.cache = True
        x = MagicMock()
        x.headers = {}
        x.read.return_value = b'{"ok":1}'
        w.opener.open = MagicMock()
        w.opener.open.return_value.__enter__.return_value = x
        for fresh in (False, False, True):
            w.fetch("https://local.invalid", fresh=fresh)
        self.assertEqual((w.calls, w.hits), (2, 1))

    def test_private_endpoint(self):
        with self.assertRaises(Invalid):
            self.p.w.fetch("http://non-local.invalid")

    def test_budget(self):
        with patch.dict(os.environ, MAX_REQUESTS="1"):
            self.p.w.calls = 1
            with self.assertRaises(Budget):
                self.p.w.fetch("https://local.invalid")

    def test_history(self):
        for t in range(52):
            self.s.record({"date": t})
        self.assertEqual(len(self.s.history()), 50)
        self.s.put("history", False)
        self.assertEqual(self.s.history(), [])

    def test_clear(self):
        self.s.cache_set("hello", b"world")
        self.s.put("lang", "en")
        self.s.bookmark("ton", "wallet", A, "work", "hidden")
        self.s.clear()
        self.assertEqual(self.s.pref("lang"), "en")
        self.assertIsNone(self.s.cache_get("hello"))
        self.assertEqual(len(dispatch(args("--bookmarks"), self.s)["results"]), 1)

    def test_wallet(self):
        self.p.history = lambda *a: [self.m, transfer(3, C, A, 3), transfer(4, A, A, 6)]
        self.p.balance = lambda *a: D(5)
        r = wallet(self.p, A, "TON", Window(0, 6000), args())
        self.assertEqual([r[k] for k in ("sent", "received", "net", "count")], ["1", "3", "2", 3])

    def test_redact_key(self):
        with patch.dict(os.environ, TONCENTER_API_KEY="test_value_never_print"):
            r = dispatch(args("--settings"), self.s)
            self.assertNotIn("test_value_never_print", str(r))

    def test_secret_on_windows(self):
        if os.name == "nt":
            self.assertEqual(protect(protect(b"test", True), False), b"test")
        else:
            with self.assertRaises(Invalid):
                protect(b"test", True)

    def test_incomplete(self):
        self.p.history = MagicMock(side_effect=Gap("failure"))
        with patch("scope.engine.provider", return_value=self.p):
            r = dispatch(args("-n", "ton", "-c", "TON", "-d", "2026-01-01"), self.s)
        self.assertEqual(code(r), 1)
        self.assertTrue(r["partial"])

    def test_retry(self):
        a = args("-n", "ton,sol", "-c", "USDT", "-d", "2026-01-02")
        called = []

        def mock(w):
            called.append(w.net)
            p = provider(w)

            def history(*_):
                if w.net == "sol" and called.count("sol") == 1:
                    raise Gap("limit")
                yield transfer(1, A, B, 1, t=1767312000, n=w.net, coin="USDT")

            p.history = history
            return p

        with patch("scope.engine.provider", side_effect=mock):
            r = dispatch(a, self.s)
            self.assertEqual(code(r), 3)
            r = dispatch(a, self.s, r)
            self.assertEqual(code(r), 0)
            self.assertEqual((r["count"], called.count("ton")), (2, 1))

    def test_cli(self):
        r = subprocess.run(
            [sys.executable, "-m", "ledgerscope", "--check", "--json"],
            capture_output=True,
            check=True,
        )
        self.assertEqual(json.loads(r.stdout)["version"], VERSION)

    def test_invalid_cli(self):
        r = subprocess.run(
            [sys.executable, "main.py", "--verify", H, "-n", "ton", "--json"], capture_output=True
        )
        self.assertEqual(r.returncode, 2)

    def test_legacy_command(self):
        r = subprocess.run(
            [sys.executable, "-m", "scope", "main.py", "--list-networks", "--json"],
            capture_output=True,
            check=True,
        )
        self.assertEqual(len(json.loads(r.stdout)["networks"]), 16)
