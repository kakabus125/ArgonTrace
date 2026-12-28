# SPDX-FileCopyrightText: 2026 kakabus125
# SPDX-License-Identifier: AGPL-3.0-only
# See NOTICE in the project root for additional terms under AGPLv3 section 7.

"""Regression cases for the guided terminal, reports and a local profile upgrade."""

from contextlib import closing
import csv
from io import BytesIO, StringIO
from pathlib import Path
import json
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch, MagicMock
from zipfile import ZipFile

from rich.console import Console
from scope import compat
from scope.controls import ADVANCED, CHAINS, coins
from scope.criteria import Score, window
from scope.desk import Desk
from scope.engine import check_payment, sort_rows
from scope.entry import parser, dispatch
from scope.files import excel, csv_bytes
from scope.local import Store
from scope.model import ASSETS, D, Invalid, Move, Receipt

A = "0x" + "aa" * 20
B = "0x" + "bb" * 20
T = "0x" + "12" * 32
T2 = "0x" + "34" * 32


class Profile(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.old = self.root / "state.sqlite3"
        self.store = Store(self.root)

    def legacy(self, corrupt=False):
        with closing(sqlite3.connect(self.old)) as old, old:
            old.executescript("""
            CREATE TABLE prefs(name TEXT PRIMARY KEY, value TEXT);
            CREATE TABLE favorites(net TEXT,kind TEXT,item TEXT,title TEXT,note TEXT,exchange INTEGER);
            CREATE TABLE history(id INTEGER PRIMARY KEY,created REAL,query TEXT);
            CREATE TABLE payments(net TEXT,tx TEXT,order_ref TEXT UNIQUE,event TEXT,created INTEGER);
            """)
            old.executemany(
                "INSERT INTO prefs VALUES(?,?)",
                [
                    (k, json.dumps(x))
                    for k, x in dict(
                        tz="Europe/Prague",
                        theme="violet",
                        weights="1,2,3",
                        lang="en",
                        history=True,
                    ).items()
                ],
            )
            old.execute(
                "INSERT INTO favorites VALUES('eth','wallet',?,'exchange','note',1)",
                (A,),
            )
            old.execute(
                "INSERT INTO favorites VALUES('eth','tx',?,'payment','other',0)", (T,)
            )
            old.execute(
                "INSERT INTO history VALUES(1,1,?)",
                (
                    json.dumps(
                        dict(
                            network="eth",
                            coin="ETH",
                            date="23.12.2026",
                            time="12:30",
                            span="5min",
                            order="bad",
                            verify=T,
                            export=["bad"],
                        )
                    ),
                ),
            )
            old.execute("INSERT INTO payments VALUES ('eth',?,'old-1','0',2)", (T,))
            old.execute(
                "INSERT INTO payments VALUES ('eth',?,'old-2','0',3)",
                ("bad" if corrupt else T2,),
            )

    def test_import_identity(self):
        self.legacy()
        before = self.old.read_bytes()
        for _ in range(2):
            s = Store(self.root)
            self.assertEqual(len(s.history()), 1)
            self.assertEqual(s.pref("weights"), "1,2,3")
            self.assertEqual(s.pref("tz"), "Europe/Prague")
            self.assertEqual(s.pref("theme"), "violet")
            self.assertEqual(s.pref("lang"), "en")
            self.assertEqual(len(s.rows("select * from paid")), 2)
            self.assertEqual(len(s.rows("select * from records")), 2)
            self.assertEqual(
                s.rows("select note,exchange from records where kind='wallet'"),
                [dict(note="note", exchange=1)],
            )
            self.assertEqual(s.reserve("eth", T, "new", {}), "TXID already recorded")
            self.assertEqual(
                s.reserve("eth", "0x" + "ac" * 32, "old-1", {}),
                "Order already recorded",
            )
            q = s.history()[0]["args"]
            self.assertEqual(q["range"], "5min")
            self.assertFalse(any(k in q for k in ("export", "order", "verify")))
        self.assertEqual(before, self.old.read_bytes())
        s.record(dict(coin="ETH"))
        self.assertGreater(s.history()[0]["id"], 0)
        s.clear()
        self.assertFalse(Store(self.root).history())

    def test_conflicts(self):
        self.store.put("lang", "ru")
        self.store.put("history", False)
        self.store.reserve("eth", T, "old-2", {})
        self.legacy()
        s = Store(self.root)
        self.assertEqual(len(s.rows("SELECT * FROM old_claims")), 2)
        self.assertFalse(s.history())
        self.assertEqual(s.pref("lang"), "ru")
        self.assertTrue(s.reserve("eth", T2, "xyz", {}))
        self.assertTrue(s.reserve("eth", "0x" + "ff" * 32, "old-1", {}))

    def test_failed_upgrade_is_atomic(self):
        self.legacy(True)
        with self.assertRaises(Invalid):
            Store(self.root)
        for table in ("upgrades", "paid", "records", "prefs", "searches"):
            self.assertEqual(self.store.rows("select * from " + table), [])

    def test_settings(self):
        self.assertEqual(
            dispatch(parser().parse_args(["--set", "weights=2,3,4"]), self.store)[
                "weights"
            ],
            "2,3,4",
        )
        with self.assertRaises(Invalid):
            dispatch(parser().parse_args(["--set", "weights=0,0,0"]), self.store)
        self.assertEqual(self.store.pref("weights"), "2,3,4")

    def test_payment_ambiguity_and_reuse(self):
        events = [Move("eth", T, str(i), A, B, "ETH", D(1), 1000) for i in range(2)]
        r = Receipt("eth", T, True, 1000, 1, 2, None, events)
        a = parser().parse_args(
            ["--verify", T, "--recipient", B, "-a", "1", "--order", "x"]
        )
        self.assertFalse(check_payment(a, r, "ETH", self.store)["verified"])
        a.event = "1"
        self.assertTrue(check_payment(a, r, "ETH", self.store)["verified"])
        self.assertFalse(check_payment(a, r, "ETH", self.store)["verified"])


class Interactive(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.s = Store(self.temp.name)
        # Windows needs the log closed before TemporaryDirectory cleanup.
        for handler in self.s.log.handlers:
            self.addCleanup(handler.close)
            self.addCleanup(self.s.log.removeHandler, handler)
        self.ui = Desk("ru", self.s)
        self.terminal = StringIO()
        self.ui.out = Console(
            file=self.terminal, width=120, markup=False, highlight=False
        )

    def test_catalog(self):
        self.assertEqual(len(CHAINS), 16)
        self.assertEqual(set(CHAINS), set(ASSETS))
        self.assertEqual(len(ADVANCED), 11)
        self.assertTrue({"ton", "btc", "sol"} <= set(ADVANCED))
        for n in CHAINS:
            for c in coins(n):
                self.assertIn("TON" if c == "GRAM" else c, ASSETS[n])
        self.assertEqual(coins("eth"), ["ETH", "USDT", "USDC"])
        self.assertEqual(coins("sol"), ["SOL", "USDC", "USDT", "RAY", "JUP"])

    def test_quick_btc(self):
        with (
            patch.object(self.ui, "choose", side_effect=[13, 1, 0]) as menus,
            patch.object(
                self.ui, "ask", side_effect=["UTC", "23.12.2026", "17:54", ""]
            ) as fields,
            patch.object(self.ui, "search") as submit,
        ):
            self.ui.form()
        self.assertEqual(menus.call_count, 3)
        self.assertEqual(fields.call_count, 4)
        a = submit.call_args.args[0]
        self.assertEqual((a.network, a.coin, a.range), ("btc", "BTC", "minute"))
        self.assertIn("17:55:00 UTC", self.terminal.getvalue())

    def test_intervals(self):
        for i, width in enumerate([1, 60, 61, 121, 601, 1201, 1801, 901]):
            fields = (
                ["UTC", "23.12.2026", "17:54:36"]
                + (["450s"] if i == 7 else [])
                + ["3.28"]
            )
            with (
                patch.object(self.ui, "choose", side_effect=[1, 0, i, 0]),
                patch.object(self.ui, "ask", side_effect=fields),
                patch.object(self.ui, "search") as submit,
            ):
                self.ui.form()
            w = window(submit.call_args.args[0])
            self.assertEqual((w.end - w.start) // 1000, width)

    def test_review_cancel(self):
        with (
            patch.object(self.ui, "choose", side_effect=[2, 1, 2]),
            patch.object(
                self.ui,
                "ask",
                side_effect=["UTC", "23.12.2026", "23:59..00:01", "100-850"],
            ),
            patch.object(self.ui, "search") as submit,
        ):
            self.ui.form()
        submit.assert_not_called()
        self.assertIn("24.12.2026 00:02:00", self.terminal.getvalue())

    def test_wallet_sorts(self):
        for sort, expected in enumerate(
            [["3", "1", "2"], ["2", "1", "3"], ["3", "2", "1"], ["1", "2", "3"]]
        ):
            items = [dict(ms=t, value=x) for t, x in [(1, "2"), (2, "1"), (3, "3")]]
            with (
                patch.object(self.ui, "pick", side_effect=["sort", "return"]),
                patch.object(self.ui, "choose", return_value=sort),
                patch.object(self.ui, "describe"),
            ):
                self.ui.analyze(dict(mode="wallet", network="ton", results=items))
            self.assertEqual([x["value"] for x in items], expected)

    def test_alias_and_sort(self):
        self.assertEqual(parser().parse_args(["-m", "hello"]).memo, "hello")
        data = [
            dict(network="tron", txid="t", ms=2, score=0, event="e", value=x)
            for x in ["12", "2", "0.001"]
        ]
        sort_rows(data, "smallest")
        self.assertEqual([m["value"] for m in data], ["0.001", "2", "12"])

    def test_stops_invalid_fees_and_weights(self):
        for params in (
            "--fee 4 -a 3",
            "--fee 1 -a 3-4",
            "--fee 2",
            "--weights 0,0,1",
            "--weights 0,1,0",
        ):
            a = parser().parse_args(["-d", "23.12.2026", *params.split()])
            with self.assertRaises(Invalid):
                Score(a, window(a))

    def test_classic_exports(self):
        a = parser().parse_args(
            "-d 23.12.2026 -t 17:54:36 -n tron -c USDT -a 3.28".split()
        )
        provider = MagicMock()
        provider.history.return_value = [
            Move(
                "tron",
                "a" * 64,
                "0",
                "A",
                "B",
                "USDT",
                D("3.276001"),
                window(a).start,
                contract=ASSETS["tron"]["USDT"][0],
            )
        ]
        with patch("scope.engine.provider", return_value=provider):
            result = dispatch(a, self.s)
        legacy = compat.output(result, "0.2")
        self.assertEqual(legacy["matches"][0]["confidence"], 0.94581301)
        self.assertEqual(
            legacy["matches"][0]["score_detail"]["difference"], "-0.003999"
        )
        self.assertEqual(compat.output(result, "0.3")["results"][0]["score"], 94.581301)
        self.assertEqual(compat.output(result)["total_matches"], 1)
        with ZipFile(BytesIO(excel(result))) as z:
            for name in ("Matches", "Coverage", "Query"):
                self.assertIn(name, z.read("xl/workbook.xml").decode())
        values = list(csv.reader(StringIO(csv_bytes(result).decode("utf-8-sig"))))
        self.assertEqual(values[0][7], "tx_id")
        self.assertEqual(values[1][6], "94.5813%")
        self.assertEqual(values[1][7], "a" * 64)
