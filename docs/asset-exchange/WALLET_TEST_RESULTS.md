# Portefeuilles externes : résultats des essais

État au 27 décembre 2026. Réseaux de test seulement, commission 0 %, **NO-GO pour les fonds réels**.

## Simulés

- Connecteur : 12 essais sur 12, `app/test/wallets.test.mjs`. Code à scanner : 1 sur 1, et 318 textes comparés à un encodeur et un lecteur indépendants.
- Coffre et portefeuille : paiement extérieur 7 sur 7, retour d'un remboursement 1 sur 1, une seule signature par adresse 2 sur 2.
- Page dans Chrome, ordinateur et téléphone, portefeuille simulé : images dans `qualification/evidence/2026-12-27-wallets/`.

## Vrais nœuds d'essai, payeur extérieur simulé par un compte étranger à l'échange

| Échange | Payé de l'extérieur | Résultat |
|---|---|---|
| LTC → DOGE, DOGE → LTC | des deux côtés | réglés |
| ETH → LTC, LTC → ETH | des deux côtés | réglés |
| SOL → LTC, LTC → SOL | des deux côtés | réglés |
| ETH → SOL, SOL → ETH | des deux côtés | réglés |
| ZEC → BCH | des deux côtés | réglé |
| BCH → ZEC | des deux côtés | **pas compté** : le portefeuille d'essai qui devait payer s'était verrouillé, rien n'a été payé. À refaire |
| BTC → PRL, PRL → BTC | des deux côtés | **pas compté** : montant BTC de l'essai sous le minimum (0,01 au lieu de 0,02), refusé avant tout échange. À refaire |
| LTC → DOGE, pièces reçues renvoyées à un troisième portefeuille | non | réglé, montants vérifiés |
| LTC → DOGE, l'autre disparaît, dépôt renvoyé à un troisième portefeuille | non | remboursé : 0,499944 LTC reçus sur 0,5, le reste en frais de réseau. Un premier essai n'est pas compté : script arrêté avant la dernière vérification (`r1`) |
| ETH → LTC payé de l'extérieur, l'autre disparaît | oui | remboursé : 0,49993 ETH de plus sur le compte de l'échange du payeur, pour 0,5 payé. Solde final lu directement sur la chaîne d'essai (`d6-solde-final-sur-la-chaine.txt`), car le script l'avait lu quelques secondes trop tôt. Trois essais avant celui-ci ne sont pas comptés |
| LTC → DOGE, mauvais montant (le double) | oui | rendu : 1 LTC payé, 0,99997 LTC revenu après le délai sur le compte de l'échange du payeur, rien déposé en face (`w2`). Trois essais avant celui-ci ne sont pas comptés : premier coupé par manque de mémoire ; deuxième arrêté par le script, qui attendait 25 minutes alors que le délai en demande 37 ; troisième sans fin possible : le réseau d'essai ne fabriquait plus de blocs, car il n'en fait que pour un échange suivi par un gardien, et un mauvais montant n'en a pas (`w2-blocs-arretes.log`). Les vrais réseaux ne s'arrêtent pas. |

Preuves : `qualification/evidence/2026-12-27-wallets/nodes/`.

## Pas faits

- Vraies extensions, téléphones, Ledger, Trezor.
- BTC, BCH, ZEC et PRL payés de l'extérieur.
- Pannes, redémarrages et endurance de 30 minutes avec paiement extérieur.
- Non-régression des 28 paires sur cette version : les 56 sens en cours concernent la version d'avant les portefeuilles.
