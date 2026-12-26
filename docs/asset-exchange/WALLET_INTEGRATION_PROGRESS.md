# Portefeuilles externes : avancement

État au 27 décembre 2026. Réseaux de test seulement, commission 0 %, **NO-GO pour les fonds réels**. Aucun vrai portefeuille n'a encore été essayé.

## Fait

- `apps/web/exchange-wallets.js` : connecteur commun. Ethereum par EIP-6963 et EIP-1193, Solana par Wallet Standard. Connexion, déconnexion, compte, réseau, solde ETH, envoi ordinaire ETH sur Sepolia et SOL sur Devnet. Plusieurs portefeuilles à la fois, chacun avec sa session.
- Un changement de compte ou de réseau annule ce qui était préparé. Mainnet est refusé. Deux clics font un seul envoi. Le texte d'un portefeuille n'est jamais montré.
- Une réponse peu claire du portefeuille compte comme un envoi peut-être parti : la page ne propose pas de payer de nouveau.
- 10 essais avec des portefeuilles **simulés** : `asset-exchange/app/test/wallets.test.mjs`.

- Page : bouton « Connecter mon portefeuille » (onglet Portefeuille), liste des portefeuilles trouvés, liens officiels des autres, déconnexion, passage sur le réseau de test. Au moment d'un échange, un bouton remplit l'adresse de réception ETH ou SOL.
- Essai dans Chrome avec un portefeuille **simulé**, en taille ordinateur et téléphone : `qualification/evidence/2026-12-27-wallets/`.

- **Payer depuis son portefeuille, pour toutes les monnaies.** Avant une offre, une acceptation ou une confirmation, la page calcule ce qui manque et affiche le montant, une adresse et un code à scanner. ETH et SOL ont aussi un bouton « Payer avec… ». L'échange continue dès que les pièces sont arrivées.
- **Être remboursé sur son portefeuille.** Une adresse de retour, donnée avec le mot de passe avant l'échange, reçoit le dépôt s'il est remboursé. Le coffre ne signe ce renvoi qu'une fois, vers cette adresse seulement, jamais pour plus que le dépôt.
- Code à scanner fait sur l'ordinateur (`apps/web/exchange-qr.js`) : 318 textes au hasard, 318 identiques à un encodeur indépendant et relus par un lecteur indépendant.

## Choix : passer par une adresse de l'ordinateur, pas payer directement le contrat

Un portefeuille ordinaire ne sait ni préparer le remboursement, ni respecter l'ordre « gardiens d'abord, dépôt ensuite ». Un montant faux ou un paiement en retard resterait bloqué dans le contrat jusqu'au délai. Les pièces arrivent donc sur une adresse dont seul cet ordinateur a la clé, puis le moteur déjà testé fait le dépôt. GPUbnb n'a jamais cette clé.

Contreparties : des frais de réseau en plus, et une attente de confirmation. Si cet ordinateur est perdu à ce moment, il faut la sauvegarde. Si l'échange est annulé avant le dépôt, les pièces restent dans le portefeuille local et se renvoient avec « Envoyer ».

## Limites actuelles

- Aucun vrai portefeuille essayé. Retour d'un remboursement : essayé sur le coffre et le portefeuille, **pas encore sur de vrais nœuds**.
- La page a toujours besoin du programme local.
- Recevoir ETH ou SOL demande d'avoir d'abord un peu de cette monnaie pour les frais de réseau.
- Les réseaux publics de test du programme sont BTC, ETH et SOL. LTC et DOGE n'ont que le réseau privé d'essai : le paiement LTC et DOGE depuis Trust Wallet ne peut donc pas encore être essayé sans valeur.

## Ordre de travail

1. Échange et remboursement complets avec adresses extérieures, sur les nœuds d'essai.
2. Essai avec les vrais Trust Wallet, MetaMask et Phantom, pièces sans valeur.
3. Fonctionner depuis le site, sans programme local.
4. Matrice de compatibilité et autres documents.
5. Accès aux vrais réseaux pour les personnes admises par le propriétaire : après les essais sans valeur et avec son accord sur les montants.

## Constats

| Portefeuille | Constat | Source |
|---|---|---|
| Trust Wallet, extension 26.45.1 | fournisseurs déclarés : Ethereum, Solana, Binance, Tron, Bitcoin. Rien pour DOGE. LTC non cité non plus | `TRUST_WALLET_DOGE_REVIEW_2026-11-22.md` |
| Trust Wallet, Ethereum | s'annonce par EIP-6963 | documentation officielle, page EVM (extrait de recherche) |
| Trust Wallet, extension Chrome | une mise à jour piratée a envoyé des phrases secrètes en décembre 2025 | extrait de Wikipédia, à vérifier à la source |
| Phantom, Solana | avertit quand il ne peut pas simuler une transaction : à prévoir avec notre programme | documentation officielle (extrait de recherche) |
| Vultisig | le guide cite Litecoin, Dogecoin et Bitcoin Cash. Signature d'un contrat : non trouvée | documentation officielle (extrait de recherche) |
