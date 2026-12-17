"""Boucle principale du bot en paper trading.  Lancer : python -m bot.main"""
import time
from . import config as C
from .dexscreener import latest_token_addresses, best_pairs
from .paper import Paper
from .strategy import snapshot, entry_reason, exit_reason


def tick(pf, verbose=False):
    # 1. Mettre à jour les positions ouvertes
    pairs = best_pairs(C.CHAIN, list(pf.positions))
    prices = {}
    for addr, pos in list(pf.positions.items()):
        pair = pairs.get(addr)
        if pair is None:  # paire disparue : on traite comme un rug
            s = {"price": 0, "liquidity": 0}
            pf.sell(addr, s, "RUG")
            continue
        s = snapshot(pair)
        prices[addr] = s["price"]
        pos["peak_price"] = max(pos["peak_price"], s["price"])
        reason = exit_reason(pos, s)
        if reason:
            pf.sell(addr, s, reason)

    # 2. Chercher de nouvelles entrées
    candidates = [a for a in latest_token_addresses(C.CHAIN) if a not in pf.seen]
    for addr, pair in best_pairs(C.CHAIN, candidates).items():
        if len(pf.positions) >= C.MAX_OPEN_POSITIONS:
            break
        s = snapshot(pair)
        refus = entry_reason(s)
        if refus is None:
            pf.buy(addr, s)
        elif verbose:
            print(f"  ignoré {s['symbol']:<12} {refus}")

    pf.save()
    print(f"[{time.strftime('%H:%M:%S')}] cash {pf.balance:.2f}$ | "
          f"positions {len(pf.positions)} | valeur totale ~{pf.equity(prices):.2f}$")


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", help="un seul tour puis arrêt")
    ap.add_argument("-v", "--verbose", action="store_true", help="affiche les tokens refusés")
    args = ap.parse_args()
    pf = Paper()
    print(f"Paper trading {C.CHAIN} - argent FICTIF - Ctrl+C pour arrêter")
    while True:
        tick(pf, args.verbose)
        if args.once:
            break
        time.sleep(C.POLL_SECONDS)


if __name__ == "__main__":
    main()
