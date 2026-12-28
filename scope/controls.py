# SPDX-FileCopyrightText: 2026 kakabus125
# SPDX-License-Identifier: AGPL-3.0-only
# See NOTICE in the project root for additional terms under AGPLv3 section 7.

"""Line prompts, single-choice controls and read-only status views."""

import os
import re
from contextlib import contextmanager
from prompt_toolkit import Application, prompt
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import Layout, Window
from prompt_toolkit.layout.controls import FormattedTextControl
from prompt_toolkit.output import ColorDepth
from rich.console import Console
from rich.text import Text
from rich.live import Live
from rich.panel import Panel
from rich.table import Table

from . import VERSION
from .edition import EDITION
from .model import ASSETS, FULL
from .wire import STOP

CHAINS = dict(
    tron="TRON · TRC-20",
    ton="TON · Jetton",
    eth="Ethereum mainnet",
    bsc="BNB Smart Chain",
    base="Base (Coinbase L2)",
    arbitrum="Arbitrum One",
    polygon="Polygon PoS",
    avalanche="Avalanche C-Chain",
    optimism="OP Mainnet",
    sol="Solana · SPL",
    xrp="XRP Ledger",
    xlm="Stellar",
    btc="Bitcoin",
    ltc="Litecoin",
    doge="Dogecoin",
    bch="Bitcoin Cash",
)
ADVANCED = [n for n in CHAINS if n in FULL and n not in ("ton", "btc", "sol")] + [
    "btc",
    "ton",
    "sol",
]
PALETTES = dict(
    lagoon=("#51e1be", "#85bafa", "#90a5ba"),
    violet=("#d7a2ff", "#96d3ff", "#a997c6"),
    amber=("#ffd272", "#ffab83", "#b9aa96"),
    light=("#006351", "#18518b", "#526576"),
)
PALETTES.update(
    ocean=PALETTES["lagoon"],
    forest=("#57e596", "#a5db88", "#9eacab"),
    mono=("#bbbbbb", "#ffffff", "#aaaaaa"),
)


def clean(v):
    return re.sub(r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]", " ", str(v))


def short(v, limit):
    v = clean(v)
    return v if len(v) <= limit else v[: limit - 6] + "…" + v[-5:]


def coins(net, full=False):
    if net in ("auto", "all") or "," in net:
        return list(dict.fromkeys(x for n in CHAINS for x in coins(n)))
    if net == "eth":
        return ["ETH", "USDT", "USDC"]
    if net == "avalanche":
        return ["AVAX", "USDC", "USDT"]
    if net == "arbitrum":
        return ["ETH", "USDC", "USDT0"]
    if net == "sol":
        return ["SOL", "USDC", "USDT", "RAY", "JUP"]
    if net == "tron":
        return ["USDT", "USDC"] + (["TRX"] if full else [])
    if net == "ton" and not full:
        return ["GRAM", "USDT", "NOT"]
    return list(ASSETS[net])


class Back(Exception):
    pass


