# SPDX-FileCopyrightText: 2026 kakabus125
# SPDX-License-Identifier: AGPL-3.0-only
# See NOTICE in the project root for additional terms under AGPLv3 section 7.

from .contracts import Ethereum, Tron
from .ledgers import Ledger
from .model import EVM
from .solana import Solana
from .ton import Ton
from .utxo import Core, Esplora

SOURCES = {
    **dict.fromkeys(EVM, Ethereum),
    "tron": Tron,
    "ton": Ton,
    "sol": Solana,
    "btc": Esplora,
    "ltc": Esplora,
    "doge": Core,
    "bch": Core,
    "xlm": Ledger,
    "xrp": Ledger,
}


def provider(w):
    return SOURCES[w.net](w)
