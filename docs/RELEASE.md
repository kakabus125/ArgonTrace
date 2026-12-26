## ArgonTrace Community 0.4.1

Search for a transfer by time and amount on 16 networks. On 11 of them, including Bitcoin, TON and Solana, you can also check a payment or follow the funds from an address or transaction.

### Windows x64

1. Download **ArgonTrace-0.4.1-Community-Windows-x64.zip** from the release assets. It includes Python.
2. Extract the entire folder and run **CHECK.cmd**. Look for `"status": "OK"`.
3. Open **ArgonTrace.exe**. Press **P** and paste a public address, transaction ID or explorer link. To use English, open **Настройки / Language**.

### What's in 0.4.1

- **Trace Funds** follows up to 5 hops and 100 wallets per trace, including the starting wallet. The defaults are 5 hops and 35 wallets.
- **Smart Paste** recognizes addresses and transactions locally. You choose the network if several match.
- **Bitcoin graphs** show a loop when funds return to the same script. You can reopen saved HTML graphs offline.
- **Provider fallback** retries a query on a compatible endpoint when one is available. If the result is incomplete, check the coverage warnings.

[Bitcoin example](https://github.com/kakabus125/ArgonTrace/blob/v0.4.1/README.md#where-did-the-40-btc-go) · [Run from source](https://github.com/kakabus125/ArgonTrace/blob/v0.4.1/README.md#run-from-source) · [Personal use license](https://github.com/kakabus125/ArgonTrace/blob/v0.4.1/LICENSE)

### По-русски

Скачай **ArgonTrace-0.4.1-Community-Windows-x64.zip** и распакуй папку целиком. Запусти **CHECK.cmd** для проверки, затем открой **ArgonTrace.exe**. Python уже в комплекте.

Если знаешь только сумму и примерное время перевода, выбери «Поиск в блокчейне». Если есть адрес, TXID или ссылка на транзакцию, нажми **P** и вставь их в терминал.

В Trace Funds можно выбрать до 5 переходов и до 100 кошельков, включая стартовый. По умолчанию выбраны 5 переходов и 35 кошельков. [Примеры для TON, Bitcoin и Solana](https://github.com/kakabus125/ArgonTrace/blob/v0.4.1/START-RU.md#trace-funds).

Community бесплатна для личного некоммерческого использования. Для запросов к сети программа обращается к внешним провайдерам. Приватные ключи и seed-фразы не нужны.
