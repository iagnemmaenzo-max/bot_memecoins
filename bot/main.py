"""Boucle principale du bot en paper trading.  Lancer : python -m bot.main"""
import time
from . import config as C
from . import rugcheck
from . import jupiter
from .dexscreener import latest_token_addresses, best_pairs
from .paper import Paper
from .strategy import snapshot, entry_reason, exit_reason


def fast_check(pf):
    """Toutes les 3 s : prix temps réel des positions ouvertes, pour ne pas rater un take profit.
    La liquidité (détection de rug) reste vérifiée par le tour complet toutes les 30 s."""
    if not pf.positions:
        return
    live = jupiter.prices(pf.positions)
    sold = False
    for addr, pos in list(pf.positions.items()):
        price = live.get(addr)
        if not price:
            continue
        s = {"price": price, "liquidity": pos.get("last_liquidity", pos["entry_liquidity"])}
        pos["last_price"] = price
        pos["peak_price"] = max(pos["peak_price"], price)
        reason = exit_reason(pos, s)
        if reason and reason != "RUG":
            pf.sell(addr, s, reason)
            sold = True
    if sold:
        pf.save()
        pf.write_status(dict(sorted(pf.rejects.items(), key=lambda kv: -kv[1])[:12]))


def tick(pf, verbose=False):
    # 1. Mettre à jour les positions ouvertes
    pairs = best_pairs(C.CHAIN, list(pf.positions))
    for addr, pos in list(pf.positions.items()):
        pair = pairs.get(addr)
        if pair is None:  # paire disparue : on traite comme un rug
            pf.sell(addr, {"price": 0, "liquidity": 0}, "RUG")
            continue
        s = snapshot(pair)
        pos["last_price"] = s["price"]
        pos["last_liquidity"] = s["liquidity"]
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
        refus = entry_reason(s) or rugcheck.check(addr)  # RugCheck seulement si le reste passe
        if refus is None:
            pf.buy(addr, s)
        else:
            key = refus.split(" (")[0]
            pf.rejects[key] = pf.rejects.get(key, 0) + 1
            if verbose:
                print(f"  ignoré {s['symbol']:<12} {refus}")

    pf.record()
    pf.save()
    pf.write_status(dict(sorted(pf.rejects.items(), key=lambda kv: -kv[1])[:12]))
    print(f"[{time.strftime('%H:%M:%S')}] cash {pf.balance:.2f}$ | "
          f"positions {len(pf.positions)} | valeur totale {pf.equity():.2f}$")


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", help="un seul tour puis arrêt")
    ap.add_argument("--minutes", type=float, default=0, help="s'arrêter après N minutes (0 = jamais)")
    ap.add_argument("-v", "--verbose", action="store_true", help="affiche les tokens refusés")
    args = ap.parse_args()
    pf = Paper()
    try:
        from . import backfill
        backfill.run()  # complète les MC des anciens trades (une fois)
    except Exception as e:
        print(f"[backfill] ignoré : {e!r}")
    end = time.time() + args.minutes * 60 if args.minutes else None
    print(f"Paper trading {C.CHAIN} - argent FICTIF - Ctrl+C pour arrêter")
    next_full = 0
    while True:
        try:
            if time.time() >= next_full:
                tick(pf, args.verbose)
                next_full = time.time() + C.POLL_SECONDS
            else:
                fast_check(pf)
        except Exception as e:  # une erreur réseau ne doit pas tuer le bot
            print(f"[erreur] {e!r}")
        if args.once or (end and time.time() + C.FAST_SECONDS > end):
            break
        time.sleep(C.FAST_SECONDS)


if __name__ == "__main__":
    main()
