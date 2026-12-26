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
