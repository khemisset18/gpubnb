# Qualification Zcash transparent sur Zebra

Le suivi a testé la bascule NU6.3 → NU7, l'ancienne signature, la frontière de frais, l'éviction et la récupération sur un nœud neuf. [Preuves du scénario de mise à niveau](ZCASH_TRANSPARENT_UPGRADE_2026-11-29.md)

**29 novembre 2026 · Cycle de verrouillage et remboursement PASS en Regtest · Qualification interne complète BLOCKED.** Deux nœuds Zebra 7.1.0 ont confirmé le financement, exercé les deux branches de dépense et convergé sur le remboursement après une réorganisation. Le périmètre couvre les transactions transparentes V5 dans la branche NU7 `77190ad9`. [PR brouillon #429](https://github.com/khemisset18/gpubnb/pull/429) · [Run Regtest](https://github.com/khemisset18/gpubnb/actions/runs/46210864533)

Le harnais applique ZIP 244 avec les bibliothèques épinglées de Zebra. Il finance un verrou P2SH à deux branches, l'une exigeant un préimage et l'autre un remboursement à partir d'une hauteur fixée. Chaque dépense utilise `SIGHASH_ALL`. Le vérificateur relit les termes et les octets publics après l'arrêt du processus signataire, avant la soumission du financement. [Harnais](../../asset-exchange/qualification/zcash/qualify.py) · [Construction et vérification](../../asset-exchange/qualification/zcash/fixture.rs) · [ZIP 244](https://zips.z.cash/zip-0244) · [ZIP 259](https://zips.z.cash/zip-0259)

## Résultats vérifiés

| Contrôle | Résultat |
|---|---|
| Provenance et réseau | SHA-256 du binaire et de l'archive vérifiés. Cosign valide le manifeste signé pour le workflow officiel du tag v7.1.0. Les nœuds retrouvent le genesis Regtest, sans pair ni route réseau externe. |
| Financement | Le bloc 102 confirme **1 000 000 zatoshis** au verrou attendu. Les deux nœuds retrouvent cette sortie. |
| Refus précoce et intégrité | Zebra refuse le remboursement avant la fin du verrou de hauteur 104. Le moteur de scripts refuse le remboursement si le montant signé change d'un zatoshi. |
| Claim | La branche avec préimage confirme **990 000 zatoshis** au bloc 103 sur le premier nœud. |
| Remboursement | Le remboursement présigné confirme **990 000 zatoshis** au bloc 105 sur le second nœud, avec **10 000 zatoshis de frais**. |
| Réorganisation | Après import de la branche plus longue, les deux nœuds retiennent le même bloc 105 et la sortie du claim disparaît de l'état confirmé. |
| Relecture des preuves | Les 105 blocs de la chaîne finale ont été relus avec Zebra. Le contrôle recalcule les hashes, le chaînage et les racines de Merkle, retrouve les octets du financement et du remboursement dans leurs blocs et revérifie les trois scripts. |

L'archive conserve les blocs canoniques, les transactions publiques et les empreintes. La preuve de confirmation du claim sur la branche écartée provient du journal natif. Sa signature et ses termes sont vérifiés lors de la relecture hors ligne. [Archive originale vérifiée](research/2026-11-29/zec-transparent/regtest-46210864533.zip) · [Journal Regtest](research/2026-11-29/zec-transparent/native.jsonl) · [Sortie de la relecture](research/2026-11-29/zec-transparent/archive-audit.txt) · [Empreintes](research/2026-11-29/zec-transparent/SHA256SUMS)

## Suite de la qualification

La campagne couvre une seule branche de consensus. Le remboursement de laboratoire utilise `nExpiryHeight = 0`. La qualification doit encore établir le comportement au passage d'une mise à niveau, notamment la possibilité de récupérer avec une autorisation signée avant le changement de branche. La politique de frais et de congestion, la reprise depuis un état neuf et le signataire externe restent à qualifier. Sapling, Orchard et Ironwood exigent chacun leurs propres preuves. [ZIP 203](https://zips.z.cash/zip-0203) · [Politique de frais ZIP 2009](https://zips.z.cash/zip-2009) · [Feuille de route des familles](CHAIN_FAMILY_SETTLEMENT_ROADMAP_V1.md)

ZEC transparent, Sapling et Orchard conservent les statuts `MARKETPLACE_ONLY` et `RESTRICTED`. Les capacités de nouveau trade et de règlement automatique restent désactivées. [Registre](../../asset-exchange/core/src/asset-registry.mjs)

## Candidat et non-régressions

Le run a exécuté `a2dc7c9dadc277404787b8c9d5c24dcc4d8ce29a`. Son parent de harnais `7c82cd7f46cd7cc610f040f7e69324e6a0167c93` et le commit de test de la PR `80ea6c34f8bece3076925c6300b4864c6f39f374` partagent l'arbre `e5eeb2ac5940fc46cefe3abd97d38fb825c81651`. Les 277 tests de la fondation Exchange et la CI générale ont réussi. Le rapport Trivy contient zéro vulnérabilité sur huit cibles. Les audits npm de la racine, de l'API et du Desktop affichent zéro vulnérabilité. [Commit testé](https://github.com/khemisset18/gpubnb/commit/a2dc7c9dadc277404787b8c9d5c24dcc4d8ce29a) · [Fondation Exchange](https://github.com/khemisset18/gpubnb/actions/runs/46210878363) · [CI](https://github.com/khemisset18/gpubnb/actions/runs/46210878315) · [Reçu des artefacts](research/2026-11-29/zec-transparent/artifact-verification.json)

Le vérificateur de l'archive se compile en exemple de `zebra-script` à la révision amont `534549fe6b4c851b4785515fd03380cbea9e1a23` avec le verrou Cargo de la release. Il reçoit les trois transactions sous forme hexadécimale, puis les enregistrements de blocs dans l'ordre. Le format d'entrée figure dans le fichier. [Vérificateur](research/2026-11-29/zec-transparent/audit_public.rs) · [Release officielle](https://github.com/ZcashFoundation/zebra/releases/tag/v7.1.0)
