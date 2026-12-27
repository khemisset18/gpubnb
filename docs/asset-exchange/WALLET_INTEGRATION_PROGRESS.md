# Portefeuilles externes : avancement

État au 27 décembre 2026. Réseaux de test seulement, commission 0 %, **NO-GO pour les fonds réels**. Aucun vrai portefeuille n'a encore été essayé.

## Fait

- `apps/web/exchange-wallets.js` : connecteur commun. Ethereum par EIP-6963 et EIP-1193, Solana par Wallet Standard. Connexion, déconnexion, compte, réseau, solde ETH, envoi ordinaire ETH sur Sepolia et SOL sur Devnet. Plusieurs portefeuilles à la fois, chacun avec sa session.
- Un changement de compte ou de réseau annule ce qui était préparé. Mainnet est refusé. Deux clics font un seul envoi. Le texte d'un portefeuille n'est jamais montré.
- Une réponse peu claire du portefeuille compte comme un envoi peut-être parti : la page ne propose pas de payer de nouveau.
- 12 essais avec des portefeuilles **simulés** : `asset-exchange/app/test/wallets.test.mjs`.

- Page : bouton « Connecter mon portefeuille » (onglet Portefeuille), liste des portefeuilles trouvés, liens officiels des autres, déconnexion, passage sur le réseau de test. Au moment d'un échange, un bouton remplit l'adresse de réception ETH ou SOL.
- Essai dans Chrome avec un portefeuille **simulé**, en taille ordinateur et téléphone : `qualification/evidence/2026-12-27-wallets/`.

- **Être remboursé sur son portefeuille.** Une adresse de retour, donnée avec le mot de passe avant l'échange, reçoit le dépôt s'il est remboursé. Le coffre ne signe ce renvoi qu'une fois, vers cette adresse seulement, jamais pour plus que le dépôt.
- **Payer directement le contrat de l'échange** depuis un autre portefeuille. BTC, LTC, DOGE, BCH, ZEC et PRL : adresse, montant et code à scanner, envoi ordinaire. ETH : bouton « Payer avec… » et appel du contrat ; le remboursement revient au compte de l'échange. SOL : une transaction à deux signatures, préparée et relue sur l'ordinateur, que Phantom signe et envoie ; le paiement et le dépôt se font ensemble ou pas du tout.
  - L'adresse n'apparaît que si toutes les conditions d'un dépôt sont réunies, gardiens compris, et disparaît dès qu'un paiement est vu.
  - Un autre montant ou un paiement en retard est cherché pendant 14 jours et rendu après le délai. Un paiement en double pendant l'échange peut être pris par l'autre personne : la page le dit.
- Vrais nœuds d'essai, 27 décembre : LTC contre DOGE payé des deux côtés par un troisième portefeuille, réglé, portefeuilles locaux non débités ; et un échange dont les pièces repartent vers un troisième portefeuille. Preuves : `qualification/evidence/2026-12-27-wallets/nodes/`. ETH contre LTC payé des deux côtés de l'extérieur : réglé dans les deux sens. SOL contre LTC, de même : réglé dans les deux sens.
- Un remboursement renvoyé à un troisième portefeuille : vérifié jusqu'au montant reçu. Un premier essai n'est pas compté : ce troisième portefeuille s'était verrouillé avant la vérification finale.
- Code à scanner fait sur l'ordinateur (`apps/web/exchange-qr.js`) : 318 textes au hasard, 318 identiques à un encodeur indépendant et relus par un lecteur indépendant.

## Erreur corrigée

Le commit `cd6170ba` faisait passer les pièces par le portefeuille local avant l'échange. La mission l'interdit (section 7). Cette partie est retirée. Le paiement va maintenant directement au contrat de l'échange. La clé de remboursement est celle du coffre local, déjà comprise dans sa sauvegarde.

## Limites actuelles

- Aucun vrai portefeuille essayé. Retour d'un remboursement : essayé sur de vrais nœuds avec LTC seulement.
- Les pièces reçues ou remboursées passent encore par une adresse de l'ordinateur avant de repartir vers l'adresse donnée par l'utilisateur.
- ETH et SOL : les frais du remboursement doivent déjà être dans le portefeuille local.
- La page a toujours besoin du programme local.
- Recevoir ETH ou SOL demande d'avoir d'abord un peu de cette monnaie pour les frais de réseau.
- Les réseaux publics de test du programme sont BTC, ETH et SOL. LTC et DOGE n'ont que le réseau privé d'essai : le paiement LTC et DOGE depuis Trust Wallet ne peut donc pas encore être essayé sans valeur.

## Ordre de travail

1. Les huit monnaies ont été payées de l'extérieur sur les nœuds d'essai. Réception et remboursement directs, sans passage par l'ordinateur, là où c'est possible.
2. Échange et remboursement complets avec adresses extérieures, sur les nœuds d'essai.
3. Essai avec les vrais Trust Wallet, MetaMask et Phantom, pièces sans valeur.
4. Fonctionner depuis le site, sans programme local : plan et prototype dans `BROWSER_ONLY_PLAN.md`, rien d'utilisable.
5. Matrice et autres documents : premières versions écrites, à compléter avec les essais.
6. Accès aux vrais réseaux pour les personnes admises par le propriétaire : après les essais sans valeur et avec son accord sur les montants.

## Constats

| Portefeuille | Constat | Source |
|---|---|---|
| Trust Wallet, extension 26.45.1 | fournisseurs déclarés : Ethereum, Solana, Binance, Tron, Bitcoin. Rien pour DOGE. LTC non cité non plus | `TRUST_WALLET_DOGE_REVIEW_2026-11-22.md` |
| Trust Wallet, Ethereum | s'annonce par EIP-6963 | documentation officielle, page EVM (extrait de recherche) |
| Trust Wallet, extension Chrome | une mise à jour piratée a envoyé des phrases secrètes en décembre 2025 | extrait de Wikipédia, à vérifier à la source |
| Phantom, Solana | avertit quand il ne peut pas simuler une transaction : à prévoir avec notre programme | documentation officielle (extrait de recherche) |
| Vultisig | le guide cite Litecoin, Dogecoin et Bitcoin Cash. Signature d'un contrat : non trouvée | documentation officielle (extrait de recherche) |
