"""Règles d'entrée et de sortie. C'est le seul fichier à modifier pour tester une idée."""
import time
from . import config as C
from .strategies import param, TRENCH, DIP, CONF, SMART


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
    """Retourne None si on entre, sinon la raison du refus.
    Ne regarde que les chiffres de marché : les holders sont vérifiés à part (holders_reason)."""
    kind = (strat or {}).get("ENTRY")
    if kind == "trencheurs":
        return trench_reason(s)
    if kind == "repli":
        return dip_reason(s)
    if kind == "confirme":
        return confirm_reason(s)
    if kind == "malins":
        return smart_reason(s)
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


def _fake_volume(s, max_per_buyer):
    return s.get("volume_h1", 0) / max(s.get("buyers_h1", 0), 1) > max_per_buyer


def trench_reason(s):
    t = TRENCH
    if s["price"] <= 0:
        return "pas de prix"
    if s["age_min"] > t["MAX_AGE_MIN"]:
        return "migré depuis plus de 3 h"
    if s["liquidity"] < t["MIN_LIQUIDITY_USD"]:
        return "liquidité trop faible"
    if not (t["MIN_MCAP_USD"] <= s["mcap"] <= t["MAX_MCAP_USD"]):
        return "market cap hors plage"
    if s.get("buyers_h1", 0) < t["MIN_BUYERS_H1"]:
        return "trop peu d'acheteurs"
    if _fake_volume(s, t["MAX_VOLUME_PER_BUYER"]):
        return "volume fabriqué (peu d'acheteurs)"
    if s.get("volume_h24", 0) < s["mcap"] * t["MIN_VOLUME_TO_MCAP"]:
        return "volume inférieur à la market cap"
    if s["change_m5"] < 0:
        return "en baisse sur 5 min"
    return None


def dip_reason(s):
    d = DIP
    if s["price"] <= 0:
        return "pas de prix"
    if not (d["MIN_AGE_MIN"] <= s["age_min"] <= d["MAX_AGE_MIN"]):
        return "âge hors plage"
    if s["mcap"] < d["MIN_MCAP_USD"]:
        return "market cap trop basse"
    if s["liquidity"] < d["MIN_LIQUIDITY_USD"]:
        return "liquidité trop faible"
    if s["volume_h1"] < d["MIN_VOLUME_H1"] or s.get("buyers_h1", 0) < d["MIN_BUYERS_H1"]:
        return "plus assez d'activité"
    if _fake_volume(s, d["MAX_VOLUME_PER_BUYER"]):
        return "volume fabriqué (peu d'acheteurs)"
    high = s.get("high")
    if not high:
        return "plus haut inconnu"
    drawdown = 1 - s["price"] / high
    if drawdown < d["MIN_DRAWDOWN"]:
        return "pas assez retombé"
    if drawdown > d["MAX_DRAWDOWN"]:
        return "trop retombé (narratif mort ?)"
    if s["change_m5"] < 0:
        return "encore en chute sur 5 min"
    return None


def confirm_reason(s):
    """Filtre de marché du « repli confirmé ». Les bougies sont vérifiées à part (confirmation),
    seulement si ce filtre passe, car chaque appel GeckoTerminal compte."""
    d = CONF
    if s["price"] <= 0:
        return "pas de prix"
    if not (d["MIN_AGE_MIN"] <= s["age_min"] <= d["MAX_AGE_MIN"]):
        return "âge hors plage"
    if not (d["MIN_MCAP_USD"] <= s["mcap"] <= d["MAX_MCAP_USD"]):
        return "market cap hors plage"
    if s["liquidity"] < d["MIN_LIQUIDITY_USD"]:
        return "liquidité trop faible"
    if s["volume_h1"] < d["MIN_VOLUME_H1"] or s.get("buyers_h1", 0) < d["MIN_BUYERS_H1"]:
        return "plus assez d'activité"
    if _fake_volume(s, d["MAX_VOLUME_PER_BUYER"]):
        return "volume fabriqué (peu d'acheteurs)"
    return None


def smart_reason(s):
    """Filtre de marché des « wallets malins » (le signal lui-même vient de bot/wallets.py)."""
    d = SMART
    if s["price"] <= 0:
        return "pas de prix"
    if s.get("smart_wallets", 0) < 2:
        return "moins de 2 wallets malins"
    if s["age_min"] < d["MIN_AGE_MIN"]:
        return "trop récent"
    if not (d["MIN_MCAP_USD"] <= s["mcap"] <= d["MAX_MCAP_USD"]):
        return "market cap hors plage"
    if s["liquidity"] < d["MIN_LIQUIDITY_USD"]:
        return "liquidité trop faible"
    if s["change_m5"] < d["MIN_CHANGE_M5_PCT"]:
        return "en chute sur 5 min"
    if s["change_h1"] > d["MAX_CHANGE_H1_PCT"]:
        return "déjà trop monté"
    return None


