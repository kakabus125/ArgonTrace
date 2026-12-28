# SPDX-FileCopyrightText: 2026 kakabus125
# SPDX-License-Identifier: AGPL-3.0-only
# See NOTICE in the project root for additional terms under AGPLv3 section 7.

"""Commands returning serializable reports. A coverage gap is a first-class result."""

import os
import re
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed

from . import VERSION
from .criteria import Score, bounds, window
from .flow import Flow, event_choice, labels, validate_trace_limits
from .local import setting
from .model import (
    ASSETS,
    FULL,
    D,
    Gap,
    Invalid,
    account,
    decimal,
    fmt,
    network,
    select,
    transaction,
)
from .sources import provider
from .wire import STOP, Wire


def sort_rows(rows, key):
    orders = {
        "score": lambda r: (-r["score"], r["ms"]),
        "amount": lambda r: -D(r["value"]),
        "smallest": lambda r: D(r["value"]),
        "time": lambda r: r["ms"],
        "newest": lambda r: -r["ms"],
        "network": lambda r: (r["network"], -r["score"]),
    }
    rows.sort(key=lambda r: (orders[key](r), r["network"], r["txid"], r["event"]))


def code(report):
    if report.get("error"):
        return 1
    if report.get("mode") == "verify" and not report["verified"]:
        return 4
    stats = report.get("coverage", [])
    if stats and all(r["status"] == "error" for r in stats):
        return 1
    return 3 if report.get("partial") else 0


def log(store, mode, r):
    store.log.info(
        "%s %s %s calls=%d seconds=%.3f",
        mode,
        r["network"],
        r["status"],
        r["requests"],
        r["elapsed"],
    )


def describe_failure(e):
    if isinstance(e, (Gap, Invalid)):
        return str(e)
    return "Unexpected provider data (" + type(e).__name__ + ")"


DATA_ERRORS = (
    Gap,
    KeyError,
    ValueError,
    TypeError,
    IndexError,
    ArithmeticError,
    AttributeError,
)


def multi(a, store, previous=None):
    diagnostic = a.diagnostics
    mode = "diagnostics" if diagnostic else "search"
    if diagnostic:
        chosen = (
            {n: None for n in ASSETS}
            if a.network.lower() in ("auto", "all")
            else {network(x): None for x in a.network.split(",")}
        )
        q = {}
    else:
        chosen = select(a.network, a.coin, require_memo=a.require_memo)
        if "tron" in chosen and chosen["tron"] == "TRX":
            raise Invalid("TRX requires --wallet, --txid, --verify or --trace")
        if a.require_memo and chosen.get("tron") in ("USDT", "USDC"):
            del chosen["tron"]
        if not chosen:
            raise Invalid("No provider supports this memo search")
        if a.network.lower() in ("auto","all"):
            order="tron ton eth bsc base arbitrum polygon avalanche optimism sol xrp xlm btc ltc doge bch".split()
            chosen={n:chosen[n] for n in order if n in chosen}
        span = window(a)
        scorer = Score(a, span)
        q = {
            k: getattr(a, k)
            for k in (
                "network",
                "coin",
                "date",
                "time",
                "range",
                "tz",
                "amount",
                "fee",
                "tolerance",
                "sender",
                "recipient",
                "address",
                "memo",
                "require_memo",
                "weights",
                "min_amount",
                "max_amount",
                "since",
                "until",
                "sort",
            )
        }
        if (
            not previous
            and not a.no_history
            and (a.keep_history or store.pref("history", False))
        ):
            store.record(q)

    def task(n):
        w = Wire(
            n,
            store,
            not (diagnostic or a.no_cache or previous) and store.pref("cache", True),
        )
        feedback = getattr(a, "progress", None)
        w.feedback = feedback
        rows = []
        seen = set()
        failed = False
        tip = None
        try:
            p = provider(w)
            if diagnostic:
                if getattr(a, "probe_key", None) == "ETHERSCAN_API_KEY":
                    reply = w.fetch(
                        "https://api.etherscan.io/v2/api",
                        dict(
                            module="proxy",
                            action="eth_blockNumber",
                            chainid=1,
                            apikey=store.key(a.probe_key),
                        ),
                        fresh=True,
                    )
                    if not str(reply.get("result", "")).startswith("0x"):
                        raise Gap("Check provider, key or quota.")
                    tip = int(reply["result"], 16)
                else:
                    tip = p.probe()
            else:
                for m in p.history(None, chosen[n], span.start, span.end):
                    if (
                        m.key in seen
                        or m.coin != chosen[n]
                        or m.contract != ASSETS[n][chosen[n]][0]
                    ):
                        continue
                    seen.add(m.key)
                    r = scorer.rate(m)
                    if r:
                        rows.append(r)
        except DATA_ERRORS as e:
            w.warn(describe_failure(e))
            failed = not seen
        stat = w.stats(failed)
        stat.update(matches=len(rows), examined=len(seen))
        if tip is not None:
            stat["tip"] = tip
            stat["endpoint"] = getattr(w, "endpoint", "—")
        if feedback:
            feedback(n, stat["status"], w.calls)
        log(store, mode, stat)
        return stat, rows

    results = {}
    if previous:
        for st in previous["coverage"]:
            n = st["network"]
            if st["status"] == "ok":
                results[n] = (
                    st,
                    [m for m in previous.get("results", []) if m["network"] == n],
                )
    pool = ThreadPoolExecutor(max_workers=min(setting("MAX_WORKERS"), len(chosen)))
    try:
        tasks = {pool.submit(task, n): n for n in chosen if n not in results}
        for fut in as_completed(tasks):
            n = tasks[fut]
            stats, rows = fut.result()
            if previous:
                old = [m for m in previous.get("results", []) if m["network"] == n]
                if old and stats["status"] != "ok":
                    rows = list(
                        {(m["txid"], m["event"]): m for m in old + rows}.values()
                    )
                    stats["status"] = "partial"
                    stats["matches"] = len(rows)
                    stats["warnings"].append("Retained earlier partial results")
            results[n] = (stats, rows)
    except KeyboardInterrupt:
        STOP.set()
        raise
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
    stats = [results[n][0] for n in chosen]
    rows = [row for n in chosen for row in results[n][1]]
    partial = any(x["status"] != "ok" for x in stats)
    r = dict(
        mode=mode,
        coverage=stats,
        partial=partial,
        warnings=[x["network"] + ": " + t for x in stats for t in x["warnings"]],
    )
    if not diagnostic:
        sort_rows(rows, a.sort)
        r.update(query=q, window=span.export(), results=rows, count=len(rows))
    return r


