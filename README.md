# bot_memecoins

Bot de trading de memecoins Solana en **paper trading** (argent fictif), avec un tableau de bord consultable sur téléphone.
Objectif : mesurer si une stratégie gagne vraiment, une fois comptés les frais, le slippage et les rugs, **avant** de risquer un euro.

**Tableau de bord :** https://iagnemmaenzo-max.github.io/bot_memecoins/

## Activer le mode fictif depuis le téléphone (une seule fois)

Tout se fait sur github.com (navigateur ou app GitHub), rien à installer :

1. **Tableau de bord** : dépôt > *Settings* > *Pages* > *Source* : **GitHub Actions**.
   Puis *Actions* > *Tableau de bord* > *Run workflow*.
2. **Bot** : *Actions* > *Paper bot* > *Run workflow*.
   Il tourne ensuite tout seul, une exécution par heure, chacune de ~55 min.
3. Ouvrir le lien du tableau de bord et l'ajouter à l'écran d'accueil (Partager > *Sur l'écran d'accueil*).

Pour **arrêter** le bot : *Actions* > *Paper bot* > menu `…` > *Disable workflow*.
Pour **remettre à zéro** le portefeuille : supprimer la branche `paper-data`.

Le tableau de bord se rafraîchit chaque minute ; les données ont jusqu'à ~10 min de retard (enregistrement toutes les 5 min + cache GitHub).

## Lancer sur un PC

```bash
pip install -r requirements.txt
python -m bot.main            # tourne en boucle (Ctrl+C pour arrêter)
python -m bot.main --once -v  # un seul tour, affiche les tokens refusés
python -m bot.stats           # bilan des trades clôturés
python -m unittest            # tests
```

Les données vont dans `data/` (`state.json`, `trades.csv`, `status.json`). Supprimer `data/` remet le portefeuille à zéro.

## Trois stratégies en parallèle

Le bot fait un seul scan et le donne à trois portefeuilles fictifs de 1 000 $ chacun :

- **Actuelle** : take profit +50 %, stop −25 %, trailing 20 %, 2 h max.
- **Vente en deux fois** : vend la moitié à +30 %, puis stop au prix d'achat sur le reste, trailing 20 %, take profit +150 %.
- **Plage de market cap** : mêmes règles que l'actuelle, mais n'achète qu'entre 100 k $ et 2 M $ de market cap.

Trois autres stratégies viennent des vidéos YouTube de décembre 2026 (analyse : `docs/recherche/videos.html`). Elles ne prennent pas les tokens mis en avant contre paiement sur DexScreener : elles partent des tokens pump.fun qui viennent de migrer sur PumpSwap (GeckoTerminal), et vérifient la répartition des holders avec RugCheck.

- **Filtres des trencheurs** (arrêté le 19 déc. 2026, −93 % en un jour) : migré depuis moins de 3 h, market cap 30 k $ à 3 M $, au moins 80 acheteurs uniques en 1 h, pas de volume fabriqué, volume ≥ market cap, top holder ≤ 5 %, top 10 ≤ 35 %, créateur ≤ 5 %, insiders ≤ 20 %. Stop −25 %, moitié vendue à ×2, puis stop au prix d'achat et trailing 30 %.
- **Achat sur repli** : market cap ≥ 500 k $, retombé de 35 à 60 % sous le plus haut des 48 h, encore du volume. Stop −30 %, vente à 90 % de l'ancien plus haut, trailing 20 %.
- **Risque/gain 1:10** (arrêté le 19 déc. 2026) : entrées des trencheurs, stop −35 %, objectif +350 %, rien entre les deux.
- **Repli confirmé** (ajouté le 19 déc. 2026, après l'analyse de 24 vidéos) : coins établis (1 M $ à 300 M $, 6 h à 30 jours, source GeckoTerminal tous DEX) retombés de 40 à 80 % sous le plus haut des 7 jours. Achat seulement après au moins 4 bougies rouges de 15 min puis 2 vertes (ou 1 verte au moins moitié aussi grande que la dernière rouge). Stop 5 % sous le creux (entre −12 et −35 %), vente en paliers (30 % à +50 %, 40 % à +100 %, le reste à +150 %), sortie si le volume 1 h tombe sous 30 % de celui de l'achat, 48 h max.

- **Wallets malins** (ajouté le 19 déc. 2026) : le bot repère lui-même les gros acheteurs (≥ 300 $) des pools les plus actifs (GeckoTerminal), note chaque achat 6 h plus tard (DexScreener), et garde les wallets avec au moins 4 coins notés, la moitié à +30 % ou mieux et un gain médian ≥ +20 % (`bot/wallets.py`). Il achète quand 2 wallets malins prennent le même coin en moins d'1 h. Les wallets sont suivis en direct avec Helius (`bot/helius.py`, secret GitHub `HELIUS_API_KEY`, 20 000 appels par jour maximum). Stop −25 %, vente en paliers, 24 h max.

Règles communes depuis le 19 déc. 2026 : pas de nouvel achat si le SOL perd plus de 3 % en 1 h ou 6 % en 24 h (`WEATHER` dans `bot/strategies.py`), et pause jusqu'au lendemain 00:00 UTC après 2 pertes d'affilée (`LOSS_STREAK_PAUSE`).

Chaque portefeuille a son dossier `data/strategies/<id>/`. Le comparatif du tableau de bord ne compte que les trades ouverts depuis le lancement en parallèle. Bilan en ligne de commande : `python -m bot.stats`.

## Fichiers

| Fichier | Rôle |
|---|---|
| `bot/config.py` | tous les réglages (mise, frais, filtres, TP/SL, RugCheck) |
| `bot/strategies.py` | les stratégies qui tournent en parallèle, **le fichier à modifier pour tester une idée** |
| `bot/strategy.py` | règles d'entrée et de sortie communes |
| `bot/backfill.py` | reconstitue les market caps des anciens trades (historique Git + GeckoTerminal) |
| `bot/rugcheck.py` | contrôle anti-arnaque (holders concentrés, liquidité non verrouillée…) |
| `bot/paper.py` | portefeuille fictif, frais, slippage, export pour le tableau de bord |
| `bot/gecko.py` | source « migrations » : tokens pump.fun passés sur PumpSwap (GeckoTerminal) |
| `bot/dexscreener.py` | données de marché (API publique, sans clé) |
| `docs/index.html` | tableau de bord mobile (aperçu, positions, trades avec MC d'achat/vente/plus haut, bot) |
| `.claude/skills/` | skills de design installés (Hallmark, UI/UX Pro Max) |
| `.github/workflows/` | exécution automatique sur GitHub Actions |

## Limites connues

- Les prix DexScreener ont quelques secondes de retard : en vrai, on achète plus cher que simulé (d'où `EXTRA_SLIPPAGE_PCT`).
- Les tokens encore sur la bonding curve pump.fun n'ont pas de liquidité affichée : ils sont ignorés.
- GitHub Actions n'est pas un serveur : les exécutions planifiées peuvent démarrer en retard, ce qui laisse parfois des trous de quelques minutes. Pour du 24/7 fiable, un Raspberry Pi ou un petit VPS est mieux.
- Aucune exécution réelle : pas de wallet, pas de clé privée. C'est volontaire.
