# ArgonTrace Community 0.4.2 · Command reference

[Overview](../README.md) · [Русский](../START-RU.md)

## Getting started

Extract the entire Windows x64 directory and start ArgonTrace.exe, or run START.cmd. Use CHECK.cmd for a local installation check. Existing scripts can still use run.cmd main.py followed by options. PowerShell users can call .\ArgonTrace.exe with the arguments below. A source checkout runs with Python 3.11–3.14. Install dependencies with `python -m pip install -r requirements.txt` and start `python main.py` or `python -m argontrace`. On systems without an IANA zone database install tzdata. The portable package already contains the required runtime and zones.

| Network | Assets | Explorer tools |
|---|---|---|
| ton | TON (alias GRAM), USDT, NOT | All |
| btc | BTC | All |
| sol | SOL, USDT, USDC, RAY, JUP | All |
| tron | USDT, USDC, TRX | All. TRX needs a wallet or transaction |
| eth | ETH, USDC, USDT | All |
| bsc | BNB, USDC, USDT | All. Binance-pegged tokens |
| base, optimism | ETH, USDC | All |
| arbitrum | ETH, USDC, USDT0 | All |
| polygon | POL, USDC, USDT0 | All. Explicit USDT resolves to USDT0 |
| avalanche | AVAX, USDC, USDT | All |
| xrp, xlm, ltc, doge, bch | Native only | Time and amount search, diagnostics and reports |

## Smart Paste

Press **P** on the main screen. The parser recognizes known explorer links, public transaction hashes and wallet identifiers locally. You can try `--paste VALUE --json`. Pass `-n NETWORK` to disambiguate. No pasted URL is fetched. A transaction offers receipt lookup, tracing and payment verification. A wallet offers activity or tracing.

## Provider failover

Bitcoin, Solana, XRP and the seven EVM chains have built-in alternatives. EVM RPC endpoints must return the expected chain ID. An indexed Etherscan request can fall back to bounded RPC scans. Set an optional comma-separated endpoint list using the primary variable name with _URL replaced by _FALLBACKS, for example TONCENTER_FALLBACKS or TRONGRID_FALLBACKS. Use compatible mainnet services only. A custom primary disables built-in fallback. Provider headers and the original base URL's query string are omitted on alternate hosts. Query data may reach any configured service. Requests on the alternate endpoint count against the same budget. The failovers counter in JSON coverage records switches.

## Guided terminal

Use Up and Down to choose an item. Enter opens it. Esc leaves a menu. Enter accepts the value in brackets and /q cancels text input. Search shows a review before sending data. Highlight the filters action to adjust a tolerance, fee and weights. You can continue to Trace Funds or inspect a receipt from transfer details. Payment verification asks for the expected amount and destination independently.

For search, CSV and XLSX use the 0.2 headers and sheet names by default. JSON carries both sets of names. The classic query is primary and `query_v3` retains the 0.3 inputs. Use `--schema 0.2` for the classic search JSON or `--schema 0.3` for the previous 0.3 field names and columns. `-m` and `--memo` are equivalent. The new trace graph remains on schema v3. A partial search returns exit code 3 even when every provider failed. Set `--schema 0.3` to keep the 0.3 exit code in that case.

## Commands

| Purpose | Arguments |
|---|---|
| Help, supported assets, providers | --help · --list-networks --json · --diagnostics [-n ton,btc,sol] |
| Time search | -n auto -c USDT -d 23.12.2026 -t 17:54:36 -a 3.276001 --tolerance 0 |
| Wallet analysis | --wallet ADDRESS -n ton -c TON --since 2026-12-22 --until 2026-12-23 |
| Read receipt | --txid HASH -n btc --json |
| Check payment | --verify HASH -n sol -c USDC --recipient OWNER --amount 12.5 --confirmations 5 |
| Trace an address | --trace ADDRESS -n ton -c USDT --since START --until END --depth 2 |
| Trace a transfer | --trace-tx HASH -n btc -c BTC --event 1 --max-wallets 12 --depth 2 |
| Save wallet or TXID | --bookmark-wallet ADDRESS -n ton --name NAME [--note TEXT] [--exchange] · --bookmark-tx HASH -n sol --name NAME |
| Remove a bookmark | Use the same bookmark argument with --delete instead of a name |
| Local records | --bookmarks · --payments · --show-history · --repeat ID |
| Preferences | --settings · --set lang=en · --set tz=Europe/Prague · --set theme=violet · --set weights=5,4,1 · --set cache=off · --set history=on |
| Optional release lookup | --check-update (defaults to kakabus125/ArgonTrace) |

