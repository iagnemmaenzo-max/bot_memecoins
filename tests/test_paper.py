import json
import os
import tempfile
import time
import unittest
from unittest import mock

from bot import config as C
from bot import paper
from bot.strategies import STRATEGIES
from bot.strategy import entry_reason, exit_reason

STRAT = {s["id"]: s for s in STRATEGIES}


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        C.DATA_DIR = self.dir
        self.s = {"symbol": "TEST", "url": "https://dexscreener.com/solana/x", "price": 1.0, "liquidity": 100_000,
                  "mint": "MintX", "pair": "PairX", "mcap": 500_000}

    def trades(self, pf):
        return paper.read_trades(pf.trades_path)


class PaperTest(Base):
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
        pf.sell("a", {"price": 0.05, "liquidity": 1000}, "RUG")  # prix effondré, liquidité retirée
        self.assertLess(pf.balance, C.START_BALANCE_USD - C.POSITION_USD * 0.85)

    def test_flat_price_is_not_a_rug(self):
        """Liquidité plus basse mais prix stable (autre source, autre façon de compter) : pas un rug."""
        pos = {"entry_price": 1.0, "peak_price": 1.0, "entry_liquidity": 33_000, "opened_at": time.time()}
        self.assertIsNone(exit_reason(pos, {"price": 1.0, "liquidity": 11_000}))
        self.assertEqual(exit_reason(pos, {"price": 0.4, "liquidity": 11_000}), "RUG")

    def test_exit_rules(self):
        pos = {"entry_price": 1.0, "peak_price": 1.0, "entry_liquidity": 100_000, "opened_at": time.time()}
        liq = 100_000
        self.assertEqual(exit_reason(pos, {"price": 1.6, "liquidity": liq}), "take profit")
        self.assertEqual(exit_reason(pos, {"price": 0.7, "liquidity": liq}), "stop loss")
        self.assertEqual(exit_reason(pos, {"price": 0.5, "liquidity": 20_000}), "RUG")
        self.assertIsNone(exit_reason(pos, {"price": 1.05, "liquidity": liq}))
        pos["peak_price"] = 1.4
        self.assertEqual(exit_reason(pos, {"price": 1.1, "liquidity": liq}), "trailing stop")

    def test_trade_records_mcap(self):
        pf = paper.Paper()
        pf.buy("MintX", self.s)
        pf.positions["MintX"]["peak_price"] = 1.5
        pf.sell("MintX", {**self.s, "price": 1.2}, "trailing stop")
        t = self.trades(pf)[0]
        self.assertEqual(int(t["entry_mcap"]), 500_000)
        self.assertEqual(int(t["exit_mcap"]), 600_000)
        self.assertEqual(int(t["peak_mcap"]), 750_000)
        self.assertEqual(t["source"], "live")

    def test_status_file(self):
        books = [paper.Paper(s) for s in STRATEGIES]
        books[0].buy("a", self.s)
        books[0].record()
        paper.write_status(books, time.time() - 60)
        with open(os.path.join(self.dir, "status.json")) as f:
            st = json.load(f)
        self.assertEqual([s["id"] for s in st["strategies"]], [s["id"] for s in STRATEGIES])
        self.assertEqual(st["strategies"][0]["compare"]["open"], 1)

    def test_strategies_have_separate_files(self):
        a, b = paper.Paper(STRAT["actuelle"]), paper.Paper(STRAT["deux-temps"])
        a.buy("a", self.s)
        a.save()
        b.save()
        self.assertNotEqual(a.state_path, b.state_path)
        self.assertEqual(paper.Paper(STRAT["deux-temps"]).positions, {})


