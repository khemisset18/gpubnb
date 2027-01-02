# DOGE/LTC — préparation du moteur web et campagne multi-actifs

## Composants isolés

- `asset-exchange/browser-prototype/storage.mjs` reprend le stockage testé le 1er janvier sur la branche `codex/exchange-browser-storage-20270101` (`c090a7de42c46f717fab4c181ebade49f8e4385f`). Il exige une écriture IndexedDB à durabilité stricte avec comparaison de révision.
- `guardian-receipts.mjs` vérifie les reçus Ed25519 du gardien Python. La question contient un nonce aléatoire. Le reçu doit correspondre au profil, à l'échange, au dossier exact, à l'identité épinglée et à sa période de fraîcheur. Deux identités et hôtes distincts sont exigés. La vérification refuse une erreur même si un ancien gardien annonce active. L'identité et l'hôte ne prouvent pas l'indépendance physique.
- `funding-reservation.mjs` protège un journal expérimental DOGE/LTC avec AES-GCM Web Crypto et une clé non exportable fournie par le futur coffre. La révision et l'identité sont authentifiées avec le contenu. La réservation d'un engagement est écrite avant qu'un appelant puisse demander un paiement. Un autre onglet ou un processus relancé ne peut pas obtenir une nouvelle réservation du même engagement. Un identifiant de paiement rapporté ne vaut pas confirmation. Le module ne signe, ne transmet ni ne débite rien.

Le code est isolé dans browser-prototype. Il n'est pas chargé par la page de production. Les interfaces réseau et portefeuille, le coffre et sa récupération après effacement, la gestion des réorganisations, l'autorisation de diffusion et la sécurisation du code web restent à intégrer. Le journal ne peut pas détecter une restauration complète d'un ancien instantané authentique. Une preuve externe persistante est nécessaire pour ce cas. Le vérificateur de reçus dépend de points d'accès TLS et d'identités épinglées fournis par un composant autorisé, à raccorder et vérifier. Il ne prouve pas l'absence de panne après son retour.

## Tests locaux du 2 janvier 2027

```sh
node --test asset-exchange/browser-prototype/test_guardian_receipts.mjs asset-exchange/browser-prototype/test_funding_reservation.mjs
```

11/11 tests réussis sous Node 24, avec Web Crypto et données synthétiques. Le dernier test des reçus dialogue réellement avec le Keeper Python. Les tests de journal utilisent une interface CAS en mémoire, et non IndexedDB. Le test Chromium historique du 1er janvier est inclus, mais n'a pas été reproduit aujourd'hui car le binaire du navigateur n'était pas présent dans l'environnement local.

## Campagne demandée par le propriétaire

La matrice finale du 26 décembre annonce 28 paires de test (56 sens) pour les huit monnaies BTC, LTC, DOGE, ZEC, BCH, PRL, ETH et SOL. Les huit paires XMR restent suspendues selon la décision enregistrée. Se reporter à [FINAL_REPORT_2026-12-26.md](FINAL_REPORT_2026-12-26.md) et [WALLET_COMPATIBILITY_MATRIX.md](WALLET_COMPATIBILITY_MATRIX.md).

| Priorité | Actifs | Travaux avant tout essai réel depuis le site |
| --- | --- | --- |
| 1 | DOGE/LTC | Preuve des deux gardiens sur hôtes indépendants, connexions réelles, règlement depuis le navigateur, preuve Trust Wallet et remboursement confirmé après panne. |
| 2 | BTC, BCH | Refaire la qualification du moteur navigateur et des sorties UTXO avec chaque format de portefeuille. |
| 3 | ZEC | Adresse transparente autorisée uniquement, traiter les mises à niveau de consensus et les frais. |
| 4 | PRL (Pearl) | Vérifier précisément le réseau, Taproot, les portefeuilles et les observateurs. |
| 5 | ETH, SOL | Vérifier les contrats sur le réseau choisi, les signatures, les frais et les portefeuilles. Le journal DOGE/LTC n'est pas un adaptateur de transaction compte. |
| Bloqué | XMR | Préserver le blocage des paires tant que leurs risques connus ne sont pas résolus et éprouvés. |

Chaque paire devra être qualifiée dans les deux sens, avec des preuves de paiement, règlement, perte de réseau, remboursement et reprise. Les preuves existantes de laboratoire ont une valeur technique, mais ne permettent pas d'ouvrir des fonds réels. Aucun changement de commission (0 % GPUbnb), aucun fonds transféré, aucun abonnement et aucune activation en production.
