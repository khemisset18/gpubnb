# ETH et SOL en échange direct : rapport d'étape du 25 décembre 2026

**Provisoire.** Pièces d'essai seulement, commission 0 %, échange non activé. Décision commerciale : toujours NON.
Il manque ici la nouvelle vérification des 15 anciennes paires HTLC (le moteur a changé), ajoutée dès qu'elle sera
terminée.

## Laboratoire (`lab/`)

Vrais nœuds, réseaux privés. Dernière exécution complète de chaque série :

| Paire | ETH | SOL |
|---|---|---|
| LTC | 48 réussis, 0 échec | 47, 0 |
| BTC | 48, 0 | 48, 0 |
| DOGE | 48, 0 | 47, 0 |
| ZEC | 48, 0 | 48, 0 |
| BCH | 48, 0 | 47, 0 |
| PRL | 48, 0 | 48, 0 |
| ETH | | 49, 0 |

Séries : `pairs` (échange et remboursements, deux sens), `crash` (22 arrêts brutaux), `faults` (pannes, blocs annulés,
serveur bloqué, journal perdu), `blackout` (coupure totale), `accounts` (cas propres à ETH et SOL).
Attaques directes des contrats (`contracts`, dossier `lab/fin2`) : Ethereum 9 sur 9 repoussées, Solana 9 sur 9.
Les cas `NOT APPLICABLE` ne sont pas comptés. Les séries n'ont pas toutes tourné sur le même commit : il est noté sur
la première ligne de chaque fichier.

### Échecs conservés, puis rejoués
Tous venaient du banc d'essai ; le moteur n'a pas été modifié pour les faire passer.

| Série (`lab/serie2`, `lab/serie3`) | Cause | Reprise |
|---|---|---|
| `faults` BTC/SOL et ZEC/SOL, « journal perdu avant dépôt » | le test perdait le journal trop tard | `serie3` |
| `faults` ZEC/SOL, retrait annulé | le banc s'arrêtait dès 3 confirmations, sans redemander au moteur | `serie3` |
| `faults` ETH/ZEC, 16 échecs | base de données de geth abîmée par l'arrêt brutal | `serie3` |
| `crash` ETH/SOL, non démarrée | port réseau déjà pris | `fin` |
| `accounts` ETH/SOL, arrêtée à la main (absente des résumés) | embouteillage Ethereum simulé sans fin | `fin2` |

Une première campagne a aussi eu un échec LTC/SOL (serveur bloqué, course du banc), rejoué dans `serie2`. Des séries
ont été coupées par manque de mémoire du PC et reprises depuis le début ; elles ne figurent pas dans les résumés.

## Réseaux publics d'essai (`public/`) : Sepolia et Devnet

| Essai | Résultat | Dossier |
|---|---|---|
| ETH vers SOL | réussi | `settle-eth-sol` |
| SOL vers ETH | réussi | `settle-sol-eth` |
| Remboursement SOL | réussi | `refund-sol` |
| Remboursement ETH | réussi | `refund-eth-9` |

Avant `refund-eth-9`, plusieurs essais n'ont **rien déposé** : second serveur Solana saturé, puis délais mal choisis
et refusés par le moteur. `refund-eth-4` est gardé comme exemple.

Contrat EtherSwap (Boltz, non modifié) : `0x4cc716f4880394aba634d81f093114ef1b605da3`.
Programme Solana (le nôtre, sans autorité de mise à jour) : `BQUYp8ji5s9BfgjBcH495dEcA6dvBPZoRXFdMgwGpL8M`.

## Limites
- Notre programme Solana **n'a pas été audité**.
- Trois confirmations ne suffisent pas pour cesser de surveiller un échange réel.
- Un seul validateur Solana en laboratoire, vu à travers deux relais.
- Règles « Amsterdam » d'Ethereum vues seulement sur Sepolia, pas en laboratoire.
- Serveurs publics gratuits, vite saturés. `devnet.rpcpool.com` est le même serveur que `api.devnet.solana.com` :
  il ne compte pas comme second avis.
- ETH/XMR et SOL/XMR ne sont pas disponibles.
