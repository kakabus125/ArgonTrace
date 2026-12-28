![ArgonTrace Community · a Bitcoin output splits into 10 and 30 BTC](docs/assets/banner.png)

# ArgonTrace Community 0.4.2

[**Download for Windows x64 (.zip)**](https://github.com/kakabus125/ArgonTrace/releases/download/v0.4.2/ArgonTrace-0.4.2-Community-Windows-x64.zip) · [Руководство на русском](START-RU.md) · [Run from source](#run-from-source) · [Report a bug](https://github.com/kakabus125/ArgonTrace/issues/new/choose)

ArgonTrace is a terminal tool for looking up public blockchain transfers. If you only know the amount and approximate time, search across **16 networks**. If you have an address or transaction ID, you can trace the next transfers on **11 networks**, including Bitcoin, TON and Solana.

Community is open source under [AGPLv3](LICENSE) with [additional terms on attribution and branding](NOTICE). It runs in English and Russian. You never need to connect a wallet or enter a private key or seed phrase.

[CLI reference](docs/QUICKSTART.md) · [Release notes](docs/RELEASE.md) · [All releases](https://github.com/kakabus125/ArgonTrace/releases)

## First run

1. Extract **ArgonTrace-0.4.2-Community-Windows-x64.zip** in full. Keep `runtime` next to `ArgonTrace.exe`. Python is included.
2. Run `CHECK.cmd` to verify the local installation. Expect **Community**, **0.4.2**, **16** search networks and **11** tracing networks.
3. Start `ArgonTrace.exe`. Use ↑ and ↓ to choose, Enter to confirm and Esc to return. Switch language in **Настройки / Language** or launch with `--lang en`.
4. Press **P** and paste a public address, transaction ID or explorer link. If several networks match, select one. You can also start with **Live search** and choose a time window and amount.

Try Smart Paste offline in PowerShell from the extracted directory.

```powershell
.\ArgonTrace.exe --paste "https://mempool.space/tx/f4184fc596403b9d638783cf57adfe4c75c605f6356fbc91338530e9831e9e16"
```

## Where did the 40 BTC go?

In this Bitcoin example, the next transaction spends a **40 BTC** output. It sends **10 BTC** to a different script and **30 BTC** back to the original script. The loop shows the return transfer. It could be change. The graph alone cannot tell you who controls the addresses.

![Actual Trace Funds export showing two Bitcoin outputs, including one returning to the same script](docs/assets/trace-btc.png)

Reproduce the graph with a live query. Then open `reports/btc.html` in a browser. The saved graph works offline. Click an arrow to inspect the transfer, drag nodes to reorganize the graph or filter the table by address, amount or transaction ID.

```powershell
.\ArgonTrace.exe --lang en -n btc -c BTC --trace-tx f4184fc596403b9d638783cf57adfe4c75c605f6356fbc91338530e9831e9e16 --event 1 --until 2012-01-01 --depth 1 -o reports/btc.html
```

## Coverage

| Task | Support |
|---|---|
| Search, wallet activity, transaction lookup, payment verification and Trace Funds | Bitcoin, TON, Solana, TRON, Ethereum, BNB Smart Chain, Base, Arbitrum, Polygon, Avalanche and Optimism |
| Additional networks for time and amount search | XRP, Stellar, Litecoin, Dogecoin and Bitcoin Cash |
| Trace Funds | Start with a wallet or transaction. Choose **1–5 hops** and **1–100 wallets**, including the starting wallet. Set time bounds, minimum amount and whether to follow labeled exchanges |
| Local tools | Bookmarks, exchange labels, payment register, optional history, provider diagnostics and configurable fallback endpoints |
| Exports | Search results in CSV, JSON, XLSX or HTML. Graphs in HTML, JSON, GraphML or CSV |

Trace Funds starts with **5 hops and 35 wallets** by default. Each branch stops at the depth you select. If the wallet limit cuts off a branch, the report marks the graph as partial. You can still export the transfers already found.

Use `--list-networks --json` for asset identifiers. Each trace follows one asset on one network. Swaps and bridges can interrupt the trail. Provider retention, indexing delays and rate limits can leave gaps. Check **coverage** and **partial** before interpreting a result.

## Run from source

Use Python 3.11–3.14. In Windows PowerShell, run these commands from the repository root.

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m argontrace --check --json
.\.venv\Scripts\python.exe -m argontrace --lang en
```

On Linux or macOS with a supported Python version, use a separate virtual environment.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m argontrace --check --json
.venv/bin/python -m argontrace --lang en
```

From an environment with the dependencies installed, run `python -m unittest discover -s tests` for the offline suite. The [build instructions](docs/QUICKSTART.md#portable-windows-build) cover a fresh Windows archive.

## Privacy and licensing

The parser handles pasted text locally. Live queries go to external providers. Supply read-only API keys only if needed. Keep `.env`, reports and the database outside Git. See the [security guidance](SECURITY.md).

ArgonTrace Community is licensed under the [GNU Affero General Public License, version 3 only](LICENSE). You can use it commercially, modify it, sell copies and distribute forks under the license. If you distribute a covered binary, make the corresponding source available as required by section 6. If you modify the program and your version supports remote interaction over a network, prominently offer those users free access to its corresponding source as required by section 13.

Keep the credit to **kakabus125** as the original author. Clearly identify modified versions and date your changes. You can give your fork its own name. Do not claim authorship of the original code or present a fork as an official release. The license grants no trademark rights to the ArgonTrace name or logo. See [NOTICE](NOTICE) for the section 7 terms.

[Source for the 0.4.2 Windows build](https://github.com/kakabus125/ArgonTrace/archive/refs/tags/v0.4.2.zip) · [Third-party notices](THIRD-PARTY.txt)

© 2026 kakabus125