class Controls:
    def __init__(self, lang, store):
        self.lang = lang
        self.db = store
        self.out = Console(highlight=False, markup=False)
        self.palette()

    def palette(self):
        self.accent, self.blue, self.dim = PALETTES.get(
            self.db.pref("theme", "lagoon"), PALETTES["lagoon"]
        )
        self.warn = "#f6c575"
        self.danger = "#ff8f86"

    def t(self, ru, en):
        return ru if self.lang == "ru" else en

    def line(self, v="", color="", bold=False):
        self.out.print(Text(clean(v), style=("bold " if bold else "") + color))

    def header(self):
        self.out.clear()
        text = Text()
        for mark, extra, language in [
            ("    ▲   ━┳━ ", "", ""),
            (
                "   ╱ ╲   ┃     ArgonTrace",
                "   /   " + EDITION.upper() + "   " + VERSION,
                "   " + self.lang.upper(),
            ),
            (
                "  ╱━━━╲  ┃  ",
                self.t(
                    "   Поиск переводов   /   Кошельки   /   Trace Funds",
                    "   Transfer search   /   Wallets   /   Trace Funds",
                ),
                "",
            ),
            (" ╱     ╲ ╹  ", "", ""),
        ]:
            text.append(mark, "bold " + self.accent)
            text.append(extra, "bold " + self.dim)
            text.append(language, "bold " + self.blue)
            text.append("\n")
        self.out.print(text)

    def ask(self, label, default="", *, secret=False):
        hint = (
            f" [{clean(default)}]" if default is not None and str(default) != "" else ""
        )
        val = prompt(
            [("", "  " + label + hint + " "), ("fg:" + self.accent, "› ")],
            is_password=secret,
            color_depth=self.depth(),
        ).strip()
        if val == "/q":
            raise Back()
        return val or str(default if default is not None else "")

    def depth(self):
        return ColorDepth.DEPTH_1_BIT if "NO_COLOR" in os.environ else None

    def pause(self):
        self.ask(self.t("Enter для возврата", "Enter to return"))

    def choose(self, title, options, pos=0, shortcuts=None):
        self.line("  " + title, self.blue, True)
        labels = list(map(clean, options))
        total = len(labels)
        if not total:
            raise Back()
        width = min(total, 9)
        pos %= total
        hint = "  ↑ ↓  " + self.t(
            "выбор   Enter  открыть   Esc  назад", "select   Enter  open   Esc  back"
        )
        keys = KeyBindings()

        def render():
            start = max(0, min(pos - width // 2, total - width))
            pieces = []
            for j in range(start, start + width):
                pieces.append(
                    (
                        ("bold fg:" + self.accent if j == pos else ""),
                        ("  ▸ " if j == pos else "    ") + labels[j],
                    )
                )
                pieces.append(("", "\n"))
            prefix = f"  {pos + 1}/{total} · " if total > width else ""
            pieces.append(("fg:" + self.dim, prefix + hint))
            return pieces

        def move(step, absolute=False):
            def navigate(e):
                nonlocal pos
                pos = (step if absolute else pos + step) % total
                e.app.invalidate()

            return navigate

        for key, d in (
            ("up", -1),
            ("down", 1),
            ("k", -1),
            ("j", 1),
            ("pageup", -width),
            ("pagedown", width),
        ):
            keys.add(key)(move(d))
        keys.add("home")(move(0, True))
        keys.add("end")(move(-1, True))

        for char, choice in (shortcuts or {}).items():

            def use(e, index=choice):
                e.app.exit(result=index)

            keys.add(char)(use)
            keys.add(char.upper())(use)

        @keys.add("enter")
        def accept(e):
            e.app.exit(result=pos)

        @keys.add("escape")
        @keys.add("q")
        @keys.add("backspace")
        def cancel(e):
            e.app.exit(exception=Back())

        @keys.add("c-c")
        def interrupt(e):
            e.app.exit(exception=KeyboardInterrupt())

        @keys.add("c-d")
        def finish(e):
            e.app.exit(exception=EOFError())

        window = Window(
            FormattedTextControl(render), height=width + 1, wrap_lines=False
        )
        return Application(
            layout=Layout(window),
            key_bindings=keys,
            erase_when_done=True,
            full_screen=False,
            color_depth=self.depth(),
        ).run()

    def pick(self, title, actions):
        labels = list(actions)
        keys = {
            "sort": "s",
            "graph": "h",
            "retry": "r",
            "export": "e",
            "save": "b",
            "bookmark": "b",
            "copy": "c",
            "open": "o",
        }
        shortcuts = {keys[v]: i for i, v in enumerate(actions.values()) if v in keys}
        return actions[labels[self.choose(title, labels, shortcuts=shortcuts)]]

    def chain(self):
        return ADVANCED[
            self.choose(
                self.t("Сеть", "Chain"),
                [f"{n.upper():12}{CHAINS[n]}" for n in ADVANCED],
            )
        ]

    def asset(self, net):
        values = coins(net, True)
        return (
            values[0]
            if len(values) == 1
            else values[self.choose(self.t("Актив", "Asset"), values)]
        )

    def error(self, e):
        self.line(self.t("  Ошибка · ", "  Error · ") + str(e), self.danger)
        self.pause()

    @contextmanager
    def progress(self, selected):
        states = {k: ("", 0) for k in selected}
        stages = {
            "tron": ("Страницы TRON", "TRON pages"),
            "ton": ("Страницы TON", "TON pages"),
            "sol": ("Блоки Solana", "Solana blocks"),
            "xlm": ("Реестры Stellar", "Stellar ledgers"),
            "xrp": ("Реестры XRP", "XRP ledgers"),
        }

        def update(n, status, num):
            states[n] = (status, num)

        def panel():
            table = Table.grid(padding=(0, 1))
            for n in selected:
                status, number = states[n]
                detail = self.t("Ожидание", "Waiting")
                if status == "load":
                    detail = self.t(
                        *stages.get(n, ("Проверка блоков", "Checking blocks"))
                    )
                elif status:
                    detail = self.label(status)
                table.add_row(
                    Text(n.upper().ljust(11), style="bold"),
                    Text("·", style=self.accent),
                    Text(" " * 13 + detail),
                )
            return Panel.fit(
                table,
                title=self.t("Поиск", "Searching"),
                subtitle=self.t("Ctrl+C  отмена", "Ctrl+C  cancel"),
                border_style=self.dim,
            )

        with Live(
            console=self.out, get_renderable=panel, refresh_per_second=8, transient=True
        ):
            try:
                yield update
            finally:
                STOP.clear()

    def label(self, status):
        return self.t(
            dict(
                ok="готово", partial="неполно", error="ошибка", cancelled="отменено"
            ).get(status, status),
            {"ok": "done"}.get(status, status),
        )