def wallet(p, addr, c, span, a):
    low = decimal(a.min_amount)
    high = decimal(a.max_amount) if a.max_amount else None
    if high is not None and low > high:
        raise Invalid("Minimum exceeds maximum")
    try:
        balance = fmt(p.balance(addr, c))
    except DATA_ERRORS as e:
        balance = None
        p.w.warn("Balance: " + describe_failure(e))
    rows = {}
    incoming = outgoing = D(0)
    others = Counter()
    seen = False
    try:
        for m in p.history(addr, c, span.start, span.end):
            seen = True
            if (
                m.key in rows
                or m.coin != c
                or m.contract != ASSETS[p.n][c][0]
                or not span.start <= m.ms < span.end
            ):
                continue
            if m.value < low or high is not None and m.value > high:
                continue
            sent = addr in (m.extra.get("input_addresses") or [m.sender])
            got = m.recipient == addr
            if not sent and not got:
                continue
            direction = "self" if sent and got else "out" if sent else "in"
            attributed = m.value
            if p.n == "btc" and sent:
                ins = m.extra["inputs"]
                own = sum(x["sats"] for x in ins if x["address"] == addr)
                total = sum(x["sats"] for x in ins)
                if own < total:
                    attributed = (m.value * own / total).quantize(D("0.00000001"))
                    p.w.warn("Multi-party BTC transaction: proportional attribution")
                    if got:
                        direction = "in"
                        attributed = m.value - attributed
            if direction == "out":
                outgoing += attributed
                others[m.recipient] += 1
            if direction == "in":
                incoming += attributed
                others[m.sender] += 1
            rows[m.key] = dict(**m.export(), direction=direction)
    except DATA_ERRORS as e:
        if balance is None and not seen:
            raise
        p.w.warn("History: " + describe_failure(e))
    return dict(
        mode="wallet",
        network=p.n,
        coin=c,
        address=addr,
        balance=balance,
        minimum=a.min_amount,
        maximum=a.max_amount,
        window=span.export(),
        sent=fmt(outgoing),
        received=fmt(incoming),
        net=fmt(incoming - outgoing),
        count=len(rows),
        transactions=len({k[0] for k in rows}),
        counterparties=[dict(address=k, count=v) for k, v in others.most_common(20)],
        results=sorted(rows.values(), key=lambda m: -m["ms"]),
    )


