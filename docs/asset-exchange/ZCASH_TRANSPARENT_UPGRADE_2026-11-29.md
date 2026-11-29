# Zcash transparent — remboursement après NU7

**29 novembre 2026 · Bascule NU6.3 → NU7, frontière de frais, éviction et récupération PASS dans le scénario Regtest testé.** Le laboratoire Zebra 7.1.0 a planifié NU7 au bloc 105. Les deux variantes de branche et la variante à frais insuffisants ont été signées et vérifiées avant le financement. Le processus signataire et le nœud source se sont arrêtés avant la récupération. [PR #429](https://github.com/khemisset18/gpubnb/pull/429) · [Run natif](https://github.com/khemisset18/gpubnb/actions/runs/46267915941)

| Contrôle | Résultat natif |
|---|---|
| Signature liée à NU6.3 | Au bloc 104, la tête annonce `37a5165b` et le prochain bloc `77190ad9`. Zebra refuse le remboursement présigné pour l'ancienne branche. |
| Frontière de frais | La variante NU7 à **1 999 zatoshis** est refusée pour action impayée. La variante à **2 000 zatoshis** respecte les deux actions tarifées de ce paiement. |
| Éviction | Sous un plafond de coût de 10 000 configuré pour le laboratoire, le nœud retient l'autre paiement et évince le remboursement admissible. |
| Récupération | Un nouveau nœud rejoue les 104 blocs et relit le remboursement NU7 dans le dossier public. Les mêmes octets confirment **998 000 zatoshis** au bloc 105. Zéro nouvelle signature de récupération. |

La relecture hors ligne des **105 blocs** recalcule les hashes, le chaînage et les racines de Merkle. Elle vérifie le financement V5 au bloc 102, les branches de consensus activées et le remboursement V5 au bloc 105. Le moteur de scripts de Zebra revérifie indépendamment les trois variantes présignées et refuse la modification d'un zatoshi. [Archive originale](research/2026-11-29/zec-upgrade/zec-upgrade-46267915941.zip) · [Journal](research/2026-11-29/zec-upgrade/native.jsonl) · [Relecture](research/2026-11-29/zec-upgrade/zec-upgrade-audit.txt) · [Empreintes](research/2026-11-29/zec-upgrade/SHA256SUMS)

Une autorisation signée pour NU6.3 conserve la limite de sa branche avec `nExpiryHeight = 0`. La sortie éprouvée dépend d'une variante autorisée à l'avance pour la branche suivante connue. La campagne couvre une éviction avec un plafond de laboratoire. Un profil de congestion prolongée, la récupération en cas de mise à niveau future et un parcours avec signataire externe restent à qualifier. Le règlement demeure fermé. [ZIP 244](https://zips.z.cash/zip-0244) · [ZIP 259](https://zips.z.cash/zip-0259) · [ZIP 2009](https://zips.z.cash/zip-2009) · [ZIP 401](https://zips.z.cash/zip-0401)

Le candidat `0ea3f031573f16d8783368c5f8006b04406c9dfc` conserve le scénario de financement, claim et réorganisation déjà exécuté. Le test hors ligne a également revérifié le chemin de construction d'origine après ajout des variantes pour la bascule. La fondation Exchange et la CI du candidat passent. [Commit](https://github.com/khemisset18/gpubnb/commit/0ea3f031573f16d8783368c5f8006b04406c9dfc) · [Premier cycle validé](ZCASH_TRANSPARENT_REGTEST_2026-11-29.md) · [Fondation](https://github.com/khemisset18/gpubnb/actions/runs/46267922654) · [CI](https://github.com/khemisset18/gpubnb/actions/runs/46267922673)
