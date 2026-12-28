# SPDX-FileCopyrightText: 2026 kakabus125
# SPDX-License-Identifier: AGPL-3.0-only
# See NOTICE in the project root for additional terms under AGPLv3 section 7.

"""Navigation, preferences and local collections."""

from pathlib import Path
from datetime import datetime
import os, sqlite3, webbrowser
from rich.table import Table
from .controls import CHAINS, Controls, Back, short, clean
from .criteria import weights, zone
from .find import Search
from .inspectors import Inspectors
from .entry import dispatch, parser
from .paste import detect
from .files import export
from .model import Invalid, Gap, account, transaction, FULL
from .wire import STOP
from .upgrade import SEARCH_FIELDS


class Desk(Search, Inspectors, Controls):
    def smart(self):
        t = self.t
        data = self.valid(
            t("Адрес, TXID или ссылка", "Address, TXID or explorer link"), "", detect
        )
        hits = detect(data)["results"]
        idx = (
            0
            if len(hits) == 1
            else self.choose(
                t("Подходящие сети", "Possible networks"),
                [x["network"].upper() + " · " + x["kind"] for x in hits],
            )
        )
        hit = hits[idx]
        n, v = hit["network"], hit["ident"]
        if hit["kind"] == "tx":
            items = [
                ("TXID", lambda: self.receipt(n, v)),
                ("Trace Funds", lambda: self.trace_tx(n, v)),
                (
                    t("Проверить оплату", "Verify payment"),
                    lambda: self.payment(n, None, v),
                ),
            ]
        else:
            items = [
                (
                    t("Анализ кошелька", "Wallet activity"),
                    lambda: self.wallet(n, None, v),
                ),
                ("Trace Funds", lambda: self.trace_wallet(n, self.asset(n), v)),
            ]
        op = self.choose(
            n.upper() + " · " + short(v, 56), [label for label, fn in items]
        )
        items[op][1]()

    def args(self, **params):
        a = parser().parse_args([])
        a.lang = self.lang
        a.tz = self.db.pref("tz", "UTC")
        a.weights = self.db.pref("weights", "5,4,1")
        vars(a).update(params)
        return a

    def run(self):
        t = self.t
        while True:
            STOP.clear()
            self.header()
            try:
                options = [
                    t("Поиск в блокчейне", "Live search"),
                    t("Проверить TRON · реальный запрос", "Test TRON · live request"),
                    t("Trace Funds · граф переводов", "Trace Funds · flow graph"),
                    t("Анализ кошелька", "Wallet activity"),
                    t("Поиск по TXID", "Transaction ID"),
                    t("Проверка оплаты", "Verify payment"),
                    "Smart Paste [P]",
                    t("Избранное и метки бирж", "Bookmarks and exchange labels"),
                    t("История поиска", "Search history"),
                    t("Реестр платежей", "Payment register"),
                    t("Ключи и диагностика API", "API keys and diagnostics"),
                    t("Настройки / Language", "Settings / Язык"),
                    t("Выход", "Quit"),
                ]
                try:
                    j = self.choose(
                        t("Главное меню", "Main menu"), options, shortcuts={"p": 6}
                    )
                except (Back, KeyboardInterrupt):
                    return 0
                if j == 12:
                    return 0
                [
                    self.form,
                    self.check_tron,
                    self.trace,
                    self.wallet,
                    self.receipt,
                    self.payment,
                    self.smart,
                    self.bookmarks,
                    self.history,
                    self.register,
                    self.api,
                    self.settings,
                ][j]()
            except Back:
                continue
            except EOFError:
                return 0
            except KeyboardInterrupt:
                STOP.set()
                self.line(t("  Поиск отменён", "  Cancelled"), self.warn)
            except (
                Gap,
                Invalid,
                ValueError,
                OverflowError,
                OSError,
                sqlite3.Error,
                ArithmeticError,
            ) as e:
                try:
                    self.error(
                        e
                        if isinstance(e, (Invalid, Gap, ValueError))
                        else type(e).__name__
                    )
                except (Back, KeyboardInterrupt):
                    continue

    def check_tron(self):
        self.search(self.args(test_tron=True, network="tron", coin="USDT"))

    def save(self, r, open_graph=False):
        t = self.t
        search = r["mode"] == "search"
        formats = (
            ["HTML", "JSON", "GRAPHML", "CSV"]
            if r["mode"] == "trace"
            else ["JSON", "CSV", "XLSX", "HTML"]
            if search
            else ["JSON", "CSV"]
        )
        ext = (
            "html"
            if open_graph
            else formats[self.choose(t("Формат", "Format"), formats)].lower()
        )
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S" + ("" if search else "-%f"))
        path = "reports/ArgonTrace-" + stamp + "." + ext
        if not open_graph:
            path = self.ask(
                t("Путь к файлу" if search else "Имя файла", "File path"), path
            )
            if not path.lower().endswith("." + ext):
                path += "." + ext
        export(r, [path], False, self.lang)
        self.line("  " + str(Path(path).resolve()), self.accent)
        if open_graph:
            webbrowser.open(Path(path).resolve().as_uri())
        else:
            self.pause()

    def history(self):
        history = self.db.history()
        t = self.t
        if not history:
            self.line(
                t(
                    "  История пуста. Включить её можно в настройках.",
                    "  Empty. History can be enabled in settings.",
                )
            )
            return self.pause()

        def line(q):
            parts = [
                q.get("network", "auto"),
                q.get("coin", ""),
                q.get("amount") or "—",
                " ".join(
                    filter(None, [q.get("date", ""), q.get("time"), q.get("tz", "UTC")])
                ),
            ]
            return " · ".join(map(str, parts))

        i = self.choose(
            t("Повторить поиск", "Repeat search"), [line(h["args"]) for h in history]
        )
        a = self.args(
            **{k: v for k, v in history[i]["args"].items() if k in SEARCH_FIELDS}
        )
        self.search(a)

    def register(self):
        t = self.t
        rows = self.db.rows("SELECT net,txid,invoice,at FROM paid ORDER BY at DESC")
        if not rows:
            self.line(t("Пока нет записей", "No recorded payments."))
        for x in rows:
            self.line(f"  {x['net'].upper()}   {x['invoice']}   {x['txid']}")
        for x in self.db.rows("SELECT * FROM old_claims"):
            self.line(
                t("  Конфликт записей", "  Conflicting entries")
                + f"   {x['net']}   {x['invoice']}   {x['txid']}",
                self.warn,
            )
        self.pause()

    def bookmark(self, n, kind, ident):
        t = self.t
        value = (account if kind == "wallet" else transaction)(n, ident)
        prev = self.db.rows(
            "SELECT * FROM records WHERE net=? AND kind=? AND ident=?", (n, kind, value)
        )
        old = prev[0] if prev else {}
        self.line(value)
        label = self.ask(t("Название", "Name"), old.get("name", ""))
        if not label:
            raise Back()
        note = self.ask(
            t("Заметка · дефис очищает поле", "Note · dash clears the field"),
            old.get("note", ""),
        )
        exchange = False
        if kind == "wallet":
            exchange = self.choose(
                t("Тип адреса", "Address type"),
                [
                    t("Обычный адрес", "Regular address"),
                    t("Биржа · остановка Trace Funds", "Exchange · stop Trace Funds"),
                ],
                old.get("exchange", 0),
            )
        self.db.bookmark(n, kind, value, label, "" if note == "-" else note, exchange)
        self.line(t("Сохранено", "Saved"), self.accent)

    def bookmarks(self):
        t = self.t
        back = t("Назад", "Back")
        while True:
            data = self.db.rows("SELECT * FROM records ORDER BY net,name")
            options = [
                t("Добавить адрес или биржу", "Add address or exchange"),
                t("Добавить TXID", "Add TXID"),
            ]
            options += [
                f"{x['net'].upper()}   "
                + ("◆ " if x["exchange"] else "")
                + x["name"]
                + "   "
                + short(x["ident"], 17)
                for x in data
            ]
            options.append(back)
            j = self.choose(t("Избранное", "Bookmarks"), options)
            if j == len(options) - 1:
                return
            try:
                if j < 2:
                    n = self.chain()
                    self.bookmark(
                        n,
                        ["wallet", "tx"][j],
                        self.ask(t("Адрес", "Address") if j == 0 else "TXID"),
                    )
                    continue
                x = data[j - 2]
                n = x["net"]
                kind = x["kind"]
                key = x["ident"]
                self.line(key)
                self.line(x["note"])
                actions = {}
                if n in FULL:
                    actions = {t("Открыть", "Open"): "open", "Trace Funds": "trace"}
                actions.update(
                    {
                        t("Изменить", "Change"): "change",
                        t("Удалить", "Remove"): "delete",
                        back: "back",
                    }
                )
                op = self.pick(x["name"], actions)
                if op == "change":
                    self.bookmark(n, kind, key)
                elif op == "delete" and self.confirm(
                    t("Удалить запись?", "Remove bookmark?")
                ):
                    self.db.bookmark(n, kind, key, "", delete=True)
                elif op == "open":
                    if kind == "wallet":
                        self.wallet(n, None, key)
                    else:
                        self.receipt(n, key)
                elif op == "trace":
                    if kind == "wallet":
                        self.trace_wallet(n, self.asset(n), key)
                    else:
                        self.trace_tx(n, key)
            except Back:
                pass

    def confirm(self, text):
        return self.choose(text, [self.t("Нет", "No"), self.t("Да", "Yes")]) == 1

    def settings(self):
        t = self.t
        get = self.db.pref

        def yes(key, default):
            return t("вкл", "on") if get(key, default) else t("выкл", "off")

        while True:
            self.line("  " + str(self.db.home), self.dim)
            j = self.choose(
                t("Настройки", "Settings"),
                [
                    "Русский / English    " + self.lang.upper(),
                    t("Часовой пояс    ", "Time zone    ") + get("tz", "UTC"),
                    t(
                        "Веса  (время, сумма, memo)    ",
                        "Weights  (time, amount, memo)    ",
                    )
                    + get("weights", "5,4,1"),
                    t("Кеш ответов    ", "Response cache    ") + yes("cache", True),
                    t("История запросов    ", "Query history    ")
                    + yes("history", False),
                    t("Очистить кеш и историю", "Clear cache and history"),
                    t("Оформление и обновления", "Appearance and releases"),
                    t("Назад", "Back"),
                ],
            )
            try:
                if j == 0:
                    self.lang = "en" if self.lang == "ru" else "ru"
                    self.db.put("lang", self.lang)
                if j == 1:
                    self.db.put(
                        "tz",
                        self.valid(
                            "UTC / Europe/Prague / +01:00", get("tz", "UTC"), zone
                        ),
                    )
                if j == 2:
                    self.db.put(
                        "weights",
                        self.valid(
                            t("Веса", "Weights"), get("weights", "5,4,1"), weights
                        ),
                    )
                if j in (3, 4):
                    setting = "cache" if j == 3 else "history"
                    new = not get(setting, j == 3)
                    if new or self.choose(
                        t(
                            "При отключении данные удалятся",
                            "Disabling deletes saved data",
                        ),
                        [t("Отмена", "Cancel"), t("Удалить", "Delete")],
                    ):
                        self.db.put(setting, new)
                        if j == 3 and not new:
                            with self.db.db() as db:
                                db.execute("DELETE FROM memo")
                if j == 5 and self.choose(
                    t("Удалить локальные данные?", "Clear local data?"),
                    [t("Отмена", "Cancel"), t("Удалить", "Clear")],
                ):
                    self.db.clear()
                if j == 6:
                    choice = self.choose(
                        t("Оформление и обновления", "Appearance and releases"),
                        [
                            t("Цветовая тема", "Color theme"),
                            t("Проверить релизы GitHub", "Check GitHub releases"),
                            t("Назад", "Back"),
                        ],
                    )
                    if choice == 0:
                        themes = ["Lagoon", "Violet", "Amber", "Light"]
                        self.db.put(
                            "theme",
                            themes[self.choose(t("Тема", "Theme"), themes)].lower(),
                        )
                        self.palette()
                    if choice == 1:
                        repo = self.ask(
                            "GitHub · owner/repo",
                            os.getenv("GITHUB_REPOSITORY") or "kakabus125/ArgonTrace",
                        )
                        if repo:
                            data = dispatch(
                                self.args(check_update=True, repo=repo), self.db
                            )
                            self.line(
                                data["current"]
                                + " → "
                                + data["latest"]
                                + "   "
                                + data["url"]
                            )
                            self.pause()
                if j == 7:
                    return
            except Back:
                pass

    def api(self):
        t = self.t
        back = t("Назад", "Back")
        mapping = {
            "TRONGRID_API_KEY": "tron",
            "TONCENTER_API_KEY": "ton",
            "ETHERSCAN_API_KEY": "eth",
            "HELIUS_API_KEY": "sol",
        }
        while True:
            items = [t("Проверить все подключения", "Test all providers")]
            for k in mapping:
                try:
                    label = t("задан", "set") if self.db.key(k) else "—"
                except Invalid:
                    label = "DPAPI ?"
                items.append(k + "   ·   " + label)
            j = self.choose("API", items + [back])
            if j == len(items):
                return
            try:
                if j == 0:
                    self.probes("all")
                    continue
                key = list(mapping)[j - 1]
                actions = {
                    t("Проверить ключ", "Check key"): "test",
                    t("Задать до выхода", "Use for this session"): "session",
                }
                if os.name == "nt":
                    actions[
                        t("Сохранить в Windows · DPAPI", "Save in Windows · DPAPI")
                    ] = "persist"
                actions[t("Удалить ключ", "Remove key")] = "delete"
                actions[back] = "back"
                op = self.pick(key, actions)
                if op == "back":
                    continue
                if op == "test":
                    if not self.db.key(key):
                        self.line(t("Ключ не задан.", "Key is not set."))
                        self.pause()
                    else:
                        self.probes(mapping[key], key)
                elif os.getenv(key):
                    self.line(
                        t(
                            "Ключ задан в окружении или .env. Измени его там.",
                            "Environment or .env has priority.",
                        )
                    )
                    self.pause()
                elif op == "delete":
                    if self.confirm(t("Удалить ключ?", "Delete key?")):
                        self.db.save_key(key, "", False)
                else:
                    value = self.ask(key, secret=True)
                    if value:
                        self.db.save_key(key, value, op == "persist")
            except Back:
                pass

    def probes(self, net, key=None):
        t = self.t
        with self.out.status(t("Проверяю API…", "Testing providers…")):
            a = self.args(diagnostics=True, network=net)
            a.probe_key = key
            r = dispatch(a, self.db)
        self.diagnostics(r)
        self.pause()

    def diagnostics(self, r):
        t = self.t
        table = Table(
            t("Сеть", "Chain"),
            "API",
            t("Статус", "Status"),
            "ms",
            t("Остаток", "Remaining"),
            box=None,
            header_style="bold cyan",
        )
        for c in sorted(r["coverage"], key=lambda x: list(CHAINS).index(x["network"])):
            ok = c["status"] == "ok"
            remaining = next(
                (str(v) for k, v in c["quota"].items() if "remaining" in k.lower()), "—"
            )
            table.add_row(
                c["network"],
                clean(c.get("endpoint", "—") if ok else "—"),
                "OK" if ok else "Check provider, key or quota.",
                str(round(c["elapsed"] * 1000)),
                clean(remaining),
            )
        self.out.print(table)
        self.line(
            t(
                "  Прочерк в квоте означает отсутствие данных.",
                "  A dash means remaining quota is unknown.",
            )
        )
