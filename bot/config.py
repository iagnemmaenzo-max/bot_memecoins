"""Tous les réglages du bot. Change-les ici, pas dans le code."""

CHAIN = "solana"
POLL_SECONDS = 30            # pause entre deux tours de boucle

# --- Capital fictif ---
START_BALANCE_USD = 1000.0
POSITION_USD = 50.0          # mise par trade
MAX_OPEN_POSITIONS = 5

# --- Coûts réels simulés (c'est ce qui tue la plupart des stratégies) ---
FEE_PCT = 0.01               # frais DEX + plateforme/bot, par trade (1 %)
FIXED_FEE_USD = 0.10         # priority fee / tip Jito par transaction
EXTRA_SLIPPAGE_PCT = 0.01    # retard d'exécution : on arrive après les snipers

# --- Filtres d'entrée ---
MIN_LIQUIDITY_USD = 20_000
MIN_AGE_MIN = 30             # on évite les toutes premières minutes (snipers, rugs)
MAX_AGE_MIN = 24 * 60
MIN_VOLUME_H1_USD = 20_000
MIN_BUY_SELL_RATIO_M5 = 1.2  # plus d'achats que de ventes sur 5 min
MIN_CHANGE_H1_PCT = 0
MAX_CHANGE_H1_PCT = 150      # déjà +150 % en 1 h : trop tard
MAX_FDV_USD = 5_000_000

# --- Sorties ---
TAKE_PROFIT_PCT = 0.50       # +50 %
STOP_LOSS_PCT = 0.25         # -25 %
TRAILING_PCT = 0.20          # on sort si on retombe de 20 % sous le plus haut
MAX_HOLD_MIN = 120
RUG_LIQUIDITY_DROP = 0.5     # liquidité divisée par 2 => rug, on considère la mise perdue à 90 %

DATA_DIR = "data"
