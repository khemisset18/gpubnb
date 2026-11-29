# Qualification Pearl PRL — mempool chargée et signature externe

Le suivi Regtest a confirmé le refus au-dessus du plafond, puis la reprise du remboursement et de la dépense suivante après baisse du plancher. [Preuves de reprise après baisse des frais](PEARL_PRL_FEE_RELIEF_2026-11-29.md)

**29 novembre 2026 · Congestion, éviction et dépendances PASS pour le profil Simnet testé · Signature matérielle BLOCKED.** Deux nœuds Pearl v1.5.8 ont confirmé le remboursement préautorisé à 3 000 grains et la dépense du bénéficiaire après six blocs à forte charge. L'essai sur Oyster v1.5.8 a atteint sa fonction de signature avec le remboursement exact sans témoin. Oyster a renvoyé l'erreur RPC `-4` indiquant que la signature arbitraire est indisponible. Les offres et le règlement PRL restent fermés. [PR brouillon #399](https://github.com/khemisset18/gpubnb/pull/399) · [Run natif](https://github.com/khemisset18/gpubnb/actions/runs/46208566173)

## P4 · Remboursement sous charge

Le harnais a revalidé les 104 blocs Simnet archivés et les trois paires de transactions du plan signé. Les deux nœuds distincts ont exécuté les règles standard avec une limite de mempool de 5 000 000 octets et des blocs de 90 000 vbytes au plus selon la politique du mineur de test. Le trafic ordinaire venait d'un coinbase Simnet distinct, mûri sur 100 blocs. Une clé jetable a signé sa répartition et 69 paiements. Le processus signataire a quitté avant leur soumission. Le plan existant a fourni les signatures du contrat. [Plan et archives d'origine](research/2026-11-29/prl-fee-plan/README.md) · [Journal natif](research/2026-11-29/prl-pressure/pressure.jsonl)

| Cas | Constat sur les deux nœuds |
|---|---|
| Dépendance | La dépense du bénéficiaire reçoit `missing-inputs` avant le remboursement à 1 500 grains. Elle est retenue après l'entrée du remboursement en mempool. |
| Éviction | La charge évince le remboursement à 1 500 grains et sa dépense dépendante. Le financement demeure disponible. |
| Six blocs chargés | Aux hauteurs 206 à 211, chaque bloc inclut un paiement ordinaire. Après chaque recharge, les deux mempools sont à 4 960 920 octets sur 5 000 000, soit 99,2 %. |
| Trafic imprévu | Le garde-fou refuse de soumettre tant que les transactions en attente diffèrent du jeu d'essai attendu. Il vérifie aussi qui dépense l'entrée du remboursement. |
| Remboursement à 3 000 grains | Les deux nœuds gardent la transaction en mempool, puis confirment les **997 000 grains** à la destination prévue au bloc 212. |
| Dépense du bénéficiaire | Les deux nœuds confirment **994 000 grains** à la seconde destination, avec les frais autorisés, au bloc 213. Après recharge, les deux mempools retrouvent 99,2 %. |

Le profil teste la pression sur plusieurs blocs Simnet et le sort d'une dépendance directe. Les plafonds de relais jusqu'à 21 746 grains/kvB et le refus à 21 747 restent documentés par la campagne Regtest PoUW et Simnet antérieure. La couverture de congestion mesurée ici correspond aux paramètres du laboratoire ci-dessus. Une sortie lorsque le prix d'inclusion dépasse les 3 000 grains préautorisés reste bloquée par le budget signé. [Campagne des frais](PEARL_PRL_REFUND_FEES_2026-11-29.md) · [Tests du garde-fou](research/2026-11-29/prl-pressure/software.log)

## P8 · Résultat de la signature

Le harnais a retiré le témoin du remboursement à 3 000 grains, vérifié son txid et envoyé les octets avec l'outpoint et le script confirmés à l'Oyster officiel. Un portefeuille vierge et temporaire a donné le même refus explicite lors des deux runs. Le résultat établit la limite de la route JSON-RPC Oyster v1.5.8 pour cette dépense. BitGo documente un portefeuille Pearl multisig avec sa propre politique Taproot. L'affichage et la signature sur appareil de la feuille de remboursement GPUbnb restent à démontrer. [Journal Oyster](research/2026-11-29/prl-pressure/oyster.jsonl) · [Code Oyster v1.5.8](https://github.com/pearl-research-labs/pearl/blob/3db05e0de0ca90c3a043abd927b968cf53bcd4c8/wallet/wallet/wallet.go#L3567-L3574) · [Politique publiée par BitGo](https://developers.bitgo.com/docs/pearl)