Use --lang ru or --lang en to select terminal language. Technical errors, machine fields and help use English. The CLI uses UTC unless --tz specifies a zone or offset. The terminal menu uses the saved timezone. Set --tz=-04:00 for a negative offset. Ambiguous civil times require an explicit offset.

Dates accept DD.MM.YYYY and YYYY-MM-DD. A date pair such as 2026-12-22..2026-12-23 includes both days. HH:MM and HH:MM:SS cover a minute and second, respectively. A time pair may cross midnight. Use -r 30s, 5min or 1h for a radius, or -r second or minute. ISO --since is inclusive and --until exclusive. Historical ranges and active accounts can generate many requests. Use short windows.

Search accepts a target or an inclusive range such as 100-120. The relative tolerance defaults to 0.01. A fixed --fee adds the alternative target after a deduction. --weights 5,4,1 scores time, amount and memo. --memo prefers a substring, --require-memo makes it mandatory, and XRP tags match exactly. --sender, --recipient and --address accept fragments, or an equals sign before an exact match. --min-amount and --max-amount constrain searches and wallet summaries. --limit 0 displays all results. --sort supports score, time, newest, amount, smallest, network. --explain shows details.

--json prints machine-readable data. Repeat --export or -o for JSON, CSV, XLSX or standalone HTML. Trace supports GraphML too. Use --overwrite explicitly to replace a file. CSV contains one row per match or edge. JSON preserves the nested structure and coverage even if there are no rows. Amounts are decimal strings.

Payment verification checks one successful transfer, the exact asset identity, amount, recipient and optional sender. The requested confirmation count is a policy threshold. On Solana it counts produced blocks for a finalized slot and on TON it uses masterchain depth. Set --order only when intentionally claiming the TXID for that order. Matched transfers do not establish payer identity. Use the same state directory for consistent local duplicate detection. The first launch in a profile containing 0.2.0 state.sqlite3 imports that file read-only. Existing 0.3 settings and bookmarks take priority. Duplicate order or transaction conflicts reserve both identifiers. Use --settings to see import totals. Do not continue writing orders in two versions.

Trace follows one asset per run. Use --txid first to read the event identifier when a transaction contains several transfers. Community accepts `--depth` from 1 to 5 and `--max-wallets` from 1 to 100. The defaults are 5 hops and 35 wallets. The starting wallet counts toward the limit. A transaction seed starts at the selected recipient, at depth zero. Values outside these ranges return exit code 2 before a provider request. Reaching the selected depth is a normal stop. Skipped wallets set `partial` and increment `over_wallet_limit`. The available graph can still be exported. Smaller transfers consume the model balance even when --min-amount hides them. --follow-exchanges continues past exchange labels. The graph reports observed value, estimated share and parents. See the Russian guide for examples and the Bitcoin allocation rule.

## Coverage and limitations

TON uses TON Center v3 inbound messages and Jetton transfers for time searches. Activity, verification and traces use finalized actions. Unclassified contract funding, fees and unconfirmed messages do not qualify for payment verification. Aliases of the same Jetton action share a local claim. TON accepts raw and user-friendly mainnet addresses and hex or base64 hashes.

Solana uses finalized, parsed System and SPL instructions, including inner instructions. Closed token accounts, unsupported instruction types, provider indexing gaps and unavailable ownership records may limit coverage. Bitcoin uses confirmed Esplora outputs. Change may appear as another branch. Script-only outputs are identified by their script. BTC transaction inputs can have several senders. A mixed-input transaction does not certify the identity of a payer. The history also depends on provider retention.

TRON requires solid receipts. EVM uses standard ERC-20 Transfer logs and successful top-level native transfers. Internal calls, swaps and bridge transfers are outside the trace model. An Etherscan key enables indexed history on supported plans. Native RPC scans have block caps. XRP uses validated delivered amounts. Stellar reads successful native payments. BCH public time scans are approximate. Times and UTXO block order can differ. Limit or connectivity warnings matter even when the report has matches.

