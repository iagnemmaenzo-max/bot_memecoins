import os
import tempfile
import time
import unittest

from bot import config as C
from bot import paper
from bot.strategy import exit_reason


class PaperTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        C.DATA_DIR = self.dir
        paper.STATE = os.path.join(self.dir, "state.json")
        paper.TRADES = os.path.join(self.dir, "trades.csv")
        paper.STATUS = os.path.join(self.dir, "status.json")
        self.s = {"symbol": "TEST", "url": "https://dexscreener.com/solana/x", "price": 1.0, "liquidity": 100_000,
                  "mint": "MintX", "pair": "PairX", "mcap": 500_000}

    def test_flat_round_trip_loses_money(self):
        pf = paper.Paper()
        pf.buy("a", self.s)
        pf.sell("a", self.s, "durée max")
        # prix inchangé : on doit perdre les frais + slippage, jamais gagner
        self.assertLess(pf.balance, C.START_BALANCE_USD)
        self.assertAlmostEqual(pf.balance + pf.fees_paid + pf.slippage_paid, C.START_BALANCE_USD, delta=0.5)

    def test_rug_loses_most_of_stake(self):
        pf = paper.Paper()
        pf.buy("a", self.s)
        pf.sell("a", {"price": 1.0, "liquidity": 1000}, "RUG")
        self.assertLess(pf.balance, C.START_BALANCE_USD - C.POSITION_USD * 0.85)

    def test_exit_rules(self):
        pos = {"entry_price": 1.0, "peak_price": 1.0, "entry_liquidity": 100_000, "opened_at": time.time()}
        liq = 100_000
        self.assertEqual(exit_reason(pos, {"price": 1.6, "liquidity": liq}), "take profit")
        self.assertEqual(exit_reason(pos, {"price": 0.7, "liquidity": liq}), "stop loss")
        self.assertEqual(exit_reason(pos, {"price": 1.0, "liquidity": 20_000}), "RUG")
        self.assertIsNone(exit_reason(pos, {"price": 1.05, "liquidity": liq}))
        pos["peak_price"] = 1.4
        self.assertEqual(exit_reason(pos, {"price": 1.1, "liquidity": liq}), "trailing stop")

    def test_trade_records_mcap(self):
        pf = paper.Paper()
        pf.buy("MintX", self.s)
        pf.positions["MintX"]["peak_price"] = 1.5
        pf.sell("MintX", {**self.s, "price": 1.2}, "trailing stop")
        t = paper.read_trades()[0]
        self.assertEqual(int(t["entry_mcap"]), 500_000)
        self.assertEqual(int(t["exit_mcap"]), 600_000)
        self.assertEqual(int(t["peak_mcap"]), 750_000)
        self.assertEqual(t["source"], "live")

    def test_status_file(self):
        pf = paper.Paper()
        pf.buy("a", self.s)
        pf.record()
        pf.write_status({"x": 1})
        self.assertTrue(os.path.exists(paper.STATUS))


if __name__ == "__main__":
    unittest.main()
