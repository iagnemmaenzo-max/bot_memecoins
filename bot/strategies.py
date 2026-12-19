"""Les stratégies qui tournent en parallèle, chacune avec son portefeuille fictif.
Chaque stratégie ne précise que ce qui change par rapport à config.py."""
from . import config as C

STRATEGIES = [
    {
        "id": "actuelle",
        "name": "Actuelle",
        "short": "Actuelle",
        "desc": "Take profit +50 %, stop −25 %, trailing 20 %, 2 h max.",
    },
    {
        "id": "deux-temps",
        "name": "Vente en deux fois",
        "short": "2 temps",
        "desc": "Vend la moitié à +30 %. Le reste : stop au prix d’achat, trailing 20 %, take profit +150 %.",
        "PARTIAL_TP_PCT": 0.30,
        "PARTIAL_FRACTION": 0.5,
        "TAKE_PROFIT_PCT": 1.50,
    },
    {
        "id": "plage-mc",
        "name": "Plage de market cap",
        "short": "Plage MC",
        "desc": "Règles de l’actuelle, mais n’achète qu’entre 100 k $ et 2 M $ de market cap.",
        "MIN_MCAP_USD": 100_000,
        "MAX_MCAP_USD": 2_000_000,
    },
    # --- Inspirées des vidéos YouTube de décembre 2026 (voir docs/recherche/) ---
    # Source « migrations » : tokens pump.fun qui viennent de passer sur PumpSwap (GeckoTerminal),
    # au lieu des tokens mis en avant contre paiement sur DexScreener.
    {
        "id": "repli",
        "name": "Achat sur repli",
        "short": "Repli",
        "desc": "Tokens de plus de 500 k $ retombés de 35 à 60 % sous leur plus haut, avec encore du volume. "
                "Stop −30 %, sortie près de l’ancien plus haut, trailing 20 %, 24 h max.",
        "SOURCE": "migrations",
        "ENTRY": "repli",
        "STOP_LOSS_PCT": 0.30,
        "TAKE_PROFIT_PCT": 9.00,
        "TRAILING_PCT": 0.20,
        "MAX_HOLD_MIN": 24 * 60,
    },
    # --- Ajouté après l'analyse des 24 vidéos (docs/recherche/videos.html) ---
    {
        "id": "repli-confirme",
        "name": "Repli confirmé",
        "short": "Repli conf.",
        "desc": "Coins établis (plus de 1 M$, moins de 30 jours) retombés de 40 à 80 %. Achat seulement après "
                "4 bougies rouges puis 2 vertes (15 min). Stop sous le creux, vente en 3 paliers "
                "(30 % à +50 %, 40 % à +100 %, le reste à +150 %), sortie si le volume s’effondre, 48 h max.",
        "SOURCE": "etablis",
        "ENTRY": "confirme",
        "STOP_LOSS_PCT": 0.35,     # plafond : le vrai stop est sous le creux du repli
        "LADDER": [[0.50, 0.30], [1.00, 0.40]],
        "TAKE_PROFIT_PCT": 1.50,
        "TRAILING_PCT": 0.25,
        "VOLUME_EXIT": 0.30,       # volume 1 h tombé sous 30 % de celui de l'achat (après 1 h)
        "MAX_HOLD_MIN": 48 * 60,
    },
    {
        "id": "malins",
        "name": "Wallets malins",
        "short": "Malins",
        "desc": "Achète quand au moins 2 wallets « malins » achètent le même coin en moins d’1 h. Les wallets "
                "sont repérés par le bot lui-même (leurs achats sont notés 6 h après), et suivis en direct avec "
                "Helius. Stop −25 %, vente en 3 paliers (30 % à +50 %, 40 % à +100 %, le reste à +150 %), 24 h max.",
        "SOURCE": "wallets",
        "ENTRY": "malins",
        "STOP_LOSS_PCT": 0.25,
        "LADDER": [[0.50, 0.30], [1.00, 0.40]],
        "TAKE_PROFIT_PCT": 1.50,
        "TRAILING_PCT": 0.25,
        "MAX_HOLD_MIN": 24 * 60,
    },
    # --- Arrêtés le 19 déc. 2026 : source « migrations », −93 % en un jour. Gardés pour l'historique.
    {
        "id": "trencheurs",
        "name": "Filtres des trencheurs",
        "short": "Trencheurs",
        "desc": "Tokens migrés depuis moins de 3 h, filtres des vidéos (holders, snipers, faux volume). "
                "Stop −25 %, moitié vendue à ×2, puis stop au prix d’achat et trailing 30 %.",
        "SOURCE": "migrations",
        "OFF": True,
        "ENTRY": "trencheurs",
        "STOP_LOSS_PCT": 0.25,
        "PARTIAL_TP_PCT": 1.00,
        "PARTIAL_FRACTION": 0.5,
        "TAKE_PROFIT_PCT": 9.00,
        "TRAILING_PCT": 0.30,
        "MAX_HOLD_MIN": 360,
    },
    {
        "id": "rr-1-10",
        "name": "Risque/gain 1:10",
        "short": "1:10",
        "desc": "Mêmes entrées que les trencheurs, mais sortie à la Ray : stop −35 %, objectif +350 %, "
                "rien entre les deux (pas de trailing), 24 h max.",
        "SOURCE": "migrations",
        "OFF": True,
        "ENTRY": "trencheurs",
        "STOP_LOSS_PCT": 0.35,
        "TAKE_PROFIT_PCT": 3.50,
        "TRAILING_PCT": 1.0,  # 100 % = jamais déclenché
        "MAX_HOLD_MIN": 24 * 60,
    },
]

