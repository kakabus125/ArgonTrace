# SPDX-FileCopyrightText: 2026 kakabus125
# SPDX-License-Identifier: AGPL-3.0-only
# See NOTICE in the project root for additional terms under AGPLv3 section 7.

"""Distribution checks that also run against the portable application zip."""

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scope.desk import Desk
from scope.entry import dispatch, parser
from scope.local import Store
from scope.paste import detect
from scope.wire import Wire

CHAIN = "btc"
TXID = "7" * 64
URL = "https://mempool.space/tx/" + TXID
WALLET = "1BoatSLRHtKNngkdXEeobR76b53LETtpyT"


class Release(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(Path(folder.name))

    def call(self, *args):
        return dispatch(parser().parse_args(args), self.store)

    def test_build_identity(self):
        info = self.call("--check")
        self.assertEqual((info["edition"], info["version"]), ("Community", "0.4.2"))
        out = io.StringIO()
        with self.assertRaises(SystemExit), redirect_stdout(out):
            parser().parse_args(["--version"])
        self.assertEqual(out.getvalue().strip(), "ArgonTrace Community 0.4.2")

    def test_action_inventory(self):
        groups = parser()._mutually_exclusive_groups
        self.assertEqual(
            {arg.dest for arg in groups[-1]._group_actions},
            set(
                "list_networks diagnostics show_history clear_data check_update bookmarks payments settings check test_tron wallet paste txid verify trace trace_tx bookmark_wallet bookmark_tx repeat set".split()
            ),
        )

    def test_network_inventory(self):
        results = self.call("--list-networks")["networks"]
        self.assertEqual(len(results), 16)
        self.assertEqual(
            {row["network"] for row in results if row["trace"]},
            set(
                "btc ton sol tron eth bsc base arbitrum optimism polygon avalanche".split()
            ),
        )

    def test_detection_is_local(self):
        with patch.object(Wire, "fetch", side_effect=AssertionError):
            data = self.call("--paste", URL)
            self.assertEqual(data["results"][0]["actions"], ["txid", "trace", "verify"])
            self.assertEqual(
                detect(WALLET)["results"][0]["actions"], ["wallet", "trace"]
            )

    def test_paste_export(self):
        path = self.store.home / "parsed.json"
        self.call("--paste", URL, "--export", str(path))
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        self.assertEqual(data["results"][0]["ident"], TXID)
        self.assertFalse(data["ambiguous"])

    def test_paste_dispatch_does_not_repeat_input(self):
        for lang in ["ru", "en"]:
            ui = Desk(lang, self.store)
            with (
                patch.object(ui, "ask", return_value=URL) as read,
                patch.object(ui, "choose", return_value=1) as choose,
                patch.object(ui, "trace_tx") as trace,
            ):
                ui.smart()
                trace.assert_called_once_with(CHAIN, TXID)
                self.assertEqual((read.call_count, choose.call_count), (1, 1))
            with (
                patch.object(ui, "ask", return_value=WALLET),
                patch.object(ui, "choose", return_value=0),
                patch.object(ui, "wallet") as wallet,
            ):
                ui.smart()
                wallet.assert_called_once_with(CHAIN, None, WALLET)

    def test_ambiguous_network_offers_choice(self):
        ui = Desk("en", self.store)
        address = "0x" + "c" * 40
        with (
            patch.object(ui, "ask", return_value=address),
            patch.object(ui, "choose", side_effect=[1, 0]) as choose,
            patch.object(ui, "wallet") as wallet,
        ):
            ui.smart()
            self.assertEqual(len(choose.call_args_list[0].args[1]), 7)
            wallet.assert_called_once_with(
                detect(address)["results"][1]["network"], None, address
            )
