# Pearl PRL — reprise du remboursement après baisse des frais

**29 novembre 2026 · PASS pour la reprise Regtest après retour sous le plafond · Qualification interne complète BLOCKED.** Le nouveau scénario part du plan signé et des blocs publics de la campagne précédente. Trois processus Pearl v1.5.8 en Regtest privé ont revalidé 316 blocs archivés et soumis cinq transactions déjà signées. Il a fallu zéro nouvelle signature et zéro nouveau bloc. [PR #399](https://github.com/khemisset18/gpubnb/pull/399) · [Run natif](https://github.com/khemisset18/gpubnb/actions/runs/46267515685)

| Cas | Résultat observé |
|---|---|
| Plancher de **21 747 grains/kvB** | Le second nœud exige **3 001 grains**. Les deux nœuds gardent le financement intact et leurs mempools vides. Zéro envoi. |
| Retour à **20 000 grains/kvB** sur un nœud neuf | Le harnais choisit la variante présignée à **3 000 grains**. Elle remplace le remboursement à **1 500 grains** en attente sur le premier nœud. Les deux nœuds la retiennent. |
| Confirmation du remboursement | Les deux nœuds revalident le bloc 105 et retrouvent **997 000 grains** sur la sortie attendue. |
| Dépense suivante | Les deux nœuds vérifient la dépense présignée, revalident le bloc 106 et retrouvent **994 000 grains** à la seconde destination. |

Les admissions et les soumissions ont été exécutées sur les nœuds natifs. Les confirmations utilisent les deux blocs PoUW déjà archivés. Les accès RPC autorisent uniquement les transactions du plan et les blocs de l'archive. Le journal, le reçu GitHub et les empreintes de la campagne ont été vérifiés. [Harnais](../../asset-exchange/qualification/pearl/native/qualify_fee_relief.py) · [Plan et blocs](research/2026-11-29/prl-fee-plan/README.md) · [Journal](research/2026-11-29/prl-fee-relief/native.jsonl) · [Empreintes](research/2026-11-29/prl-fee-relief/SHA256SUMS)

P4 dispose désormais d'une preuve de retour à l'admission après un dépassement du plafond. La campagne de congestion à 5 Mo sur six blocs Simnet demeure la preuve de pression et d'éviction. Un prix d'inclusion durablement supérieur au budget signé empêche toujours la sortie. P8 demande un signataire matériel et une interface capables d'afficher et de signer la dépense exacte. L'audit indépendant de P9 reste **NON RÉALISÉ**. [Congestion et signature](PEARL_PRL_PRESSURE_AND_SIGNER_2026-11-29.md)

Le code testé est `3c997f3704edeef8658dd05bba8613917be3dc88`. La CI de la PR, la fondation Exchange et la concurrence PostgreSQL passent sur cette révision. [Commit testé](https://github.com/khemisset18/gpubnb/commit/3c997f3704edeef8658dd05bba8613917be3dc88) · [CI](https://github.com/khemisset18/gpubnb/actions/runs/46267521867) · [Fondation](https://github.com/khemisset18/gpubnb/actions/runs/46267521795) · [PostgreSQL](https://github.com/khemisset18/gpubnb/actions/runs/46267521929)
