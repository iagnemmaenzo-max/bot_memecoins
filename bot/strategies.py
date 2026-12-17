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
]


def param(strat, key, default=None):
    """Réglage de la stratégie, sinon celui de config.py."""
    if strat and key in strat:
        return strat[key]
    return getattr(C, key, default)
