import sqlite3
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest import TestCase
from unittest.mock import Mock, patch

from poopec.bitget import Growth
from poopec.cli import OrderSettings, execute
from poopec.client import BybitDemoClient
from poopec.journal import Journal
from poopec.signals import Signals, snapshot


class OscillatorTest(TestCase):
    def test_public_inputs_and_missing_hour(self):
        now = datetime.now(UTC)
        hour = now.replace(minute=0, second=0, microsecond=0)
        sample = now.replace(minute=now.minute // 5 * 5, second=0, microsecond=0)

        def row(at, low):
            return [
                str(int(at.timestamp() * 1000)),
                str(low),
                "110",
                str(low),
                "105",
                "1",
                "1",
            ]

        hourly = [row(hour - timedelta(hours=i), 100) for i in range(1, 6)]
        book = {
            "s": "BTCUSDT",
            "ts": int(now.timestamp() * 1000),
            "b": [["99", "4"]],
            "a": [["100", "1"]],
        }

        def response(url, *, params, timeout):
            self.assertEqual(params["symbol"], "BTCUSDT")
            result = (
                book
                if "orderbook" in url
                else {
                    "list": hourly if params["interval"] == "60" else [row(sample, 99)]
                }
            )
            return Mock(json=lambda: {"retCode": 0, "result": result})

        session = Mock()
        session.get.side_effect = response
        points = tuple(
            Growth(timestamp=hour - timedelta(hours=i), growth=2)
            for i in reversed(range(14))
        )
        with patch("poopec.signals.fetch_growth", return_value=points) as growth:
            signals = snapshot(session)
            growth.assert_called_once_with("BTC", period="24h")
            self.assertEqual(signals.loan, 100)
            self.assertAlmostEqual(signals.bid_share, 39600 / 496)
            self.assertEqual(signals.side(now), "Buy")
            hourly.pop()
            self.assertIsNone(snapshot(session).side(now))

    def test_protected_sell_and_duplicate(self):
        now = datetime.now(UTC)
        signals = Signals(now, now, 40, 40, -1)
        client = Mock()
        client.position.return_value = None
        client.has_open_orders.return_value = False
        client.order_by_link.return_value = None
        client.last_price.return_value = Decimal(100000)
        client.linear_perpetual.return_value = {
            "symbol": "BTCPERP",
            "priceFilter": {"tickSize": "0.1"},
            "lotSizeFilter": {
                "minOrderQty": "0.001",
                "maxMktOrderQty": "10",
                "qtyStep": "0.001",
                "minNotionalValue": "5",
            },
        }
        settings = OrderSettings(Decimal(1), Decimal(2))
        client.available_usdt.return_value = Decimal(999)

        def fresh_journal():
            db = sqlite3.connect(":memory:")
            self.addCleanup(db.close)
            return Journal(db, "test")

        journal = fresh_journal()
        info = client.linear_perpetual.return_value
        neutral = Signals(now, now, 40, 50, -1)
        self.assertIsNone(execute(client, neutral, settings, journal, info))
        client.tunnel_market_order.assert_not_called()
        execute(client, signals, settings, journal, info)
        self.assertIsNone(execute(client, signals, settings, journal, info))
        client.tunnel_market_order.assert_called_once()
        entry = client.tunnel_market_order.call_args.args[0]
        self.assertEqual(
            (entry.side, entry.stop, entry.target), ("Sell", 101000, 98000)
        )
        for method in (
            client.position,
            client.has_open_orders,
            client.last_price,
        ):
            method.assert_called_once_with("BTCPERP")
        self.assertEqual(client.order_by_link.call_args.args[0], "BTCPERP")
        self.assertEqual(
            client.tunnel_market_order.call_args.kwargs["symbol"], "BTCPERP"
        )
        self.assertEqual(entry.quantity, Decimal("0.008"))
        client.available_usdt.return_value = Decimal(20000)
        execute(
            client,
            signals,
            settings,
            fresh_journal(),
            info,
        )
        self.assertEqual(
            client.tunnel_market_order.call_args.args[0].quantity, Decimal("0.1")
        )
        client.tunnel_market_order.reset_mock()
        client.available_usdt.return_value = Decimal(10)
        with self.assertRaisesRegex(ValueError, "Deposit-based"):
            execute(
                client,
                signals,
                settings,
                fresh_journal(),
                info,
            )
        client.order_by_link.return_value = {"orderId": "accepted"}
        self.assertIsNone(
            execute(
                client,
                signals,
                settings,
                fresh_journal(),
                info,
            )
        )
        client.tunnel_market_order.assert_not_called()
        self.assertIsNone(signals.side(now + timedelta(seconds=11)))

    def test_execution_pair_config_and_contract_selection(self):
        client = BybitDemoClient("", "")
        rows = [
            {
                "symbol": symbol,
                "baseCoin": "BTC",
                "quoteCoin": coin,
                "settleCoin": coin,
                "contractType": "LinearPerpetual",
                "status": "Trading",
            }
            for symbol, coin in (("BTCPERP", "USDC"), ("BTCUSDT", "USDT"))
        ]
        rows.append(rows[0] | {"symbol": "dated", "contractType": "LinearFutures"})
        rows.append(rows[1] | {"symbol": "DOGEUSDT", "baseCoin": "DOGE"})
        for pair, expected in (("BTCUSDC", "BTCPERP"), ("BTCUSDT", "BTCUSDT"), ("DOGEUSDT", "DOGEUSDT")):
            with patch.dict(
                "os.environ",
                {
                    "POOPEC_EXECUTION_PAIR": pair,
                    "POOPEC_STOP_PCT": "1",
                    "POOPEC_TARGET_PCT": "2",
                },
                clear=True,
            ):
                settings = OrderSettings.load()
            with patch.object(client, "_request", return_value={"list": rows}):
                self.assertEqual(
                    client.linear_perpetual(settings.execution_pair)["symbol"], expected
                )
