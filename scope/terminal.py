# SPDX-FileCopyrightText: 2026 kakabus125
# SPDX-License-Identifier: AGPL-3.0-only
# See NOTICE in the project root for additional terms under AGPLv3 section 7.

"""Shared terminal views for commands and the interactive session."""

from .files import dump


def show(a, s, r):
    mode = r["mode"]
    if r.get("error"):
        from .controls import clean

        print(clean(r["error"]))
        return
    if mode not in (
        "search",
        "wallet",
        "txid",
        "trace",
        "verify",
        "networks",
        "diagnostics",
        "history",
    ):
        print(dump(r))
        return
    from .controls import CHAINS, coins
    from .desk import Desk

    ui = Desk(a.lang, s)
    if mode == "networks":
        for net, title in CHAINS.items():
            ui.line(f"{net:<11}{title:<25}" + ", ".join(coins(net)))
        return
    if mode == "history":
        for h in r["results"]:
            q = h["args"]
            ui.line(
                f"{h['id']}  "
                + " · ".join(
                    str(q.get(k) or "—")
                    for k in ("network", "coin", "amount", "date", "time", "tz")
                )
            )
        return
    if mode == "diagnostics":
        ui.diagnostics(r)
        return
    ui.header()
    items = r.get("results") or r.get("moves") or r.get("edges") or []
    limit = a.limit or max(1, len(items))
    if mode == "search":
        ui.results(r, 0, limit)
        if a.explain:
            for m in items[:limit]:
                ui.explain(r, m)
    else:
        ui.describe(r, items, limit)
    for path in a.export:
        ui.line("→ " + path)


def menu(initial, s):
    from .desk import Desk

    return Desk(initial.lang, s).run()
