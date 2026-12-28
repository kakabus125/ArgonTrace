# SPDX-FileCopyrightText: 2026 kakabus125
# SPDX-License-Identifier: AGPL-3.0-only
# See NOTICE in the project root for additional terms under AGPLv3 section 7.

"""CLI and command routing. The same calls are used by the terminal menu."""

import argparse
import os
import sqlite3
import sys

from . import VERSION, edition
from .criteria import zone
from .engine import code, multi, release, single
from .files import dump, export
from .local import KEYS, Store, config
from .model import ASSETS, FULL, Gap, Invalid, account, network, transaction
from .wire import STOP


def parser():
    p = argparse.ArgumentParser(
        prog="ArgonTrace",
        description="Read-only transfer search and Trace Funds · " + VERSION,
        allow_abbrev=False,
    )
    add = p.add_argument
    add(
        "--version",
        "-V",
        action="version",
        version=f"ArgonTrace {edition.EDITION} {VERSION}",
    )
    add(
        "-n",
        "--network",
        default="auto",
        help="network ID, comma-separated networks, auto or all",
    )
    add("-c", "--coin", help="asset symbol. TON and GRAM select the native TON asset")
    add("-d", "--date", help="DD.MM.YYYY, YYYY-MM-DD or inclusive date..date")
    add("-t", "--time", help="HH:MM[:SS] or start..end")
    add("-r", "--range", help="second, minute, or radius such as 30s or 5min")
    add("--tz", default="UTC", help="IANA timezone or fixed offset")
    add("-a", "--amount", help="amount or min-max")
    add("--tolerance", default="0.01")
    add("--fee", default="0")
    for k in (
        "sender",
        "recipient",
        "address",
        "since",
        "until",
        "max-amount",
        "event",
        "order",
    ):
        add("--" + k)
    add("-m", "--memo")
    add(
        "--schema",
        choices=["both", "0.2", "0.3"],
        default="both",
        help="Report format. Both includes legacy JSON names and classic tabular columns",
    )
    add("--min-amount", default="0")
    add("--require-memo", action="store_true")
    add("--weights", default="5,4,1")
    add("--confirmations", type=int, default=1)
    add("--limit", type=int, default=20, help="terminal display limit. 0 means all")
    add(
        "--depth",
        type=int,
        default=5,
        help=f"Trace Funds: 1 to {edition.MAX_TRACE_DEPTH} hops (default: %(default)s)",
    )
    add(
        "--max-wallets",
        type=int,
        default=35,
        help=f"Trace Funds: 1 to {edition.MAX_TRACE_WALLETS} wallets including the root (default: %(default)s)",
    )
    add("--follow-exchanges", action="store_true")
    add(
        "--sort",
        choices=("score", "amount", "smallest", "time", "newest", "network"),
        default="score",
    )
    add("--explain", action="store_true")
    add("--json", action="store_true")
    add(
        "-o",
        "--export",
        action="append",
        default=[],
        metavar="FILE",
        help="repeat for JSON, HTML, GraphML (trace), CSV or XLSX",
    )
    add("--overwrite", action="store_true")
    add("--no-cache", action="store_true")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--keep-history", action="store_true")
    g.add_argument("--no-history", action="store_true")
    add("--lang", choices=["ru", "en"])
    add("--repo")
    add("--name")
    add("--note", default="")
    add("--exchange", action="store_true")
    add("--delete", action="store_true")
    action = p.add_mutually_exclusive_group()
    for flag in (
        "list-networks",
        "diagnostics",
        "show-history",
        "clear-data",
        "check-update",
        "bookmarks",
        "payments",
        "settings",
        "check",
        "test-tron",
    ):
        action.add_argument("--" + flag, action="store_true")
    for flag, value in [
        ("paste", "ID_OR_URL"),
        ("wallet", "ADDRESS"),
        ("txid", "HASH"),
        ("verify", "HASH"),
        ("trace", "ADDRESS"),
        ("trace-tx", "HASH"),
        ("bookmark-wallet", "ADDRESS"),
        ("bookmark-tx", "HASH"),
        ("repeat", "HISTORY_ID"),
        ("set", "NAME=VALUE"),
    ]:
        action.add_argument("--" + flag, metavar=value)
    return p


