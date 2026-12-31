# DOGE / LTC — observations du 31 décembre 2026

## Lecture publique depuis Render, Francfort

Code observé dans apps/api/src/exchange-networks.ts à la révision 9cace4fb3fac87f5ca39674db29dfbbfbe1c666b.
Le service de diagnostic a interrogé deux observateurs Electrum TLS par réseau et comparé les sommets après vérification du bloc initial.
Deux lectures espacées d’environ 30 secondes ont retourné les mêmes résultats.

| Réseau | Hauteur | Empreinte du bloc |
| --- | ---: | --- |
| DOGE | 6521280 | 14d6d0ddbad5633777cc32c8fbe477e9ca936ac5bba4a80567942fe3b4706272 |
| LTC | 3239497 | 1b7fdb3e52e8b90458509642b8bca6b0250ed22633d33939c5b01a1cd40250c7 |

Le diagnostic a été suspendu. Ces observations ponctuelles ne prouvent ni la progression des chaînes ni la disponibilité continue du service.

## Reprise du gardien

Depuis asset-exchange/app, lancer `python3 test/test_wallet.py LateDeposit`.
Les deux réseaux sont simulés dans ce test. Un premier contrôle sans dépôt est suivi d'un dossier signé tardif. Le test LTC simule aussi une interruption entre la sauvegarde et la reprise.
Le test compare la transaction de remboursement transmise aux deux observateurs simulés et contrôle la sortie dépensée, la destination, les frais et la clôture.

## Limites avant utilisation avec des fonds

Aucun paiement Trust Wallet ni remboursement sur chaîne réelle n'est attesté ici.
Le QR seul ne donne pas au gardien un remboursement signé pour la sortie exacte du dépôt.
Il reste à vérifier la récupération après fermeture du navigateur avant la remise du dossier, la conservation durable du dossier par un gardien disponible en continu et le cycle complet sur chaîne.
