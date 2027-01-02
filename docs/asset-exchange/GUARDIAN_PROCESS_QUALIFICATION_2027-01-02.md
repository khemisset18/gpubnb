# DOGE/LTC — refus de couverture dégradée et reprise après arrêt de processus

État du 2 janvier 2027, à partir de `d3d5a63c526a8df01cc6172fb045b45157977783`.
**Fonds réels : NO-GO.** Aucune fusion, aucun changement de production, aucun envoi sur une chaîne réelle.

## Défaut reproduit et correction

Un gardien de la branche précédente pouvait signer un reçu « active » malgré une vue incomplète ou divergente des observateurs. Un reçu déjà récent pouvait conserver cet état après une erreur. Le moteur pouvait aussi accepter l'état active accompagné d'une erreur dans certaines vérifications.

Pour DOGE/LTC, les gardiens exigent désormais deux vues disponibles, un sommet commun et des historiques de l'échange identiques pour annoncer une couverture saine. Une erreur sur cette paire invalide immédiatement la fraîcheur du reçu. Le moteur refuse même le reçu d'un ancien gardien qui dit active avec une erreur. Cette protection concerne les nouveaux engagements et ne bloque pas la tentative de remboursement d'une sortie déjà engagée.

## Essai reproductible

```sh
python3 asset-exchange/app/test/test_wallet.py GuardianProcesses GuardianFirst.test_doge_ltc_refuses_active_receipt_with_problem_from_older_guardian
python3 asset-exchange/app/test/test_wallet.py
python3 asset-exchange/qualification/pairs/test_guardian.py
GPUBNB_NETWORKS=public-test python3 asset-exchange/app/test/test_public.py
```

Les observateurs et les fonds sont synthétiques. Le test démarre deux véritables processus Python, avec deux identités et dossiers persistants distincts, sans accès RPC réel. Il vérifie la perte immédiate de couverture en cas de panne d'un observateur, de sommet divergent ou d'historique divergent. Il tue les deux processus, redémarre le second depuis son dossier, vérifie l'entrée, la destination et les frais de la transaction de remboursement reconstruite, puis refuse de clôturer sur une seule source avant d'obtenir deux observations simulées concordantes. Le scénario est exécuté pour DOGE et LTC.

| Contrôle local | Résultat |
| --- | --- |
| Régression sur l'ancien code | Échec reproduit sur DOGE et LTC (reçu actif au lieu de reçu non actif) |
| Suite portefeuille, incluant la panne de processus et le reçu ancien | 46/46 |
| Suite gardien | 8/8 |
| Suite réseaux publics avec observateurs simulés | 13/13 |

## Limites

Deux processus de la même machine ne constituent pas deux hébergeurs indépendants. Aucun fonds réel, aucune transaction Trust Wallet, aucun remboursement confirmé par un réseau réel. Le parcours web autonome reste à raccorder. L'exécution sur deux machines réellement indépendantes, les preuves sur chaîne et la revue de sécurité restent requises avant mise en service. Les frais réseau subsistent malgré la commission de 0 %.
