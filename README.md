# poopec

Both traders use BTC margin-loan growth, the BTCUSDT linear order book and BTCUSDT spot retest candles for confirmation. Each service takes its execution pair from its own environment file. Set `POOPEC_EXECUTION_PAIR=BTCUSDC` (default), `BTCUSDT` or `DOGEUSDT` in the trading environment file. On entry the bot resolves the active Bybit Demo linear perpetual by base, quote and settlement coin, and uses its exchange symbol for position checks, sizing and protected orders. Requires Python >=3.14 and uses uv. From this directory, run one public market observation with:

```sh
uv sync --locked
uv run --locked poopec observe
```

Each JSON line reports Bitget BTC margin-loan growth momentum (positive growth as a percentage of absolute growth over 14 contiguous hourly observations), Bybit linear bid share (bid notional as a percentage of the combined top 50 levels on each side), and the Bybit spot retest vote. The five-minute opening price votes +1 at or below the lowest low of the previous five consecutive completed hourly candles, and -1 at or above their highest high. Touching neither or both gives 0.

Set `POOPEC_CONFIRMATION="retest + imbalance + margin-loan"` for all three confirmations (default), or `POOPEC_CONFIRMATION="retest + (imbalance or margin-loan)"` for a directional retest plus either matching oscillator. Use the setting in each service’s environment. Both rules retain the five-minute sample and ten-second order-book freshness checks.

With the default rule, a buy requires both rates at or above 60 and a +1 retest. The default sell rule requires both at or below 40 and a -1 retest. An incomplete retest window, loan observation two hours old or older, or book older than ten seconds suppresses entry. The bot checks current positions and orders, uses the existing exchange leverage setting and submits a market order with full-position market stop-loss and take-profit. One client order ID per five-minute sample prevents duplicate entries on retries. The initial exits use the pre-order demo ticker. On a confirmed fill, the bot recalculates both from the average fill price and rounds them inward to the contract tick.

## Demo execution

Create a private configuration file and fill in the demo account credentials and your order settings:

```sh
install -d -m 700 ~/.config/poopec
install -m 600 -T demo.env.example ~/.config/poopec/demo.env  # first setup only
```

On each entry the bot reads the demo unified account’s USDT wallet balance. As in the shipped /paper Bybit Demo snapshot-tunnel configuration, it uses the smaller of 90% of that balance and POOPEC_INITIAL_CAPITAL (default 10000 USDT), divides by the selected demo perpetual price, and rounds down to the exchange quantity step. POOPEC_MINIMUM_ORDER_SIZE defaults to 5 USDT. For BTCUSDC, sizing treats one USDT of budget as one USDC of contract notional. Both the configured and exchange limits must be satisfied. A stop or target value of 1 means one percent. Run one evaluation with:

```sh
uv run --locked --env-file "$HOME/.config/poopec/demo.env" poopec trade
```

## Trade recovery

Trade mode automatically resumes its SQLite journal in `~/.local/state/poopec/trades.sqlite` (or `$XDG_STATE_HOME/poopec/trades.sqlite`). Keep this directory across deployments and use the same service user for manual runs. A file lock permits one trader per state directory. Each five-minute candle gets one recorded decision. The intent and candle are committed together before an order is sent.

On startup and each trade cycle, the bot checks exchange state before reading oscillator data. It reconciles pending orders by client order ID, protects confirmed partial and full fills, and checks owned positions against the symbol, side, one-way position index and submitted size. It reapplies full-position SL/TP from the average fill and reconciles the configured trailing distance. Unresolved order outcomes, unowned positions and unexpected open orders block entries. If a submission response was lost or the service stopped between journaling and submission, inspect the exchange order history and the journal before changing state. For a pending market entry whose sample is at least one hour old, the trader closes the journal entry if Bybit returns no matching order, no open orders and no position on the symbol. The original sample stays consumed.

The journal is bound to the API key and order settings. For a configuration change, stop the service, resolve pending orders, verify the old execution contract is flat with no open orders, and archive the state directory before starting with a fresh journal. On the first upgrade from a version without a journal, an already-open position has no ownership record. Its existing exchange-side protection stays active; manage it on Bybit until flat before resuming entries.

Optional settings are `POOPEC_TRAILING_STOP_PCT` (zero disables trailing), `POOPEC_OPEN_POSITION_SIDE` (`Both`, `Long` or `Short`), and `POOPEC_ALLOW_IMMEDIATE_REENTRY`. Setting reentry to `false` blocks additional entries after the first recorded intent for that journal.

## Debian user service

Run from a permanent checkout as the service user. The installer bootstraps uv if needed, syncs the lockfile, and starts poopec.service. Running it again switches the service mode. Idle evaluations run every 30 seconds and the trader polls active recovery every two seconds. Systemd restarts failed runs after 30 seconds.

```sh
sh install.sh observe
sh install.sh trade  # enables demo order submission with the configured settings
systemctl --user status poopec
journalctl --user -u poopec -f
systemctl --user disable --now poopec
```

For startup at boot and operation after logout, enable lingering with `sudo loginctl enable-linger "$USER"`.

## Automatic VPS updates

Clone the protected master branch into a dedicated checkout as the service user, then run `sh deploy/auto.sh observe` or `sh deploy/auto.sh trade` there once. Trade mode uses the existing private demo.env and trading journal. Keep the checkout in place. The service user needs noninteractive read access to origin. Enable lingering with `sudo loginctl enable-linger "$USER"` for operation after logout.

The user timer checks master every five minutes, builds and tests new revisions in separate Git worktrees, then restarts poopec in the selected mode. A failed build leaves the current process running. If activation or the immediate systemd active check fails, the updater reinstalls the previous release. That check measures process status, not exchange connectivity or subsequent trading health. For a mode change rerun auto.sh from the dedicated checkout with the desired mode.

Inspect with `systemctl --user list-timers poopec-update.timer` and `journalctl --user -u poopec-update.service`. Trigger a check with `systemctl --user start poopec-update.service`. Pause automatic deployment with `systemctl --user disable --now poopec-update.timer`.

## Run BTCUSDC and DOGEUSDT together

Keep the existing BTCUSDC trader on `poopec.service` with its original demo.env and journal.
Both services load the same credentials from `~/.config/poopec/account.env`. The first trade installation of this version copies the two BYBIT credential entries from the existing demo.env. Edit account.env for subsequent credential changes. Keep each bot's sizing, exit percentages and confirmation rule in its own file, demo.env for BTC and doge.env for DOGE. Both size against the same wallet, so set each capital cap for its intended allocation.
Run `systemctl --user enable --now poopec-doge` once. The DOGE service uses its own journal under `~/.local/state/poopec-doge/poopec`.
View its output with `journalctl --user -u poopec-doge -f`. Start or stop each service independently.
With the primary trader running, `systemctl --user start poopec-update` deploys master and restarts the running traders.

## Manual VPS demo order test

Run `sh ~/.local/share/poopec/project/deploy/test-perp.sh poopec` for the
primary service or pass `poopec-doge` for the DOGE service. The command
temporarily stops the selected running service, uses its installed environment
files, and restores it afterwards. Run it while the configured symbol is flat.
It submits a protected minimum-sized demo market entry, waits for the actual
fill, submits a reduce-only market close, and prints PASS after verifying both
fills, a flat position, and no open orders. On an uncertain result use the
printed order links to inspect Bybit Demo before repeating the test.
