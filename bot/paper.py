"""Portefeuille fictif : simule les achats/ventes avec frais et slippage réalistes."""
import csv
import json
import os
import time
from . import config as C

STATE = os.path.join(C.DATA_DIR, "state.json")
TRADES = os.path.join(C.DATA_DIR, "trades.csv")
STATUS = os.path.join(C.DATA_DIR, "status.json")
FIELDS = ["date", "symbol", "reason", "cost", "proceeds", "pnl", "minutes", "url"]


def price_impact(size_usd, liquidity_usd):
    """Pool à produit constant : la moitié de la liquidité est côté SOL/USDC.
    Acheter pour `size` dans une réserve R décale le prix d'environ size/(R+size)."""
    reserve = max(liquidity_usd / 2, 1)
    return size_usd / (reserve + size_usd)


class Paper:
    def __init__(self):
        os.makedirs(C.DATA_DIR, exist_ok=True)
        st = {}
        if os.path.exists(STATE):
            with open(STATE) as f:
                st = json.load(f)
        self.balance = st.get("balance", C.START_BALANCE_USD)
        self.positions = st.get("positions", {})
        self.seen = set(st.get("seen", []))  # tokens déjà tradés : on n'y revient pas
        self.fees_paid = st.get("fees_paid", 0.0)
        self.slippage_paid = st.get("slippage_paid", 0.0)
        self.history = st.get("history", [])  # [[timestamp, valeur totale], ...]
        self.started_at = st.get("started_at", time.time())
        self.rejects = st.get("rejects", {})  # pourquoi les tokens sont refusés

    def save(self):
        with open(STATE, "w") as f:
            json.dump({"balance": self.balance, "positions": self.positions,
                       "seen": sorted(self.seen), "fees_paid": self.fees_paid,
                       "slippage_paid": self.slippage_paid, "history": self.history,
                       "started_at": self.started_at, "rejects": self.rejects}, f)

    def buy(self, addr, s):
        size = C.POSITION_USD
        if self.balance < size + C.FIXED_FEE_USD:
            return False
        slip = price_impact(size, s["liquidity"]) + C.EXTRA_SLIPPAGE_PCT
        fill = s["price"] * (1 + slip)
        invested = size * (1 - C.FEE_PCT)
        self.balance -= size + C.FIXED_FEE_USD
        self.fees_paid += size * C.FEE_PCT + C.FIXED_FEE_USD
        self.slippage_paid += invested * slip / (1 + slip)
        self.positions[addr] = {
            "symbol": s["symbol"], "url": s["url"], "opened_at": time.time(),
            "entry_price": fill, "peak_price": fill, "last_price": s["price"],
            "tokens": invested / fill, "cost": size + C.FIXED_FEE_USD,
            "entry_liquidity": s["liquidity"],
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
        after_slip = gross * (1 - slip)
        proceeds = max(after_slip * (1 - C.FEE_PCT) - C.FIXED_FEE_USD, 0)
        self.slippage_paid += gross - after_slip
        self.fees_paid += after_slip * C.FEE_PCT + C.FIXED_FEE_USD
        self.balance += proceeds
        pnl = proceeds - pos["cost"]
        held = (time.time() - pos["opened_at"]) / 60
        print(f"  VENTE  {pos['symbol']:<12} {reason:<13} PnL {pnl:+.2f}$ ({pnl / pos['cost']:+.1%}) après {held:.0f} min")
        new = not os.path.exists(TRADES)
        with open(TRADES, "a", newline="") as f:
            w = csv.writer(f)
            if new:
                w.writerow(FIELDS)
            w.writerow([time.strftime("%Y-%m-%d %H:%M", time.gmtime()), pos["symbol"], reason,
                        round(pos["cost"], 2), round(proceeds, 2), round(pnl, 2), round(held), pos["url"]])

    def equity(self):
        return self.balance + sum(p["tokens"] * p["last_price"] for p in self.positions.values())

    def record(self):
        self.history.append([int(time.time()), round(self.equity(), 2)])
        self.history = self.history[-C.HISTORY_POINTS:]

    def write_status(self, rejects):
        """Fichier lu par le tableau de bord (docs/index.html)."""
        trades = []
        if os.path.exists(TRADES):
            with open(TRADES) as f:
                trades = list(csv.DictReader(f))
        pnls = [float(t["pnl"]) for t in trades]
        status = {
            "updated_at": int(time.time()),
            "started_at": int(self.started_at),
            "chain": C.CHAIN,
            "start_balance": C.START_BALANCE_USD,
            "cash": round(self.balance, 2),
            "equity": round(self.equity(), 2),
            "fees_paid": round(self.fees_paid, 2),
            "slippage_paid": round(self.slippage_paid, 2),
            "stats": {
                "trades": len(pnls),
                "wins": sum(p > 0 for p in pnls),
                "pnl": round(sum(pnls), 2),
                "best": max(pnls, default=0),
                "worst": min(pnls, default=0),
            },
            "positions": [
                {"symbol": p["symbol"], "url": p["url"], "cost": p["cost"],
                 "value": round(p["tokens"] * p["last_price"], 2),
                 "change": round(p["last_price"] / p["entry_price"] - 1, 4),
                 "minutes": round((time.time() - p["opened_at"]) / 60)}
                for p in self.positions.values()
            ],
            "trades": trades[-100:][::-1],
            "rejects": rejects,
            "history": self.history,
            "rules": {
                "position": C.POSITION_USD, "tp": C.TAKE_PROFIT_PCT, "sl": C.STOP_LOSS_PCT,
                "trailing": C.TRAILING_PCT, "max_hold": C.MAX_HOLD_MIN,
                "fee": C.FEE_PCT, "min_liquidity": C.MIN_LIQUIDITY_USD,
            },
        }
        with open(STATUS, "w") as f:
            json.dump(status, f)
