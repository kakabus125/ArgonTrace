# SPDX-FileCopyrightText: 2026 kakabus125
# SPDX-License-Identifier: AGPL-3.0-only
# See NOTICE in the project root for additional terms under AGPLv3 section 7.

"""Per-user state. Network cache and payment assignments have separate lifetimes."""

import ctypes
import json
import logging
import os
import sqlite3
import time
import zlib
from contextlib import closing, contextmanager
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .model import Invalid

KEYS = ("TONCENTER_API_KEY", "TRONGRID_API_KEY", "ETHERSCAN_API_KEY", "HELIUS_API_KEY")
SESSION = {}


def profile(old=False):
    if os.name == "nt":
        return Path(os.getenv("LOCALAPPDATA", Path.home())) / (
            "LedgerScope" if old else "ArgonTrace"
        )
    return Path(os.getenv("XDG_STATE_HOME", Path.home() / ".local/state")) / (
        "ledgerscope" if old else "argontrace"
    )


def root():
    target = os.getenv("ARGONTRACE_HOME") or os.getenv("LEDGERSCOPE_HOME")
    return Path(target).expanduser() if target else profile()


def previous(home, explicit):
    if explicit:
        return home
    if os.getenv("LEDGERSCOPE_HOME"):
        return Path(os.environ["LEDGERSCOPE_HOME"]).expanduser()
    if os.getenv("ARGONTRACE_HOME"):
        return home
    return profile(True)


def base():
    target = os.getenv("ARGONTRACE_BIN_DIR") or os.getenv("LEDGERSCOPE_BIN_DIR")
    return Path(target) if target else Path(__file__).resolve().parents[1]


def config():
    file = base() / ".env"
    if file.exists():
        for ln in file.read_text(encoding="utf-8-sig").splitlines():
            k, sep, v = ln.partition("=")
            k = k.strip()
            if sep and k and not k.startswith("#") and v.strip():
                if (
                    k in KEYS
                    or k.endswith(("_URL", "_FALLBACKS"))
                    or k in DEFAULTS
                    or k in ("GITHUB_REPOSITORY", "LEDGERSCOPE_HOME", "ARGONTRACE_HOME")
                ):
                    os.environ.setdefault(k, v.strip().strip('"').strip("'"))


DEFAULTS = dict(
    REQUEST_TIMEOUT=15.0,
    RETRY_ATTEMPTS=3,
    REQUEST_INTERVAL=0.15,
    MAX_REQUESTS=600,
    MAX_WORKERS=4,
    PAGE_LIMIT=200,
    MAX_PAGES=200,
    PAGE_DELAY=0.15,
    CACHE_TTL=300,
    HISTORY_PAGES=5,
    TRACE_EVENTS=2000,
    WALLET_LOG_BLOCKS=1000,
    WALLET_NATIVE_BLOCKS=120,
    EVM_MAX_NATIVE_BLOCKS=2000,
    SOL_MAX_BLOCKS=24,
    UTXO_MAX_BLOCKS=1000,
    UTXO_LOOKBACK_SECONDS=7200,
    MAX_LEDGERS=1000,
)


def setting(name):
    v = DEFAULTS[name]
    try:
        n = type(v)(os.getenv(name) or v)
        if (
            n < 0
            or n > 100000000
            or n != n
            or n == 0
            and name
            not in (
                "PAGE_DELAY",
                "REQUEST_INTERVAL",
                "CACHE_TTL",
                "UTXO_LOOKBACK_SECONDS",
            )
        ):
            raise ValueError
        return n
    except ValueError:
        raise Invalid("Bad setting " + name)


def protect(data, encrypt):
    if os.name != "nt":
        raise Invalid("Use session or environment keys on this system")

    class Blob(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]

    mem = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.addressof(mem))
    dest = Blob()
    api = ctypes.windll.crypt32
    fn = api.CryptProtectData if encrypt else api.CryptUnprotectData
    if not fn(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(dest)):
        raise Invalid("Windows DPAPI failed")
    try:
        return ctypes.string_at(dest.data, dest.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(dest.data))


