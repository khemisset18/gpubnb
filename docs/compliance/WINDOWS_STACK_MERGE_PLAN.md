# Fusion de la pile Windows native sur `main` : inventaire et plan (19 décembre 2026)

État : **non fusionnée**. Mesuré en fusionnant `qualification/windows-wts-hardening` (sommet de la pile
#194 à #417, plus le correctif `a7c00a69`) sur `qualification/consolidated-2026-12-19` : **35 fichiers en
conflit, environ 110 zones**, dont 33 dans les lockfiles (régénérables par `npm install --package-lock-only`).
Une fusion à trois voies par instruction (`;`, `,`, `{`, `}`) ne réduit pas ce nombre : ce sont de vrais
chevauchements, pas du bruit de ligne.

## 1. Incompatibilité d'architecture à trancher avant tout merge

| Sujet | `main` | Pile Windows | Conséquence |
|---|---|---|---|
| `agent/gpubnb_agent/workspace_gateway_v8.py` | couche **VM GPU** (VFIO), au-dessus de v7 | couche **reconnexion** (pause Docker 10 min), au-dessus de v7 | Même nom, deux rôles : conflit add/add. v9 et v10 Windows dépendent de la couche reconnexion. |
| Sessions VM sous la reconnexion | sans objet | `_pause_runtime_for_reconnect` met en pause le **conteneur Docker** | Une session VM n'a pas de conteneur : il faut une pause explicite (QEMU `stop`/`cont`) ou un refus côté API. Sans cela, calcul gratuit possible pendant la grâce. |
| Autorité d'admission | `admitLaunch`, `admittedImageDigest`, `admissionDecisionId` | `lockSelectedWorkspaceBooking`, `runtimeBackend`, `events`, `privateConsoleDesiredFields` | Les deux doivent coexister dans `server.ts`, `workspace-renter-routes.ts`, `workspace-gateway.ts` : aucune création de session sans décision d'admission **et** sans verrou de réservation. |
| `GATEWAY_WORKSPACE_SLUGS` | `…,'vm-gpu'` | `…,'cloud-desktop','creator','cad','gaming'` | Union, les slugs Windows restant refusés tant que `windowsNativeCommercialReleaseEnabled()` est faux. |

Décision proposée (à valider) : renommer la couche de `main` en `workspace_gateway_vmgpu.py`, la poser sur la
couche reconnexion, et refuser la grâce de reconnexion aux sessions `vm-gpu` tant qu'une pause QEMU n'est pas
qualifiée sur KVM réel.

## 2. Fichiers en conflit (zones)

`apps/api/src/server.ts` (8), `workspace-renter-routes.ts` (9), `workspace-gateway.ts` (2),
`rental-workflow-transactions.ts` (2), `machine-workspace-catalog.ts` (3), `workspace-manifests.ts` (2),
`rental-resource-routes.ts` (1), `rental-resource-authority.ts` (1), `machine-diagnostics-routes.ts` (1),
`prisma/schema.prisma` (2), `serializable-guard-allowlist.json` (1), tests API (4 fichiers, 7),
`agent/gpubnb_agent/{__init__,cli,client}.py` (1, 1, 2), `workspace_gateway_v8.py` (add/add),
`agent/tests/{test_agent_package_wiring,test_workspace_gateway}.py` (2, 2), `apps/host-desktop` (3),
`apps/web/*` (7 fichiers), workflows (5), `package.json` (4 + 3), lockfiles (33).

## 3. Ordre de résolution

1. Schéma Prisma et migrations (union des modèles ; contrôler l'ordre des migrations).
2. Couche agent (renommage VM GPU, chaîne `install_runtime_layers`), tests agent.
3. API : `server.ts`, routes locataire, passerelle, transactions de location ; `tsc --noEmit`.
4. Tests API sous PostgreSQL 16 et Valkey (suite de 776 tests sur `main`), plus les tests Windows.
5. Web, Host desktop, workflows, lockfiles.
6. Rejouer `node scripts/zero-royalty.mjs check` et `node scripts/global-matrix.mjs check`.

Aucune protection n'est retirée pour faire passer un test. Tout composant Windows reste désactivé par défaut.
