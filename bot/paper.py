"""Portefeuille fictif : simule les achats/ventes avec frais et slippage réalistes."""
import csv
import json
import os
import time
from . import config as C

STATE = os.path.join(C.DATA_DIR, "state.json")
TRADES = os.path.join(C.DATA_DIR, "trades.csv")


def price_impact(size_usd, liquidity_usd):
    """Pool à produit constant : la moitié de la liquidité est côté SOL/USDC.
    Acheter pour `size` dans une réserve R décale le prix d'environ size/(R+size)."""
    reserve = max(liquidity_usd / 2, 1)
    return size_usd / (reserve + size_usd)


class Paper:
    def __init__(self):
        os.makedirs(C.DATA_DIR, exist_ok=True)
        if os.path.exists(STATE):
            with open(STATE) as f:
                st = json.load(f)
        else:
            st = {"balance": C.START_BALANCE_USD, "positions": {}, "seen": []}
        self.balance = st["balance"]
        self.positions = st["positions"]
        self.seen = set(st["seen"])  # tokens déjà tradés : on n'y revient pas

    def save(self):
        with open(STATE, "w") as f:
            json.dump({"balance": self.balance, "positions": self.positions,
                       "seen": sorted(self.seen)}, f, indent=2)

    def buy(self, addr, s):
        size = C.POSITION_USD
        if self.balance < size + C.FIXED_FEE_USD:
            return False
        slip = price_impact(size, s["liquidity"]) + C.EXTRA_SLIPPAGE_PCT
        fill = s["price"] * (1 + slip)
        invested = size * (1 - C.FEE_PCT)
        self.balance -= size + C.FIXED_FEE_USD
        self.positions[addr] = {
            "symbol": s["symbol"], "url": s["url"], "opened_at": time.time(),
            "entry_price": fill, "peak_price": fill, "tokens": invested / fill,
            "cost": size + C.FIXED_FEE_USD, "entry_liquidity": s["liquidity"],
        }
        self.seen.add(addr)
        print(f"  ACHAT  {s['symbol']:<12} {size:.2f}$ @ {fill:.8g} (slippage {slip:.1%})")
        return True

    def sell(self, addr, s, reason):
        pos = self.positions.pop(addr)
        gross = pos["tokens"] * s["price"]
        if reason == "RUG":
            gross *= 0.1  # en vrai on revend rarement quelque chose après un rug
        slip = price_impact(gross, max(s["liquidity"], 1)) + C.EXTRA_SLIPPAGE_PCT
        proceeds = max(gross * (1 - slip) * (1 - C.FEE_PCT) - C.FIXED_FEE_USD, 0)
        self.balance += proceeds
        pnl = proceeds - pos["cost"]
        held = (time.time() - pos["opened_at"]) / 60
        print(f"  VENTE  {pos['symbol']:<12} {reason:<13} PnL {pnl:+.2f}$ ({pnl / pos['cost']:+.1%}) après {held:.0f} min")
        new = not os.path.exists(TRADES)
        with open(TRADES, "a", newline="") as f:
            w = csv.writer(f)
            if new:
                w.writerow(["date", "symbol", "reason", "cost", "proceeds", "pnl", "minutes", "url"])
            w.writerow([time.strftime("%Y-%m-%d %H:%M"), pos["symbol"], reason,
                        round(pos["cost"], 2), round(proceeds, 2), round(pnl, 2), round(held), pos["url"]])

    def equity(self, prices):
        open_value = sum(p["tokens"] * prices.get(a, p["entry_price"]) for a, p in self.positions.items())
        return self.balance + open_value