def check_payment(a, r, c, store):
    if not a.recipient or not a.amount:
        raise Invalid("--verify needs --recipient and --amount")
    recipient = account(r.network, a.recipient)
    sender = account(r.network, a.sender) if a.sender else None
    value = decimal(a.amount)
    if value <= 0 or a.confirmations < 1:
        raise Invalid("Amount and confirmations must be positive")
    token, places = ASSETS[r.network][c]
    checks = dict(
        success=r.success,
        final=r.final,
        confirmations=r.confirmations >= a.confirmations,
    )
    checks["confirmed"] = r.success and r.final
    checks["contract"] = checks["addresses"] = checks["amount"] = False
    matches = []
    for m in r.moves:
        if m.coin != c or m.contract != token or m.extra.get("unverified"):
            continue
        checks["contract"] = True
        if (
            m.recipient != recipient
            or (sender and sender != m.sender)
            or m.sender == recipient
        ):
            continue
        checks["addresses"] = True
        if m.value != value:
            continue
        checks["amount"] = True
        if a.event is not None and a.event != m.event:
            continue
        if a.memo and m.memo != a.memo:
            continue
        if r.network == "btc" and m.extra.get("coinbase"):
            continue
        matches.append(m)
    checks["single_event_match"] = len(matches) == 1
    reason = ""
    if all(checks.values()):
        data = dict(
            value=fmt(value),
            coin=c,
            recipient=recipient,
            event=matches[0].event,
            identities=[m.extra["action"] for m in r.moves if m.extra.get("action")],
        )
        reason = store.reserve(r.network, r.txid, a.order, data)
        checks["unused"] = not reason
    verified = all(checks.values())
    return dict(
        mode="verify",
        network=r.network,
        coin=c,
        verified=verified,
        required=a.confirmations,
        amount=fmt(value),
        sender=sender,
        recipient=recipient,
        contract=token,
        checks=checks,
        order=a.order,
        recorded=bool(a.order and verified),
        reason=reason or ", ".join(k for k, v in checks.items() if not v),
        match=matches[0].export() if matches else None,
        receipt=r.export(),
    )


def single(a, store):
    mode = (
        "wallet"
        if a.wallet
        else "txid"
        if a.txid
        else "verify"
        if a.verify
        else "trace"
    )
    if mode == "trace":
        validate_trace_limits(a.depth, a.max_wallets, a.lang)
    if a.network.lower() == "auto" and not a.coin:
        raise Invalid("Specify --network")
    if mode == "txid":
        n = network(a.network)
        c = None
        if n not in FULL:
            raise Invalid("Unsupported receipt network")
    else:
        if not a.coin and mode == "verify":
            raise Invalid("--verify needs --coin")
        picked = select(a.network, a.coin, True)
        n, c = next(iter(picked.items()))
    if a.verify:
        if (
            not a.recipient
            or not a.amount
            or decimal(a.amount) <= 0
            or a.confirmations < 1
        ):
            raise Invalid("Payment needs recipient, positive amount and confirmations")
        account(n, a.recipient)
        if a.sender:
            account(n, a.sender)
    w = Wire(n, store, not (a.no_cache or a.verify) and store.pref("cache", True))
    now = int(time.time() * 1000)
    try:
        p = provider(w)
        if a.wallet:
            address = account(n, a.wallet)
            r = wallet(p, address, c, bounds(a, n, c, now), a)
        else:
            rec = None
            if a.trace_tx or a.verify or a.txid:
                tx = transaction(n, a.trace_tx or a.verify or a.txid)
                rec = p.receipt(tx)
            if mode == "txid":
                r = dict(mode=mode, **rec.export())
            elif mode == "verify":
                r = check_payment(a, rec, c, store)
            else:
                seed = event_choice(rec, c, a.event) if rec else None
                root = seed.recipient if seed else account(n, a.trace)
                span = bounds(a, n, c, now, seed)
                r = Flow(
                    p,
                    c,
                    root,
                    span,
                    seed,
                    depth=a.depth,
                    maximum=a.max_wallets,
                    minimum=decimal(a.min_amount),
                    follow=a.follow_exchanges,
                    book=labels(store, n),
                ).run()
        stats = w.stats()
    except Invalid:
        raise
    except DATA_ERRORS as e:
        err = describe_failure(e)
        w.warn(err)
        stats = w.stats(True)
        r = dict(mode=mode, error=err, network=n)
    log(store, mode, stats)
    r.update(coverage=[stats], partial=bool(w.warnings), warnings=w.warnings.copy())
    return r


def release(a, store):
    repo = a.repo or os.getenv("GITHUB_REPOSITORY") or "kakabus125/ArgonTrace"
    if not re.fullmatch(r"[A-Za-z0-9_-]+/[a-zA-Z0-9_.-]+", repo):
        raise Invalid("Specify --repo OWNER/REPO")
    r = Wire("github", store, False).fetch(
        "https://api.github.com/repos/" + repo + "/releases/latest"
    )
    version = r["tag_name"].lstrip("v")
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise Invalid("Expected semantic release tag")
    return dict(
        mode="update",
        current=VERSION,
        latest=version,
        newer=tuple(map(int, version.split("."))) > tuple(map(int, VERSION.split("."))),
        url="https://github.com/" + repo + "/releases/latest",
    )
