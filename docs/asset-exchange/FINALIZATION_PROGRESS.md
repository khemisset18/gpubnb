# Avancement de la finalisation

## 25 décembre 2026, soir

- Paires Monero suspendues. 28 paires sur 36 restent ouvertes en laboratoire.
- Gardien écrit et essayé sur de vrais nœuds. Le témoin sans gardien montre bien que B perd ses pièces.
- Application complète essayée par deux utilisateurs simulés sur une seule machine : offre, acceptation, confirmation, dépôts, réception, historique.
- Échanges réglés : LTC/DOGE dans les deux sens, ETH/SOL dans les deux sens, BCH/PRL, BTC/ZEC.
- Pannes surmontées : coupure des deux utilisateurs, B absent au pire moment, A absent deux minutes, arrêt complet des réseaux en plein échange, B absent avant son dépôt (A remboursé).
- Six défauts trouvés par ces essais et corrigés, voir `SECURITY_REVIEW.md`.
- Tests JavaScript sous Linux : 374 réussis. Un test échouait parce qu'un fichier manquait dans la copie de travail ; rejoué avec le fichier, il passe.
- `global-matrix check` : 88 entrées valides, NO-GO. `zero-royalty check` : cohérent. Syntaxe : 145 fichiers.
- Pas lancés sur ce PC : Gitleaks et Trivy, qui n'y sont pas installés. La CI recherche les secrets à chaque envoi.

## 25 décembre 2026, fin de soirée

- Gardien : la première campagne a échoué dans 14 directions sur 56, quand ETH ou SOL est déposé en premier. Défaut réel de l'application, corrigé. Les 14, rejouées en entier après correction, réussissent.
- Remboursement public sur Bitcoin Signet réussi (délai 336745, remboursement envoyé au bloc 336746 et inscrit au bloc 336747), avec Dogecoin injoignable.
- Tests de mutation du moteur remis à jour : 8 pannes volontaires sur 8 détectées, sur LTC/BTC et sur LTC/ZEC.
- Portefeuille protégé par un mot de passe, verrouillé à chaque démarrage. Essayé par un échange complet, par une coupure brutale des deux utilisateurs et par la vraie page.
- PC d'Alice coupé juste après son dépôt ETH, dans l'application : le gardien rembourse au terme du délai, Alice encore éteinte. Les deux personnes sont remboursées, moins les frais de réseau.
- Les trois essais publics Dogecoin ne sont pas faits : le DNS de la connexion est en panne.

## 25 décembre 2026, nuit

- L'application sait maintenant lire les réseaux publics de test : Bitcoin Signet, Ethereum Sepolia, Solana Devnet. Chaque ordinateur interroge lui-même deux services indépendants par monnaie. Aucun réseau réel ne peut être choisi : le programme refuse de démarrer.
- Une paire reste fermée tant que son échange public n'a pas réussi. BTC/ETH et BTC/SOL sont ouvertes sur la machine de test seulement, par un réglage nommé.
- Défaut trouvé dès le premier essai public, invisible en laboratoire : sur Sepolia, payer un compte ETH neuf coûte 207 391 unités de gaz, pas 21 000. Le paiement échouait avant tout dépôt ; seuls les frais étaient perdus. Corrigé, un test le couvre.
- Bouton « Envoyer » : le mot de passe est redemandé à chaque envoi, le coffre relit l'adresse lui-même, une adresse mal copiée ou d'un autre réseau est refusée. Essayé d'un utilisateur à l'autre avec les huit monnaies du laboratoire, et dans la vraie page pour LTC. Pas encore essayé sur un réseau public.
- Adresses normales affichées pour BTC, ETH et SOL sur les réseaux publics.

## 26 décembre 2026, 0 h 40