L'essai matériel requiert un appareil et une application qui acceptent le réseau Pearl privé et la feuille Taproot de remboursement.

1. Relever modèle, firmware et application. Dériver une clé publique de test sur l'appareil et créer un nouveau contrat de laboratoire pour cette clé.
2. Préparer la demande avec l'outpoint, la valeur, le script précédent, la feuille de remboursement, son bloc de contrôle, le verrou, les frais et la destination. Vérifier l'identité de réseau avec le genesis et la magic, ainsi que les termes affichés sur l'appareil. [Champs Taproot d'une demande PSBT](https://github.com/bitcoin/bips/blob/master/bip-0371.mediawiki)
3. Vérifier que la demande liée aux termes acceptés produit la bonne signature Schnorr `SIGHASH_ALL`. Soumettre aussi des demandes d'essai dont le réseau, le verrou, la destination ou les frais ont été modifiés et contrôler leur refus dans le parcours d'approbation. [Vérificateur Pearl](../../asset-exchange/qualification/pearl/native/cmd/verifyrefund/main.go)
4. Rejouer la transaction signée dans la VM Pearl, puis obtenir sa confirmation sur les deux nœuds privés. Conserver les octets publics, les preuves de l'écran, les versions et les empreintes.

## Intégrité et non-régressions

Le premier run a passé le contrôle Oyster. Le scénario de congestion s'est arrêté car le relevé lisait `capacity` alors que le champ natif s'appelle `cap`. Le correctif valide le type et la valeur du champ officiel. Il exige aussi que le trafic attendu laisse intact l'outpoint à dépenser. Le run suivant passe les 15 tests logiciels et les deux essais natifs. Les processus temporaires et les répertoires de données ont été nettoyés. [Premier run](https://github.com/khemisset18/gpubnb/actions/runs/46208390484) · [Run corrigé](https://github.com/khemisset18/gpubnb/actions/runs/46208566173) · [Empreintes](research/2026-11-29/prl-pressure/SHA256SUMS)

Gitleaks a associé le libellé du txid de la récompense Simnet à une règle de détection de jetons Coinbase. La copie publiée emploie `mining_reward_txid` pour identifier précisément ce champ et conserve sa valeur d'origine. Le changement est réversible octet pour octet et le reçu contient les deux empreintes. [Diagnostic Gitleaks](https://github.com/khemisset18/gpubnb/actions/runs/46208918094/job/141177962061) · [Reçu de vérification](research/2026-11-29/prl-pressure/artifact-verification.json)

Le candidat `d893b48a878bb80e8d0669ea76337ea615c05c59`, le harnais `ab545b7d7c03ba52e1963f210b07d84622289017` et le commit de test de la PR `c5ee3631abc488b21d19596c838553a8132f0154` partagent l'arbre `0bf9750306d8da60ef344f5e9c613d2fecf853c3`. La CI vérifie aussi l'API, l'Agent, le contrat, le Desktop et les verrous de production. Le rapport Trivy contient zéro vulnérabilité sur huit cibles analysées. Les audits npm racine et API affichent zéro vulnérabilité. [Candidat testé](https://github.com/khemisset18/gpubnb/commit/d893b48a878bb80e8d0669ea76337ea615c05c59) · [Artefact natif](https://github.com/khemisset18/gpubnb/actions/runs/46208566173/artifacts/15288203415) · [Actes de vérification](research/2026-11-29/prl-pressure/artifact-verification.json) · [CI](https://github.com/khemisset18/gpubnb/actions/runs/46208571896) · [PostgreSQL](https://github.com/khemisset18/gpubnb/actions/runs/46208571972)

**Qualification interne complète BLOCKED.** P0 à P3 et P5 à P7 conservent les preuves du laboratoire. Cette campagne ajoute la preuve P4 sous charge, avec les limites mesurées ci-dessus. P8 attend une signature et un affichage vérifiés sur appareil. L'audit indépendant de P9 est au statut **NON RÉALISÉ**. [Matrice P0–P9](PEARL_PRL_OBSERVER_QUALIFICATION_2026-11-29.md)
