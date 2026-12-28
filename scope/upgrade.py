# SPDX-FileCopyrightText: 2026 kakabus125
# SPDX-License-Identifier: AGPL-3.0-only
# See NOTICE in the project root for additional terms under AGPLv3 section 7.

"""One-way import into the ArgonTrace store. The previous database is never a write target."""

import json
import os
import sqlite3
from contextlib import closing
from .model import ASSETS, Invalid, account, transaction
from .criteria import zone

SEARCH_FIELDS = frozenset(
    "network coin date time range tz amount tolerance fee sender recipient address memo require_memo weights min_amount max_amount since until sort".split()
)


def search_args(raw):
    obj = json.loads(raw)
    if not isinstance(obj, dict):
        raise Invalid("Invalid search")
    if "span" in obj and "range" not in obj:
        obj["range"] = obj["span"]
    if "amount_tolerance" in obj and "tolerance" not in obj:
        obj["tolerance"] = obj["amount_tolerance"]
    if isinstance(obj.get("weights"), list):
        obj["weights"] = ",".join(map(str, obj["weights"]))
    return {
        k: v if k == "require_memo" else str(v)
        for k, v in obj.items()
        if k in SEARCH_FIELDS and v is not None and v != ""
    }


def preference(k, v):
    if k in ("history", "cache"):
        return isinstance(v, bool)
    if k == "lang":
        return v in ("en", "ru")
    if k == "theme":
        return v in ("lagoon", "violet", "light", "amber")
    if k == "tz" and isinstance(v, str):
        zone(v)
        return True
    if k == "weights" and isinstance(v, str):
        from .criteria import weights

        weights(v)
        return True
    return False


def migrate(store, keys, source=None):
    source = source or store.home
    src = source / "state.sqlite3"
    if not src.is_file():
        return
    with store.db() as dst:
        dst.execute("BEGIN IMMEDIATE")
        if dst.execute("SELECT 1 FROM upgrades WHERE source='0.2'").fetchone():
            return
        stats = dict(
            prefs=0, history=0, favorites=0, payments=0, keys=0, skipped=0, conflicts=0
        )
        try:
            with closing(
                sqlite3.connect(
                    src.resolve().as_uri() + "?mode=ro", uri=True, timeout=5
                )
            ) as old:
                old.execute("PRAGMA query_only=ON")
                old.execute("PRAGMA trusted_schema=OFF")
                old.execute("BEGIN")
                tables = {
                    row[0]
                    for row in old.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    )
                }
                if "prefs" not in tables:
                    raise Invalid("Unrecognized state.sqlite3")
                for k, raw in old.execute("SELECT name,value FROM prefs"):
                    try:
                        v = json.loads(raw)
                        if preference(k, v):
                            stats["prefs"] += dst.execute(
                                "INSERT OR IGNORE INTO prefs VALUES (?,?)",
                                (k, json.dumps(v)),
                            ).rowcount
                    except (ValueError, TypeError, Invalid):
                        stats["skipped"] += 1
                saved = dst.execute("SELECT v FROM prefs WHERE k='history'").fetchone()
                if "history" in tables and (not saved or json.loads(saved[0])):
                    # Negative IDs keep existing 0.3 shortcuts stable. New rows remain positive.
                    items = old.execute(
                        "SELECT created,query FROM history ORDER BY created DESC LIMIT 50"
                    )
                    for idx, (at, raw) in enumerate(items, 1):
                        try:
                            q = search_args(raw)
                            if not q.get("date") or not q.get("coin"):
                                raise Invalid("Not a search")
                            stats["history"] += dst.execute(
                                "INSERT OR IGNORE INTO searches(id,at,args) VALUES (?,?,?)",
                                (-idx, int(at), json.dumps(q)),
                            ).rowcount
                        except (TypeError, ValueError, Invalid):
                            stats["skipped"] += 1
                if "favorites" in tables:
                    for n, t, i, label, note, exchange in old.execute(
                        "SELECT net,kind,item,title,note,exchange FROM favorites"
                    ):
                        try:
                            if n not in ASSETS or t not in ("wallet", "tx"):
                                raise Invalid("Bad bookmark")
                            key = (account if t == "wallet" else transaction)(n, i)
                            stats["favorites"] += dst.execute(
                                "INSERT OR IGNORE INTO records VALUES (?,?,?,?,?,?)",
                                (n, t, key, label, note, int(bool(exchange))),
                            ).rowcount
                        except (ValueError, Invalid, TypeError, AttributeError):
                            stats["skipped"] += 1
                if "payments" in tables:
                    for n, tx, order, event, at in old.execute(
                        "SELECT net,tx,order_ref,event,created FROM payments"
                    ):
                        if n not in ASSETS or not order or not order.strip():
                            raise Invalid("Unrecognized historical payment")
                        tx = transaction(n, tx)
                        order = order.strip()
                        inserted = dst.execute(
                            "INSERT OR IGNORE INTO paid VALUES(?,?,?,?,?)",
                            (
                                n,
                                tx,
                                order,
                                int(at),
                                json.dumps(dict(event=event, imported=True)),
                            ),
                        ).rowcount
                        stats["payments"] += inserted
                        if (
                            not inserted
                            and not dst.execute(
                                "SELECT 1 FROM paid WHERE net=? AND txid=? AND invoice=?",
                                (n, tx, order),
                            ).fetchone()
                        ):
                            # A conflict on either ID must not free the other one.
                            dst.execute(
                                "INSERT OR IGNORE INTO old_claims VALUES(?,?,?)",
                                (n, tx, order),
                            )
                            stats["conflicts"] += 1
                if os.name == "nt":
                    for name in keys:
                        path = source / (name + ".dpapi")
                        if (
                            path.is_file()
                            and not path.is_symlink()
                            and 0 < path.stat().st_size <= 65536
                        ):
                            stats["keys"] += dst.execute(
                                "INSERT OR IGNORE INTO vault VALUES (?,?)",
                                (name, path.read_bytes()),
                            ).rowcount
            dst.execute("INSERT INTO upgrades VALUES('0.2',?)", (json.dumps(stats),))
        except (sqlite3.Error, OSError, Invalid, ValueError, TypeError) as e:
            raise Invalid(
                "Cannot import state.sqlite3. Previous data unchanged. "
                + type(e).__name__
            ) from e


