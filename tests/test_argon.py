# SPDX-FileCopyrightText: 2026 kakabus125
# SPDX-License-Identifier: AGPL-3.0-only
# See NOTICE in the project root for additional terms under AGPLv3 section 7.

"""Offline acceptance checks for local detection, profiles and API failover."""

import os
import sqlite3
from pathlib import Path
from contextlib import closing
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from scope import VERSION
from scope.local import Store
from scope.model import ASSETS, EVM, D, Gap, Budget, Move, Invalid, friendly
from scope.paste import detect
from scope.wire import Wire, Source

A, B = ["0x" + c * 40 for c in "ab"]
BASE = 1767225600000
BTC_A = "1BoatSLRHtKNngkdXEeobR76b53LETtpyT"


def ev(i, src=A, dst=B, val=10, sec=None, n="eth", coin="ETH", extra=None):
    return Move(
        n,
        ("0x" if n in EVM else "") + f"{i:064x}",
        str(i),
        src,
        dst,
        coin,
        D(str(val)),
        BASE + 1000 * (i if sec is None else sec),
        i,
        i,
        contract=ASSETS[n][coin][0],
        extra=extra or {},
    )


class Paste(TestCase):
    def test_evm_never_guesses(self):
        hit = detect(A)
        self.assertTrue(hit["ambiguous"])
        self.assertEqual({x["network"] for x in hit["results"]}, set(EVM))

    def test_explorer_hints(self):
        for url, n, kind in [
            ("https://etherscan.io/address/" + A + "?foo=z", "eth", "wallet"),
            ("https://mempool.space/tx/" + "a" * 64, "btc", "tx"),
            ("https://tronscan.org/#/transaction/" + "1" * 64, "tron", "tx"),
            ("solscan.io/account/" + "1" * 32, "sol", "wallet"),
            ("https://tonviewer.com/" + friendly("0:" + "11" * 32), "ton", "wallet"),
            ("https://tonviewer.com/transaction/" + "c" * 64, "ton", "tx"),
        ]:
            hit = detect(url)
            self.assertFalse(hit["ambiguous"])
            self.assertEqual(
                (hit["results"][0]["network"], hit["results"][0]["kind"]), (n, kind)
            )

    def test_transaction_id_restrict(self):
        self.assertTrue(detect("11" * 32)["ambiguous"])
        self.assertEqual(detect("11" * 32, "btc")["results"][0]["network"], "btc")

    def test_bitcoin_checksum(self):
        self.assertEqual(detect(BTC_A)["results"][0]["network"], "btc")
        with self.assertRaises(Invalid):
            detect(BTC_A[:-1] + "1", "btc")

    def test_paste_untrusted_url(self):
        for text in [
            "https://etherscan.io.fakedomain.test/tx/" + "a" * 64,
            "https://u@etherscan.io/tx/" + "b" * 64,
            "https://mempool.space/testnet/tx/" + "c" * 64,
            "https://etherscan.io/tx/../",
            "bad",
            "",
        ]:
            with self.assertRaises(Invalid):
                detect(text)

    def test_mismatch(self):
        with self.assertRaises(Invalid):
            detect("https://etherscan.io/address/" + A, "bsc")

    def test_ton_normalization(self):
        adr = "0:" + "09" * 32
        self.assertEqual(detect(friendly(adr))["results"][0]["ident"], adr)