- BTC/ETH réglé dans les deux sens sur Signet et Sepolia, par l'application complète. BTC/DOGE réglé dans les deux sens sur Signet et Dogecoin Testnet, par le moteur. Preuves : `qualification/evidence/2026-12-26-public-app`.
- Huit paires sont maintenant réussies en public : les cinq précédentes, BTC/DOGE, BTC/ETH et ETH/SOL (réglée le 25 décembre).
- Bouton « Envoyer » essayé en public : un envoi BTC et deux envois ETH sont partis, un mauvais mot de passe est refusé. Les deux envois ETH sont arrivés ; l'envoi BTC est vu par le réseau et attend un bloc.
- En cours : BTC/SOL dans les deux sens par l'application ; remboursement BTC avec les deux personnes absentes ; remboursement DOGE.

- Adresses normales pour les huit monnaies, affichées et relues par le même code (`agent/destination.py`). Les nœuds Bitcoin, Litecoin, Dogecoin, Bitcoin Cash et Pearl les relisent vers la même sortie ; Zebra (ZEC) les déclare valides. Un envoi de chaque monnaie est arrivé au laboratoire.
- Adresse SOL, ou ETH écrite sans majuscules, qui n'a jamais servi : la page prévient avant l'envoi, car une faute de frappe ne peut pas y être détectée. C'est une limite de ces adresses, pas une protection complète.

- Recevoir sur une autre adresse, facultatif, choisi avant l'échange avec le mot de passe. Les pièces arrivent d'abord dans le portefeuille de l'application, puis partent une seule fois ; le coffre refuse un montant supérieur à ce que l'échange a rapporté. Remboursements et gardien inchangés. Essayé au laboratoire avec un troisième portefeuille : LTC/DOGE, ZEC/BCH, SOL/LTC, BTC/PRL, et ETH/SOL avec une coupure brutale pendant l'envoi final. Chaque montant signé est arrivé une seule fois. Pas encore essayé en public.
- Défaut trouvé en public : deux services Ethereum honnêtes ont souvent un bloc d'écart, et l'application attendait un accord parfait. Elle les lit maintenant au même bloc (10 accords sur 10) ; deux chaînes différentes restent détectées.
- Second service Solana saturé : remplacé, l'ancien sert de secours du second seulement.
- L'essai DOGE/ZEC de réception ailleurs n'a pas eu lieu : B n'avait plus assez de ZEC de test.

- Version installable : un dossier de 45 Mo avec trois boutons. DEMARRER ouvre deux pages, une par personne, sur les réseaux publics de test. Essayé sous Windows dans un dossier avec espace et accent : démarrage, diagnostic, arrêt. Il faut Ubuntu 26.04 sous Windows ; le paquet n'est publié nulle part.

- Défaut trouvé et corrigé : deux serveurs bloqués sur le même vieux bloc étaient crus. L'âge du dernier bloc est maintenant contrôlé avant tout nouveau risque. Version corrigée essayée au laboratoire (LTC/DOGE, ETH/BTC) et installée pendant deux échanges publics, qui ont continué.
- Dossier de relecture pour une personne extérieure : `AUDIT_PACKAGE_2026-12-26.md`.

## 26 décembre 2026, matin

- Remboursement public DOGE réussi, et remboursement public BTC par le gardien réussi, les deux personnes éteintes.
- BTC/SOL réglé dans les deux sens par l'application : neuf paires réussies en public.
- Pannes au laboratoire après la correction du double démarrage : coupure des deux (ETH/BTC), B absent au pire moment (BTC/ETH), A absent une minute (LTC/ETH) réussies. A absent juste après son dépôt : interrompu par manque de mémoire, sans résultat.
- Le PC s'est coupé seul vers 9 h 57. Aucun travail enregistré n'est perdu.
- Tous les journaux de campagne restés sur le PC sont maintenant dans `qualification/evidence/2026-12-26-journals`.

## Comment reprendre

`asset-exchange/app/README.md` décrit l'application. Les campagnes longues écrivent leurs résultats dans `~/gpubnb-exchange-finish/ethsol/campaign/` (Ubuntu).
