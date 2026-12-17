"""Reconstitue les market caps des anciens trades (ceux d'avant le suivi des MC).

- L'adresse du token vient de l'historique Git de data/ (branche paper-data), où chaque
  état du portefeuille est enregistré avec les positions ouvertes.
- Les prix d'achat, de vente et le plus haut viennent des bougies 1 minute de GeckoTerminal.
- La market cap = prix x supply (supply = market cap actuelle / prix actuel, DexScreener).
Les lignes reconstituées sont marquées source=reconstitué ; en cas d'échec, source=introuvable.
Lancer à la main : python -m bot.backfill"""
import calendar
import json
import subprocess
import time
import requests
from . import config as C
import os
from .paper import read_trades, write_trades, price_impact, strategy_dir

GT = "https://api.geckoterminal.com/api/v2/networks/solana"


def _ts(s):
    return calendar.timegm(time.strptime(s, "%Y-%m-%d %H:%M"))


def positions_from_history():
    """Toutes les positions vues dans l'historique Git de data/ : {(symbol): [infos...]}."""
    found = {}
    # avant les stratégies en parallèle, l'état était à la racine de data/
    for path in ("state.json", "strategies/actuelle/state.json"):
        try:
            revs = subprocess.run(["git", "-C", C.DATA_DIR, "log", "--format=%H", "--", path],
                                  capture_output=True, text=True, timeout=60).stdout.split()
        except (OSError, subprocess.SubprocessError):
            return found
        for rev in revs:
            out = subprocess.run(["git", "-C", C.DATA_DIR, "show", f"{rev}:{path}"],
                                 capture_output=True, text=True).stdout
            try:
                st = json.loads(out)
            except ValueError:
                continue
            for mint, p in st.get("positions", {}).items():
                found.setdefault(p["symbol"], {})[mint] = p
    return found


def _get(url):
    for attempt in range(3):
        r = requests.get(url, timeout=15, headers={"accept": "application/json"})
        if r.status_code == 429:
            time.sleep(15 * (attempt + 1))
            continue
        r.raise_for_status()
        return r.json()
    raise RuntimeError("rate limit")


def candles(pair, start, end):
    """Bougies 1 min [ts, o, h, l, c, v] couvrant start..end."""
    limit = min(1000, int((end - start) / 60) + 10)
    d = _get(f"{GT}/pools/{pair}/ohlcv/minute?aggregate=1&limit={limit}&before_timestamp={int(end) + 120}&currency=usd")
    time.sleep(2.5)  # GeckoTerminal : 30 requêtes/min max
    return sorted(d["data"]["attributes"]["ohlcv_list"])


def price_at(cs, ts):
    before = [c for c in cs if c[0] <= ts]
    return (before[-1] if before else cs[0])[4]


def fill(row, history):
    opened_guess = _ts(row["date"]) - int(float(row["minutes"])) * 60
    mint = row.get("mint")
    pos = None
    if not mint:
        cands = history.get(row["symbol"], {})
        best = min(cands.items(), key=lambda kv: abs(kv[1]["opened_at"] - opened_guess), default=None)
        if not best or abs(best[1]["opened_at"] - opened_guess) > 15 * 60:
            return False
        mint, pos = best
    tok = _get(f"https://api.dexscreener.com/tokens/v1/{C.CHAIN}/{mint}")
    if not tok:
        return False
    pair = max(tok, key=lambda p: (p.get("liquidity") or {}).get("usd") or 0)
    now_price = float(pair.get("priceUsd") or 0)
    mcap_now = pair.get("marketCap") or pair.get("fdv") or 0
    if not now_price or not mcap_now:
        return False
    supply = mcap_now / now_price
    opened = pos["opened_at"] if pos else opened_guess
    closed = _ts(row["date"])
    cs = candles(pair["pairAddress"], opened, closed)
    if not cs:
        return False
    held = [c for c in cs if opened - 60 <= c[0] <= closed]
    entry, exit_ = price_at(cs, opened), price_at(cs, closed)
    if pos:
        # prix exacts vus par le bot : on retire le slippage simulé du prix payé,
        # et on remonte au prix de vente depuis le montant récupéré
        liq = pos["entry_liquidity"]
        entry = pos["entry_price"] / (1 + price_impact(C.POSITION_USD, liq) + C.EXTRA_SLIPPAGE_PCT)
        if row["reason"] != "RUG":
            after_slip = (float(row["proceeds"]) + C.FIXED_FEE_USD) / (1 - C.FEE_PCT)
            gross = after_slip
            for _ in range(5):  # le slippage dépend du montant brut : on itère
                gross = after_slip / (1 - price_impact(gross, liq) - C.EXTRA_SLIPPAGE_PCT)
            exit_ = gross / pos["tokens"]
    peak = max([c[2] for c in held] + [entry, exit_])
    row.update({
        "mint": mint, "pair": pair["pairAddress"], "opened": time.strftime("%Y-%m-%d %H:%M", time.gmtime(opened)),
        "entry_price": f"{entry:.10g}", "exit_price": f"{exit_:.10g}",
        "entry_mcap": round(entry * supply), "exit_mcap": round(exit_ * supply), "peak_mcap": round(peak * supply),
        "entry_liquidity": round(pos["entry_liquidity"]) if pos else "",
        "source": "reconstitué",
    })
    return True


def run():
    """Seuls les trades de « actuelle » peuvent être antérieurs au suivi des MC."""
    path = os.path.join(strategy_dir("actuelle"), "trades.csv")
    rows = read_trades(path)
    todo = [r for r in rows if not r.get("source")]
    if not todo:
        if rows:
            write_trades(rows, path)  # migration éventuelle des colonnes
        return 0
    history = positions_from_history()
    done = 0
    for r in todo:
        try:
            ok = fill(r, history)
        except (requests.RequestException, RuntimeError, KeyError, ValueError) as e:
            print(f"[backfill] {r['symbol']}: {e!r}")
            continue  # erreur réseau : on retentera au prochain démarrage
        r["source"] = r.get("source") or ("reconstitué" if ok else "introuvable")
        done += ok
        print(f"[backfill] {r['symbol']}: {'MC reconstituées' if ok else 'introuvable'}")
    write_trades(rows, path)
    return done


if __name__ == "__main__":
    print(f"{run()} trade(s) complété(s)")
