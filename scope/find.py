# SPDX-FileCopyrightText: 2026 kakabus125
# SPDX-License-Identifier: AGPL-3.0-only
# See NOTICE in the project root for additional terms under AGPLv3 section 7.

"""Interactive transfer search. Only the review action can submit a request."""

from copy import copy
from datetime import datetime
import webbrowser
from rich.text import Text
from rich.table import Table
from rich.panel import Panel
from .controls import CHAINS, Back, coins, clean, short
from .model import D, FULL, Invalid, network, select
from .entry import dispatch
from .engine import sort_rows
from .criteria import Score, window, zone, day
from .compat import parameters, match


def moment(instant):
    return datetime.fromisoformat(instant).strftime("%d.%m.%Y %H:%M:%S")


def networks(a):
    choices = select(a.network, a.coin, require_memo=a.require_memo)
    if a.require_memo:
        choices.pop("tron", None)
    if not choices:
        raise Invalid(f"{a.coin}: incompatible network or memo. Options: ton, sol")
    return (
        [n for n in CHAINS if n in choices]
        if a.network in ("auto", "all")
        else list(choices)
    )


class Search:
    def valid(self, title, default, check):
        while True:
            x = self.ask(title, default)
            try:
                check(x)
                return x
            except (Invalid, ValueError) as e:
                self.line(str(e), self.danger)

    def form(self):
        t = self.t
        a = self.args()
        ns = ["auto", *CHAINS, "custom"]
        index = self.choose(
            t("01   Сеть", "01   Network"),
            [
                t("Определить автоматически по монете", "Auto-select by asset"),
                *[f"{n.upper():10}{v}" for n, v in CHAINS.items()],
                t("Свой список сетей", "Custom network list"),
            ],
        )
        a.network = ns[index]
        if a.network == "custom":
            raw = self.valid(
                t("Сети через запятую", "Comma-separated networks"),
                "tron,eth",
                lambda x: [network(n) for n in x.split(",")],
            )
            a.network = ",".join(dict.fromkeys(network(n) for n in raw.split(",")))
        symbols = coins(a.network)
        while True:
            a.coin = (
                symbols[0]
                if len(symbols) == 1
                else symbols[self.choose(t("02   Монета", "02   Asset"), symbols)]
            )
            try:
                networks(a)
                break
            except Invalid as e:
                self.line(e, self.danger)
        self.line("  " + a.network.upper() + "   /   " + a.coin, self.accent)
        a.tz = self.valid(t("Часовой пояс", "Time zone"), a.tz, zone)

        def dates(text):
            pair = text.split("..")
            if len(pair) > 2 or day(pair[-1]) < day(pair[0]):
                raise Invalid("Invalid date interval")

        a.date = self.valid(
            t("Дата или даты через ..", "Date or dates separated by .."),
            datetime.now(zone(a.tz)).strftime("%d.%m.%Y"),
            dates,
        )
        if ".." not in a.date:

            def times(text):
                a.time = text
                window(a)

            a.time = self.valid(
                t("Время (ЧЧ:ММ или ЧЧ:ММ:СС)", "Time (HH:MM or HH:MM:SS)"), "", times
            )
            if ".." not in a.time:
                choices = [
                    t("Введённая секунда", "Exact second"),
                    t("Вся минута", "Whole minute"),
                    "± 30 s",
                    "± 1 min",
                    "± 5 min",
                    "± 10 min",
                    "± 15 min",
                    t("Другой интервал", "Custom"),
                ]
                which = self.choose(
                    t("03   Интервал", "03   Window"),
                    choices,
                    int(a.time.count(":") == 1),
                )
                if which == 7:

                    def check(text):
                        a.range = text
                        window(a)

                    a.range = self.valid("±  (45s, 8min, 1h)", "2min", check)
                else:
                    a.range = [
                        "second",
                        "minute",
                        "30s",
                        "1min",
                        "5min",
                        "10min",
                        "15min",
                    ][which]
        while True:
            a.amount = (
                self.ask(
                    t(
                        "Сумма или диапазон, например 800-850 · Enter пропустить",
                        "Amount or range, e.g. 800-850 · Enter to skip",
                    )
                )
                or None
            )
            try:
                # A preset may rely on a memo the user has not entered yet.
                temp = copy(a)
                temp.weights = "5,4,1"
                Score(temp, window(temp))
                break
            except Invalid as e:
                self.line(e, self.danger)
        while True:
            span = window(a)
            nets = networks(a)
            self.line(
                "  "
                + ", ".join(k.upper() for k in nets)
                + "  ·  "
                + a.coin
                + "  ·  "
                + (a.amount or "—"),
                self.blue,
            )
            z = span.export()
            self.line(f"  {moment(z['start'])} → {moment(z['end'])} UTC", self.dim)
            if a.amount and "-" not in a.amount:
                self.line(
                    f"  ± {D(a.tolerance.replace(',', '.')) * 100:.2f}%   ·   "
                    + t("комиссия ", "fee ")
                    + a.fee
                )
            self.line(
                "  "
                + t("Веса", "Weights")
                + "  "
                + a.weights
                + "   ·  "
                + t("Конец интервала исключён", "End excluded"),
                self.dim,
            )
            for label, v in [
                (t("Адрес", "Address"), a.address),
                (t("Отправитель", "Sender"), a.sender),
                (t("Получатель", "Recipient"), a.recipient),
                ("Memo", a.memo),
            ]:
                if v:
                    self.line(f"  {label}  {v}")
            if span.end - span.start > 120000:
                self.line(
                    t(
                        "  Большой интервал может исчерпать лимиты API.",
                        "  A wide window may exhaust provider limits.",
                    ),
                    self.warn,
                )
            op = self.choose(
                t("04   Запуск", "04   Review"),
                [
                    t("Начать поиск", "Start search"),
                    t("Фильтры, комиссия и веса", "Filters, fee and weights"),
                    t("Отмена", "Cancel"),
                ],
            )
            if op == 2:
                return
            if op == 0:
                try:
                    Score(a, span)
                except Invalid as e:
                    self.line(e, self.danger)
                    continue
                return self.search(a)
            b = copy(a)
            try:
                self.line(
                    t(
                        "  Для полного совпадения начни адрес с =. Введи - для сброса поля.",
                        "  Prefix exact addresses with =. Enter - to clear a field.",
                    ),
                    self.dim,
                )
                for k, label in [
                    ("address", t("Любой адрес", "Either address")),
                    ("sender", t("Отправитель", "Sender")),
                    ("recipient", t("Получатель", "Recipient")),
                    ("memo", "Memo / Tag"),
                ]:
                    x = self.ask(label, getattr(b, k) or "")
                    setattr(b, k, None if x in ("", "-") else x)
                b.require_memo = bool(b.memo) and bool(
                    self.choose(
                        "Memo",
                        [
                            t("Подсказка", "Prefer matches"),
                            t("Обязательное совпадение", "Required"),
                        ],
                        int(b.require_memo),
                    )
                )
                if a.amount and "-" not in a.amount:
                    b.tolerance = self.ask(
                        t("Допуск, 0.01 = 1%", "Tolerance, 0.01 = 1%"), a.tolerance
                    )
                    b.fee = self.ask(
                        t("Возможная комиссия в монетах", "Possible fee in coins"),
                        a.fee,
                    )
                b.weights = self.ask(
                    t("Веса времени, суммы, memo", "Time, amount, memo weights"),
                    a.weights,
                )
                Score(b, span)
                networks(b)
                a = b
            except Invalid as e:
                self.line(e, self.danger)
            except Back:
                pass

    def search(self, a):
        t = self.t
        current = None
        offset = 0
        while True:
            todo = (
                [c["network"] for c in current["coverage"] if c["status"] != "ok"]
                if current
                else networks(a)
            )
            with self.progress(todo) as update:
                a.progress = update
                current = dispatch(a, self.db, current)
            data = current["results"]
            self.header()
            self.results(current, offset, 10)
            while True:
                menu = {}
                if data:
                    menu[t("Подробности по номеру", "Details by number")] = "detail"
                    if offset + 10 < len(data):
                        menu[t("Следующая страница", "Next page")] = "next"
                    if offset:
                        menu[t("Предыдущая страница", "Previous page")] = "prev"
                    menu[t("Сортировка", "Sort results")] = "sort"
                if current["partial"]:
                    menu[
                        t("Повторить только неполные сети", "Retry incomplete networks")
                    ] = "retry"
                menu[t("Экспорт всех результатов", "Export all results")] = "export"
                menu[t("Главное меню", "Main menu")] = "quit"
                action = self.pick(t("Действия", "Actions"), menu)
                try:
                    if action == "quit":
                        return
                    if action == "retry":
                        offset = 0
                        break
                    if action == "next":
                        offset += 10
                    if action == "prev":
                        offset -= 10
                    if action == "sort":
                        keys = [
                            "score",
                            "amount",
                            "smallest",
                            "newest",
                            "time",
                            "network",
                        ]
                        j = self.choose(
                            t("Сортировка", "Sort"),
                            [
                                t("Балл", "Score"),
                                t("Сумма ↓", "Amount ↓"),
                                t("Сумма ↑", "Amount ↑"),
                                t("Время ↓", "Time ↓"),
                                t("Время ↑", "Time ↑"),
                                t("Сеть", "Network"),
                            ],
                        )
                        a.sort = keys[j]
                        sort_rows(data, a.sort)
                        offset = 0
                    if action in ("sort", "prev", "next"):
                        self.page(current, offset, 10)
                    if action == "export":
                        self.save(current)
                    if action == "detail":
                        num = int(
                            self.ask(
                                t("Номер перевода", "Transfer number"), str(offset + 1)
                            )
                        )
                        if not 1 <= num <= len(data):
                            raise Invalid(t("Неверный номер", "Invalid number"))
                        try:
                            self.card(current, data[num - 1])
                        finally:
                            self.page(current, offset, 10)
                except Back:
                    pass
                except (Invalid, ValueError, OSError) as e:
                    self.error(e)

    def results(self, r, start, limit):
        t = self.t
        q = parameters(r)
        self.line(
            "  LIVE   /   "
            + q["coin"]
            + "   /   "
            + t("Найдено", "Matches")
            + "  "
            + str(r["count"]),
            self.accent,
            True,
        )
        self.line(
            "  [" + moment(q["time_from"]) + ", " + moment(q["time_to"]) + ")  UTC",
            self.dim,
        )
        for c in r["coverage"]:
            x = Text("  " + c["network"].upper().ljust(11), style="bold")
            x.append(
                self.label(c["status"]),
                style={"ok": self.accent, "error": self.danger}.get(
                    c["status"], self.warn
                ),
            )
            x.append(
                f"  ·  {c['matches']}  ·  {c['elapsed']:.1f} s  ·  {c['requests']} HTTP  ·  {c['cache_hits']} "
                + t("из кеша", "cached"),
                style=self.dim,
            )
            self.out.print(x)
            for warning in c["warnings"]:
                if warning.startswith("Network/response error (") and warning.endswith(
                    ")"
                ):
                    warning = (
                        warning[24:-1]
                        + ": check endpoint, credentials and provider availability."
                    )
                self.line("     " + warning, self.warn)
        if r["partial"]:
            self.line(
                t(
                    "  Поиск неполный. Пропущенные данные могут изменить результат.",
                    "  Incomplete search. Missing data can affect these results.",
                ),
                self.warn,
            )
        if not r["results"]:
            self.line(
                t(
                    "  В полученных данных совпадений нет.",
                    "  No matches in the retrieved data.",
                )
            )
            self.line()
            return
        self.line(
            t(
                "  Балл показывает сходство с запросом. Он не подтверждает оплату.",
                "  Similarity scores are not proof of payment.",
            ),
            self.dim,
        )
        self.line()
        self.page(r, start, limit)

    def page(self, r, start, limit):
        t = self.t
        q = parameters(r)
        table = Table(box=None, header_style="bold " + self.blue)
        for i, k in enumerate(
            [
                "#",
                t("Балл", "Score"),
                t("Сеть", "Chain"),
                t("Сумма", "Amount"),
                t("Время", "Time"),
                "TXID",
            ]
        ):
            table.add_column(
                k, justify="right" if i in (0, 3) else "left", no_wrap=True
            )
        for j, m in enumerate(r["results"][start : start + limit], start + 1):
            table.add_row(
                str(j),
                Text(f"{m['score']:.1f}", style=self.accent),
                m["network"].upper(),
                m["value"] + " " + ("GRAM" if q["coin"] == "GRAM" else m["coin"]),
                datetime.fromisoformat(m["time"]).strftime(
                    "%d.%m %H:%M:%S" if self.out.width >= 100 else "%H:%M:%S"
                ),
                short(m["txid"], 23 if self.out.width >= 100 else 14),
            )
        self.out.print(table)
        if r["count"] > limit:
            self.line(
                f"  {start + 1}–{min(start + limit, r['count'])} / {r['count']}",
                self.dim,
            )

    def explain(self, r, m):
        t = self.t
        x = match(m, parameters(r))
        d = x["score_detail"]
        text = Text()

        def pair(k, v, style=""):
            text.append(k + "  ", style=self.dim)
            text.append(clean(v) + "\n", style=style)

        pair("TXID", x["tx_id"], self.accent)
        if x["event_id"] != "":
            pair(t("Операция", "Event"), x["event_id"])
        pair(t("Время", "Time"), x["timestamp"].replace("Z", "+00:00"))
        pair(t("Сумма", "Amount"), m["value"] + " " + x["coin"])
        pair(t("Откуда", "From"), x["from_address"])
        pair(t("Куда", "To"), x["to_address"])
        if x["memo"]:
            pair("Memo", x["memo"])
        text.append("\n")
        if "seconds" in d:
            pair(t("Сдвиг времени", "Time offset"), f"{d['seconds']:+g} s")
        if "difference" in d:
            basis = (
                t("после комиссии", "net of fee")
                if d["basis"] == "net"
                else t("исходная сумма", "gross")
            )
            pair(t("Разница", "Delta"), f"{d['difference']} {x['coin']} · {basis}")
        for key, label in [
            ("time", t("Время", "Time")),
            ("amount", t("Сумма", "Amount")),
            ("memo", "Memo"),
        ]:
            if d[key] == "off":
                continue
            val = d[key]
            wt = d[key + "_weight"]
            pair(label, f"{val:.1%} × {wt:.1%} = {100 * val * wt:.2f} / 100")
        text.append(clean(x["explorer"]), style=self.blue)
        title = f"{x['network']}   /   {m['score']:.2f} " + t("из 100", "of 100")
        self.out.print(Panel(text, title=title, border_style=self.dim))

    def card(self, r, m):
        t = self.t
        n = m["network"]
        self.explain(r, m)
        while True:
            actions = {
                t("Копировать TXID", "Copy TXID"): "copy",
                t("Открыть в обозревателе", "Open explorer"): "open",
            }
            if n in FULL:
                actions.update(
                    {"Trace Funds": "trace", t("Детали TXID", "Inspect TXID"): "txid"}
                )
            actions[t("Сохранить TXID", "Bookmark TXID")] = "save"
            if n in FULL:
                actions[t("Проверить оплату", "Verify payment")] = "verify"
            actions[t("Назад", "Back")] = "back"
            op = self.pick(t("Перевод", "Transfer"), actions)
            if op == "back":
                return
            try:
                if op == "copy":
                    import pyperclip

                    try:
                        pyperclip.copy(m["txid"])
                        self.line(t("  TXID скопирован", "  Copied TXID"), self.accent)
                    except pyperclip.PyperclipException:
                        self.line(
                            t(
                                "  Буфер обмена недоступен. Скопируй TXID выше.",
                                "  No clipboard. Copy the TXID above.",
                            ),
                            self.warn,
                        )
                if op == "open":
                    webbrowser.open(m["explorer"])
                if op == "save":
                    self.bookmark(n, "tx", m["txid"])
                if op == "txid":
                    self.receipt(n, m["txid"])
                if op == "trace":
                    self.trace_tx(n, m["txid"], m)
                if op == "verify":
                    self.payment(n, m["coin"], m["txid"], m)
            except Back:
                pass
            except (Invalid, ValueError, OSError) as e:
                self.error(e)
