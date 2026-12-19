"""Surveillance des wallets malins en temps réel avec Helius (RPC Solana, clé gratuite).

La clé est lue dans la variable d'environnement HELIUS_API_KEY (secret GitHub Actions),
jamais dans le code. Sans clé, ce module ne fait rien.
Offre gratuite : ~1 million de crédits par mois, 1 crédit par appel RPC standard.
On se limite à DAILY_CALLS appels par jour (environ 600 000 par mois)."""
import os
import time
import requests

KEY = os.environ.get("HELIUS_API_KEY", "").strip()
URL = "https://mainnet.helius-rpc.com/"
DAILY_CALLS = 20_000
MAX_WATCH = 12             # wallets surveillés en même temps (les mieux notés)
POLL_S = 180               # chaque wallet est relu toutes les 3 min
MAX_TX_PER_POLL = 5        # transactions décodées par wallet et par relecture
SOL = "So11111111111111111111111111111111111111112"
QUOTES = {SOL, "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v", "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB"}
_session = requests.Session()


def active():
    return bool(KEY)


def _rpc(state, method, params):
    day = time.strftime("%Y-%m-%d", time.gmtime())
    if state.get("day") != day:
        state["day"], state["calls"] = day, 0
    if state["calls"] >= DAILY_CALLS:
        return None
    state["calls"] += 1
    try:
        r = _session.post(URL, params={"api-key": KEY}, timeout=15,
                          json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
        if r.status_code == 429:
            time.sleep(2)
            return None
        r.raise_for_status()
        return r.json().get("result")
    except (requests.RequestException, ValueError) as e:
        print(f"[helius] {type(e).__name__}")  # jamais l'URL : elle contient la clé
        return None


def buys_in_tx(tx, wallet):
    """Tokens achetés par `wallet` dans une transaction (format jsonParsed) : [(mint, nb de tokens)].
    Un achat = le solde d'un token monte pendant que le SOL (ou l'USDC/USDT) du wallet baisse."""
    meta = (tx or {}).get("meta") or {}
    if meta.get("err") is not None:
        return []
    keys = [k["pubkey"] if isinstance(k, dict) else k for k in tx["transaction"]["message"]["accountKeys"]]

    def bal(rows):
        out = {}
        for b in rows or []:
            if b.get("owner") == wallet:
                amt = float((b.get("uiTokenAmount") or {}).get("uiAmount") or 0)
                out[b["mint"]] = out.get(b["mint"], 0) + amt
        return out

    pre, post = bal(meta.get("preTokenBalances")), bal(meta.get("postTokenBalances"))
    paid = False
    if wallet in keys:
        i = keys.index(wallet)
        lam = meta["preBalances"][i] - meta["postBalances"][i]
        paid = lam > meta.get("fee", 0) + 5_000_000  # plus de 0,005 SOL dépensés en plus des frais
    paid = paid or any(post.get(q, 0) < pre.get(q, 0) for q in QUOTES)
    if not paid:
        return []
    return [(m, post[m] - pre.get(m, 0)) for m in post
            if m not in QUOTES and post[m] > pre.get(m, 0)]


def poll(wallets, state):
    """Relit les wallets malins et retourne leurs nouveaux achats : [(wallet, mint, ts)].
    `state` (sauvegardé avec la base des wallets) garde la dernière signature vue par wallet."""
    if not KEY:
        return []
    last = state.setdefault("last_sig", {})
    seen_at = state.setdefault("polled", {})
    found = []
    now = time.time()
    for w in wallets[:MAX_WATCH]:
        if now - seen_at.get(w, 0) < POLL_S:
            continue
        seen_at[w] = now
        opts = {"limit": 20}
        if last.get(w):
            opts["until"] = last[w]
        sigs = _rpc(state, "getSignaturesForAddress", [w, opts])
        if not sigs:
            continue
        first_time = w not in last
        last[w] = sigs[0]["signature"]
        if first_time:  # premier passage : on note seulement où on en est, sans relire l'historique
            continue
        for sg in [s for s in sigs if s.get("err") is None][:MAX_TX_PER_POLL]:
            tx = _rpc(state, "getTransaction", [sg["signature"], {"encoding": "jsonParsed",
                                                                  "maxSupportedTransactionVersion": 0}])
            for mint, _ in buys_in_tx(tx, w):
                found.append((w, mint, (tx or {}).get("blockTime") or int(now)))
    for w in list(last):  # oublie les wallets qui ne sont plus dans la liste
        if w not in wallets[:MAX_WATCH]:
            last.pop(w, None)
            seen_at.pop(w, None)
    return found