class TwoStepTest(Base):
    def test_partial_then_breakeven(self):
        strat = STRAT["deux-temps"]
        pf = paper.Paper(strat)
        pf.buy("MintX", self.s)
        pos = pf.positions["MintX"]
        up = {**self.s, "price": pos["entry_price"] * 1.35}
        self.assertEqual(exit_reason(pos, up, strat), "partial")
        tokens = pos["tokens"]
        pf.handle_exit("MintX", up, "partial")
        self.assertAlmostEqual(pos["tokens"], tokens / 2)
        self.assertGreater(pos["realized"], 0)
        self.assertIsNone(exit_reason(pos, up, strat))  # pas deux fois
        # retour au prix d'achat : on sort le reste
        back = {**self.s, "price": pos["entry_price"]}
        pos["peak_price"] = up["price"]
        self.assertEqual(exit_reason(pos, back, strat), "stop au prix d'achat")
        pf.handle_exit("MintX", back, "stop au prix d'achat")
        t = self.trades(pf)[0]
        # une seule ligne, avec le total encaissé : la moitié vendue à +35 % compense les frais
        self.assertGreater(float(t["pnl"]), 0)
        self.assertTrue(t["partial_mcap"])

    def test_rules_before_partial(self):
        strat = STRAT["deux-temps"]
        pos = {"entry_price": 1.0, "peak_price": 1.0, "entry_liquidity": 100_000, "opened_at": time.time()}
        self.assertEqual(exit_reason(pos, {"price": 0.7, "liquidity": 100_000}, strat), "stop loss")
        # +60 % : le TP de +50 % de l'actuelle ne s'applique pas ici, c'est la vente partielle
        self.assertEqual(exit_reason(pos, {"price": 1.6, "liquidity": 100_000}, strat), "partial")


class McapRangeTest(unittest.TestCase):
    def snap(self, mcap):
        return {"liquidity": 50_000, "age_min": 120, "volume_h1": 50_000, "buys_m5": 30, "sells_m5": 10,
                "change_h1": 40, "change_m5": 2, "fdv": mcap, "mcap": mcap, "txns_h1": 400, "price": 1}

    def test_range(self):
        strat = STRAT["plage-mc"]
        self.assertEqual(entry_reason(self.snap(50_000), strat), "market cap trop basse")
        self.assertIsNone(entry_reason(self.snap(500_000), strat))
        self.assertIsNone(entry_reason(self.snap(50_000), STRAT["actuelle"]))


class FastCheckTest(Base):
    def test_take_profit_caught_by_fast_check(self):
        from bot import main
        pf = paper.Paper()
        pf.buy("MintX", {"symbol": "T", "url": "", "price": 1.0, "liquidity": 100_000, "mcap": 1e6, "pair": "P"})
        with mock.patch.object(main.jupiter, "prices", return_value={"MintX": 1.7}):
            main.fast_check([pf], time.time())
        self.assertEqual(pf.positions, {})
        self.assertEqual(self.trades(pf)[0]["reason"], "take profit")

    def test_migration_moves_old_files(self):
        from bot import main
        with open(os.path.join(self.dir, "state.json"), "w") as f:
            json.dump({"balance": 900}, f)
        main.migrate()
        self.assertEqual(paper.Paper(STRAT["actuelle"]).balance, 900)
        self.assertEqual(paper.Paper(STRAT["deux-temps"]).balance, C.START_BALANCE_USD)


if __name__ == "__main__":
    unittest.main()


