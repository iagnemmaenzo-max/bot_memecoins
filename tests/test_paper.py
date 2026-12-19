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


class ConfirmedDipTest(Base):
    """Repli confirmé : règle des bougies de CHOP, stop sous le creux, paliers, volume, pause, météo."""

    @staticmethod
    def c(o, cl, lo=None, hi=None):
        return [0, o, hi or max(o, cl), lo or min(o, cl), cl, 1]

    def candles(self, last_two):
        reds = [self.c(1.0 - i * 0.05, 0.95 - i * 0.05) for i in range(8)]  # 8 rouges : 1,00 -> 0,60
        return [self.c(1.0, 1.0)] * 2 + reds + last_two

    def test_confirmation_rules(self):
        from bot.strategy import confirmation
        high = 1.0 / 0.4 * 0.6 * 1.2  # creux ~0,60 : environ 50 % sous ce plus haut
        two_green = self.candles([self.c(0.60, 0.63), self.c(0.63, 0.66)])
        self.assertEqual(confirmation(two_green, high, 0.66)[0], None)
        big_green = self.candles([self.c(0.65, 0.60), self.c(0.60, 0.63)])  # verte ≥ 50 % de la rouge
        self.assertIsNone(confirmation(big_green, high, 0.63)[0])
        small_green = self.candles([self.c(0.65, 0.60), self.c(0.60, 0.61)])
        self.assertEqual(confirmation(small_green, high, 0.61)[0], "pas encore de bougies vertes")
        self.assertIn("trop faible", confirmation(two_green, 0.8, 0.66)[0])
        self.assertIn("trop retombé", confirmation(two_green, 5.0, 0.66)[0])
        self.assertIn("trop remonté", confirmation(two_green, high, 0.90)[0])
        flat = [self.c(1, 1.01)] * 12
        self.assertEqual(confirmation(flat, 2.0, 1.0)[0], "pas assez de bougies rouges avant")

    def test_stop_under_low_is_bounded(self):
        from bot.strategy import stop_under_low
        self.assertAlmostEqual(stop_under_low(1.0, 0.8), 0.76)   # 5 % sous le creux
        self.assertAlmostEqual(stop_under_low(1.0, 0.98), 0.88)  # au moins −12 %
        self.assertAlmostEqual(stop_under_low(1.0, 0.3), 0.65)   # au plus −35 %

    def test_ladder_and_stop_price(self):
        strat = STRAT["repli-confirme"]
        pf = paper.Paper(strat)
        pf.buy("a", {**self.s, "stop_price": 0.8, "volume_h1": 50_000})
        pos = pf.positions["a"]
        liq = 100_000
        self.assertEqual(exit_reason(pos, {"price": 0.85, "liquidity": liq}, strat), None)
        self.assertEqual(exit_reason(pos, {"price": 0.79, "liquidity": liq}, strat), "stop loss")
        t0 = pos["tokens"]
        for price in (1.6, 2.2):
            s = {**self.s, "price": price}
            self.assertEqual(exit_reason(pos, s, strat), "partial")
            pf.handle_exit("a", s, "partial")
        self.assertAlmostEqual(pos["tokens"], t0 * 0.30, places=6)
        self.assertNotEqual(exit_reason(pos, {"price": 2.2, "liquidity": liq}, strat), "partial")
        self.assertEqual(exit_reason(pos, {"price": 2.7, "liquidity": liq}, strat), "take profit")
        self.assertEqual(pf.levels(pos)["sl_mcap"], round(pos["entry_price"] * pos["supply"]))  # stop remonté

    def test_fixed_twin_keeps_stop_under_low(self):
        strat = STRAT["repli-confirme-fixe"]
        pf = paper.Paper(strat)
        pf.buy("a", {**self.s, "stop_price": 0.8})
        pos = pf.positions["a"]
        pf.handle_exit("a", {**self.s, "price": 1.6}, "partial")
        self.assertEqual(exit_reason(pos, {"price": 0.9, "liquidity": 100_000}, strat), None)
        self.assertEqual(exit_reason(pos, {"price": 0.79, "liquidity": 100_000}, strat), "stop loss")

    def test_volume_exit(self):
        strat = STRAT["repli-confirme"]
        pos = {"entry_price": 1.0, "peak_price": 1.0, "entry_liquidity": 100_000,
               "opened_at": time.time() - 2 * 3600, "entry_volume_h1": 100_000}
        self.assertEqual(exit_reason(pos, {"price": 1.0, "liquidity": 100_000, "volume_h1": 20_000}, strat), "volume effondré")
        self.assertIsNone(exit_reason(pos, {"price": 1.0, "liquidity": 100_000, "volume_h1": 50_000}, strat))
        self.assertIsNone(exit_reason(pos, {"price": 1.0, "liquidity": 100_000}, strat))  # contrôle rapide : pas de volume

    def test_pause_after_two_losses(self):
        pf = paper.Paper(STRAT["actuelle"])
        for addr in ("a", "b"):
            pf.buy(addr, {**self.s, "symbol": addr})
            pf.sell(addr, {**self.s, "price": 0.7}, "stop loss")
        self.assertTrue(pf.paused())
        self.assertGreater(pf.paused_until - time.time(), 0)
        self.assertLessEqual(pf.paused_until - time.time(), 24 * 3600)
        twin = paper.Paper(STRAT["actuelle-fixe"])
        for addr in ("a", "b"):
            twin.buy(addr, {**self.s, "symbol": addr})
            twin.sell(addr, {**self.s, "price": 0.7}, "stop loss")
        self.assertFalse(twin.paused())  # le jumeau suit les achats de sa stratégie

    def test_win_resets_streak(self):
        pf = paper.Paper(STRAT["actuelle"])
        for addr, price in (("a", 0.7), ("b", 1.6), ("c", 0.7)):
            pf.buy(addr, {**self.s, "symbol": addr})
            pf.sell(addr, {**self.s, "price": price}, "x")
        self.assertFalse(pf.paused())

    def test_weather_blocks_buys(self):
        from bot import main
        main._weather[:] = [0.0, None]
        with mock.patch.object(main, "best_pairs", return_value={
                "So11111111111111111111111111111111111111112": {"priceChange": {"h1": -3.5, "h24": -1}}}):
            self.assertIn("SOL", main.weather())
        main._weather[:] = [0.0, None]
        with mock.patch.object(main, "best_pairs", return_value={
                "So11111111111111111111111111111111111111112": {"priceChange": {"h1": -1, "h24": 2}}}):
            self.assertIsNone(main.weather())

    def test_old_bots_are_off(self):
        self.assertTrue(STRAT["trencheurs"].get("OFF"))
        self.assertTrue(STRAT["rr-1-10"].get("OFF"))
        self.assertTrue(STRAT["trencheurs-fixe"].get("OFF"))
        pf = paper.Paper(STRAT["trencheurs"])
        self.assertTrue(pf.status(0)["off"])


