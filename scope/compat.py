# SPDX-FileCopyrightText: 2026 kakabus125
# SPDX-License-Identifier: AGPL-3.0-only
# See NOTICE in the project root for additional terms under AGPLv3 section 7.

"""Classic report views constructed from the current engine's normalized events."""

from datetime import datetime
import json
from .model import D, ASSETS


def utc(v):
    return v.replace(".000Z", "Z") if v else None


def parameters(r):
    q = r["query"]
    w = r["window"]
    amount = (q.get("amount") or "").split("-")
    anchor = w.get("anchor")
    if (
        not anchor
        and q.get("time")
        and ".." not in q["time"]
        and q["time"].count(":") == 2
        and q.get("range") != "minute"
    ):
        anchor = w["start"]
    return dict(
        time_from=utc(w["start"]),
        time_to=utc(w["end"]),
        coin=q["coin"].upper(),
        amount=amount[0] or None,
        amount_to=amount[1] if len(amount) > 1 else None,
        amount_tolerance=q["tolerance"],
        memo=q["memo"] or None,
        anchor=utc(anchor),
        fee=q["fee"],
        sender=q["sender"] or "",
        recipient=q["recipient"] or "",
        address=q["address"] or "",
        require_memo=q["require_memo"],
        weights=[float(v) for v in q["weights"].split(",")],
    )


def amount(m):
    if m["network"] == "tron" and m["coin"] in ASSETS["tron"]:
        return format(D(m["value"]), f".{ASSETS['tron'][m['coin']][1]}f")
    return m["value"]


def detail(m, q):
    parts = m["components"]
    weights = {
        k: v if parts[k] is not None else 0
        for k, v in zip(("time", "amount", "memo"), q["weights"])
    }
    total = sum(weights.values())
    result = {}
    for k, v in weights.items():
        result[k] = round(parts[k] / 100, 6) if parts[k] is not None else "off"
        result[k + "_weight"] = round(v / total, 6) if total else 0.0
    if q["anchor"]:
        result["seconds"] = (
            m["ms"] // 1000 - datetime.fromisoformat(q["anchor"]).timestamp()
        )
    if m["matched_amount"] is not None:
        target = D(m["matched_amount"])
        result["basis"] = (
            "gross" if target == D(q["amount"].replace(",", ".")) else "net"
        )
        result["difference"] = format(D(amount(m)) - target, "f")
    return result


def match(m, q):
    return dict(
        tx_id=m["txid"],
        event_id=m["event"],
        network=m["network"].upper(),
        coin=q["coin"] if q["coin"] == "GRAM" else m["coin"],
        amount=amount(m),
        timestamp=utc(m["time"]),
        from_address=m["sender"],
        to_address=m["recipient"],
        memo=m["memo"] or None,
        confidence=round(m["score"] / 100, 8),
        score_detail=detail(m, q),
        explorer=m["explorer"],
    )


def classic_stats(r):
    return [
        dict(
            network=x["network"],
            state=x["status"],
            count=x["matches"],
            requests=x["requests"],
            hits=x["cache_hits"],
            elapsed=round(x["elapsed"], 2),
            warnings=x["warnings"],
        )
        for x in r["coverage"]
    ]


def classic(r):
    mode = r["mode"]
    if mode == "search":
        q = parameters(r)
        return dict(
            source="LIVE",
            complete=not r["partial"],
            total_matches=len(r["results"]),
            query=q,
            networks=classic_stats(r),
            matches=[match(m, q) for m in r["results"]],
        )
    if mode in ("wallet", "txid", "verify"):
        c = r["coverage"][0]
        o = dict(requests=c["requests"], cache_hits=c["cache_hits"])
        if mode == "wallet":
            return dict(
                r,
                **o,
                start=utc(r["window"]["start"]),
                end=utc(r["window"]["end"]),
                events=len(r["results"]),
                transfers=r["results"],
            )
        receipt = r if mode == "txid" else r["receipt"]
        status = (
            "failed"
            if not receipt["success"]
            else "confirmed"
            if receipt["final"]
            else "pending"
        )
        if mode == "txid":
            return dict(
                r,
                **o,
                block=r["height"],
                status=status,
                sender=r["extra"].get("sender", ""),
                destination=r["extra"].get("destination", r["extra"].get("recipient"))
                or "",
                unlisted=r["extra"].get("unlisted", []),
                transfers=r["moves"],
                time=utc(r["time"]),
            )
        return dict(
            r,
            **o,
            status=status,
            passed=r["verified"],
            registry="recorded"
            if r["recorded"]
            else (
                "used"
                if r["reason"].endswith("recorded")
                else "unused"
                if r["verified"]
                else "unchecked"
            ),
            txid=receipt["txid"],
            event=(r["match"] or {}).get("event"),
            confirmations=receipt["confirmations"],
        )
    return r


def output(r, schema="both"):
    if schema == "0.3" or r.get("error"):
        return r
    old = classic(r)
    if schema == "0.2":
        return old
    if r["mode"] == "search":
        return dict(r, **old, query_v3=r["query"]) | {
            "query": {**r["query"], **old["query"]}
        }
    return {**old, **r}


def rows(r):
    yield "source complete network coin amount utc score tx_id event_id from to memo score_detail explorer".split()
    q = parameters(r)
    for m in r["results"]:
        x = match(m, q)
        yield [
            "LIVE",
            str(not r["partial"]),
            x["network"],
            x["coin"],
            x["amount"],
            x["timestamp"].replace("Z", "+00:00"),
            f"{m['score']:.4f}%",
            x["tx_id"],
            x["event_id"],
            x["from_address"],
            x["to_address"],
            x["memo"] or "",
            json.dumps(x["score_detail"], ensure_ascii=False),
            x["explorer"],
        ]


def sheets(r):
    stats = classic_stats(r)
    q = dict(
        source="LIVE",
        complete=not r["partial"],
        total_matches=r["count"],
        query=parameters(r),
    )
    return {
        "Matches": rows(r),
        "Coverage": [
            [
                "network",
                "state",
                "matches",
                "requests",
                "cache_hits",
                "seconds",
                "warnings",
            ]
        ]
        + [
            [
                x["network"],
                x["state"],
                x["count"],
                x["requests"],
                x["hits"],
                x["elapsed"],
                " | ".join(x["warnings"]),
            ]
            for x in stats
        ],
        "Query": [["field", "value"]]
        + [[k, json.dumps(v, ensure_ascii=False)] for k, v in q.items()],
    }
