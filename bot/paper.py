"""Portefeuille fictif : simule les achats/ventes avec frais et slippage réalistes.
Un portefeuille par stratégie, chacun dans data/strategies/<id>/."""
import csv
import json
import os
import shutil
import time
from . import config as C
from .strategies import param

FIELDS = ["date", "symbol", "reason", "cost", "proceeds", "pnl", "minutes", "url",
          "mint", "pair", "opened", "entry_price", "exit_price", "entry_mcap", "exit_mcap", "peak_mcap",
          "entry_liquidity", "exit_liquidity", "partial_mcap", "source",
          "tp_mcap", "sl_mcap", "trail_mcap", "target_mcap", "trailing_pct"]


def read_trades(path):
    if not os.path.exists(path):
        return []
    with open(path) as f:
        return list(csv.DictReader(f))


def write_trades(rows, path):
    """Réécrit tout le fichier (sert aussi à migrer les anciennes colonnes)."""
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in FIELDS})


def fmt_time(ts):
    return time.strftime("%Y-%m-%d %H:%M", time.gmtime(ts))


def price_impact(size_usd, liquidity_usd):
    """Pool à produit constant : la moitié de la liquidité est côté SOL/USDC.
    Acheter pour `size` dans une réserve R décale le prix d'environ size/(R+size)."""
    reserve = max(liquidity_usd / 2, 1)
    return size_usd / (reserve + size_usd)


def strategy_dir(strat_id):
    return os.path.join(C.DATA_DIR, "strategies", strat_id)


