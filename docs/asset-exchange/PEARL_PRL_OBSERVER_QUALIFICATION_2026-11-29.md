# Qualification Pearl PRL — accord des observateurs avant envoi

Le suivi a confirmé le remboursement après six blocs de charge Simnet, ainsi que l'éviction du remboursement à bas frais et de sa dépendance. Il a vérifié le refus exact d'Oyster pour le remboursement sans signature. [Résultats sous congestion et essai Oyster](PEARL_PRL_PRESSURE_AND_SIGNER_2026-11-29.md)

**29 novembre 2026 · Contrôles des observateurs PASS · Qualification interne complète BLOCKED.** Le harnais de qualification vérifie l'admission par les deux nœuds privés et relit leur état avant le premier envoi d'un remboursement. Les essais réutilisent les transactions et blocs Regtest publics du laboratoire. La campagne a importé 210 blocs archivés, produit zéro bloc, créé zéro signature et envoyé zéro transaction. Les offres et les règlements PRL restent fermés. [PR brouillon #399](https://github.com/khemisset18/gpubnb/pull/399) · [Périmètre du run](research/2026-11-29/prl-observers/scope.json)

## Défaut corrigé

Dans la version de référence `015e7486fb1f61335318fb847f26879e27ec688f`, le modèle RPC reproduit la séquence suivante. A admet le remboursement, le harnais l'envoie à A, puis B le refuse. Le défaut est observé dans le modèle logiciel avant tout appel à un nœud. [Trace de reproduction](research/2026-11-29/prl-observers/before.json)

Pour le financement et chaque dépense, le harnais vérifie le réseau, la hauteur et le hash du bloc de tête, l'état de la mempool et les frais de relais. Pour un remboursement ou sa dépense suivante, il vérifie également la sortie confirmée, le script et le montant. Chaque admission doit correspondre au txid, au wtxid et à la taille attendus, avec les frais exacts pour les dépenses préautorisées. Le harnais relit les observateurs après ces admissions. Le premier nœud destinataire est relu en dernier. Un changement après cette dernière lecture peut encore provoquer un refus du nœud à la soumission. Une soumission incertaine remonte à l'appelant sans réessai automatique. [Harnais corrigé](../../asset-exchange/qualification/pearl/native/qualify_fee_plan.py) · [11 tests de régression](research/2026-11-29/prl-observers/software.log)

## Résultat sur deux nœuds Pearl v1.5.8

Deux processus aux répertoires distincts démarrent dans un espace réseau jetable avec uniquement le loopback actif, zéro route et zéro pair. Ils vérifient le genesis et le réseau, rejouent 105 blocs archivés chacun et valident les transactions avec le nœud officiel. Les octets du plan et du vérificateur natif sont vérifiés par empreinte. [Provenance de la release](research/2026-11-29/prl-observers/provenance.txt) · [Journal natif](research/2026-11-29/prl-observers/native.jsonl)

| Cas natif | Observation | Résultat |
|---|---|---|
| Remboursement à 3 000 grains au bloc 104 | Les deux nœuds l'admettent en lecture seule, avec des planchers de 1 000 et 20 000 grains/kvB. | PASS |
| Remboursement à 1 500 grains au bloc 104 | A l'admet. B demande 2 760 grains. Les deux mempools restent vides. | PASS |
| Changement de tête après les deux admissions | B valide le bloc 105 archivé. La relecture détecte sa nouvelle tête et interrompt le remboursement. Les deux mempools restent vides. | PASS |
| Dépense du bénéficiaire après convergence au bloc 105 | Les deux nœuds admettent en lecture seule la dépense présignée du remboursement à 3 000 grains inclus au bloc 105. | PASS |

Les deux premières tentatives restent consultables. GitHub a rejeté le premier workflow car la référence au dossier temporaire du runner était déclarée au niveau du job. La deuxième tentative a exposé un défaut du relevé de preuve. Pearl omet le champ `allowed` lors du refus natif. Le relevé final contrôle le txid et le motif exact de ce refus. [Workflow initial](https://github.com/khemisset18/gpubnb/actions/runs/46205944513) · [Essai natif initial](https://github.com/khemisset18/gpubnb/actions/runs/46206104102) · [Run final](https://github.com/khemisset18/gpubnb/actions/runs/46206247290)

## État P0–P9

| Critère | État en laboratoire | Preuve et condition restante |
|---|---|---|
| P0 · Provenance | PASS | Attestation de release Pearl v1.5.8, empreintes de l'archive et du vérificateur. [Provenance](research/2026-11-29/prl-observers/provenance.txt) |
| P1 · Nœud et réseau | PASS | Deux démarrages Regtest isolés, genesis et réseau vérifiés. [Journal](research/2026-11-29/prl-observers/native.jsonl) |
| P2 · Transactions et scripts | PASS | La campagne précédente a vérifié Schnorr, Taproot, préimage, verrou et mutations avec la VM et le nœud. [Rapport natif](PEARL_PRL_REGTEST_NATIVE_2026-11-24.md) |
| P3 · Financement, claim et remboursement | PASS | Dépenses confirmées sur des branches distinctes. Les confirmations acquises proviennent de la campagne précédente. [Rapport natif](PEARL_PRL_REGTEST_NATIVE_2026-11-24.md) |
| P4 · Frais, mempool et conflits | BLOCKED · couverture partielle | Remplacement et remboursement confirmés jusqu'à 21 746 grains/kvB avec le plafond signé de 3 000 grains. Refus contrôlé à 21 747, où le minimum passe à 3 001. Les nouveaux cas d'accord et de divergence passent. La congestion prolongée, l'éviction et les dépendances en mempool restent à mesurer. Toute hausse du plafond exige une décision sur le budget et une autorisation signée. [Campagne des frais](PEARL_PRL_REFUND_FEES_2026-11-29.md) · [Nouveaux cas](research/2026-11-29/prl-observers/native.jsonl) |
| P5 · Réorganisation | PASS | Un claim confirmé disparaît lors d'une réorganisation. Le nouveau contrôle de divergence après admission couvre un avancement distinct de ce cas. [Rapport natif](PEARL_PRL_REGTEST_NATIVE_2026-11-24.md) |
| P6 · Récupération | PASS dans le budget testé | Remboursement et dépense du bénéficiaire confirmés après reprise à partir des données publiques, puis rejeu sur des nœuds neufs. [Rejeu Regtest](research/2026-11-29/prl-fee-plan/regtest-passive.jsonl) · [Rejeu Simnet](research/2026-11-29/prl-fee-plan/simnet-passive.jsonl) |
| P7 · API et PostgreSQL | PASS | Essais antérieurs sur PostgreSQL 16.16 et CI de concurrence sur ce candidat. Les offres PRL restent fermées. [Rapport PostgreSQL](PEARL_PRL_POSTGRES_NATIVE_2026-11-24.md) · [CI concurrence](https://github.com/khemisset18/gpubnb/actions/runs/46206251055) |
| P8 · Signataire externe et matériel | BLOCKED | Signature logicielle de laboratoire acquise. Il reste à valider un appareil capable de vérifier et signer la dépense PRL Taproot exacte. L'implémentation Oyster v1.5.8 appelée par `signrawtransaction` retourne une erreur pour la signature arbitraire. [Implémentation Oyster](https://github.com/pearl-research-labs/pearl/blob/3db05e0de0ca90c3a043abd927b968cf53bcd4c8/wallet/wallet/wallet.go#L3567-L3574) |
| P9 · Audit indépendant et activation | NON RÉALISÉ · production BLOCKED | La revue indépendante et la décision d'activation sont des conditions distinctes des essais internes. [Grille de référence](PEARL_PRL_REGTEST_NATIVE_2026-11-24.md) |

Pour reprendre P8, consigner le modèle, le firmware, le logiciel et le mode réseau du matériel. Préparer un contrat Regtest synthétique pour une clé de test propre à l'appareil. Vérifier sur son écran le réseau, le chemin de dépense, les montants, les frais et la destination. Contrôler chaque signature et les octets finaux avec la VM Pearl, puis vérifier le refus des variantes qui altèrent la destination, les frais, le réseau ou le verrou. Conserver la demande publique, la transaction signée, les confirmations et les empreintes du logiciel. Ce contrôle attend un appareil et une interface capables de traiter cette dépense PRL. [Vérificateur existant](../../asset-exchange/qualification/pearl/native/cmd/verifyrefund/main.go)

## Candidat testé et preuves

Le run privé a exécuté `94113e6f225da6fd8d3699522fc6bfd1d5acde76`. Son parent de harnais `ebba192aba6231d1b87affe046d768def52581c2` et le commit de test GitHub de la PR `71d62b86c471084a7744d0fd4fd3721ec4bb25f1` ont tous le même arbre `9d9a4d884e5199461a5f304d6411d72fe673d916`. [Commit testé](https://github.com/khemisset18/gpubnb/commit/94113e6f225da6fd8d3699522fc6bfd1d5acde76) · [Artefact natif](https://github.com/khemisset18/gpubnb/actions/runs/46206247290/artifacts/15287438926) · [Empreintes](research/2026-11-29/prl-observers/SHA256SUMS)

Les CI de branche et de PR, la fondation Exchange et la concurrence PostgreSQL ont abouti. Le rapport Trivy vérifié contient zéro vulnérabilité sur huit cibles. Les rapports npm de la racine, de l'API et du Desktop comptent chacun zéro alerte. [CI de la PR](https://github.com/khemisset18/gpubnb/actions/runs/46206250985) · [CI de branche](https://github.com/khemisset18/gpubnb/actions/runs/46206247307) · [Fondation Exchange](https://github.com/khemisset18/gpubnb/actions/runs/46206250980) · [PostgreSQL](https://github.com/khemisset18/gpubnb/actions/runs/46206251055) · [Reçu des artefacts et des empreintes](research/2026-11-29/prl-observers/artifact-verification.json)
