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

## Comment reprendre

`asset-exchange/app/README.md` décrit l'application. Les campagnes longues écrivent leurs résultats dans `~/gpubnb-exchange-finish/ethsol/campaign/` (Ubuntu).
