# Portefeuilles externes : revue de sécurité

État au 27 décembre 2026. Réseaux de test seulement, commission 0 %, **NO-GO pour les fonds réels**.

Revue interne, faite par l'auteur du code. **Ce n'est pas un audit.**

| Danger | Protection | Preuve |
|---|---|---|
| Demande de phrase secrète ou de clé | jamais demandée, aucun champ pour la saisir | lecture du code |
| Mauvais réseau | Sepolia et Devnet seulement, relu juste avant chaque demande | `wallets.test.mjs` |
| Compte ou réseau changé entre l'écran et la signature | la demande est refusée | `wallets.test.mjs` |
| Deux clics | une seule demande par portefeuille et par échange | `wallets.test.mjs` |
| Réponse peu claire | comptée comme peut-être partie, jamais reproposée par la page ouverte | `wallets.test.mjs` |
| Appel Ethereum détourné | un seul appel accepté : `lock` du contrat, quatre mots. Aucune autorisation de jeton | `wallets.test.mjs` |
| Transaction Solana détournée | relue octet par octet : payeur, montant, programmes, comptes | `wallets.test.mjs` |
| Paiement au mauvais moment | adresse montrée seulement si gardiens, confirmations et délais sont bons | `test_wallet.py` |
| Autre montant, ou paiement en retard | cherché pendant 14 jours et rendu après le délai | `test_wallet.py` ; vrais nœuds : double du montant en LTC rendu. Paiement en retard : à faire |
| Texte d'un portefeuille malveillant | jamais montré ; nom nettoyé, icône en image locale seulement | `wallets.test.mjs` |
| Adresse envoyée à un service pour le code à scanner | code fait sur l'ordinateur | `qr.test.mjs` |

## Risques qui restent

- **Un mauvais montant n'est suivi par aucun gardien** : seul l'ordinateur du payeur peut le rendre. Il doit être rallumé après le délai, dans les 14 jours.
- **Paiement en double** vers un contrat BTC, LTC, DOGE, BCH, ZEC ou PRL : l'autre personne peut prendre les deux. Le programme ne peut que prévenir.
- **Montant trop grand** payé par la personne qui dépose en second : l'autre peut prendre le tout.
- **Paiement très en retard**, après la disparition de l'adresse : il revient, sauf si l'autre personne le prend avant. La page donne l'heure limite.
- Page rechargée après une demande donnée au portefeuille : le bouton réapparaît jusqu'à ce que le réseau montre le paiement. ETH et SOL refusent un second dépôt ; seuls des frais sont perdus.
- Extension piratée ou fausse extension du même nom : la page ne peut pas le savoir.
- Pièces reçues ou remboursées : elles passent par une adresse de l'ordinateur avant de repartir vers l'adresse de l'utilisateur.
- ETH et SOL : les frais viennent du portefeuille local. Environ 0,002 SOL reste bloqué dans chaque compte d'échange Solana.
