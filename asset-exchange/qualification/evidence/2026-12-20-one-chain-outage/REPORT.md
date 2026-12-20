# Panne d'un seul réseau — 20 décembre 2026

Réseaux privés locaux, aucun fonds réel. Commit testé : `3f9ffa31`, dossier de travail propre.

## Défaut trouvé

Pendant l'échange public ZEC/BTC, la recherche de noms du PC est tombée en panne et le serveur ZEC n'a plus répondu pendant environ 30 minutes. Le moteur s'arrêtait dès qu'un des deux réseaux était muet, sans regarder l'autre.

- **Risque** : un remboursement BTC arrivé à échéance, ou un encaissement BTC dont le secret était déjà connu, attendait la fin de la panne ZEC. Si la panne durait trop longtemps, l'autre partie pouvait reprendre ses fonds.
- **Effet réel** : aucun. La panne a fini avant toute échéance et aucun fonds n'a été perdu.

## Correction

`swap_engine.py` agit sur le réseau visible même si l'autre est muet. Il ne dépose rien et ne révèle aucun secret sans voir les deux. Il ne déclare jamais un échange terminé sans avoir vu ce qui manque.

## Essais

Campagne complète refaite, car le moteur a changé : 89 travaux sur 89, dont 696 scénarios d'échange sur 696 pour les 15 paires.

- Deux scénarios nouveaux par paire (`blackout`) : Alice est remboursée alors que l'autre réseau reste muet ; Bob, redémarré après une coupure, encaisse alors que le réseau où il a lu le secret est muet.
- 16 protections retirées sur 16 détectées, dont celle-ci.
- Tableaux : `tables.md`, calculés par `../summarize.py`. Son contrôle ne signale aucune anomalie.

## Limites

- Nœuds partagés entre les deux parties. La campagne avec nœuds séparés a commencé sur ce moteur, mais n'est pas terminée.
- Les essais XMR (BasicSwap) n'utilisent pas ce moteur : ils n'ont pas été refaits.
