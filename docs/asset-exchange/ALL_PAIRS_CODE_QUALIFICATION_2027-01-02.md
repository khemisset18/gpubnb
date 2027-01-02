# Qualification croisée des contrats et de la finalité — 2 janvier 2027

Périmètre : uniquement `asset-exchange`, 0 % de commission GPUbnb. Ce dossier est une qualification de code hors ligne, pas une autorisation de mise en production ni un audit indépendant. Aucun fonds déplacé, aucune clé utilisateur, aucun service payant.

## Matrice

Toutes les combinaisons BTC, LTC, DOGE, ZEC, BCH, PRL (Pearl), ETH et SOL sont contrôlées dans les deux sens : 28 paires et 56 sens. Les 8 paires XMR restent suspendues (voir `DIRECT_PAIRS_MATRIX.md`). Le test vérifie l'orientation des bénéficiaires et rembourseurs, les secrets de 32 octets, les deux échéances, la commission à zéro, les montants, la liaison aux identités de contrat et les décisions du moteur et du gardien. Les observateurs sont des fixtures, pas des nœuds blockchain.

| Chaîne | Construction contrôlée | Qualification physique de cette version |
| --- | --- | --- |
| BTC | P2WSH HTLC, SHA256, CLTV, BIP143 | À refaire |
| LTC | P2WSH HTLC, SHA256, CLTV, BIP143, CPFP | À refaire |
| DOGE | P2SH HTLC, signature legacy | À refaire |
| ZEC | P2SH transparent, ZIP244, branche consensus | À refaire, y compris upgrade réseau |
| BCH | P2SH HTLC, ForkID | À refaire |
| PRL | Taproot, feuilles de claim/refund, BIP340/341 | À refaire |
| ETH | EtherSwap de Boltz (MIT), EIP1559, identifiant lié au montant/secret/participants/échéance, runtime attendu | À refaire, contrat déployé à vérifier |
| SOL | Programme HTLC maison, PDA lié aux termes, instruction claim/refund, état finalisé | À refaire, binaire reproductible et absence d'autorité d'upgrade à prouver |

## Corrections transversales

- `Side.safe_lock()` exige, sur tous les observateurs configurés, même vue de chaîne, dépôt unique au montant exact, même hauteur d'inclusion, profondeur minimale et absence de dépense ; pas de finalité ETH implicite si le marqueur manque. Un identifiant de tête vide ne constitue pas un accord.
- Aucun nouveau financement s'il existe déjà un dépôt vu par un observateur, même si sa valeur n'est pas celle attendue. La première révélation du secret par Alice exige les deux dépôts confirmés et suffisamment de temps pour leur réclamation. Une réclamation déjà révélée reste possible pendant une panne.
- `Side.confirmed_spend()` partage la règle de finalité entre le moteur et le gardien : dépôt et dépense confirmés, même transaction, hauteur et données de dépense sur toutes les sources. Pour les UTXO, le gardien vérifie aussi le point couvert par les signatures. Une vue isolée ne suffit pas pour arrêter la surveillance. Le moteur ne déclare pas « non exposé » pendant un désaccord ou si un financement journalisé reste introuvable ; cela peut prolonger la surveillance et nécessiter une récupération manuelle. Les tentatives de claim/refund déjà nécessaires restent autorisées par le moteur pendant une panne.
- Le workflow `asset-exchange-app.yml` exécute désormais les tests de comptes ETH/SOL, du runner testnet et de la matrice. Aucun changement de dépendance partagée, de politique d'activation, de gaming ou des workspaces.

## Essais reproduits

Sur les fichiers de cette branche, 176 tests unittest réussis : 100 en qualification (dont 5 méthodes paramétrées couvrant 56 sens, 112 jambes et plus de 1 000 refus injectés) ; 46 wallet ; 13 public ; 17 profil réel hors ligne. Les tests de signer et lecteurs utilisent des transactions/données fictives ou vecteurs connus et ne diffusent rien. La suite nouvelle couvre également un claim déjà révélé pendant une panne et un dépôt signalé par une seule source avant financement. Les résultats GitHub doivent être vérifiés au SHA exact après publication du commit ; aucun compte rendu de CI antérieur ne couvre les modifications.

## Preuves historiques et limites

Le rapport du 26/12 (`FINAL_REPORT_2026-12-26.md`) documente 1 567 scénarios moteur réussis, un échec puis une répétition des 7 suites Ethereum, et 56 sens applicatifs réglés sur un ancien code (54 avec vérification des soldes, DOGE/BCH dans les deux sens à refaire). Ce ne sont pas des preuves d'exécution de ce nouveau code. Cette session ne dispose pas des binaires des huit nœuds ni des compilateurs de contrats ; la campagne `qualification/pairs/run_campaign.sh` n'a pas été rejouée. Les contrats ETH/SOL restent non audités dans l'intégration. Le programme SOL conserve le rent du PDA ; le coût réseau est distinct de la commission de plateforme. Les gardiens et observateurs indépendants doivent être qualifiés physiquement, pas uniquement par leur signature ou leur nom d'hôte.

## Porte de publication inchangée

Aucune paire n'est déclarée prête pour des fonds réels. Rejouer la campagne native, vérifier les soldes sur les 56 sens, les contrats ETH/SOL déployés et leurs propriétés, les pannes/réorganisations, la récupération après fermeture navigateur et les portefeuilles adaptés à chaque chaîne. Pour DOGE/LTC, obtenir en particulier les preuves de paiement Trust Wallet, de deux gardiens physiques indépendants et de remboursement confirmé après arrêt, depuis le site sans moteur local obligatoire pour l'utilisateur. Exiger les contrôles GitHub, CI et licences sur le SHA exact, fermer tout blocage de sécurité, ne fusionner/déployer qu'après les conditions de la tâche de surveillance. Ne pas activer les paires XMR. Aucun contournement de la mise à jour `ws` séparée.