class VideoStrategiesTest(unittest.TestCase):
    def snap(self, **kw):
        s = {"price": 1.0, "age_min": 40, "liquidity": 30_000, "mcap": 80_000, "buyers_h1": 300,
             "volume_h1": 60_000, "volume_h24": 120_000, "change_m5": 2, "change_h1": 50,
             "txns_h1": 900, "buys_m5": 20, "sells_m5": 10, "fdv": 80_000}
        s.update(kw)
        return s

    def test_trencheurs(self):
        st = STRAT["trencheurs"]
        self.assertIsNone(entry_reason(self.snap(), st))
        self.assertEqual(entry_reason(self.snap(age_min=400), st), "migré depuis plus de 3 h")
        self.assertEqual(entry_reason(self.snap(buyers_h1=22), st), "trop peu d'acheteurs")
        # beaucoup de volume pour peu d'acheteurs : volume fabriqué (cas SuperPNUT)
        self.assertIn("fabriqué", entry_reason(self.snap(volume_h1=900_000, buyers_h1=100), st))
        self.assertEqual(entry_reason(self.snap(volume_h24=10_000), st), "volume inférieur à la market cap")

    def test_holders(self):
        from bot.strategy import holders_reason
        ok = {"top1": 2, "top10": 20, "dev": 0, "insiders": 0, "danger": []}
        self.assertIsNone(holders_reason(ok))
        self.assertEqual(holders_reason({**ok, "top1": 9}), "un holder a plus de 5 %")
        self.assertEqual(holders_reason({**ok, "dev": 8}), "le créateur garde plus de 5 %")
        self.assertEqual(holders_reason(None), "RugCheck indisponible")

    def test_repli(self):
        st = STRAT["repli"]
        base = self.snap(age_min=600, mcap=800_000, liquidity=90_000, buyers_h1=200, volume_h1=50_000)
        self.assertIsNone(entry_reason({**base, "high": 2.0}, st))           # -50 %
        self.assertEqual(entry_reason({**base, "high": 1.2}, st), "pas assez retombé")
        self.assertEqual(entry_reason({**base, "high": 4.0}, st), "trop retombé (narratif mort ?)")
        pos = {"entry_price": 1.0, "peak_price": 1.0, "entry_liquidity": 90_000,
               "opened_at": time.time(), "target_price": 1.8}
        self.assertEqual(exit_reason(pos, {"price": 1.85, "liquidity": 90_000}, st), "retour vers le plus haut")

    def test_rr_has_no_trailing(self):
        st = STRAT["rr-1-10"]
        pos = {"entry_price": 1.0, "peak_price": 3.0, "entry_liquidity": 90_000, "opened_at": time.time()}
        self.assertIsNone(exit_reason(pos, {"price": 1.2, "liquidity": 90_000}, st))
        self.assertEqual(exit_reason(pos, {"price": 0.6, "liquidity": 90_000}, st), "stop loss")
        self.assertEqual(exit_reason(pos, {"price": 4.6, "liquidity": 90_000}, st), "take profit")


class FixedStopTest(Base):
    def test_fixed_group_mirrors_each_strategy(self):
        ids = [s["id"] for s in STRATEGIES]
        for s in [s for s in STRATEGIES if s["GROUP"] == "trailing"]:
            self.assertIn(s["id"] + "-fixe", ids)

    def test_no_trailing_and_stop_never_moves(self):
        st = STRAT["deux-temps-fixe"]
        pos = {"entry_price": 1.0, "peak_price": 1.25, "entry_liquidity": 90_000, "opened_at": time.time()}
        # +25 % puis retour à -2 % : la version trailing vendrait, la version fixe garde
        self.assertIsNone(exit_reason(pos, {"price": 0.98, "liquidity": 90_000}, st))
        self.assertEqual(exit_reason(pos, {"price": 0.98, "liquidity": 90_000}, STRAT["actuelle"]), "trailing stop")
        # après la vente partielle, le stop reste à -25 % (pas de stop au prix d'achat)
        pos["partial_done"] = True
        self.assertIsNone(exit_reason(pos, {"price": 0.9, "liquidity": 90_000}, st))
        self.assertEqual(exit_reason(pos, {"price": 0.74, "liquidity": 90_000}, st), "stop loss")

    def test_fixed_bot_reset_once(self):
        st = STRAT["actuelle-fixe"]
        os.makedirs(paper.strategy_dir(st["id"]), exist_ok=True)
        with open(os.path.join(paper.strategy_dir(st["id"]), "state.json"), "w") as f:
            json.dump({"balance": 90, "positions": {"X": {}}}, f)   # ancien état, avant le miroir
        pf = paper.Paper(st)
        self.assertEqual(pf.balance, C.START_BALANCE_USD)
        self.assertEqual(pf.positions, {})
        pf.balance = 95
        pf.save()
        self.assertEqual(paper.Paper(st).balance, 95)  # une seule fois
