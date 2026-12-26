# Portefeuilles externes : avancement

État au 27 décembre 2026. Réseaux de test seulement, commission 0 %, **NO-GO pour les fonds réels**. Aucun vrai portefeuille n'a encore été essayé.

## Fait

- `apps/web/exchange-wallets.js` : connecteur commun. Ethereum par EIP-6963 et EIP-1193, Solana par Wallet Standard. Connexion, déconnexion, compte, réseau, solde ETH, envoi ETH ordinaire sur Sepolia. Plusieurs portefeuilles à la fois, chacun avec sa session.
- Un changement de compte ou de réseau annule ce qui était préparé. Mainnet est refusé. Deux clics font un seul envoi. Le texte d'un portefeuille n'est jamais montré.
- 8 essais avec des portefeuilles **simulés** : `asset-exchange/app/test/wallets.test.mjs`.

- Page : bouton « Connecter mon portefeuille » (onglet Portefeuille), liste des portefeuilles trouvés, liens officiels des autres, déconnexion, passage sur le réseau de test. Au moment d'un échange, un bouton remplit l'adresse de réception ETH ou SOL.
- Essai dans Chrome avec un portefeuille **simulé**, en taille ordinateur et téléphone : `qualification/evidence/2026-12-27-wallets/`.

**Limites actuelles** : le portefeuille extérieur sert à recevoir, pas encore à payer un échange. L'envoi et le solde ETH existent dans le connecteur mais pas sur la page. La page a toujours besoin du programme local.

## Ordre de travail

1. Fait avec un portefeuille simulé : bouton « Connecter mon portefeuille », adresse de réception. Reste à essayer avec les vrais Trust Wallet et Phantom.
2. LTC et DOGE depuis Trust Wallet : envoi ordinaire vers l'adresse du contrat de l'échange, réception sur l'adresse de l'utilisateur. À concevoir : clé temporaire de remboursement, sa sauvegarde, dossier des gardiens, montant faux, envoi en retard, envoi en double.
3. ETH et SOL : signature de l'échange dans le portefeuille.
4. Autres portefeuilles de la liste, puis matrice de compatibilité.
5. Accès aux vrais réseaux pour les personnes admises par le propriétaire : après les essais sans valeur et avec son accord sur les montants.

## Constats

| Portefeuille | Constat | Source |
|---|---|---|
| Trust Wallet, extension 26.45.1 | fournisseurs déclarés : Ethereum, Solana, Binance, Tron, Bitcoin. Rien pour DOGE. LTC non cité non plus | `TRUST_WALLET_DOGE_REVIEW_2026-11-22.md` |
| Trust Wallet, Ethereum | s'annonce par EIP-6963 | documentation officielle, page EVM (extrait de recherche) |
| Trust Wallet, extension Chrome | une mise à jour piratée a envoyé des phrases secrètes en décembre 2025 | extrait de Wikipédia, à vérifier à la source |
| Phantom, Solana | avertit quand il ne peut pas simuler une transaction : à prévoir avec notre programme | documentation officielle (extrait de recherche) |
| Vultisig | le guide cite Litecoin, Dogecoin et Bitcoin Cash. Signature d'un contrat : non trouvée | documentation officielle (extrait de recherche) |