def import_scope(store, source):
    """Import one consistent snapshot. Never copy cached responses or plaintext .env."""
    db = source / "scope-030.sqlite3"
    if not db.is_file():
        return
    with store.db() as dst:
        dst.execute("BEGIN IMMEDIATE")
        if dst.execute("SELECT 1 FROM upgrades WHERE source='0.3'").fetchone():
            return
        stats = {"conflicts": 0}
        try:
            with closing(
                sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
            ) as old:
                old.execute("PRAGMA query_only=ON")
                old.execute("PRAGMA trusted_schema=OFF")
                old.execute("BEGIN")
                tables = {
                    r[0]
                    for r in old.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    )
                }
                # 0.3.0 predates import tracking. A partially missing 0.3.1
                # schema must fail closed instead of silently losing claims.
                if ("old_claims" in tables) != ("upgrades" in tables):
                    raise Invalid("Incomplete LedgerScope database")
                # Keep the new profile's settings on conflict. No dynamic SQL from the old DB.
                for table, fields in [
                    ("prefs", "k,v"),
                    ("records", "net,kind,ident,name,note,exchange"),
                    ("old_claims", "net,txid,invoice"),
                    ("claimed", "net,operation"),
                    ("vault", "k,v"),
                    ("searches", "id,at,args"),
                    ("paid", "net,txid,invoice,at,details"),
                ]:
                    stats[table] = 0
                    if table == "old_claims" and table not in tables:
                        continue
                    if table == "searches":
                        pref = dst.execute(
                            "SELECT v FROM prefs WHERE k='history'"
                        ).fetchone()
                        if pref and json.loads(pref[0]) is False:
                            continue
                    marks = ",".join("?" for _ in fields.split(","))
                    for row in old.execute(f"SELECT {fields} FROM {table}"):
                        added = dst.execute(
                            f"INSERT OR IGNORE INTO {table} ({fields}) VALUES({marks})",
                            row,
                        ).rowcount
                        stats[table] += added
                        if (
                            table == "paid"
                            and not added
                            and not dst.execute(
                                "SELECT 1 FROM paid WHERE net=? AND txid=? AND invoice=?",
                                row[:3],
                            ).fetchone()
                        ):
                            dst.execute(
                                "INSERT OR IGNORE INTO old_claims VALUES(?,?,?)",
                                row[:3],
                            )
                            stats["conflicts"] += 1
                if "upgrades" in tables:
                    for item in old.execute(
                        "SELECT source,stats FROM upgrades WHERE source='0.2'"
                    ):
                        dst.execute("INSERT OR IGNORE INTO upgrades VALUES(?,?)", item)
                dst.execute(
                    "INSERT INTO upgrades VALUES('0.3',?)", (json.dumps(stats),)
                )
        except (sqlite3.Error, OSError, ValueError, TypeError) as exc:
            raise Invalid(
                "Cannot import LedgerScope profile. Original database unchanged. "
                + type(exc).__name__
            ) from exc
