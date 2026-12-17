# bot_memecoins

Bot de trading de memecoins Solana en **paper trading** (argent fictif).
Objectif : mesurer si une stratégie gagne vraiment, une fois comptés les frais, le slippage et les rugs, **avant** de risquer un euro.

## Lancer

```bash
pip install -r requirements.txt
python -m bot.main          # tourne en boucle (Ctrl+C pour arrêter)
python -m bot.main --once -v  # un seul tour, affiche les tokens refusés
python -m bot.stats         # bilan des trades clôturés
```

Les données vont dans `data/` (`state.json` = portefeuille, `trades.csv` = historique). Supprimer `data/` remet le portefeuille à zéro.

## Fichiers

| Fichier | Rôle |
|---|---|
| `bot/config.py` | tous les réglages (mise, frais, filtres, TP/SL) |
| `bot/strategy.py` | règles d'entrée et de sortie, **le fichier à modifier pour tester une idée** |
| `bot/paper.py` | portefeuille fictif, simulation des frais et du slippage |
| `bot/dexscreener.py` | données de marché (API publique DexScreener, sans clé) |
| `bot/main.py` | boucle principale |
| `bot/stats.py` | bilan |

## Limites connues

- Les prix DexScreener ont quelques secondes de retard : en vrai, on achète plus cher que ce qui est simulé (d'où `EXTRA_SLIPPAGE_PCT`).
- Les tokens encore sur la bonding curve pump.fun n'ont pas de liquidité affichée : ils sont ignorés.
- Pas de détection de honeypot / freeze authority / concentration des holders : à ajouter avant tout passage en réel.
- Aucune exécution réelle : pas de wallet, pas de clé privée. C'est volontaire.
