# L'échange depuis le site, sans programme sur l'ordinateur : plan

État au 27 décembre 2026. **Prototype de faisabilité seulement. Rien n'est utilisable depuis le site.** Réseaux de test, NO-GO pour les fonds réels.

## Idée

Garder le code Python déjà essayé (coffre, moteur, contrats) et le faire tourner dans la page avec Pyodide (MPL-2.0, gratuit), au lieu de le réécrire en JavaScript.

## Vérifié

`asset-exchange/browser-prototype/` : le module du coffre, sous Pyodide 0.29.0 lancé par Node et sous Python dans Ubuntu, donne les mêmes résultats : scripts d'adresse des six monnaies de la famille Bitcoin, adresse Ethereum, signature Solana, dérivation des clés, scrypt, Keccak sur 300 longueurs. Une signature ECDSA est vérifiée ; pour Schnorr, seule la longueur est contrôlée.
Démarrage : environ 3 secondes sur cet ordinateur, plus le téléchargement.

Pas vérifié : un vrai navigateur, un téléphone, le moteur d'échange, le stockage, un échange complet.

## Ce qui manque

1. Remplacer les sockets, les processus et les fils d'exécution par des appels directs dans un Web Worker.
2. Remplacer les fichiers par le stockage du navigateur, avec les mêmes garanties : écrit sur le disque avant d'agir, un seul onglet à la fois.
3. Parler aux nœuds et aux gardiens par le site.
4. Refaire toutes les campagnes sur cette version : ce n'est plus le même environnement.

## Obstacles

- **OpenSSL trop ancien.** Pyodide 0.29.0 embarque OpenSSL 1.1.1w, qui n'est plus maintenu. La version 314.0.8, plus récente, plante au chargement de `cryptography` sous Node. À résoudre avant tout usage.
- **Un serveur avec des nœuds.** Aujourd'hui les nœuds et les gardiens tournent sur l'ordinateur. Le site devrait en joindre pour chaque monnaie, en permanence, et deux sources indépendantes. Aucune solution gratuite n'est trouvée pour les huit monnaies.
- **Page fermée.** Rien ne surveille plus sauf les gardiens. Un mauvais montant n'a pas de gardien : il faut rouvrir la page.
- **Données du navigateur effacées.** Sans le code et le fichier de sauvegarde, la clé de remboursement est perdue. La sauvegarde doit être faite avant le premier paiement.
- **Le site devient un point sensible.** Quelqu'un qui prend le contrôle du site peut changer le code envoyé aux visiteurs et voler les clés des échanges en cours. Avec le programme local, ce danger n'existe pas sous cette forme. C'est le premier sujet pour l'audit.
- Protection de la mémoire : les barrières du programme local (processus séparé, pas de copie de la mémoire) n'existent pas dans une page.

## Ordre proposé

1. OpenSSL et vrai navigateur. 2. Coffre et stockage. 3. Moteur, un échange LTC/DOGE en laboratoire. 4. Pannes : page fermée, onglet double, stockage effacé. 5. Les autres monnaies. 6. Audit.