def local(a, s):
    if a.paste is not None:
        from .paste import detect

        return detect(a.paste, a.network)
    if a.list_networks:
        return dict(
            mode="networks",
            networks=[
                dict(
                    network=n,
                    coins=list(v),
                    wallet=n in FULL,
                    receipt=n in FULL,
                    verify=n in FULL,
                    trace=n in FULL,
                    aliases=["GRAM"] if n == "ton" else [],
                    contracts={k: v[0] for k, v in v.items()},
                )
                for n, v in ASSETS.items()
            ],
        )
    if a.check:
        import ssl

        from .model import friendly, tonaddr
        from .sources import SOURCES

        t = ASSETS["ton"]["USDT"][0]
        if (
            tonaddr(friendly(t)) != t
            or set(SOURCES) != set(ASSETS)
            or s.rows("PRAGMA quick_check")[0]["quick_check"] != "ok"
        ):
            raise Invalid("Installation incomplete")
        return dict(
            mode="check",
            edition=edition.EDITION,
            version=VERSION,
            status="OK",
            ssl=ssl.OPENSSL_VERSION,
            timezone=str(zone("Europe/Prague")),
            networks=len(SOURCES),
            trace=len(FULL),
        )
    if a.show_history:
        return dict(mode="history", results=s.history())
    if a.payments:
        return dict(
            mode="payments", results=s.rows("SELECT * FROM paid ORDER BY at DESC")
        )
    if a.clear_data:
        s.clear()
        return dict(mode="clear", cleared=["cache", "history"])
    if a.bookmark_wallet or a.bookmark_tx:
        n = network(a.network)
        kind = "wallet" if a.bookmark_wallet else "tx"
        value = (
            account(n, a.bookmark_wallet)
            if a.bookmark_wallet
            else transaction(n, a.bookmark_tx)
        )
        if not a.delete and not (a.name or "").strip():
            raise Invalid("Specify --name")
        s.bookmark(n, kind, value, a.name, a.note, a.exchange, a.delete)
        return dict(
            mode="bookmarks",
            status="deleted" if a.delete else "saved",
            network=n,
            kind=kind,
            ident=value,
        )
    if a.bookmarks:
        return dict(
            mode="bookmarks", results=s.rows("SELECT * FROM records ORDER BY net,name")
        )
    if a.check_update:
        return release(a, s)
    if a.set:
        k, op, v = a.set.partition("=")
        if not op:
            raise Invalid("--set NAME=VALUE")
        if k in ("cache", "history"):
            if v not in ("on", "off"):
                raise Invalid("Use on/off")
            v = v == "on"
        elif k == "theme" and v in (
            "ocean",
            "forest",
            "amber",
            "mono",
            "lagoon",
            "violet",
            "light",
        ):
            pass
        elif k == "lang" and v in ("ru", "en"):
            pass
        elif k == "weights":
            from .criteria import weights

            weights(v)
        elif k == "tz":
            zone(v)
        else:
            raise Invalid("Unknown setting or value")
        s.put(k, v)
    if a.set or a.settings:
        return dict(
            mode="settings",
            **{
                k: s.pref(k, v)
                for k, v in dict(
                    lang="ru",
                    theme="lagoon",
                    weights="5,4,1",
                    tz="UTC",
                    cache=True,
                    history=False,
                ).items()
            },
            imports=s.rows("SELECT * FROM upgrades"),
            conflicts=s.rows("SELECT * FROM old_claims"),
            keys={k: bool(s.key(k)) for k in KEYS},
        )


def dispatch(a, s, previous=None):
    if a.limit < 0:
        raise Invalid("--limit must be non-negative")
    if a.order is not None and not a.verify:
        raise Invalid("Orders require --verify")
    if a.delete and not (a.bookmark_wallet or a.bookmark_tx):
        raise Invalid("Deletion requires a bookmark")
    report = local(a, s)
    if report is None:
        if a.repeat:
            item = next((x for x in s.history() if str(x["id"]) == a.repeat), None)
            if not item:
                raise Invalid("No saved search with this ID")
            from .upgrade import SEARCH_FIELDS

            for k, v in item["args"].items():
                if k not in SEARCH_FIELDS:
                    continue
                setattr(a, k, v)
        if a.test_tron:
            a.network = "tron"
            a.coin = "USDT"
            a.tz = "UTC"
            a.date = "2026-12-23"
            a.time = "17:54:36"
            a.range = None
            a.amount = "3.276001"
            a.tolerance = "0"
            a.no_cache = True
        if a.trace or a.trace_tx or a.verify or a.txid or a.wallet:
            report = single(a, s)
        else:
            report = multi(a, s, previous)
    report.update(version=VERSION)
    if a.export and not report.get("error"):
        export(report, a.export, a.overwrite, a.lang or s.pref("lang", "ru"), a.schema)
    return report


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if (
        argv and argv[0].lower() == "main.py"
    ):  # run.cmd main.py [options] from earlier automation
        argv = argv[1:]
    for target in (sys.stdout, sys.stderr):
        if hasattr(target, "reconfigure") and not target.isatty():
            target.reconfigure(encoding="utf-8", errors="replace")
    try:
        if os.name != "nt":
            os.umask(0o077)
        config()
        p = parser()
        a = p.parse_args(argv)
        s = Store()
        STOP.clear()
        if not a.lang:
            a.lang = s.pref("lang", "ru")
        from .terminal import menu, show

        if not [
            x for x in argv if x not in ("--lang", "ru", "en", "--lang=en", "--lang=ru")
        ]:
            if sys.stdin.isatty():
                return menu(a, s)
            p.print_help()
            return 0
        report = dispatch(a, s)
        if a.json:
            from .compat import output

            print(dump(output(report, a.schema)))
        else:
            show(a, s, report)
        if (
            a.schema != "0.3"
            and report.get("mode") == "search"
            and report.get("partial")
        ):
            return 3
        return code(report)
    except KeyboardInterrupt:
        return 130
    except (Invalid, Gap, OSError, sqlite3.Error, ValueError, OverflowError) as e:
        error = str(e) if isinstance(e, (Invalid, Gap)) else type(e).__name__
        if "--json" in argv:
            print(dump(dict(error=error, version=VERSION)))
        else:
            print("ArgonTrace · " + error, file=sys.stderr)
        return 2 if isinstance(e, (Invalid, ValueError, OverflowError)) else 1