class LocalAndRoutes(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = Store(self.root / "old")
        self.original = self.store.home / "scope-030.sqlite3"
        self.new = self.root / "next"

    def create_old(self):
        self.store.put("theme", "violet")
        self.store.put("history", True)
        self.store.record({"amount": "7", "coin": "ETH", "date": "2026-01-01"})
        self.store.bookmark("eth", "wallet", A, "name", "private-note", True)
        self.store.reserve("eth", ev(1).txid, "id", dict(identities=["alpha"]))
        self.store.cache_set("cached", b"do-not-import")
        with self.store.db() as db:
            db.execute(
                "INSERT INTO vault VALUES('TONCENTER_API_KEY',?)", (b"encrypted-test",)
            )
        with closing(sqlite3.connect(self.original)) as old, self.store.db() as current:
            current.backup(old)
        return self.original.read_bytes()

    def target(self):
        with patch.dict(
            os.environ,
            ARGONTRACE_HOME=str(self.new),
            LEDGERSCOPE_HOME=str(self.store.home),
        ):
            return Store()

    def test_readonly_migration_and_order(self):
        before = self.create_old()
        new = self.target()
        self.assertEqual(new.pref("theme"), "violet")
        self.assertEqual(new.history()[0]["args"]["amount"], "7")
        self.assertEqual(new.rows("select * from records")[0]["note"], "private-note")
        self.assertEqual(new.rows("select v from vault")[0]["v"], b"encrypted-test")
        self.assertIsNone(new.cache_get("cached"))
        self.assertIn(
            "recorded",
            new.reserve("eth", ev(2).txid, "next", dict(identities=["alpha"])),
        )
        self.assertIn("recorded", new.reserve("eth", ev(1).txid, "next", {}))
        self.assertEqual(self.original.read_bytes(), before)

    def test_before_upgrade_tables(self):
        self.create_old()
        with closing(sqlite3.connect(self.original)) as old, old:
            old.execute("DROP TABLE upgrades")
            old.execute("DROP TABLE old_claims")
        new = self.target()
        self.assertEqual(new.pref("theme"), "violet")
        self.assertEqual(len(new.rows("SELECT * FROM paid")), 1)

    def test_once_clear_and_restart(self):
        self.create_old()
        db = self.target()
        db.put("theme", "amber")
        db.clear()
        db = self.target()
        self.assertEqual(db.pref("theme"), "amber")
        self.assertEqual(db.history(), [])

    def test_default_paths(self):
        self.create_old()
        with patch.dict(
            os.environ,
            {
                "XDG_STATE_HOME": str(self.root),
                "LOCALAPPDATA": str(self.root),
                "LEDGERSCOPE_HOME": "",
                "ARGONTRACE_HOME": "",
            },
        ):
            from scope.local import profile

            source = profile(True)
            source.mkdir(exist_ok=True)
            (source / self.original.name).write_bytes(self.original.read_bytes())
            self.assertEqual(Store().pref("theme"), "violet")

    def test_keep_local_on_conflict(self):
        self.create_old()
        current = Store(self.new)
        current.put("theme", "amber")
        current.reserve("eth", ev(2).txid, "id", {})
        db = self.target()
        self.assertEqual(db.pref("theme"), "amber")
        self.assertIn("recorded", db.reserve("eth", ev(1).txid, "something", {}))

    def test_migration_rollback(self):
        with closing(sqlite3.connect(self.original)) as old, old:
            old.execute("create table prefs(k,v)")
            old.execute("insert into prefs values('theme','1')")
        with self.assertRaises(Invalid):
            self.target()
        self.assertIsNone(Store(self.new).pref("theme"))

    def test_custom_primary_only(self):
        with patch.dict(
            os.environ, {"BTC_API_URL": "https://custom.invalid"}, clear=True
        ):
            w = Wire("btc", self.store)
            self.assertEqual(
                Source(w).option("BTC_API_URL", "https://default.invalid"),
                "https://custom.invalid",
            )
            self.assertFalse(w.routes)

    def test_fallback_strips_credentials_and_sticks(self):
        with patch.dict(
            os.environ,
            {"TONCENTER_FALLBACKS": "https://second.invalid/api/v3"},
            clear=True,
        ):
            w = Wire("ton", self.store)
            primary = Source(w).option(
                "TONCENTER_URL", "https://primary.invalid/api/v3"
            )
            with patch.object(
                w, "_fetch", side_effect=[Gap("rate"), {"ok": 1}, {"ok": 2}]
            ) as f:
                for i in [1, 2]:
                    self.assertEqual(
                        w.fetch(primary + "/actions", headers={"X-API-Key": "never"})[
                            "ok"
                        ],
                        i,
                    )
                self.assertEqual(f.call_count, 3)
                for call in f.call_args_list[1:]:
                    self.assertNotIn("never", str(call))
                    self.assertEqual(
                        call.args[0], "https://second.invalid/api/v3/actions"
                    )
            self.assertEqual(w.stats()["failovers"], 1)

    def test_sol_key_not_forwarded(self):
        w = Wire("sol", self.store)
        with patch.dict(os.environ, {}, clear=True):
            url = Source(w).option(
                "SOL_RPC_URL", "https://first.invalid/?api-key=hidden"
            )
            with patch.object(
                w, "_fetch", side_effect=[Gap("out"), {"result": 123}]
            ) as f:
                self.assertEqual(w.rpc(url, "getSlot", []), 123)
                self.assertNotIn("hidden", str(f.call_args_list[-1]))

    def test_budget_not_bypassed(self):
        w = Wire("btc", self.store)
        w.routes["https://one.invalid"] = ["https://one.invalid", "https://two.invalid"]
        with patch.object(w, "_fetch", side_effect=Budget("limit")) as f:
            with self.assertRaises(Budget):
                w.fetch("https://one.invalid/tx")
        self.assertEqual(f.call_count, 1)

    def test_http_denied_for_remote(self):
        with self.assertRaises(Invalid):
            Wire("ton", self.store).fetch("http://remote.invalid/")

    def test_parallel_first_run(self):
        from concurrent.futures import ThreadPoolExecutor

        self.create_old()
        with patch.dict(
            os.environ,
            ARGONTRACE_HOME=str(self.new),
            LEDGERSCOPE_HOME=str(self.store.home),
        ):
            with ThreadPoolExecutor(8) as pool:
                results = list(pool.map(lambda _: Store().history(), range(20)))
            self.assertTrue(all(len(item) == 1 for item in results))

    def test_version(self):
        self.assertEqual(VERSION, "0.4.2")
