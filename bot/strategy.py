"""Règles d'entrée et de sortie. C'est le seul fichier à modifier pour tester une idée."""
import time
from . import config as C
from .strategies import param


def snapshot(pair):
    """Extrait les chiffres utiles d'une paire DexScreener."""
    txns = pair.get("txns") or {}
    txm5 = txns.get("m5") or {}
    txh1 = txns.get("h1") or {}
    created = pair.get("pairCreatedAt") or 0
    return {
        "symbol": pair["baseToken"]["symbol"],
        "mint": pair["baseToken"]["address"],
        "pair": pair.get("pairAddress"),
        "mcap": pair.get("marketCap") or pair.get("fdv") or 0,
        "dex": pair.get("dexId"),
        "url": pair.get("url"),
        "price": float(pair.get("priceUsd") or 0),
        "liquidity": (pair.get("liquidity") or {}).get("usd") or 0,
        "volume_h1": (pair.get("volume") or {}).get("h1") or 0,
        "change_h1": (pair.get("priceChange") or {}).get("h1") or 0,
        "change_m5": (pair.get("priceChange") or {}).get("m5") or 0,
        "txns_h1": txh1.get("buys", 0) + txh1.get("sells", 0),
        "buys_m5": txm5.get("buys", 0),
        "sells_m5": txm5.get("sells", 0),
        "fdv": pair.get("fdv") or 0,
        "age_min": (time.time() * 1000 - created) / 60000 if created else 0,
    }


def entry_reason(s, strat=None):
    """Retourne None si on entre, sinon la raison du refus."""
    if s["price"] <= 0:
        return "pas de prix"
    if s["liquidity"] < C.MIN_LIQUIDITY_USD:
        return "liquidité trop faible (ou encore sur la bonding curve)"
    if not (C.MIN_AGE_MIN <= s["age_min"] <= C.MAX_AGE_MIN):
        return "âge hors plage"
    if s["volume_h1"] < C.MIN_VOLUME_H1_USD:
        return "volume trop faible"
    if s["fdv"] > C.MAX_FDV_USD:
        return "FDV trop haute"
    if not (C.MIN_CHANGE_H1_PCT <= s["change_h1"] <= C.MAX_CHANGE_H1_PCT):
        return "variation 1h hors plage"
    if s["txns_h1"] < C.MIN_TXNS_H1:
        return "trop peu de transactions"
    if s["change_m5"] < C.MIN_CHANGE_M5_PCT:
        return "en baisse sur 5 min"
    ratio = s["buys_m5"] / max(s["sells_m5"], 1)
    if ratio < C.MIN_BUY_SELL_RATIO_M5:
        return "pression vendeuse"
    lo, hi = param(strat, "MIN_MCAP_USD", 0), param(strat, "MAX_MCAP_USD", 0)
    if lo and s.get("mcap", 0) < lo:
        return "market cap trop basse"
    if hi and s.get("mcap", 0) > hi:
        return "market cap trop haute"
    return None


def exit_reason(pos, s, strat=None):
    """Retourne la raison de sortie, "partial" pour une vente partielle, ou None pour garder."""
    if s["liquidity"] < pos["entry_liquidity"] * C.RUG_LIQUIDITY_DROP:
        return "RUG"
    change = s["price"] / pos["entry_price"] - 1
    partial = param(strat, "PARTIAL_TP_PCT", 0)
    if partial and not pos.get("partial_done") and change >= partial:
        return "partial"
    if change >= param(strat, "TAKE_PROFIT_PCT"):
        return "take profit"
    if pos.get("partial_done"):
        if s["price"] <= pos["entry_price"]:
            return "stop au prix d'achat"
    elif change <= -param(strat, "STOP_LOSS_PCT"):
        return "stop loss"
    if s["price"] <= pos["peak_price"] * (1 - param(strat, "TRAILING_PCT")) and pos["peak_price"] > pos["entry_price"]:
        return "trailing stop"
    if (time.time() - pos["opened_at"]) / 60 >= param(strat, "MAX_HOLD_MIN"):
        return "durée max"
    return None
