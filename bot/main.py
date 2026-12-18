"""Boucle principale du bot en paper trading.  Lancer : python -m bot.main
Les stratégies de bot/strategies.py tournent en parallèle sur les mêmes tokens,
chacune avec son propre portefeuille fictif."""
import json
import os
import shutil
import time
from . import config as C
from . import rugcheck
from . import jupiter
from . import gecko
from .strategies import DIP
from .dexscreener import latest_token_addresses, best_pairs
from .paper import Paper, write_status, strategy_dir, CHECKS
from .strategies import STRATEGIES
from .strategy import snapshot, entry_reason, exit_reason, holders_reason


def migrate():
    """Ancienne version (une seule stratégie) : ses fichiers deviennent ceux de « actuelle »."""
    dest = strategy_dir("actuelle")
    os.makedirs(dest, exist_ok=True)
    for name in ("state.json", "trades.csv"):
        old = os.path.join(C.DATA_DIR, name)
        if os.path.exists(old) and not os.path.exists(os.path.join(dest, name)):
            shutil.move(old, os.path.join(dest, name))


def reset():
    """Remise à zéro demandée par config.RESET_ID : archive les portefeuilles et repart à 1000 $."""
    mark = os.path.join(C.DATA_DIR, "reset.json")
    done = None
    if os.path.exists(mark):
        with open(mark) as f:
            done = json.load(f).get("id")
    if done == C.RESET_ID:
        return
    archive = os.path.join(C.DATA_DIR, "archive", C.RESET_ID)
    os.makedirs(archive, exist_ok=True)
    for name in ("strategies", "compare.json"):
        old = os.path.join(C.DATA_DIR, name)
        if os.path.exists(old):
            shutil.move(old, os.path.join(archive, name))
    with open(mark, "w") as f:
        json.dump({"id": C.RESET_ID, "at": int(time.time())}, f)
    print(f"Portefeuilles remis à zéro ({C.RESET_ID}), ancien historique dans {archive}")


def compare_start():
    """Date de départ du comparatif, fixée au premier lancement multi-stratégies."""
    path = os.path.join(C.DATA_DIR, "compare.json")
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f)["start"]
    start = time.time()
    with open(path, "w") as f:
        json.dump({"start": start}, f)
    return start


def fast_check(books, start):
    """Toutes les 3 s : prix temps réel des positions ouvertes, pour ne pas rater un take profit.
    La liquidité (détection de rug) reste vérifiée par le tour complet toutes les 30 s."""
    mints = {a for b in books for a in b.positions}
    if not mints:
        return
    live = jupiter.prices(mints)
    CHECKS["fast"] += 1
    CHECKS["asked"] += len(mints)
    CHECKS["priced"] += len(live)
    changed = False
    for b in books:
        sold = False
        for addr, pos in list(b.positions.items()):
            price = live.get(addr)
            if not price:
                continue
            s = {"price": price, "liquidity": pos.get("last_liquidity", pos["entry_liquidity"])}
            pos["last_price"] = price
            pos["peak_price"] = max(pos["peak_price"], price)
            b.track(pos, price)
            reason = exit_reason(pos, s, b.strat)
            if reason and reason != "RUG":
                sold |= b.handle_exit(addr, s, reason)
        if sold:
            b.save()
            changed = True
    if changed:
        write_status(books, start)


def align_with_dexscreener(snaps):
    """Prix et liquidité des migrations relus sur DexScreener, la source qui suit ensuite la position.
    GeckoTerminal compte la liquidité autrement (environ 3 fois plus sur PumpSwap) : mélanger les deux
    sources faisait croire à un rug dès la première minute."""
    pairs = best_pairs(C.CHAIN, [s["mint"] for s in snaps])
    out = []
    for s in snaps:
        p = pairs.get(s["mint"])
        if p is None:
            continue  # pas encore indexé par DexScreener : on ne pourrait pas suivre la position
        d = snapshot(p)
        out.append({**s, "price": d["price"] or s["price"], "liquidity": d["liquidity"],
                    "pair": p.get("pairAddress") or s["pair"]})
    return out


def with_high(s):
    """Ajoute le plus haut des dernières 48 h, seulement si le reste du filtre « repli » passe
    (chaque appel GeckoTerminal compte : ~30 par minute au maximum)."""
    s = {**s, "high": s["price"] * 2}  # plus haut fictif pour tester les autres critères d'abord
    if entry_reason(s, {"ENTRY": "repli"}) is not None:
        return {**s, "high": None}
    high = gecko.highest_price(s["pair"])
    out = {**s, "high": high}
    if high:
        out["target_price"] = high * DIP["TARGET_OF_HIGH"]
    return out


