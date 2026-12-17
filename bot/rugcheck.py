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