# --- Groupe « stop fixe » : les mêmes 6 bots, mêmes achats et mêmes objectifs, mais sans trailing
# et avec un stop loss qui ne bouge jamais (même après une vente partielle). Pour comparer.
for _s in STRATEGIES:
    _s["GROUP"] = "trailing"
STRATEGIES += [
    {**_s, "id": _s["id"] + "-fixe", "name": _s["name"] + " · stop fixe", "short": _s["short"] + " fixe",
     "GROUP": "fixe", "TRAILING_PCT": 1.0, "BREAKEVEN_STOP": False,
     # copie les achats du jumeau (même token, même moment, même prix) au lieu de chercher seul
     "TWIN": _s["id"], "RESET": "2026-12-18-miroir",
     "desc": "Mêmes achats et objectifs que « " + _s["name"] + " », mais sans trailing : "
             "stop loss fixe dès l’achat, qui ne bouge jamais."}
    for _s in list(STRATEGIES)
]

# Réglages des entrées « trencheurs » (vidéos insentos, KinWeb3, sleeptrades, Ray)
TRENCH = {
    "MAX_AGE_MIN": 180,        # migré depuis moins de 3 h
    "MIN_MCAP_USD": 30_000,
    "MAX_MCAP_USD": 3_000_000,
    "MIN_LIQUIDITY_USD": 10_000,
    "MIN_BUYERS_H1": 80,       # acheteurs uniques : le vrai filtre anti faux volume
    "MAX_VOLUME_PER_BUYER": 1_500,   # 2,9 M$ de volume pour 22 acheteurs = volume fabriqué
    "MIN_VOLUME_TO_MCAP": 1.0, # token jeune : volume depuis le lancement ≥ market cap (Ray)
    "MAX_TOP1_PCT": 5,
    "MAX_TOP10_PCT": 35,
    "MAX_DEV_PCT": 5,
    "MAX_INSIDERS_PCT": 20,
}
# Réglages des entrées « repli » (vidéo sleeptrades, règle 5)
DIP = {
    "MIN_AGE_MIN": 60,
    "MAX_AGE_MIN": 48 * 60,
    "MIN_MCAP_USD": 500_000,
    "MIN_LIQUIDITY_USD": 40_000,
    "MIN_VOLUME_H1": 20_000,
    "MIN_BUYERS_H1": 50,
    "MAX_VOLUME_PER_BUYER": 3_000,
    "MIN_DRAWDOWN": 0.35,
    "MAX_DRAWDOWN": 0.60,
    "TARGET_OF_HIGH": 0.90,    # on vend à 90 % de l'ancien plus haut
}
# Réglages des entrées « repli confirmé » (vidéos CHOP, gravy, starwifpump, sleeptrades, BJW)
CONF = {
    "MIN_AGE_MIN": 6 * 60,
    "MAX_AGE_MIN": 30 * 24 * 60,
    "MIN_MCAP_USD": 1_000_000,
    "MAX_MCAP_USD": 300_000_000,
    "MIN_LIQUIDITY_USD": 50_000,
    "MIN_VOLUME_H1": 20_000,
    "MIN_BUYERS_H1": 50,
    "MAX_VOLUME_PER_BUYER": 5_000,
    "HIGH_HOURS": 7 * 24,      # plus haut cherché sur 7 jours
    "MIN_DIP": 0.40,           # creux au moins 40 % sous le plus haut (CHOP)
    "MAX_DIP": 0.80,           # au-delà de 80 % : narratif sans doute mort
    "CANDLE_MIN": 15,
    "RED_WINDOW": 8,           # on compte les rouges dans les 8 bougies avant la confirmation
    "MIN_RED": 4,              # au moins 4 bougies rouges en bas du repli
    "MAX_ABOVE_LOW": 0.25,     # déjà remonté de plus de 25 % depuis le creux : trop tard
    "STOP_UNDER_LOW": 0.05,    # stop 5 % sous le creux...
    "MIN_STOP": 0.12,          # ...mais entre −12 %
    "MAX_STOP": 0.35,          # et −35 % du prix d'achat
}
# Réglages des entrées « wallets malins »
SMART = {
    "MIN_AGE_MIN": 15,
    "MIN_MCAP_USD": 50_000,
    "MAX_MCAP_USD": 100_000_000,
    "MIN_LIQUIDITY_USD": 20_000,
    "MIN_CHANGE_M5_PCT": -15,  # pas un coin en pleine chute
    "MAX_CHANGE_H1_PCT": 200,  # déjà ×3 dans l'heure : les malins ont déjà gagné, pas nous
}
# Météo du marché, pour tous les bots : pas de nouvel achat quand le SOL chute
WEATHER = {"MAX_DROP_H1": -3.0, "MAX_DROP_H24": -6.0, "CACHE_S": 60}
# Pause après une série de pertes (James Wang) : jusqu'au lendemain 00:00 UTC
LOSS_STREAK_PAUSE = 2


def param(strat, key, default=None):
    """Réglage de la stratégie, sinon celui de config.py."""
    if strat and key in strat:
        return strat[key]
    return getattr(C, key, default)