class Paper:
    def __init__(self, strat=None):
        self.strat = strat or {"id": "actuelle", "name": "Actuelle", "desc": ""}
        self.dir = strategy_dir(self.strat["id"])
        self.state_path = os.path.join(self.dir, "state.json")
        self.trades_path = os.path.join(self.dir, "trades.csv")
        os.makedirs(self.dir, exist_ok=True)
        st = {}
        if os.path.exists(self.state_path):
            with open(self.state_path) as f:
                st = json.load(f)
        reset_id = self.strat.get("RESET")
        if reset_id and st.get("reset") != reset_id:  # remise à zéro de cette stratégie seule
            archive = os.path.join(C.DATA_DIR, "archive", reset_id, self.strat["id"])
            if os.path.exists(self.dir) and os.listdir(self.dir):
                os.makedirs(os.path.dirname(archive), exist_ok=True)
                shutil.move(self.dir, archive)
                os.makedirs(self.dir, exist_ok=True)
            st = {}
        self.reset_id = reset_id
        self.balance = st.get("balance", C.START_BALANCE_USD)
        self.positions = st.get("positions", {})
        self.seen = set(st.get("seen", []))  # tokens déjà tradés : on n'y revient pas
        self.seen_names = set(st.get("seen_names", []))  # noms déjà tradés : un même nom relancé = clone
        self.fees_paid = st.get("fees_paid", 0.0)
        self.slippage_paid = st.get("slippage_paid", 0.0)
        self.history = st.get("history", [])  # [[timestamp, valeur totale], ...]
        self.started_at = st.get("started_at", time.time())
        self.rejects = st.get("rejects", {})  # pourquoi les tokens sont refusés
        self.loss_streak = st.get("loss_streak", 0)    # pertes d'affilée
        self.paused_until = st.get("paused_until", 0)  # pause après une série de pertes

    def p(self, key, default=None):
        return param(self.strat, key, default)

    def save(self):
        with open(self.state_path, "w") as f:
            json.dump({"balance": self.balance, "positions": self.positions,
                       "seen": sorted(self.seen), "seen_names": sorted(self.seen_names), "fees_paid": self.fees_paid,
                       "slippage_paid": self.slippage_paid, "history": self.history,
                       "started_at": self.started_at, "rejects": self.rejects, "reset": self.reset_id,
                       "loss_streak": self.loss_streak, "paused_until": self.paused_until}, f)

    def paused(self):
        return time.time() < self.paused_until

    def reject(self, key):
        self.rejects[key] = self.rejects.get(key, 0) + 1

    def _streak(self, pnl):
        """Règle de James Wang : après LOSS_STREAK_PAUSE pertes d'affilée, plus d'achat jusqu'au lendemain.
        Les jumeaux « stop fixe » suivent les achats de leur stratégie : la pause ne vaut que pour elle."""
        from .strategies import LOSS_STREAK_PAUSE
        if self.strat.get("TWIN"):
            return
        self.loss_streak = self.loss_streak + 1 if pnl < 0 else 0
        if self.loss_streak >= LOSS_STREAK_PAUSE:
            import calendar
            now = time.gmtime()
            self.paused_until = calendar.timegm((now.tm_year, now.tm_mon, now.tm_mday + 1, 0, 0, 0))
            self.loss_streak = 0
            print(f"  [{self.strat['id']}] PAUSE jusqu'à demain 00:00 UTC ({LOSS_STREAK_PAUSE} pertes d'affilée)")

    def buy(self, addr, s):
        size = C.POSITION_USD
        if self.balance < size + C.FIXED_FEE_USD:
            return False
        slip = price_impact(size, s["liquidity"]) + C.EXTRA_SLIPPAGE_PCT
        fill = s["price"] * (1 + slip)
        invested = size * (1 - C.FEE_PCT)
        self.balance -= size + C.FIXED_FEE_USD
        self.fees_paid += size * C.FEE_PCT + C.FIXED_FEE_USD
        self.slippage_paid += invested * slip / (1 + slip)
        self.positions[addr] = {
            "symbol": s["symbol"], "url": s["url"], "opened_at": time.time(),
            "entry_price": fill, "peak_price": fill, "last_price": s["price"],
            "tokens": invested / fill, "cost": size + C.FIXED_FEE_USD,
            "entry_liquidity": s["liquidity"], "last_liquidity": s["liquidity"],
            "mint": addr, "pair": s.get("pair"), "market_entry_price": s["price"],
            # supply = mcap / prix : permet de convertir n'importe quel prix en market cap
            "supply": (s.get("mcap") or 0) / s["price"] if s["price"] else 0,
            "entry_mcap": s.get("mcap") or 0,
            "realized": 0.0,  # déjà encaissé par une vente partielle
            "tokens0": invested / fill,  # pour les ventes par paliers (part des tokens d'origine)
            "entry_volume_h1": s.get("dex_volume_h1", s.get("volume_h1")) or 0,
        }
        if s.get("stop_price"):  # stratégie « repli confirmé » : stop sous le creux du repli
            self.positions[addr]["stop_price"] = s["stop_price"]
        if s.get("target_price"):  # stratégie « repli » : vendre près de l'ancien plus haut
            self.positions[addr]["target_price"] = s["target_price"]
        self.seen.add(addr)
        self.seen_names.add(s["symbol"].strip().lower())
        print(f"  [{self.strat['id']}] ACHAT  {s['symbol']:<12} {size:.2f}$ @ {fill:.8g} (slippage {slip:.1%})")
        return True

    def _execute_sale(self, tokens, s, rug=False):
        """Vend `tokens` au prix de s, frais et slippage compris. Retourne le montant encaissé."""
        gross = tokens * s["price"]  # au vrai prix : l'impact sur une liquidité retirée fait le reste
        slip = price_impact(gross, max(s["liquidity"], 1)) + C.EXTRA_SLIPPAGE_PCT
        after_slip = gross * (1 - slip)
        proceeds = max(after_slip * (1 - C.FEE_PCT) - C.FIXED_FEE_USD, 0)
        self.slippage_paid += gross - after_slip
        self.fees_paid += after_slip * C.FEE_PCT + C.FIXED_FEE_USD
        self.balance += proceeds
        return proceeds

    def track(self, pos, price):
        """Garde un point de prix toutes les PATH_EVERY_S secondes, pour rejouer SL/TP/trailing plus tard."""
        path = pos.setdefault("path", [])
        now = time.time()
        if not path or now - path[-1][0] >= C.PATH_EVERY_S:
            path.append([round(now), price])
            if len(path) > 2000:
                del path[1:len(path) - 1999]

    def sell_part(self, addr, s):
        """Vente partielle (stratégie « vente en deux fois »)."""
        pos = self.positions[addr]
        ladder = self.p("LADDER")
        if ladder:  # paliers : une part des tokens achetés au départ
            k = pos.get("ladder_done", 0)
            part = min(pos["tokens"], pos.get("tokens0", pos["tokens"]) * ladder[k][1])
            pos["ladder_done"] = k + 1
        else:
            part = pos["tokens"] * self.p("PARTIAL_FRACTION", 0.5)
        got = self._execute_sale(part, s)
        pos["tokens"] -= part
        pos["realized"] = pos.get("realized", 0) + got
        if not pos.get("partial_done"):
            pos["partial_mcap"] = s["price"] * pos.get("supply", 0)
        pos["partial_done"] = True
        print(f"  [{self.strat['id']}] VENTE PARTIELLE {pos['symbol']:<12} +{got:.2f}$")

    def levels(self, pos):
        """Niveaux de sortie de la position, en market cap : take profit, stop loss, trailing, objectif."""
        sup = pos.get("supply") or 0
        e = pos["entry_price"]
        trail = self.p("TRAILING_PCT")
        if pos.get("partial_done") and self.p("BREAKEVEN_STOP", True):
            sl = e  # après la vente partielle : stop remonté au prix d'achat
        else:
            sl = pos.get("stop_price") or e * (1 - self.p("STOP_LOSS_PCT"))
        return {
            "tp_mcap": round(e * (1 + self.p("TAKE_PROFIT_PCT")) * sup),
            "sl_mcap": round(sl * sup),
            # trailing : actif seulement une fois au-dessus du prix d'achat
            "trail_mcap": round(pos["peak_price"] * (1 - trail) * sup) if trail < 1 and pos["peak_price"] > e else 0,
            "target_mcap": round(pos["target_price"] * sup) if pos.get("target_price") else 0,
            "trailing_pct": trail if trail < 1 else 0,
        }

    def sell(self, addr, s, reason):
        pos = self.positions.pop(addr)
        self.track(pos, s["price"])
        with open(os.path.join(os.path.dirname(self.trades_path), "paths.jsonl"), "a") as f:
            f.write(json.dumps({"mint": addr, "symbol": pos["symbol"], "reason": reason,
                                "entry": pos["entry_price"], "path": pos.get("path", [])}) + "\n")
        proceeds = self._execute_sale(pos["tokens"], s, rug=(reason == "RUG")) + pos.get("realized", 0)
        pnl = proceeds - pos["cost"]
        self._streak(pnl)
        held = (time.time() - pos["opened_at"]) / 60
        print(f"  [{self.strat['id']}] VENTE  {pos['symbol']:<12} {reason:<13} PnL {pnl:+.2f}$ ({pnl / pos['cost']:+.1%}) après {held:.0f} min")
        supply = pos.get("supply") or 0
        peak_market = max(pos["peak_price"], s["price"])
        rows = read_trades(self.trades_path)
        rows.append({
            "date": fmt_time(time.time()), "symbol": pos["symbol"], "reason": reason,
            "cost": round(pos["cost"], 2), "proceeds": round(proceeds, 2), "pnl": round(pnl, 2),
            "minutes": round(held), "url": pos["url"], "mint": pos.get("mint", addr), "pair": pos.get("pair", ""),
            "opened": fmt_time(pos["opened_at"]),
            "entry_price": f"{pos.get('market_entry_price', pos['entry_price']):.10g}", "exit_price": f"{s['price']:.10g}",
            "entry_mcap": round(pos.get("entry_mcap", 0)), "exit_mcap": round(s["price"] * supply),
            "peak_mcap": round(peak_market * supply),
            "entry_liquidity": round(pos["entry_liquidity"]), "exit_liquidity": round(s["liquidity"]),
            "partial_mcap": round(pos["partial_mcap"]) if pos.get("partial_mcap") else "",
            "source": "live",
            **self.levels({**pos, "peak_price": max(pos["peak_price"], s["price"])}),
        })
        write_trades(rows, self.trades_path)

    def handle_exit(self, addr, s, reason):
        """Applique une décision de exit_reason. Retourne True si quelque chose a été vendu."""
        if not reason:
            return False
        if reason == "partial":
            self.sell_part(addr, s)
        else:
            self.sell(addr, s, reason)
        return True

    def equity(self):
        return self.balance + sum(p["tokens"] * p["last_price"] for p in self.positions.values())

    def record(self):
        self.history.append([int(time.time()), round(self.equity(), 2)])
        self.history = self.history[-C.HISTORY_POINTS:]

    def min_liquidity(self):
        from .strategies import TRENCH, DIP, CONF, SMART
        return {"trencheurs": TRENCH, "repli": DIP, "confirme": CONF, "malins": SMART}.get(self.p("ENTRY", ""), {}).get("MIN_LIQUIDITY_USD", C.MIN_LIQUIDITY_USD)

    def status(self, compare_start):
        """Résumé lu par le tableau de bord (docs/index.html)."""
        trades = read_trades(self.trades_path)
        pnls = [float(t["pnl"]) for t in trades]
        # comparatif : seulement ce qui a été ouvert depuis le lancement des stratégies en parallèle
        since = fmt_time(compare_start)
        cmp_trades = [float(t["pnl"]) for t in trades if (t.get("opened") or t["date"]) >= since]
        open_pnl = sum(p["tokens"] * p["last_price"] + p.get("realized", 0) - p["cost"]
                       for p in self.positions.values() if p["opened_at"] >= compare_start)
        return {
            "id": self.strat["id"], "name": self.strat["name"], "short": self.strat.get("short", self.strat["name"]), "desc": self.strat.get("desc", ""),
            "started_at": int(self.started_at),
            "off": bool(self.strat.get("OFF")),
            "paused_until": int(self.paused_until) if self.paused() else 0,
            "start_balance": C.START_BALANCE_USD,
            "cash": round(self.balance, 2),
            "equity": round(self.equity(), 2),
            "fees_paid": round(self.fees_paid, 2),
            "slippage_paid": round(self.slippage_paid, 2),
            "stats": {
                "trades": len(pnls),
                "wins": sum(p > 0 for p in pnls),
                "pnl": round(sum(pnls), 2),
                "best": max(pnls, default=0),
                "worst": min(pnls, default=0),
            },
            "compare": {
                "trades": len(cmp_trades), "wins": sum(p > 0 for p in cmp_trades),
                "pnl": round(sum(cmp_trades), 2), "open_pnl": round(open_pnl, 2),
                "open": sum(1 for p in self.positions.values() if p["opened_at"] >= compare_start),
            },
            "positions": [
                {"symbol": p["symbol"], "url": p["url"], "cost": p["cost"], "mint": p.get("mint", a), "pair": p.get("pair", ""),
                 "opened": fmt_time(p["opened_at"]), "entry_mcap": round(p.get("entry_mcap", 0)),
                 "mcap": round(p["last_price"] * p.get("supply", 0)),
                 "peak_mcap": round(p["peak_price"] * p.get("supply", 0)),
                 "partial_mcap": round(p["partial_mcap"]) if p.get("partial_mcap") else 0,
                 "realized": round(p.get("realized", 0), 2),
                 "liquidity": round(p.get("last_liquidity", p["entry_liquidity"])),
                 "value": round(p["tokens"] * p["last_price"] + p.get("realized", 0), 2),
                 "change": round(p["last_price"] / p["entry_price"] - 1, 4),
                 "minutes": round((time.time() - p["opened_at"]) / 60), **self.levels(p)}
                for a, p in self.positions.items()
            ],
            "trades": trades[-100:][::-1],
            "rejects": dict(sorted(self.rejects.items(), key=lambda kv: -kv[1])[:12]),
            "history": self.history,
            "rules": {
                "position": C.POSITION_USD, "tp": self.p("TAKE_PROFIT_PCT"), "sl": self.p("STOP_LOSS_PCT"),
                "trailing": self.p("TRAILING_PCT"), "max_hold": self.p("MAX_HOLD_MIN"),
                "fee": C.FEE_PCT, "min_liquidity": self.min_liquidity(),
                "partial_tp": self.p("PARTIAL_TP_PCT", 0), "partial_fraction": self.p("PARTIAL_FRACTION", 0),
                "min_mcap": self.p("MIN_MCAP_USD", 0), "max_mcap": self.p("MAX_MCAP_USD", 0),
                "source": self.p("SOURCE", "dexscreener"), "entry": self.p("ENTRY", ""),
                "breakeven": self.p("BREAKEVEN_STOP", True), "group": self.p("GROUP", "trailing"),
                "ladder": self.p("LADDER") or [], "volume_exit": self.p("VOLUME_EXIT", 0),
            },
        }


CHECKS = {"fast": 0, "priced": 0, "asked": 0, "since": int(time.time())}  # vérifications rapides (ce run)


def write_status(books, compare_start):
    """data/status.json : les stratégies, classées par le tableau de bord."""
    from . import wallets
    out = {"updated_at": int(time.time()), "chain": C.CHAIN, "compare_start": int(compare_start),
           "checks": CHECKS, "strategies": [b.status(compare_start) for b in books]}
    try:
        out["wallets"] = wallets.summary()
    except Exception as e:  # le résumé des wallets ne doit jamais bloquer le tableau de bord
        print(f"[wallets] {e!r}")
    with open(os.path.join(C.DATA_DIR, "status.json"), "w") as f:
        json.dump(out, f)