class SmartWalletsTest(Base):
    def setUp(self):
        super().setUp()
        from bot import wallets
        wallets._db = None
        self.w = wallets

    def test_score(self):
        now = time.time()
        good = [["m%d" % i, 1.0, now - 9 * 3600, r] for i, r in enumerate([0.5, 0.4, 0.35, -0.2, 1.2])]
        self.assertTrue(self.w.score(good)[0])
        bad = [["m%d" % i, 1.0, now - 9 * 3600, r] for i, r in enumerate([0.5, -0.4, -0.5, -0.2, 0.1])]
        self.assertFalse(self.w.score(bad)[0])
        self.assertFalse(self.w.score(good[:3])[0])  # pas assez de coins notés
        same = [["m0", 1.0, now, 0.9]] * 5           # 5 fois le même coin = une seule note
        self.assertEqual(self.w.score(same)[2], 1)
        self.assertFalse(self.w.score(good * 9)[0])  # trop d'achats : un bot

    def test_signal_needs_two_smart_wallets(self):
        now = time.time()
        hist = [["old%d" % i, 1.0, now - 9 * 3600, 0.6] for i in range(5)]
        d = self.w.db()
        d["wallets"] = {"A": list(hist), "B": list(hist), "C": [["x", 1, now - 9 * 3600, -0.9]] * 1}
        self.w.record("A", "NEW", 0.5, now - 600)
        self.assertEqual(self.w.signals(), {})
        self.w.record("C", "NEW", 0.5, now - 300)    # C n'est pas malin
        self.assertEqual(self.w.signals(), {})
        self.w.record("B", "NEW", 0.5, now - 120)
        self.assertEqual(self.w.signals(), {"NEW": 2})

    def test_save_and_prune(self):
        now = time.time()
        d = self.w.db()
        d["wallets"] = {"once": [["a", 1, now - 30 * 3600, None]], "keep": [["a", 1, now - 3600, None]]}
        self.w.save()
        self.w._db = None
        self.assertEqual(set(self.w.db()["wallets"]), {"keep"})

    def test_parse_buy(self):
        from bot import helius
        w = "Wal1"
        tx = {"meta": {"err": None, "fee": 5000, "preBalances": [2_000_000_000, 0], "postBalances": [1_500_000_000, 0],
                       "preTokenBalances": [], "postTokenBalances": [
                           {"owner": w, "mint": "MEME", "uiTokenAmount": {"uiAmount": 1000}}]},
              "transaction": {"message": {"accountKeys": [{"pubkey": w}, {"pubkey": "pool"}]}}}
        self.assertEqual(helius.buys_in_tx(tx, w), [("MEME", 1000)])
        sell = {**tx, "meta": {**tx["meta"], "preBalances": [1_500_000_000, 0], "postBalances": [2_000_000_000, 0],
                               "preTokenBalances": tx["meta"]["postTokenBalances"], "postTokenBalances": []}}
        self.assertEqual(helius.buys_in_tx(sell, w), [])

    def test_smart_entry_filter(self):
        from bot.strategy import smart_reason
        s = {"price": 1, "smart_wallets": 2, "age_min": 60, "mcap": 400_000, "liquidity": 50_000,
             "change_m5": 0, "change_h1": 20}
        self.assertIsNone(smart_reason(s))
        self.assertEqual(smart_reason({**s, "smart_wallets": 1}), "moins de 2 wallets malins")
        self.assertEqual(smart_reason({**s, "change_h1": 300}), "déjà trop monté")
