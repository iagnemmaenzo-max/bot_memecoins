"""Source « migrations » : les tokens pump.fun qui viennent de migrer sur PumpSwap.

Les flux DexScreener que lit le bot d'origine (boosts, profils) sont des mises en avant
payées par les créateurs des tokens. Ici on part plutôt de ce qui se passe vraiment :
les pools PumpSwap les plus actifs (par volume et par nombre de transactions), via l'API
publique de GeckoTerminal (sans clé, ~30 requêtes/min : on espace les appels)."""
import calendar
import time
import requests

BASE = "https://api.geckoterminal.com/api/v2/networks/solana"
SCAN_EVERY_S = 120         # la liste des migrations change lentement
OHLCV_CACHE_S = 15 * 60
_last_call = 0.0
_scan = (0.0, [])
_ohlcv = {}


def _get(path):
    """GET avec espacement (2,2 s mini entre deux appels) et une relance si limite atteinte."""
    global _last_call
    for attempt in range(2):
        wait = 2.2 - (time.time() - _last_call)
        if wait > 0:
            time.sleep(wait)
        _last_call = time.time()
        r = requests.get(BASE + path, timeout=15, headers={"accept": "application/json"})
        if r.status_code == 429:
            time.sleep(20)
            continue
        r.raise_for_status()
        return r.json()
    raise requests.RequestException("GeckoTerminal : limite de requêtes")


def _f(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def snapshot(pool):
    """Même format que strategy.snapshot (DexScreener), plus quelques champs en plus."""
    a = pool["attributes"]
    tx = a.get("transactions") or {}
    h1, m5, h24 = tx.get("h1") or {}, tx.get("m5") or {}, tx.get("h24") or {}
    vol = a.get("volume_usd") or {}
    chg = a.get("price_change_percentage") or {}
    created = a.get("pool_created_at")
    age = (time.time() - calendar.timegm(time.strptime(created, "%Y-%m-%dT%H:%M:%SZ"))) / 60 if created else 0
    mint = pool["relationships"]["base_token"]["data"]["id"].split("_", 1)[1]
    pair = a.get("address") or pool["id"].split("_", 1)[1]
    fdv = _f(a.get("fdv_usd"))
    return {
        "symbol": (a.get("name") or "?").split(" / ")[0][:20],
        "mint": mint,
        "pair": pair,
        "mcap": _f(a.get("market_cap_usd")) or fdv,
        "dex": "pumpswap",
        "url": f"https://dexscreener.com/solana/{pair}",
        "price": _f(a.get("base_token_price_usd")),
        "liquidity": _f(a.get("reserve_in_usd")),
        "volume_h1": _f(vol.get("h1")),
        "volume_h24": _f(vol.get("h24")),
        "change_h1": _f(chg.get("h1")),
        "change_m5": _f(chg.get("m5")),
        "txns_h1": h1.get("buys", 0) + h1.get("sells", 0),
        "buys_m5": m5.get("buys", 0),
        "sells_m5": m5.get("sells", 0),
        "buyers_h1": h1.get("buyers", 0),
        "buyers_h24": h24.get("buyers", 0),
        "fdv": fdv,
        "age_min": age,
    }


def migrated_pools():
    """Snapshots des pools PumpSwap les plus actifs (mis en cache SCAN_EVERY_S)."""
    global _scan
    if time.time() - _scan[0] < SCAN_EVERY_S:
        return _scan[1]
    seen = {}
    lists = [
        "/trending_pools?duration=5m&page=1",   # ce qui bouge maintenant : migrations fraîches
        "/trending_pools?duration=5m&page=2",
        "/dexes/pumpswap/pools?page=1&sort=h24_volume_usd_desc",  # plus anciens, pour « repli »
        "/dexes/pumpswap/pools?page=1&sort=h24_tx_count_desc",
    ]
    for path in lists:
        try:
            d = _get(path)
        except requests.RequestException as e:
            print(f"[gecko] {e!r}")
            continue
        for p in d.get("data") or []:
            dex = (((p.get("relationships") or {}).get("dex") or {}).get("data") or {}).get("id")
            if dex and dex != "pumpswap":
                continue
            try:
                s = snapshot(p)
            except (KeyError, ValueError, IndexError):
                continue
            seen.setdefault(s["mint"], s)
    _scan = (time.time(), list(seen.values()))
    return _scan[1]


def highest_price(pair, hours=48):
    """Plus haut prix (bougies 1 h) sur les `hours` dernières heures, ou None si indisponible."""
    hit = _ohlcv.get(pair)
    if hit and time.time() - hit[0] < OHLCV_CACHE_S:
        return hit[1]
    try:
        d = _get(f"/pools/{pair}/ohlcv/hour?aggregate=1&limit={hours}&currency=usd")
        candles = d["data"]["attributes"]["ohlcv_list"]
        high = max(c[2] for c in candles) if candles else None
    except (requests.RequestException, KeyError, ValueError, TypeError):
        return None  # pas mis en cache : on réessaiera
    _ohlcv[pair] = (time.time(), high)
    return high