def tick(books, start, verbose=False):
    # 1. Mettre à jour les positions ouvertes (une seule requête pour toutes les stratégies)
    pairs = best_pairs(C.CHAIN, list({a for b in books for a in b.positions}))
    for b in books:
        for addr, pos in list(b.positions.items()):
            pair = pairs.get(addr)
            if pair is None:  # paire disparue : on traite comme un rug
                b.sell(addr, {"price": 0, "liquidity": 0}, "RUG")
                continue
            s = snapshot(pair)
            pos["last_price"] = s["price"]
            pos["last_liquidity"] = s["liquidity"]
            pos["peak_price"] = max(pos["peak_price"], s["price"])
            b.track(pos, s["price"])
            b.handle_exit(addr, s, exit_reason(pos, s, b.strat))

    # 2. Chercher de nouvelles entrées : chaque stratégie lit sa source, puis décide pour elle
    sources = {}
    dex_books = [b for b in books if b.p("SOURCE", "dexscreener") == "dexscreener" and not b.strat.get("TWIN")]
    if dex_books:
        candidates = [a for a in latest_token_addresses(C.CHAIN) if any(a not in b.seen for b in dex_books)]
        sources["dexscreener"] = [snapshot(p) for p in best_pairs(C.CHAIN, candidates).values()]
    if any(b.p("SOURCE") == "migrations" for b in books):
        sources["migrations"] = align_with_dexscreener(gecko.migrated_pools())
    rug, hold = {}, {}  # RugCheck une seule fois par token
    names = {}  # un même nom plusieurs fois dans les migrations du moment = série de clones
    for s in sources.get("migrations", []):
        n = s["symbol"].strip().lower()
        names[n] = names.get(n, 0) + 1
    bought = {}  # achats du tick par stratégie, recopiés par les jumeaux « stop fixe »
    for b in books:
        if b.strat.get("TWIN"):
            continue
        for s in sources.get(b.p("SOURCE", "dexscreener"), []):
            addr = s["mint"]
            if addr in b.seen or len(b.positions) >= C.MAX_OPEN_POSITIONS:
                continue
            if b.strat.get("ENTRY") == "repli":
                s = with_high(s)
            name = s["symbol"].strip().lower()
            dup = names.get(name, 0) > 1 and b.p("SOURCE") == "migrations"
            refus = "clone d'un token déjà vu" if name in b.seen_names or dup else None
            refus = refus or entry_reason(s, b.strat)
            if refus is None:
                if b.strat.get("ENTRY"):  # stratégies des vidéos : contrôle des holders
                    if addr not in hold:
                        hold[addr] = holders_reason(rugcheck.holders(addr))
                    refus = hold[addr]
                else:
                    if addr not in rug:
                        rug[addr] = rugcheck.check(addr)
                    refus = rug[addr]
            if refus is None:
                if b.buy(addr, s):
                    bought.setdefault(b.strat["id"], []).append((addr, s))
            else:
                key = refus.split(" (")[0] if not refus.startswith("volume fabriqué") else refus
                b.rejects[key] = b.rejects.get(key, 0) + 1
                if verbose:
                    print(f"  [{b.strat['id']}] ignoré {s['symbol']:<12} {refus}")

    for b in books:
        for addr, s in bought.get(b.strat.get("TWIN"), []):
            if addr not in b.seen and len(b.positions) < C.MAX_OPEN_POSITIONS:
                b.buy(addr, s)

    for b in books:
        b.record()
        b.save()
    write_status(books, start)
    print(f"[{time.strftime('%H:%M:%S')}] " + " | ".join(
        f"{b.strat['id']} {b.equity():.2f}$ ({len(b.positions)} pos.)" for b in books))


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", help="un seul tour puis arrêt")
    ap.add_argument("--minutes", type=float, default=0, help="s'arrêter après N minutes (0 = jamais)")
    ap.add_argument("-v", "--verbose", action="store_true", help="affiche les tokens refusés")
    args = ap.parse_args()
    os.makedirs(C.DATA_DIR, exist_ok=True)
    migrate()
    reset()
    start = compare_start()
    books = [Paper(s) for s in STRATEGIES]
    try:
        from . import backfill
        backfill.run()  # complète les MC des anciens trades (une fois)
    except Exception as e:
        print(f"[backfill] ignoré : {e!r}")
    end = time.time() + args.minutes * 60 if args.minutes else None
    print(f"Paper trading {C.CHAIN} - {len(books)} stratégies - argent FICTIF - Ctrl+C pour arrêter")
    next_full = 0
    while True:
        try:
            if time.time() >= next_full:
                tick(books, start, args.verbose)
                next_full = time.time() + C.POLL_SECONDS
            else:
                fast_check(books, start)
        except Exception as e:  # une erreur réseau ne doit pas tuer le bot
            print(f"[erreur] {e!r}")
        if args.once or (end and time.time() + C.FAST_SECONDS > end):
            break
        time.sleep(C.FAST_SECONDS)


if __name__ == "__main__":
    main()
