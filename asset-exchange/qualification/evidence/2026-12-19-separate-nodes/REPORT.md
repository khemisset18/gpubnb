# Nœuds séparés pour chaque partie — 19 décembre 2026

Complète `../2026-12-19/REPORT.md`. Ici, Alice et Bob ont chacun leurs deux nœuds par chaîne (`OWN_NODES=1`), soit quatre nœuds par chaîne. Réseaux privés locaux, aucun fonds réel.

## Résultat

- 49 essais sur 49 : règlement, remboursement et pannes pour les 15 paires ; coupures brutales pour LTC/BTC, LTC/ZEC, BTC/ZEC et BCH/PRL.
- Congestion pour les six monnaies, PRL comprise, et 14 protections retirées sur 14 détectées (nœuds partagés, dossier `htlc/shared`).
- Tableaux : `tables.md`, calculés par `../summarize.py`.

## Quatre échecs au premier passage

Aucun ne vient du moteur. Sorties d'origine dans `first-run/`.

| Essai | Cause | Certitude | Correction (`3c9628ef`) |
|---|---|---|---|
| `bitcoin-cash:litecoin`, `pearl:bitcoin-cash` | Un nœud BCH qui mine pendant sa connexion au bloc de départ n'est jamais entendu | Reproduit seul, puis 12 démarrages sur 12 corrects | Un premier bloc est partagé avant l'essai |
| `faults litecoin:zcash` | Après un arrêt brutal, Zebra semble avoir restauré un bloc invalidé juste avant | Probable, non reproduit seul | Le bloc est de nouveau invalidé, et le contrôle reste |
| `zcash:pearl` | Le signataire factice n'a pas répondu à temps sur un PC chargé | Probable | Délai de démarrage allongé |

`faults-bitcoin-dogecoin` et `faults-litecoin-pearl` du premier passage sont incomplets : la campagne a été arrêtée faute de mémoire, puis le PC s'est mis en veille de 21:24 à 21:39. Ils ont été refaits en entier.

## Deux commits

32 essais ont tourné sur `e712ccba`, et 17 sur `3c9628ef`, avec la congestion et les protections retirées. `swap_engine.py` est identique dans les deux. `summarize.py check` signale donc, à juste titre, que `lab_nodes.py` et `signer_service.py` diffèrent (la correction ci-dessus) : c'est la seule anomalie relevée.

## Limites

- Les quatre nœuds d'une chaîne tournent sur le même PC.
- Coupures brutales avec nœuds séparés : 4 paires sur 15. Les 15 sont couvertes avec des nœuds partagés.
