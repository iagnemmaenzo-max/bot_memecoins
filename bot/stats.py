"""Bilan des trades simulés, par stratégie.  Lancer : python -m bot.stats"""
import os
from .paper import read_trades, strategy_dir
from .strategies import STRATEGIES


def summary(name, rows):
    print(f"\n== {name} ==")
    if not rows:
        print("Aucun trade clôturé pour l'instant.")
        return
    pnls = [float(r["pnl"]) for r in rows]
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p <= 0]
    print(f"Trades clôturés : {len(pnls)}")
    print(f"Gagnants        : {len(wins)} ({len(wins) / len(pnls):.0%})")
    print(f"PnL total       : {sum(pnls):+.2f}$")
    if wins:
        print(f"Gain moyen      : {sum(wins) / len(wins):+.2f}$")
    if losses:
        print(f"Perte moyenne   : {sum(losses) / len(losses):+.2f}$")
    reasons = {}
    for r in rows:
        reasons.setdefault(r["reason"], []).append(float(r["pnl"]))
    print("Par motif de sortie :")
    for k, v in sorted(reasons.items()):
        print(f"  {k:<20} {len(v):>3} trades  {sum(v):+.2f}$")


def main():
    for s in STRATEGIES:
        summary(s["name"], read_trades(os.path.join(strategy_dir(s["id"]), "trades.csv")))


if __name__ == "__main__":
    main()
