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

## Comment reprendre

`asset-exchange/app/README.md` décrit l'application. Les campagnes longues écrivent leurs résultats dans `~/gpubnb-exchange-finish/ethsol/campaign/` (Ubuntu).