def _green(c):
    return c[4] > c[1]


def _red(c):
    return c[4] < c[1]


def confirmation(cs, high, price):
    """Règle de CHOP sur des bougies fermées [ts, o, h, l, c, v] (de la plus ancienne à la plus récente).
    Retourne (raison du refus ou None, creux du repli)."""
    d = CONF
    if not high or not cs or len(cs) < d["RED_WINDOW"] + 2:
        return "historique de prix insuffisant", None
    last, prev = cs[-1], cs[-2]
    if _green(last) and _green(prev):
        k = 2                                   # deux bougies vertes
    elif _green(last) and _red(prev) and abs(last[4] - last[1]) >= 0.5 * abs(prev[4] - prev[1]):
        k = 1                                   # une verte au moins moitié aussi grande que la rouge
    else:
        return "pas encore de bougies vertes", None
    window = cs[-(k + d["RED_WINDOW"]):-k]
    if sum(_red(c) for c in window) < d["MIN_RED"]:
        return "pas assez de bougies rouges avant", None
    low = min(c[3] for c in cs[-(k + d["RED_WINDOW"]):])
    if low <= 0:
        return "historique de prix insuffisant", None
    dip = 1 - low / high
    if dip < d["MIN_DIP"]:
        return "repli trop faible (moins de 40 %)", low
    if dip > d["MAX_DIP"]:
        return "trop retombé (plus de 80 %)", low
    if price / low - 1 > d["MAX_ABOVE_LOW"]:
        return "déjà trop remonté depuis le creux", low
    return None, low


def stop_under_low(price, low):
    """Stop 5 % sous le creux, borné entre −12 % et −35 % du prix d'achat."""
    d = CONF
    pct = 1 - low * (1 - d["STOP_UNDER_LOW"]) / price
    pct = min(max(pct, d["MIN_STOP"]), d["MAX_STOP"])
    return price * (1 - pct)


def holders_reason(h):
    """Contrôles des vidéos sur la répartition des holders (rapport RugCheck)."""
    t = TRENCH
    if h is None:
        return "RugCheck indisponible"
    if h["danger"]:
        return "RugCheck : " + ", ".join(h["danger"])
    if h["top1"] > t["MAX_TOP1_PCT"]:
        return "un holder a plus de 5 %"
    if h["top10"] > t["MAX_TOP10_PCT"]:
        return "top 10 holders au-dessus de 35 %"
    if h["dev"] > t["MAX_DEV_PCT"]:
        return "le créateur garde plus de 5 %"
    if h["insiders"] > t["MAX_INSIDERS_PCT"]:
        return "trop d'insiders"
    return None


def stop_price(pos, strat=None):
    """Niveau du stop loss : sous le creux si la stratégie l'a fixé à l'achat, sinon −STOP_LOSS_PCT."""
    return pos.get("stop_price") or pos["entry_price"] * (1 - param(strat, "STOP_LOSS_PCT"))


def exit_reason(pos, s, strat=None):
    """Retourne la raison de sortie, "partial" pour une vente partielle, ou None pour garder."""
    if (s["liquidity"] < pos["entry_liquidity"] * C.RUG_LIQUIDITY_DROP
            and s["price"] <= pos["entry_price"] * (1 - C.RUG_PRICE_DROP)):
        return "RUG"
    change = s["price"] / pos["entry_price"] - 1
    ladder = param(strat, "LADDER")
    if ladder:  # vente par paliers : [[gain, part des tokens d'origine], ...]
        k = pos.get("ladder_done", 0)
        if k < len(ladder) and change >= ladder[k][0]:
            return "partial"
    else:
        partial = param(strat, "PARTIAL_TP_PCT", 0)
        if partial and not pos.get("partial_done") and change >= partial:
            return "partial"
    if change >= param(strat, "TAKE_PROFIT_PCT"):
        return "take profit"
    if pos.get("target_price") and s["price"] >= pos["target_price"]:
        return "retour vers le plus haut"
    if pos.get("partial_done") and param(strat, "BREAKEVEN_STOP", True):
        if s["price"] <= pos["entry_price"]:
            return "stop au prix d'achat"
    elif s["price"] <= stop_price(pos, strat):
        return "stop loss"
    if s["price"] <= pos["peak_price"] * (1 - param(strat, "TRAILING_PCT")) and pos["peak_price"] > pos["entry_price"]:
        return "trailing stop"
    held = (time.time() - pos["opened_at"]) / 60
    vol_exit = param(strat, "VOLUME_EXIT", 0)
    if (vol_exit and held >= 60 and s.get("volume_h1") is not None and pos.get("entry_volume_h1")
            and s["volume_h1"] < pos["entry_volume_h1"] * vol_exit):
        return "volume effondré"
    if held >= param(strat, "MAX_HOLD_MIN"):
        return "durée max"
    return None
