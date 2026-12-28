# SPDX-FileCopyrightText: 2026 kakabus125
# SPDX-License-Identifier: AGPL-3.0-only
# See NOTICE in the project root for additional terms under AGPLv3 section 7.

"""Network registry, address identities and exact on-chain events."""

import base64
import binascii
import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal as D
from decimal import DefaultContext, getcontext
from urllib.parse import quote

DefaultContext.prec = getcontext().prec = 100


class Invalid(ValueError):
    pass


class Gap(Exception):
    pass


class Budget(Gap):
    pass


def decimal(v):
    s = str(v).strip().replace(",", ".")
    if not re.fullmatch(r"(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)", s) or len(s) > 90:
        raise Invalid("Invalid unsigned decimal")
    return D(s)


def fmt(n):
    v = format(n, "f")
    return (v.rstrip("0").rstrip(".") if "." in v else v) or "0"


def units(n, places):
    return D(int(n)).scaleb(-places)


def iso(ms):
    return (
        datetime.fromtimestamp(ms / 1000, timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def integer(x):
    return int(x, 16) if isinstance(x, str) and x.startswith("0x") else int(x)


ALPH = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def b58(data):
    number = int.from_bytes(data, "big")
    text = ""
    while number:
        number, digit = divmod(number, 58)
        text = ALPH[digit] + text
    return "1" * (len(data) - len(data.lstrip(b"\0"))) + text


def un58(s):
    num = 0
    if len(s) > 96:
        raise Invalid("Bad Base58 length")
    for ch in s:
        if ch not in ALPH:
            raise Invalid("Invalid Base58")
        num = num * 58 + ALPH.index(ch)
    return bytes(len(s) - len(s.lstrip("1"))) + num.to_bytes((num.bit_length() + 7) // 8, "big")


def checksum(v):
    return hashlib.sha256(hashlib.sha256(v).digest()).digest()[:4]


def tronaddr(s):
    if s.startswith("T"):
        raw = un58(s)
        if len(raw) != 25 or raw[0] != 65 or checksum(raw[:-4]) != raw[-4:]:
            raise Invalid("Invalid TRON address")
        return s
    if not re.fullmatch("(?:0x|41)?[0-9a-fA-F]{40}", s):
        raise Invalid("Invalid TRON address")
    raw = bytes.fromhex("41" + s[-40:])
    return b58(raw + checksum(raw))


def tonaddr(s):
    if re.fullmatch(r"(0|-1):[A-Fa-f0-9]{64}", s):
        return s.upper()
    if not re.fullmatch(r"[A-Za-z0-9_+/\-]{48}", s):
        raise Invalid("Invalid TON address")
    raw = base64.urlsafe_b64decode(s)
    if (
        raw[0] not in (0x11, 0x51)
        or raw[1] not in (0, 255)
        or binascii.crc_hqx(raw[:-2], 0) != int.from_bytes(raw[-2:], "big")
    ):
        raise Invalid("Invalid TON mainnet address or checksum")
    return ("-1:" if raw[1] else "0:") + raw[2:-2].hex().upper()


def friendly(s, tag=17):
    chain, body = tonaddr(s).split(":")
    raw = bytes([tag, int(chain) & 255]) + bytes.fromhex(body)
    return base64.urlsafe_b64encode(raw + binascii.crc_hqx(raw, 0).to_bytes(2, "big")).decode()


def tonhash(t):
    if re.fullmatch("[a-fA-F0-9]{64}", t.removeprefix("0x")):
        return t.removeprefix("0x").lower()
    if not re.fullmatch(r"[A-Za-z0-9_+/\-]{43}=?", t):
        raise Invalid("TON hash must be hex or base64")
    return base64.urlsafe_b64decode(t.rstrip("=") + "=").hex()


# Native asset, EIP-155 chain id, public endpoint, backup, explorer, registered tokens.
EVM = {
    "eth": (
        "ETH",
        1,
        "ethereum-rpc.publicnode.com",
        "eth.drpc.org",
        "etherscan.io",
        {
            "USDC": "a0b86991c6218b36c1d19d4a2e9eb0ce3606eb48",
            "USDT": "dac17f958d2ee523a2206206994597c13d831ec7",
        },
    ),
    "bsc": (
        "BNB",
        56,
        "bsc-rpc.publicnode.com",
        "bsc-dataseed.binance.org",
        "bscscan.com",
        {
            "USDT": "55d398326f99059ff775485246999027b3197955",
            "USDC": "8ac76a51cc950d9822d68b83fe1ad97b32cd580d",
        },
    ),
    "base": (
        "ETH",
        8453,
        "mainnet.base.org",
        "base-rpc.publicnode.com",
        "basescan.org",
        {"USDC": "833589fcd6edb6e08f4c7c32d4f71b54bda02913"},
    ),
    "arbitrum": (
        "ETH",
        42161,
        "arb1.arbitrum.io/rpc",
        "arbitrum-one-rpc.publicnode.com",
        "arbiscan.io",
        {
            "USDT0": "fd086bc7cd5c481dcc9c85ebe478a1c0b69fcbb9",
            "USDC": "af88d065e77c8cc2239327c5edb3a432268e5831",
        },
    ),
    "polygon": (
        "POL",
        137,
        "polygon-bor-rpc.publicnode.com",
        "polygon.drpc.org",
        "polygonscan.com",
        {
            "USDC": "3c499c542cef5e3811e1192ce70d8cc03d5c3359",
            "USDT0": "c2132d05d31c914a87c6611c10748aeb04b58e8f",
        },
    ),
    "avalanche": (
        "AVAX",
        43114,
        "api.avax.network/ext/bc/C/rpc",
        "avalanche-c-chain-rpc.publicnode.com",
        "snowtrace.io",
        {
            "USDT": "9702230a8ea53601f5cd2dc00fdbc13d4df4a8c7",
            "USDC": "b97ef9ef8734c71904d8002f8b6bc66dd9c48a6e",
        },
    ),
    "optimism": (
        "ETH",
        10,
        "mainnet.optimism.io",
        "optimism-rpc.publicnode.com",
        "optimistic.etherscan.io",
        {"USDC": "0b2c639c533813f4aa9d7837caf62653d097ff85"},
    ),
}
ASSETS = {
    "ton": {
        "TON": (None, 9),
        "USDT": ("0:B113A994B5024A16719F69139328EB759596C38A25F59028B146FECDC3621DFE", 6),
        "NOT": (tonaddr("EQAvlWFDxGF2lXm67y4yzC17wYKD9A0guwPkMs1gOsM__NOT"), 9),
    },
    "btc": {"BTC": (None, 8)},
    "sol": {
        "SOL": (None, 9),
        "USDT": ("Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB", 6),
        "USDC": ("EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v", 6),
        "RAY": ("4k3Dyjzvzp8eMZWUXbBCjEvwSkkk59S5iCNLY3QrkX6R", 6),
        "JUP": ("JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN", 6),
    },
    "tron": {
        "TRX": (None, 6),
        "USDT": ("TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t", 6),
        "USDC": ("TEkxiTehnzSmSe2XqrBj4w32RUN966rdz8", 6),
    },
}
EXPL = {
    "btc": "mempool.space/tx/",
    "ton": "tonviewer.com/transaction/",
    "sol": "solscan.io/tx/",
    "tron": "tronscan.org/#/transaction/",
    "ltc": "litecoinspace.org/tx/",
    "bch": "blockchair.com/bitcoin-cash/transaction/",
    "doge": "blockchair.com/dogecoin/transaction/",
    "xrp": "xrpscan.com/tx/",
    "xlm": "stellar.expert/explorer/public/tx/",
}
for k, (native, _, _, _, expl, toks) in EVM.items():
    ASSETS[k] = {
        native: (None, 18),
        **{c: ("0x" + addr, 18 if k == "bsc" else 6) for c, addr in toks.items()},
    }
    EXPL[k] = expl + "/tx/"
FULL = tuple(ASSETS)
for k, f in [("ltc", 8), ("doge", 8), ("bch", 8), ("xrp", 6), ("xlm", 7)]:
    ASSETS[k] = {k.upper(): (None, f)}
ALIASES = dict(
    bitcoin="btc",
    solana="sol",
    ethereum="eth",
    trx="tron",
    toncoin="ton",
    arb="arbitrum",
    avax="avalanche",
    op="optimism",
    matic="polygon",
    bnb="bsc",
    litecoin="ltc",
    dogecoin="doge",
    stellar="xlm",
    ripple="xrp",
)


def network(s):
    n = s.strip().lower()
    n = ALIASES.get(n, n)
    if n not in ASSETS:
        raise Invalid("Unknown network: " + s)
    return n


def asset(n, c, explicit=True):
    c = (c or "").upper()
    if c in ("GRAM", "TONCOIN"):
        return "TON"
    return "USDT0" if explicit and n == "polygon" and c == "USDT" else c


def select(ns, c, full=False, require_memo=False):
    auto = ns.lower() in ("all", "auto")
    pool = list(ASSETS) if auto else list(dict.fromkeys(network(n) for n in ns.split(",")))
    if full and not c and len(pool) == 1:
        c = next(iter(ASSETS[pool[0]]))
    picked = {
        n: asset(n, c, not auto)
        for n in pool
        if (not full or n in FULL)
        and asset(n, c, not auto) in ASSETS[n]
        and (not require_memo or n in ("ton", "xrp", "xlm", "sol", "tron"))
    }
    if not picked or (full and len(picked) != 1):
        raise Invalid("Specify a compatible network and asset. See --list-networks")
    return picked


def identify(n, contract):
    return next(((c, d) for c, (a, d) in ASSETS[n].items() if a == contract), ("UNKNOWN", 0))


def transaction(n, t):
    t = t.strip()
    if n == "ton":
        return tonhash(t)
    if n == "sol":
        if len(un58(t)) != 64:
            raise Invalid("Invalid Solana signature")
        return t
    if not re.fullmatch("(?:0x)?[0-9a-fA-F]{64}", t):
        raise Invalid("Expected 32-byte TXID")
    return ("0x" if n in EVM else "") + t[-64:].lower()


def segwit_address(s):
    if s not in (s.lower(), s.upper()) or not 14 <= len(s) <= 90:
        raise Invalid("Mixed-case or invalid BTC address")
    s = s.lower()
    alphabet = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"
    try:
        values = [alphabet.index(ch) for ch in s[3:]]
    except ValueError:
        raise Invalid("Bad Bech32 alphabet")
    check = 1
    for v in [3, 3, 0, 2, 3] + values:
        carry = check >> 25
        check = ((check & 0x1FFFFFF) << 5) ^ v
        for bit, generator in enumerate(
            (0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3)
        ):
            if (carry >> bit) & 1:
                check ^= generator
    version = values[0]
    size, pad = divmod((len(values) - 7) * 5, 8)
    if (
        version > 16
        or not 2 <= size <= 40
        or pad > 4
        or values[-7] & ((1 << pad) - 1)
        or (version == 0 and size not in (20, 32))
        or check != (1 if version == 0 else 0x2BC830A3)
    ):
        raise Invalid("Invalid BTC witness program or checksum")
    return s


def account(n, s):
    s = s.strip()
    if n == "ton":
        return tonaddr(s)
    if n == "tron":
        return tronaddr(s)
    if n == "sol" and len(un58(s)) != 32:
        raise Invalid("Invalid Solana public key")
    if n in EVM:
        if not re.fullmatch("0[xX][a-fA-F0-9]{40}", s):
            raise Invalid("Expected 0x address")
        return s.lower()
    if n == "btc":
        if s.lower().startswith("bc1"):
            return segwit_address(s)
        raw = un58(s)
        if len(raw) != 25 or raw[0] not in (0, 5) or raw[-4:] != checksum(raw[:-4]):
            raise Invalid("Invalid Bitcoin address")
    if not s:
        raise Invalid("Missing address")
    return s


def link(n, t):
    return "https://" + EXPL[n] + quote(t, safe="")


@dataclass(frozen=True)
class Move:
    network: str
    txid: str
    event: str
    sender: str
    recipient: str
    coin: str
    value: D
    ms: int
    height: int = 0
    position: int = -1
    memo: str = ""
    contract: str | None = None
    extra: dict = field(default_factory=dict)

    @property
    def key(self):
        return self.txid, self.event

    @property
    def order(self):
        return self.ms, self.height, self.position

    def export(self):
        return {
            **vars(self),
            "value": fmt(self.value),
            "time": iso(self.ms),
            "explorer": link(self.network, self.txid),
        }


@dataclass
class Receipt:
    network: str
    txid: str
    success: bool
    ms: int
    height: int
    confirmations: int
    fee: D | None
    moves: list
    final: bool = True
    extra: dict = field(default_factory=dict)

    def export(self):
        return {
            **vars(self),
            "time": iso(self.ms) if self.ms else None,
            "fee": fmt(self.fee) if self.fee is not None else None,
            "fee_coin": next(iter(ASSETS[self.network])),
            "explorer": link(self.network, self.txid),
            "moves": [m.export() for m in self.moves],
        }
