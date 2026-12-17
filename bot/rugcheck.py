"""Contrôle anti-arnaque via l'API publique RugCheck (https://rugcheck.xyz).
Rejette : risques classés 'danger' (holders concentrés, mint/freeze authority...),
score élevé, liquidité non verrouillée. Si l'API ne répond pas, on refuse (prudence)."""
import time
import requests
from . import config as C

_cache = {}


def check(mint):
    """Retourne None si le token passe, sinon la raison du refus."""
    if not C.RUGCHECK:
        return None
    hit = _cache.get(mint)
    if hit and time.time() - hit[0] < C.RUGCHECK_CACHE_MIN * 60:
        return hit[1]
    try:
        r = requests.get(f"https://api.rugcheck.xyz/v1/tokens/{mint}/report/summary", timeout=10)
        r.raise_for_status()
        d = r.json()
    except (requests.RequestException, ValueError):
        return "RugCheck indisponible"  # pas mis en cache : on réessaiera
    dangers = [x["name"] for x in d.get("risks") or [] if x.get("level") == "danger"]
    if dangers:
        reason = "RugCheck : " + ", ".join(sorted(set(dangers)))
    elif (d.get("score_normalised") or 0) > C.RUGCHECK_MAX_SCORE:
        reason = f"RugCheck : score {d.get('score_normalised')}"
    elif (d.get("lpLockedPct") or 0) < C.RUGCHECK_MIN_LP_LOCKED:
        reason = "RugCheck : liquidité non verrouillée"
    else:
        reason = None
    _cache[mint] = (time.time(), reason)
    return reason


_holders = {}


def holders(mint):
    """Répartition des holders (rapport complet RugCheck), hors pools et comptes connus.
    Retourne {"top1", "top10", "dev", "insiders", "danger"} en %, ou None si indisponible."""
    hit = _holders.get(mint)
    if hit and time.time() - hit[0] < C.RUGCHECK_CACHE_MIN * 60:
        return hit[1]
    try:
        r = requests.get(f"https://api.rugcheck.xyz/v1/tokens/{mint}/report", timeout=15)
        r.raise_for_status()
        d = r.json()
    except (requests.RequestException, ValueError):
        return None
    skip = set(d.get("knownAccounts") or {}) | {m.get("pubkey") for m in d.get("markets") or []}
    real = [h for h in d.get("topHolders") or [] if h.get("owner") not in skip and h.get("address") not in skip]
    pcts = sorted((h.get("pct") or 0 for h in real), reverse=True)
    supply = (d.get("token") or {}).get("supply") or 0
    out = {
        "top1": pcts[0] if pcts else 0,
        "top10": sum(pcts[:10]),
        "dev": (d.get("creatorBalance") or 0) / supply * 100 if supply else 0,
        "insiders": sum(h.get("pct") or 0 for h in real if h.get("insider")),
        "danger": sorted({x["name"] for x in d.get("risks") or [] if x.get("level") == "danger"}),
    }
    _holders[mint] = (time.time(), out)
    return out
