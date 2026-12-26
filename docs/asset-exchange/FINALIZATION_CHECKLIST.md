# Liste de travail

État au 26 décembre 2026. « Fait » veut dire essayé avec un résultat enregistré, jamais seulement écrit.

| N° | Tâche | Priorité | Critère de réussite | État |
|---|---|---|---|---|
| 1 | Suspendre toutes les paires Monero | haute | refusées par moteur, carnet, API et page | fait |
| 2 | Gardien contre l'absence de B | haute | 4 scénarios par direction, le témoin sans gardien doit perdre | 56 directions jouées : 42 réussies, 14 en échec (ETH ou SOL déposé en premier). Défaut corrigé, les 14 rejouées en entier et réussies : `qualification/evidence/2026-12-25-guardian`. Après durcissement, les 56 rejouées sur le seul commit `a7821c15` : 56 réussies, `qualification/evidence/2026-12-26-hardening` |
| 3 | Rejouer les anciennes paires après ETH et SOL | haute | aucun échec | première campagne 45/45 ; seconde 42/42, ses 2 essais de mutation étaient périmés et ont été refaits à part (8 pannes sur 8 détectées) |
| 4 | Application : coffre, portefeuille, page, carnet | haute | échange réglé dans les deux sens par la page | fait |
| 5 | Coupure brutale des deux utilisateurs | haute | échange réglé, un seul dépôt chacun | fait (LTC/DOGE) |
| 6 | B absent au pire moment | haute | le gardien paie B | fait (LTC/DOGE) |
| 7 | B absent avant son dépôt | haute | A remboursé | fait (LTC/DOGE), après un arrêt et une reprise. Le premier essai avait été compté en échec : le test attendait 25 minutes, le remboursement en demande environ 30 |
| 8 | Redémarrage complet, réseaux compris | haute | l'échange reprend et se règle | fait (SOL/ETH et BTC/ZEC) |
| 9 | Échanges simultanés | moyenne | tous réglés, aucune pièce dépensée deux fois | trois à la fois, avec un échange ralenti par un défaut corrigé |
| 10 | Remboursements publics BTC Signet et DOGE Testnet | moyenne | remboursement confirmé en public | BTC Signet fait (bloc 336747, Dogecoin injoignable à ce moment) ; DOGE fait le 26 décembre à 3 h 52, non relu par un service étranger à l'essai |
| 11 | Audit indépendant | bloquante | rapport signé par une autre personne | à faire, hors de notre portée |
| 12 | Portefeuille et blockchains réels | bloquante | audit et essais dédiés | commencé : mot de passe, envoi et réseaux publics de test pour BTC, ETH, SOL ; blockchains réelles non commencées |
| 13 | Portefeuille matériel physique | bloquante | affichage et signature vérifiés sur l'appareil | non commencé, émulateur seulement |
| 13b | Échange public BTC/ETH dans les deux sens par l'application | haute | réglé sur Signet et Sepolia | fait : `qualification/evidence/2026-12-26-public-app` |
| 13c | Échange public BTC/SOL dans les deux sens par l'application | haute | réglé sur Signet et Devnet | fait : `qualification/evidence/2026-12-26-public-app` |
| 13d | Remboursement public par le gardien, les deux personnes absentes | haute | BTC rendus sans leur ordinateur | fait : bloc 336818, relu sur deux services |
| 13e | Recevoir sur une adresse donnée par l'utilisateur | haute | montant exact reçu une seule fois, coupures comprises | fait au laboratoire, huit monnaies |
| 13f | Durcissement : gardien prouvé avant dépôt, un ordre un paiement, clés hors fichiers, liaison locale | haute | essais et rapport | fait au laboratoire : `HARDENING_2026-12-26.md` ; pas rejoué sur les réseaux publics |
| 13g | Gardiens redondants sur des machines indépendantes | bloquante | un gardien et sa machine arrêtés, l'autre termine | non acquis : essayé sur un seul PC |
| 14 | Essai sur deux ordinateurs | — | — | abandonné par le propriétaire |
