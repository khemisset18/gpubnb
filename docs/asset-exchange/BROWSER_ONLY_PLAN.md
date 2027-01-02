# L'échange depuis le site, sans programme sur l'ordinateur : plan

État de la branche au 29 décembre 2026. **Le règlement autonome depuis le site reste désactivé.** La simulation ne fait circuler aucune valeur.

## Ce qui fonctionne sur cette branche

- Le site HTTPS lit le carnet partagé, vérifie les signatures, consulte des adresses et simule les montants. Il ne consulte pas le coffre de l’agent. Les routes de ce dernier sont réservées à son interface HTTP locale.
- Le carnet d’essai utilise un espace Redis distinct. Publication, réservation exclusive, confirmation, annulation et expiration concernent uniquement des intentions. Une confirmation ne prouve aucun transfert.
- Un code de reprise à usage unique, généré avant de perdre la session, permet de reprendre son rôle dans un essai ouvert ou réservé. Il est lié à une seule offre, expire avec elle et ne peut pas restaurer des fonds. L’ancienne session perd alors ce rôle. Un changement de code invalide immédiatement le précédent. Le carnet ne conserve que l’empreinte du code.
- Dans l’application locale, le coffre ouvert peut vérifier une copie chiffrée et comparer les dossiers d’échanges, de versements et d’ordres au contenu présent sur disque. Un résultat positif est valable à l’instant de la comparaison. Il ne prouve ni la possession du code, ni la récupération des fonds sur la chaîne. Le fichier ne doit jamais être envoyé au site public.
- Dans l’application locale, le moteur réévalue le dépôt externe et, quand nécessaire, interroge les gardiens avant la demande au portefeuille. Le fichier du swap conserve une réservation avant de rendre la main au navigateur. Après une réponse incertaine, vérifier l’historique du portefeuille et la chaîne. Ne pas supprimer la réservation ni payer de nouveau. La surveillance et le remboursement ne dépendent pas de cette réservation.
- Une demande dont la réponse a été perdue peut rester bloquée jusqu’à la fin du swap. Cette protection ne contrôle pas un envoi manuel, une photo de QR code ou une sauvegarde restaurée sur un autre ordinateur. Le paiement externe en ZEC reste exclu sur le réseau réel.

## Reprise du gardien

Le test `test_offline_refund_after_restart_and_observer_disagreement` de `asset-exchange/qualification/pairs/test_guardian.py` redémarre le gardien depuis son dossier, sans portefeuille actif. Il utilise un dossier Bitcoin/Zcash de test et deux observateurs simulés par chaîne. Le remboursement est construit à partir du dossier, proposé aux deux observateurs, puis le suivi reste actif jusqu’à confirmation du même identifiant de transaction à la profondeur attendue. Aucune diffusion publique n’est effectuée. Si une source est indisponible, la clôture peut attendre son retour.

## Conditions à démontrer avant un règlement web

| Scénario | Preuve attendue |
| --- | --- |
| Deux navigateurs avec des portefeuilles de test distincts | Deux dépôts vérifiés sur les réseaux de test puis règlement des deux côtés. Aucun simple accusé d’envoi ne vaut confirmation. |
| Fermeture après dépôt | Un gardien indépendant poursuit le suivi et fournit la preuve du règlement ou du remboursement sans rouvrir la page. |
| Perte du stockage, restauration puis onglet concurrent | Récupération du même échange et absence de seconde signature. |
| Gardien absent, nœuds en désaccord, délai dépassé | Nouveau dépôt refusé et récupération des fonds déjà engagés toujours possible. |
| Dépôt incomplet ou envoyé deux fois | Suivi de chaque sortie et retour vérifié des sommes récupérables, frais distingués. |

Les tests locaux de réservation, de redémarrage du moteur et de perte de gardien ne couvrent pas encore cette campagne de bout en bout. Voir les tests dans `asset-exchange/app/test/test_wallet.py`, `wallets.test.mjs`, `app.test.mjs` et `apps/api/test/exchange-web-trial.test.ts`.

## Prototype du moteur Python dans le navigateur

## Idée

Garder le code Python déjà essayé (coffre, moteur, contrats) et le faire tourner dans la page avec Pyodide (MPL-2.0, gratuit), au lieu de le réécrire en JavaScript.

## Vérifié

`asset-exchange/browser-prototype/` : le module du coffre, sous Pyodide 0.29.0 lancé par Node et sous Python dans Ubuntu, donne les mêmes résultats : scripts d'adresse des six monnaies de la famille Bitcoin, adresse Ethereum, signature Solana, dérivation des clés, scrypt, Keccak sur 300 longueurs. Une signature ECDSA est vérifiée ; pour Schnorr, seule la longueur est contrôlée.
Démarrage : environ 3 secondes sur cet ordinateur, plus le téléchargement.

Le moteur Python sous Pyodide n’a pas été validé dans un vrai navigateur ni sur téléphone. Le stockage et un échange complet restent à qualifier.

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


## 2 janvier 2027

Le stockage expérimental a été repris de la branche du 1er janvier. Les
nouveaux modules vérifient les reçus de gardiens et authentifient la réservation
d'une demande de financement entre onglets. Ils restent hors de la page
publique. Voir [le rapport et la campagne multi-actifs](BROWSER_DOGE_LTC_QUALIFICATION_2027-01-02.md).
Le test de panne des processus et ses limites sont documentés dans
[la qualification des gardiens](GUARDIAN_PROCESS_QUALIFICATION_2027-01-02.md).