Settings and compressed cache live under LOCALAPPDATA/ArgonTrace or XDG_STATE_HOME/argontrace (fallback ~/.local/state/argontrace). ARGONTRACE_HOME overrides the location. ArgonTrace uses argontrace.sqlite3. Close LedgerScope first. A read-only import copies the default LedgerScope profile once, including scope-030.sqlite3 and any remaining state.sqlite3 migration. Set LEDGERSCOPE_HOME alongside ARGONTRACE_HOME for a non-default source and destination. The old .env and cache stay in place. --keep-history records a search once, --no-history opts out, --no-cache bypasses the response cache. History keeps the last 50 searches. Disabling history clears it. --clear-data clears history and cache only. The diagnostic log stores run metadata. No seed phrases or wallet connection are needed.

Copy .env.example to .env only if overrides are needed. Process variables take precedence. Custom endpoints are trusted by the user and may receive the corresponding provider credential. Use HTTPS or a local RPC. Do not share keys, local databases or reports containing private labels. A public RPC or paid service can observe query details and enforce limits or charges.

| Exit | Meaning |
|---|---|
| 0 | Completed within supported scope |
| 1 | Provider or local failure |
| 2 | Invalid arguments |
| 3 | Incomplete coverage |
| 4 | Payment mismatch or previously used TXID/order |
| 130 | Interrupted. |

## References

[TON Center v3](https://docs.ton.org/api/v3/overview) · [Jetton transfers](https://docs.ton.org/api/v3/jettons/get-jetton-transfers) · [Solana RPC](https://solana.com/docs/rpc/http/gettransaction) · [Esplora](https://github.com/Blockstream/esplora/blob/master/API.md) · [TronGrid](https://developers.tron.network/reference/get-trc20-transaction-info-by-account-address) · [Ethereum RPC](https://ethereum.org/en/developers/docs/apis/json-rpc/) · [Etherscan](https://docs.etherscan.io/api-reference/endpoint/txlist) · [XRPL](https://xrpl.org/docs/references/protocol/transactions/metadata) · [Horizon](https://horizon.stellar.org/) · [Circle](https://developers.circle.com/stablecoins/usdc-contract-addresses) · [Tether](https://tether.to/en/supported-protocols/) · [USDT0](https://docs.usdt0.to/technical-documentation/deployments)

Exchange labels are mutable public explorer annotations. Sources include TRONSCAN profiles [1](https://tronscan.org/address/TJqwA7SoZnERE4zW5uDEiPkbz4B66h9TFj), [2](https://tronscan.org/address/TWd4WrZ9wn84f5x1hZhL4DHvk738ns5jwb), [3](https://tronscan.org/address/TLaGjwhvA8XQYSxFAcAXy7Dvuue9eGYitv), [Etherscan 14](https://etherscan.io/address/0x28c6c06298d514db089934071355e5743bf21d60), [15](https://etherscan.io/address/0x21a31ee1afc51d94c2efccaa2092ad1028285549), [13](https://etherscan.io/address/0xda9dfa130df4de4673b89022ee50ff26f6ea73cf) and [BscScan](https://bscscan.com/address/0x28C6c06298d514Db089934071355E5743bf21d60).

## Portable Windows build

From a clean source directory with CPython 3.14 installed, use a fresh environment. The build downloads and checks the pinned Windows runtime, time zone data and portable Python dependencies. It compiles the launcher using Zig. An internet connection is required to fetch dependencies.

```powershell
py -3.14 -m venv .venv-build
.\.venv-build\Scripts\python.exe -m pip install ziglang==0.14.1
.\.venv-build\Scripts\python.exe packaging/build.py
.\.venv-build\Scripts\python.exe packaging/verify.py dist/ArgonTrace-0.4.2-Community-Windows-x64.zip
```

The Windows build runs both launchers with `--check --json`. A cross-build can validate file contents and identity but still needs a Windows launch test. The archive contains an internal `SHA256SUMS.txt` file. Whole-file hashes can change across rebuilds. Keep both the executable and its runtime folder. The archive includes [AGPLv3](../LICENSE), the [section 7 terms](../NOTICE) and [third-party notices](../THIRD-PARTY.txt).