class Store:
    def __init__(self, path=None):
        self.home = Path(path or root())
        self.home.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.file = self.home / "argontrace.sqlite3"
        with self.db() as db:
            # Parallel first starts can race while SQLite switches journal modes.
            for attempt in range(12):
                try:
                    db.execute("PRAGMA journal_mode=WAL").fetchone()
                    break
                except sqlite3.OperationalError as exc:
                    if "locked" not in str(exc) or attempt == 11:
                        raise
                    time.sleep(0.02 * (attempt + 1))
            db.executescript("""
            CREATE TABLE IF NOT EXISTS upgrades(source TEXT PRIMARY KEY,stats TEXT);
            CREATE TABLE IF NOT EXISTS old_claims(net TEXT,txid TEXT,invoice TEXT, PRIMARY KEY(net,txid,invoice));
            CREATE TABLE IF NOT EXISTS prefs(k TEXT PRIMARY KEY,v TEXT);
            CREATE TABLE IF NOT EXISTS vault(k TEXT PRIMARY KEY,v BLOB);
            CREATE TABLE IF NOT EXISTS memo(k TEXT PRIMARY KEY,expires REAL,v BLOB);
            CREATE TABLE IF NOT EXISTS searches(id INTEGER PRIMARY KEY AUTOINCREMENT, at INTEGER, args TEXT);
            CREATE TABLE IF NOT EXISTS records(net TEXT,kind TEXT,ident TEXT,name TEXT,note TEXT,exchange INTEGER,PRIMARY KEY(net,kind,ident));
            CREATE TABLE IF NOT EXISTS claimed(net TEXT, operation TEXT, PRIMARY KEY(net,operation));
            CREATE TABLE IF NOT EXISTS paid(net TEXT,txid TEXT,invoice TEXT UNIQUE,at INTEGER,details TEXT,PRIMARY KEY(net,txid));
            """)
            db.execute("DELETE FROM memo WHERE expires<?", (time.time(),))
        from .upgrade import migrate, import_scope

        source = previous(self.home, path is not None)
        import_scope(self, source)
        migrate(self, KEYS, source)
        self.log = logging.getLogger("argon." + str(self.home))
        if not self.log.handlers:
            handler = RotatingFileHandler(
                self.home / "runs.log",
                maxBytes=512000,
                backupCount=2,
                encoding="utf-8",
                delay=True,
            )
            handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
            self.log.addHandler(handler)
            self.log.setLevel(logging.INFO)
            self.log.propagate = False

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.file, timeout=10)) as db:
            db.row_factory = sqlite3.Row
            with db:
                yield db

    def rows(self, stmt, args=()):
        with self.db() as db:
            return [dict(r) for r in db.execute(stmt, args)]

    def cache_get(self, k):
        r = self.rows("SELECT v FROM memo WHERE k=? AND expires>?", (k, time.time()))
        if r:
            try:
                return zlib.decompress(r[0]["v"])
            except zlib.error:
                pass

    def cache_set(self, k, data):
        if len(data) < 4_000_000:
            with self.db() as db:
                db.execute(
                    "REPLACE INTO memo VALUES(?,?,?)",
                    (k, time.time() + setting("CACHE_TTL"), zlib.compress(data, 2)),
                )

    def pref(self, k, default=None):
        r = self.rows("SELECT v FROM prefs WHERE k=?", (k,))
        return json.loads(r[0]["v"]) if r else default

    def put(self, k, v):
        with self.db() as db:
            db.execute("REPLACE INTO prefs VALUES(?,?)", (k, json.dumps(v)))
            if k == "history" and not v:
                db.execute("DELETE FROM searches")

    def key(self, k):
        if os.getenv(k) or SESSION.get(k):
            return os.getenv(k) or SESSION[k]
        v = self.rows("SELECT v FROM vault WHERE k=?", (k,))
        return protect(v[0]["v"], False).decode() if v else ""

    def save_key(self, k, value, persist):
        if k not in KEYS:
            raise Invalid("Unknown provider")
        if not value:
            SESSION.pop(k, None)
            with self.db() as db:
                db.execute("DELETE FROM vault WHERE k=?", (k,))
        elif persist:
            with self.db() as db:
                db.execute(
                    "REPLACE INTO vault VALUES(?,?)", (k, protect(value.encode(), True))
                )
            SESSION.pop(k, None)
        else:
            SESSION[k] = value

    def record(self, args):
        with self.db() as db:
            db.execute(
                "INSERT INTO searches(id,at,args) VALUES((SELECT MAX(0,coalesce(MAX(id),0))+1 FROM searches),?,?)",
                (int(time.time()), json.dumps(args)),
            )
            db.execute(
                "DELETE FROM searches WHERE id NOT IN(SELECT id FROM searches ORDER BY at DESC,id DESC LIMIT 50)"
            )

    def history(self):
        return [
            {**r, "args": json.loads(r["args"])}
            for r in self.rows("SELECT * FROM searches ORDER BY at DESC,id DESC")
        ]

    def clear(self):
        with self.db() as db:
            db.execute("DELETE FROM memo")
            db.execute("DELETE FROM searches")

    def bookmark(self, net, kind, ident, name, note="", exchange=False, delete=False):
        with self.db() as db:
            if delete:
                db.execute(
                    "DELETE FROM records WHERE net=? AND kind=? AND ident=?",
                    (net, kind, ident),
                )
            else:
                db.execute(
                    "REPLACE INTO records VALUES (?,?,?,?,?,?)",
                    (net, kind, ident, name, note, int(exchange)),
                )

    def reserve(self, net, txid, invoice, details):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute(
                "SELECT 1 FROM (SELECT net,txid FROM paid UNION ALL SELECT net,txid FROM old_claims) WHERE net=? AND txid=?",
                (net, txid),
            ).fetchone():
                return "TXID already recorded"
            ids = details.get("identities", [])
            if any(
                db.execute(
                    "SELECT 1 FROM claimed WHERE net=? AND operation=?", (net, item)
                ).fetchone()
                for item in ids
            ):
                return "Transfer already recorded"
            if invoice is not None:
                if not invoice.strip():
                    raise Invalid("Empty order")
                if db.execute(
                    "SELECT 1 FROM (SELECT invoice FROM paid UNION ALL SELECT invoice FROM old_claims) WHERE invoice=?",
                    (invoice.strip(),),
                ).fetchone():
                    return "Order already recorded"
                db.executemany(
                    "INSERT INTO claimed VALUES (?,?)", [(net, item) for item in ids]
                )
                db.execute(
                    "INSERT INTO paid VALUES(?,?,?,?,?)",
                    (net, txid, invoice.strip(), int(time.time()), json.dumps(details)),
                )
        return ""
