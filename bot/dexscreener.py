"""Client minimal pour l'API publique DexScreener (gratuite, sans clé)."""
import time
import requests

BASE = "https://api.dexscreener.com"
_session = requests.Session()


def _get(path):
    for attempt in range(3):
        try:
            r = _session.get(BASE + path, timeout=15)
            if r.status_code == 429:  # rate limit
                time.sleep(5 * (attempt + 1))
                continue
            r.raise_for_status()
            return r.json()
        except requests.RequestException as e:
            print(f"[api] erreur {e}, nouvel essai")
            time.sleep(2 * (attempt + 1))
    return []


def latest_token_addresses(chain):
    """Tokens qui viennent de créer/mettre à jour leur profil (souvent des lancements)."""
    seen = []
    for path in ("/token-profiles/latest/v1", "/token-boosts/latest/v1", "/token-boosts/top/v1"):
        for item in _get(path) or []:
            if item.get("chainId") == chain and item["tokenAddress"] not in seen:
                seen.append(item["tokenAddress"])
    return seen


def best_pairs(chain, addresses):
    """Pour chaque token, la paire la plus liquide. Retourne {adresse_token: paire}."""
    out = {}
    for i in range(0, len(addresses), 30):  # l'API accepte 30 adresses max
        chunk = ",".join(addresses[i:i + 30])
        for p in _get(f"/tokens/v1/{chain}/{chunk}") or []:
            addr = p["baseToken"]["address"]
            liq = (p.get("liquidity") or {}).get("usd") or 0
            cur = out.get(addr)
            if cur is None or liq > ((cur.get("liquidity") or {}).get("usd") or 0):
                out[addr] = p
    return out
