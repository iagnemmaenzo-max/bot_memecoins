"""Wallets malins (vidéos Vladify, gravy, CryptMe) : on repère nous-mêmes les wallets qui achètent
les coins avant qu'ils montent, puis on regarde quand plusieurs d'entre eux achètent le même coin.

1. Repérage (gratuit, GeckoTerminal) : toutes les 10 min, les gros achats (≥ 300 $) sur les pools
   les plus actifs. Chaque achat est noté avec son prix.
2. Note (gratuit, DexScreener) : 6 h après chaque achat, on regarde où en est le prix.
   Un wallet est « malin » s'il a au moins 4 coins notés, au moins la moitié à +30 % ou mieux,
   et un gain médian d'au moins +20 %. Les wallets qui achètent sans arrêt (bots) sont écartés.
3. Signal : au moins 2 wallets malins achètent le même coin en moins d'1 h.
   Les achats viennent du repérage, et de Helius en temps réel si la clé est configurée.

Pas de liste achetée ni de KOL : les vidéos montrent que leurs PnL affichés sont souvent truqués."""
import json
import os
import statistics
import time
from . import config as C
from . import gecko
from . import helius
from .dexscreener import best_pairs

SCAN_EVERY_S = 10 * 60
POOLS_PER_SCAN = 8
RESCAN_POOL_S = 60 * 60
MIN_TRADE_USD = 300
SCORE_AFTER_S = 6 * 3600
EVAL_EVERY_S = 30 * 60
KEEP_S = 4 * 24 * 3600
MIN_SCORED = 4
MIN_WIN_RATE = 0.5
WIN_AT = 0.30
MIN_MEDIAN = 0.20
MAX_BUYS = 40              # plus de 40 achats notés en 4 jours : sans doute un bot
SIGNAL_WINDOW_S = 60 * 60
SIGNAL_MIN_WALLETS = 2

_db = None


def path():
    return os.path.join(C.DATA_DIR, "wallets.json")


def db():
    global _db
    if _db is None:
        try:
            with open(path()) as f:
                _db = json.load(f)
        except (OSError, ValueError):
            _db = {}
        _db.setdefault("wallets", {})   # wallet -> [[mint, prix, ts, gain ou null], ...]
        _db.setdefault("pools", {})     # pool -> dernier repérage
        _db.setdefault("live", [])      # achats vus par Helius : [[wallet, mint, ts], ...]
        _db.setdefault("helius", {})
        _db.setdefault("last_scan", 0)
        _db.setdefault("last_eval", 0)
    return _db


def save():
    if _db is None:
        return
    prune()
    with open(path(), "w") as f:
        json.dump(_db, f, separators=(",", ":"), sort_keys=True)


def record(wallet, mint, price, ts):
    buys = db()["wallets"].setdefault(wallet, [])
    if any(b[0] == mint and abs(b[2] - ts) < 3600 for b in buys):
        return  # le même coin racheté dans l'heure : un seul achat
    buys.append([mint, float(f"{price:.6g}") if price else None, int(ts), None])


def scan(pools):
    """Repérage : gros achats sur les pools les plus actifs (snapshots GeckoTerminal)."""
    d = db()
    now = time.time()
    if now - d["last_scan"] < SCAN_EVERY_S:
        return
    d["last_scan"] = now
    todo = [p for p in sorted(pools, key=lambda p: -p.get("volume_h1", 0))
            if now - d["pools"].get(p["pair"], 0) > RESCAN_POOL_S][:POOLS_PER_SCAN]
    for p in todo:
        d["pools"][p["pair"]] = now
        for t in gecko.trades(p["pair"], MIN_TRADE_USD):
            if t["kind"] == "buy" and t["mint"] == p["mint"] and t["price"] > 0:
                record(t["wallet"], t["mint"], t["price"], t["ts"])


def evaluate():
    """Note les achats vieux de plus de 6 h : gain entre le prix d'achat et le prix actuel."""
    d = db()
    now = time.time()
    if now - d["last_eval"] < EVAL_EVERY_S:
        return
    d["last_eval"] = now
    todo = {b[0] for buys in d["wallets"].values() for b in buys
            if b[3] is None and b[1] and now - b[2] >= SCORE_AFTER_S}
    if not todo:
        return
    prices = {}
    for m, p in best_pairs(C.CHAIN, sorted(todo)).items():
        try:
            prices[m] = float(p.get("priceUsd") or 0)
        except (TypeError, ValueError):
            pass
    if not prices:
        return  # DexScreener indisponible : on réessaiera
    for buys in d["wallets"].values():
        for b in buys:
            if b[3] is None and b[1] and now - b[2] >= SCORE_AFTER_S and b[0] in todo:
                if b[0] in prices:
                    b[3] = round(prices[b[0]] / b[1] - 1, 3)
                elif now - b[2] > 24 * 3600:
                    b[3] = -1.0  # disparu de DexScreener depuis plus d'un jour : coin mort


def score(buys):
    """(est malin, gain médian, nb de coins notés)."""
    if len(buys) > MAX_BUYS:
        return False, 0, 0
    best = {}
    for m, _, _, r in buys:  # un coin = une note (son meilleur achat), pour ne pas compter 5 fois le même
        if r is not None:
            best[m] = max(best.get(m, -1), r)
    rs = list(best.values())
    if len(rs) < MIN_SCORED:
        return False, 0, len(rs)
    med = statistics.median(rs)
    wins = sum(r >= WIN_AT for r in rs) / len(rs)
    return wins >= MIN_WIN_RATE and med >= MIN_MEDIAN, med, len(rs)


def smart():
    """Wallets malins, du mieux noté au moins bien noté."""
    out = []
    for w, buys in db()["wallets"].items():
        ok, med, n = score(buys)
        if ok:
            out.append((med, n, w))
    return [w for _, _, w in sorted(out, reverse=True)]


def signals():
    """Coins achetés par au moins 2 wallets malins dans la dernière heure : {mint: nb de wallets}."""
    d = db()
    now = time.time()
    good = set(smart())
    who = {}
    for w in good:
        for m, _, ts, _ in d["wallets"].get(w, []):
            if now - ts <= SIGNAL_WINDOW_S:
                who.setdefault(m, set()).add(w)
    for w, m, ts in d["live"]:
        if w in good and now - ts <= SIGNAL_WINDOW_S:
            who.setdefault(m, set()).add(w)
    return {m: len(ws) for m, ws in who.items() if len(ws) >= SIGNAL_MIN_WALLETS}


def watch():
    """Helius : relit les wallets malins et garde leurs nouveaux achats."""
    d = db()
    for w, m, ts in helius.poll(smart(), d["helius"]):
        d["live"].append([w, m, int(ts)])
        record(w, m, None, ts)  # sans prix : compte pour les signaux, pas pour la note


def prune():
    d = db()
    now = time.time()
    for w in list(d["wallets"]):
        buys = [b for b in d["wallets"][w] if now - b[2] < KEEP_S]
        # un seul coin acheté depuis plus d'un jour : pas assez pour le juger un jour, on oublie
        if not buys or (len({b[0] for b in buys}) == 1 and now - buys[0][2] > 24 * 3600):
            del d["wallets"][w]
        else:
            d["wallets"][w] = buys
    d["pools"] = {p: t for p, t in d["pools"].items() if now - t < RESCAN_POOL_S * 2}
    d["live"] = [x for x in d["live"] if now - x[2] < SIGNAL_WINDOW_S * 3]


def summary():
    d = db()
    return {"tracked": len(d["wallets"]), "smart": len(smart()), "helius": helius.active(),
            "helius_calls_today": d["helius"].get("calls", 0)}
