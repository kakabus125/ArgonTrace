# SPDX-FileCopyrightText: 2026 kakabus125
# SPDX-License-Identifier: AGPL-3.0-only
# See NOTICE in the project root for additional terms under AGPLv3 section 7.

"""Recognize public identifiers locally. A pasted URL is data, never a request target."""

import re
from urllib.parse import urlsplit, unquote

from .model import EXPL, EVM, FULL, Invalid, account, transaction, network

HOSTS = {url.split("/")[0]: net for net, url in EXPL.items() if net in FULL}
HOSTS.update(
    {
        "blockstream.info": "btc",
        "explorer.solana.com": "sol",
        "solana.fm": "sol",
        "tonscan.org": "ton",
        "tronscan.io": "tron",
        "www.blockchain.com": "btc",
    }
)


def detect(value, only="auto"):
    text = value.strip()
    if not text or len(text) > 1500 or re.search(r"[\x00-\x20\\]", text):
        raise Invalid("Paste a single public address, TXID or explorer link")
    hint = None if only in ("auto", "all") else network(only)
    kind = None
    if text.startswith(("https://", "http://")) or text.split("/")[0].lower() in HOSTS:
        url = urlsplit(text if "://" in text else "https://" + text)
        host = url.hostname or ""
        net = HOSTS.get(host)
        if (
            not net
            or url.username is not None
            or url.port is not None
            or hint
            and hint != net
        ):
            raise Invalid("Unsupported explorer or wrong network")
        if re.search(r"(?:testnet|devnet|cluster=(?!mainnet))", text, re.I):
            raise Invalid("Only mainnet is supported")
        hint = net
        path = url.fragment if net == "tron" and url.fragment else url.path
        parts = path.split("?")[0].strip("/").split("/")
        if net == "ton" and len(parts) == 1:
            kind = "wallet"
        elif len(parts) >= 2 and parts[-2] in (
            "tx",
            "transaction",
            "address",
            "account",
            "token",
            "blockchain",
        ):
            kind = "tx" if parts[-2] in ("tx", "transaction") else "wallet"
        else:
            raise Invalid("Unrecognized explorer path")
        text = unquote(parts[-1])
    if len(text) > 100 or not text:
        raise Invalid("Invalid public identifier")
    found = []
    for n in FULL:
        if hint and hint != n:
            continue
        if not hint and text.startswith("0x") and n not in EVM:
            continue
        for key, parse in [("wallet", account), ("tx", transaction)]:
            if kind and key != kind:
                continue
            try:
                ident = parse(n, text)
            except ValueError:
                continue
            actions = (
                ["txid", "trace", "verify"]
                if key == "tx"
                else ["wallet", "trace"]
            )
            found.append(dict(network=n, kind=key, ident=ident, actions=actions))
    if not found:
        raise Invalid("Unknown address or TXID for the supported mainnets")
    return dict(mode="paste", results=found, ambiguous=len(found) > 1)
