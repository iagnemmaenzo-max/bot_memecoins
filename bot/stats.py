"""Bilan des trades simulés.  Lancer : python -m bot.stats"""
import csv
import os
from .paper import TRADES


def main():
    if not os.path.exists(TRADES):
        print("Aucun trade clôturé pour l'instant.")
        return
    with open(TRADES) as f:
        rows = list(csv.DictReader(f))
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
    print("\nPar motif de sortie :")
    for k, v in sorted(reasons.items()):
        print(f"  {k:<14} {len(v):>3} trades  {sum(v):+.2f}$")


if __name__ == "__main__":
    main()
