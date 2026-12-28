# SPDX-FileCopyrightText: 2026 kakabus125
# SPDX-License-Identifier: AGPL-3.0-only
# See NOTICE in the project root for additional terms under AGPLv3 section 7.

"""Wallet, receipt, payment and transfer graph workflows."""

import webbrowser
from rich.table import Table
from .controls import short, clean, Back
from .edition import MAX_TRACE_DEPTH, MAX_TRACE_WALLETS
from .entry import dispatch
from .model import D, ASSETS, EVM, Invalid, Gap, account, transaction, decimal
from .compat import utc, classic
from .criteria import moment, zone


class Inspectors:
    def fetch(self, a, events=False):
        msg = (
            self.t("Загружаю операции…", "Reading transfers…")
            if events
            else self.t(
                "Получаю данные · Ctrl+C для отмены", "Fetching data · Ctrl+C cancels"
            )
        )
        with self.out.status(msg):
            result = dispatch(a, self.db)
        if result.get("error"):
            raise Gap(result["error"])
        return result

    def period(self, a, seed=False):
        t = self.t
        self.line("  YYYY-MM-DD HH:MM:SS   ·   " + a.tz, self.blue)
        if seed:
            self.line(
                t("  Начало — момент перевода.", "  Starts at the transfer."), self.dim
            )
        else:
            length = 1440
            if a.network in EVM:
                length = 60 if ASSETS[a.network][a.coin][0] else 1
            a.since = (
                self.valid(
                    t(
                        f"От · Enter для последних {length} мин. до конца",
                        f"From · Enter for {length} min before end",
                    ),
                    "",
                    lambda v: moment(v, zone(a.tz)) if v else None,
                )
                or None
            )
        a.until = (
            self.valid(
                t(
                    "До, не включая · Enter для текущего времени",
                    "Until, exclusive · Enter for now",
                ),
                "",
                lambda v: moment(v, zone(a.tz)) if v else None,
            )
            or None
        )

    def wallet(self, n=None, c=None, addr=None):
        t = self.t
        n = n or self.chain()
        c = c or self.asset(n)
        addr = addr or self.valid(
            t("Адрес кошелька", "Wallet address"), "", lambda text: account(n, text)
        )
        a = self.args(network=n, coin=c, wallet=addr)
        self.period(a)
        a.min_amount = self.valid(t("Сумма от", "Minimum"), "0", decimal)
        a.max_amount = (
            self.valid(
                t("Сумма до · Enter без ограничения", "Maximum · Enter for no limit"),
                "",
                lambda x: decimal(x) if x else None,
            )
            or None
        )
        self.analyze(self.fetch(a))

    def receipt(self, n=None, tx=None):
        n = n or self.chain()
        tx = tx or self.valid("TXID", "", lambda text: transaction(n, text))
        self.analyze(self.fetch(self.args(network=n, txid=tx)))

    def payment(self, n=None, c=None, tx=None, source=None):
        t = self.t
        n = n or self.chain()
        c = c or self.asset(n)
        tx = tx or self.valid("TXID", "", lambda text: transaction(n, text))
        a = self.args(network=n, coin=c, verify=tx)
        if (
            source
            and source["coin"] == c
            and not source["event"].startswith(("seq:", "row:"))
        ):
            a.event = source["event"]
        a.recipient = self.valid(
            t("Ожидаемый адрес получателя", "Expected recipient"),
            "",
            lambda x: account(n, x),
        )
        a.amount = self.valid(t("Точная сумма", "Exact amount"), "", decimal)
        a.sender = (
            self.valid(
                t("Отправитель · необязательно", "Sender · optional"),
                "",
                lambda x: account(n, x) if x else None,
            )
            or None
        )
        a.confirmations = int(
            self.valid(t("Минимум подтверждений", "Required confirmations"), "1", int)
        )
        self.line(
            t(
                "  Укажи номер заказа, чтобы при успехе занять TXID в локальном реестре.",
                "  Provide an order ID to reserve the TXID locally only if it matches.",
            ),
            self.dim,
        )
        a.order = (
            self.ask(
                t(
                    "Заказ · Enter для проверки без записи",
                    "Order · Enter to check without recording",
                )
            )
            or None
        )
        self.analyze(self.fetch(a))

    def trace(self):
        t = self.t
        pos = self.choose(
            "Trace Funds",
            [
                t("От конкретного перевода по TXID", "Start from a transaction ID"),
                t("От исходящих переводов кошелька", "Start from wallet outflows"),
            ],
        )
        n = self.chain()
        if pos == 0:
            return self.trace_tx(
                n, self.valid("TXID", "", lambda text: transaction(n, text))
            )
        self.trace_wallet(
            n,
            self.asset(n),
            self.valid(
                t("Адрес кошелька", "Wallet address"), "", lambda text: account(n, text)
            ),
        )

    def trace_wallet(self, n, c, address):
        self.trace_options(self.args(network=n, coin=c, trace=address))

    def choose_move(self, r, seed=None):
        options = [
            m
            for m in r["moves"]
            if m["coin"] in ASSETS[r["network"]]
            and ASSETS[r["network"]][m["coin"]][0] == m["contract"]
            and D(m["value"]) > 0
            and not m.get("extra", {}).get("unverified")
        ]
        if not (options and r["success"] and r["final"] and r["confirmations"] > 0):
            raise Invalid(
                self.t(
                    "Нет подтверждённых переводов поддерживаемых активов.",
                    "No supported confirmed transfers.",
                )
            )
        if seed is not None:
            match = [
                m
                for m in options
                if all(
                    m[k] == seed[k] for k in ("coin", "recipient", "value", "sender")
                )
            ]
            if not match:
                raise Invalid(
                    self.t(
                        "Перевод отсутствует в квитанции",
                        "Transfer not found in receipt",
                    )
                )
            same = next((m for m in match if m["event"] == seed["event"]), None)
            if same:
                return same
            options = match
        if len(options) == 1:
            return options[0]
        labels = [
            f"{short(m['event'], 14)}   {m['value']} {m['coin']}  →  {short(m['recipient'], 27)}"
            for m in options
        ]
        return options[
            self.choose(
                self.t("Выбери исходный перевод", "Choose starting transfer"), labels
            )
        ]

    def trace_tx(self, n, tx, seed=None, receipt=None):
        receipt = receipt or self.fetch(self.args(txid=tx, network=n), True)
        selected = self.choose_move(receipt, seed)
        self.line(f"  {utc(selected['time'])}  →  {selected['recipient']}", self.accent)
        self.trace_options(
            self.args(
                network=n, coin=selected["coin"], trace_tx=tx, event=selected["event"]
            )
        )

    def trace_options(self, a):
        t = self.t

        def limit(title, maximum, default):
            def validate(value):
                try:
                    if 1 <= int(value) <= maximum:
                        return
                except ValueError:
                    pass
                raise Invalid(
                    t(
                        f"Введи целое число от 1 до {maximum}",
                        f"Enter a whole number from 1 to {maximum}",
                    )
                )

            return int(self.valid(f"{title} · 1–{maximum}", str(default), validate))

        a.depth = limit(t("Глубина", "Depth"), MAX_TRACE_DEPTH, a.depth)
        a.max_wallets = limit(
            t("Лимит кошельков, включая старт", "Wallet limit, including root"),
            MAX_TRACE_WALLETS,
            a.max_wallets,
        )
        a.min_amount = self.valid(
            t("Минимальная сумма операции", "Minimum transaction amount"), "0", decimal
        )
        a.follow_exchanges = bool(
            self.choose(
                t("Когда встретится биржа", "On reaching a tagged exchange"),
                [
                    t("Остановить только эту ветвь", "Stop this branch"),
                    t("Продолжить", "Continue"),
                ],
            )
        )
        self.period(a, bool(a.trace_tx))
        self.analyze(self.fetch(a))

    def movement_table(self, items, count, trace):
        t = self.t
        table = Table(
            "#",
            "ID",
            "UTC",
            t("Откуда", "From"),
            t("Куда", "To"),
            t("Сумма", "Value"),
            "TXID",
            box=None,
            header_style="bold cyan",
        )
        if trace:
            table.add_column(t("Модель", "Model"))
        for idx, m in enumerate(items[:count], 1):
            values = [
                str(idx),
                short(m["event"], 15),
                m["time"][11:19],
                short(m["sender"], 13),
                short(m["recipient"], 13),
                m["value"] + " " + m["coin"],
                short(m["txid"], 13),
            ]
            if trace:
                values.append(m["model"])
            table.add_row(*[clean(z) for z in values])
        self.out.print(table)

    def transfer(self, n, m):
        t = self.t
        for key in (
            "time",
            "txid",
            "event",
            "sender",
            "recipient",
            "value",
            "coin",
            "contract",
            "memo",
            "model",
            "explorer",
        ):
            if m.get(key) not in ("", None):
                self.line(
                    "  " + key + "  " + str(utc(m[key]) if key == "time" else m[key])
                )
        op = self.choose(
            t("Перевод", "Transfer"),
            [
                "TXID",
                t("Кошелёк отправителя", "Sender wallet"),
                t("Кошелёк получателя", "Recipient wallet"),
                "Trace Funds",
                t("Открыть обозреватель", "Explorer"),
                t("Назад", "Back"),
            ],
        )
        if op == 0:
            self.receipt(n, m["txid"])
        if op in (1, 2):
            addr = m["sender"] if op == 1 else m["recipient"]
            inputs = m.get("extra", {}).get("input_addresses", [])
            if op == 1 and len(inputs) > 1:
                addr = inputs[self.choose(t("Отправитель", "Sender"), inputs)]
            self.wallet(n, m["coin"], addr)
        if op == 3:
            self.trace_tx(n, m["txid"], m)
        if op == 4:
            webbrowser.open(m["explorer"])

    def describe(self, r, items, count):
        t = self.t
        n = r["network"].upper()
        mode = r["mode"]

        def row(label, val):
            self.line("  " + label + "   " + str(val))

        if mode == "wallet":
            row(n, r["address"])
            row(
                t("Баланс сейчас", "Current balance"),
                (r["balance"] or "—") + " " + r["coin"],
            )
            row(
                t("Получено / отправлено", "Received / sent"),
                f"{r['received']} / {r['sent']}",
            )
            row(
                t("Транзакции / переводы", "Transactions / transfers"),
                f"{r['transactions']} / {r['count']}",
            )
            for x in r["counterparties"][:5]:
                row(t("Контрагент", "Counterparty"), f"{x['address']} × {x['count']}")
        elif mode == "txid":
            view = classic(r)
            row(n + "  ·  " + view["status"], r["txid"])
            row("UTC", view["time"] or "—")
            row(
                t("Блок / подтверждения", "Block / confirmations"),
                f"{r['height']} / {r['confirmations']}",
            )
            row(t("Комиссия", "Fee"), (r["fee"] or "—") + " " + r["fee_coin"])
            row(t("Инициатор", "Initiator"), view["sender"])
            row(t("Вызов", "Destination"), view["destination"])
            row("URL", r["explorer"])
        elif mode == "trace":
            row("TRACE FUNDS", n + " · " + r["coin"])
            row(t("Начало", "Root"), r["root"])
            row(
                t("Кошельки / переводы / развилки", "Wallets / transfers / splits"),
                f"{len(r['nodes'])} / {len(items)} / {r['splits']}",
            )
            depth = r["options"]["depth"]
            if any(edge["depth"] == depth for edge in r["edges"]):
                self.line(
                    t(
                        f"  Достигнута выбранная глубина ({depth}). Граф доступен для экспорта.",
                        f"  Selected depth reached ({depth}). The graph is available for export.",
                    ),
                    self.dim,
                )
            self.line(
                t(
                    "  Расчётная часть зависит от модели. Происхождение средств не доказано.",
                    "  Modelled shares do not establish provenance.",
                ),
                "yellow",
            )
        else:
            self.line(
                t("  Проверка пройдена", "  Checks passed")
                if r["verified"]
                else t("  Проверка не пройдена", "  Checks failed"),
                "green" if r["verified"] else "red",
                True,
            )
            row(n, r["receipt"]["txid"])
            for k, ru in [
                ("confirmed", "Статус транзакции"),
                ("confirmations", "Число подтверждений"),
                ("contract", "Актив и контракт"),
                ("addresses", "Получатель и отправитель"),
                ("amount", "Точная сумма"),
                ("unused", "Нет повтора в локальном реестре"),
            ]:
                row("[+]" if r["checks"].get(k) else "[-]", t(ru, k))
            row(t("Сверка", "Match"), f"{r['amount']} {r['coin']} → {r['recipient']}")
            row(
                t("Реестр", "Registry"),
                classic(r)["registry"] + "  " + (r["order"] or ""),
            )
            if not r["verified"]:
                self.line("  " + r["reason"], self.warn)
        if items:
            self.movement_table(items, count, mode == "trace")
        elif mode != "verify":
            row(t("Переводы", "Transfers"), 0)
        if mode == "txid":
            for m in items[:count]:
                row(m["event"], m["sender"] + " → " + m["recipient"])
                if m.get("contract"):
                    row(t("Контракт", "Contract"), m["contract"])
        for w in r.get("warnings", []):
            if mode == "trace" and w == "Wallet limit reached":
                w = t(
                    "Достигнут лимит кошельков. Собранную часть графа можно экспортировать.",
                    "Wallet limit reached. You can export the partial graph.",
                )
            self.line("  ! " + w, self.warn)

    def analyze(self, r):
        t = self.t
        n = r["network"]
        mode = r["mode"]
        items = r.get("results") or r.get("moves") or r.get("edges") or []
        rec = r.get("receipt", r)
        count = 30
        while True:
            self.header()
            self.describe(r, items, count)
            choices = {}
            if mode == "trace":
                choices[
                    t(
                        "Открыть интерактивный граф · HTML",
                        "Open interactive graph · HTML",
                    )
                ] = "graph"
            choices[t("Экспорт", "Export")] = "export"
            if len(items) > count:
                choices[t("Ещё 30 переводов", "Show 30 more")] = "more"
            if items:
                choices[
                    t("Детали перевода по номеру", "Transfer details by number")
                ] = "item"
                choices[t("Сортировка", "Sort")] = "sort"
            if mode != "trace":
                choices[t("В избранное · заметка", "Bookmark · add note")] = "bookmark"
                choices[t("Проследить дальше · Trace Funds", "Trace Funds")] = "trace"
            if mode == "txid":
                choices[t("Проверить оплату", "Verify payment")] = "pay"
            choices[t("Назад", "Back")] = "return"
            op = self.pick(t("Действия", "Actions"), choices)
            try:
                if op == "return":
                    return
                if op == "more":
                    count += 30
                if op == "item":
                    k = int(self.ask(t("Номер", "Number"), "1"))
                    if not 1 <= k <= len(items):
                        raise Invalid(t("Неверный номер", "Invalid number"))
                    self.transfer(n, items[k - 1])
                if op == "sort":
                    j = self.choose(
                        t("Сортировка", "Sort"),
                        [
                            t("Сначала новые", "Newest"),
                            t("Сначала старые", "Oldest"),
                            t("Сначала крупные", "Largest"),
                            t("Сначала мелкие", "Smallest"),
                        ],
                    )
                    items.sort(
                        key=lambda m: m["ms"] if j < 2 else D(m["value"]),
                        reverse=j in (0, 2),
                    )
                if op in ("export", "graph"):
                    self.save(r, op == "graph")
                if op == "bookmark":
                    if mode == "wallet":
                        self.bookmark(n, "wallet", r["address"])
                    else:
                        self.bookmark(n, "tx", rec["txid"])
                if op == "trace":
                    if mode == "wallet":
                        self.trace_wallet(n, r["coin"], r["address"])
                    else:
                        self.trace_tx(n, rec["txid"], r.get("match"), rec)
                if op == "pay":
                    self.payment(n, self.asset(n), rec["txid"])
            except Back:
                pass
            except (Invalid, Gap, OSError, ValueError) as e:
                self.error(e)
