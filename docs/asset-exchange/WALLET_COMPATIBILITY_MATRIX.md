# Portefeuilles externes : compatibilité

État au 27 décembre 2026. Réseaux de test seulement, commission 0 %, **NO-GO pour les fonds réels**.

**Aucun vrai portefeuille n'a été essayé.** Ce tableau dit ce que le programme sait faire, et ce que la documentation annonce. Une case « prévu » n'est pas une preuve.

Niveaux : 1 connexion, 2 adresse, 3 envoi ordinaire, 4 paiement du contrat de l'échange, 5 règlement et remboursement qualifiés, 6 reprise après panne qualifiée. **Aucun portefeuille n'est au niveau 5 ou 6.**

## Avec connexion à la page (ordinateur, extension de navigateur)

| Portefeuille | Monnaies | Connexion | Solde affiché | Paiement du contrat | Réception, remboursement | Niveau prévu | Essai |
|---|---|---|---|---|---|---|---|
| Trust Wallet | ETH, SOL | EIP-6963, Wallet Standard | non | bouton | adresse remplie par un bouton | 4 | simulé seulement |
| Phantom | SOL, ETH | Wallet Standard, EIP-6963 | non | bouton | adresse remplie par un bouton | 4 | simulé seulement |
| MetaMask | ETH ; SOL selon la version | EIP-6963 | non | bouton | adresse remplie par un bouton | 4 | simulé seulement |
| Rabby, Coinbase Wallet, OKX Wallet | ETH | EIP-6963 | non | bouton | adresse remplie par un bouton | 4 | non essayé |
| Solflare, Backpack | SOL | Wallet Standard | non | bouton | adresse remplie par un bouton | 4 | non essayé |

La page trouve tout portefeuille qui suit ces standards : la liste n'est pas fermée. Un portefeuille Solana doit savoir signer une transaction qui porte déjà une signature.

## Sans connexion : adresse, montant et code à scanner

Il suffit que le portefeuille sache envoyer un montant exact à l'adresse d'un contrat. Le type d'adresse change selon la monnaie et doit être vérifié sur chaque portefeuille.

| Monnaie | Adresse du contrat | Portefeuilles candidats | À vérifier |
|---|---|---|---|
| BTC | SegWit, 62 caractères | Trust Wallet, Sparrow, Electrum, Xverse, UniSat, Leather, Bitcoin Core | envoi vers une adresse P2WSH |
| LTC | SegWit, `ltc1q…` longue | Trust Wallet, Electrum-LTC, Litecoin Core, Vultisig | envoi vers une adresse P2WSH |
| DOGE | P2SH, `9…` ou `A…` | Trust Wallet, Dogecoin Core, MyDoge, Vultisig | envoi vers une adresse P2SH |
| BCH | P2SH, CashAddr `p…` | Trust Wallet, Electron Cash, Paytaca, Cashonize | envoi vers une adresse P2SH |
| ZEC | P2SH, `t3…` | Trust Wallet, YWallet, Zodl | envoi transparent vers `t3` |
| PRL | Taproot | Pearl Wallet officiel, Oyster | envoi vers une adresse Taproot de contrat |
| XMR | aucune | — | paires suspendues, sans rapport avec le portefeuille |

## Non étudié ou non fait

- Téléphone : aucune connexion directe. Le code à scanner sert aux envois ordinaires. WalletConnect demande un identifiant de service : pas créé.
- Ledger et Trezor : par leur logiciel ou un portefeuille de la première liste. Rien d'essayé.
- Licences : le connecteur n'embarque aucun code de portefeuille. Les conditions de chaque portefeuille n'ont pas été relues.
