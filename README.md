# poopec

All three oscillators use BTCUSDT data. Set `POOPEC_EXECUTION_PAIR=BTCUSDC` (default) or `BTCUSDT` in the trading environment file. On entry the bot resolves the active Bybit Demo linear perpetual by base, quote and settlement coin, and uses its exchange symbol for position checks, sizing, leverage and protected orders. Requires Python >=3.14 and uses uv. From this directory, run one public market observation with:

```sh
uv sync --locked
uv run --locked poopec observe
```

Each JSON line reports Bitget BTC margin-loan growth momentum (positive growth as a percentage of absolute growth over 14 contiguous hourly observations), Bybit linear bid share (bid notional as a percentage of the combined top 50 levels on each side), and the Bybit spot retest vote. The five-minute opening price votes +1 at or below the lowest low of the previous five consecutive completed hourly candles, and -1 at or above their highest high. Touching neither or both gives 0.

A buy requires both rates at or above 60 and a +1 retest. A sell requires both at or below 40 and a -1 retest. An incomplete retest window, loan observation two hours old or older, or book older than ten seconds suppresses entry. The bot checks current positions and orders, sets 1× leverage, then submits a market order with full-position market stop-loss and take-profit. One client order ID per five-minute sample prevents duplicate entries on retries. Exit distances use the pre-order demo ticker and are rounded to the instrument tick.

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

## Debian user service

Run from a permanent checkout as the service user. The installer bootstraps uv if needed, syncs the lockfile, and starts poopec.service. Running it again switches the service mode. Each successful evaluation sleeps for 30 seconds. Systemd restarts failed runs after 30 seconds.

```sh
sh install.sh observe
sh install.sh trade  # enables demo order submission with the configured settings
systemctl --user status poopec
journalctl --user -u poopec -f
systemctl --user disable --now poopec
```

For startup at boot and operation after logout, enable lingering with `sudo loginctl enable-linger "$USER"`.
