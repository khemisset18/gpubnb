# Route automatique PRL → BTC → XMR sur réseaux publics de test — 22 décembre 2026

Pièces gratuites sans valeur, commission 0. Pearl testnet2, Bitcoin Signet, Monero Stagenet (nœud public tiers). La route est calculée par `asset-exchange/tools/plan-route.mjs` et exécutée par `pairs/route_runner.py` (commits `63d049a1`, puis `9bca2fe0` pour l'étape 2).

**Résultat : route `settled`.** Alice est partie de 0,5 PRL et a encaissé des XMR. Mais ce n'est pas encore un essai sans intervention : l'étape 2 a été corrigée et relancée à la main (voir incidents).

| Étape | Transaction | Bloc |
|---|---|---|
| 1. Alice verrouille 0,5 PRL | `d9224b3e…` | PRL 174801 |
| 1. Bob verrouille 0,001 BTC | `920dd60f…` | BTC 336226 |
| 1. Alice encaisse 0,000997 BTC | `4927e755…` | BTC 336228 |
| 1. Bob encaisse les PRL | `7284fcc2…` | PRL 174813 |
| Passage de cette pièce, et d'elle seule, à l'étape 2 | `75802776…` | BTC 336251 |
| 2. Alice verrouille 0,00089 BTC | `1fbf6f66…` | BTC 336252 |
| 2. Bob verrouille les XMR | `6e4ce00e…` | XMR 2277333 |
| 2. Bob encaisse les BTC | `24409e27…` | BTC 336254 |
| 2. Alice encaisse les XMR | `c47759a9…` | XMR 2277347 |

## Vérifications

- Chaque transaction BTC dépense la sortie 0 de la précédente, de `4927e755…` à `24409e27…` (contrôlé sur les données de mempool.space, `btc-mempool-space.json`).
- Les deux transactions XMR sont confirmées par un autre nœud public (`xmr-stagenet-xmr-tw.json`).
- Les transactions PRL ne sont confirmées que par notre nœud.
- `secretHash` est renommé `hashlock` dans `leg1-prl-btc.json` (empreinte publique).

## Incidents

L'étape 2 s'est arrêtée trois fois au démarrage, avant tout dépôt. La pièce reçue à l'étape 1 est restée intacte.

1. À 3 h 46, un portefeuille `route_0` d'un essai antérieur existait déjà.
2. Un nom de portefeuille était encore écrit en dur : portefeuille non chargé.
3. Le nom tiré de la pièce était repris par l'essai suivant.

Correction : chaque essai tire son propre nom. La commande `route_runner.py retry` relance une étape arrêtée seulement si la pièce qu'elle apporte n'est pas dépensée. Pendant l'étape 2, le nœud Monero public a dépassé son délai de réponse plusieurs fois ; BasicSwap a réessayé seul et a fini.

## Limites

- Une seule route, un seul essai, un seul PC. Une route complète sans intervention reste à faire.
- Route non atomique de bout en bout : entre les deux étapes, Alice détient des BTC.
- Aucun échec réel provoqué après le dépôt de l'étape 2, ni coupure du programme pendant cette étape.
- Alice et Bob sont joués par le même opérateur : aucun service ne trouve de contrepartie.
