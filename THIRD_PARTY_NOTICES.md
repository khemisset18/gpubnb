# Notices des composants tiers

Ce fichier est un index : chaque produit distribué livre ses propres notices, générées depuis ses fichiers de verrouillage et vérifiées en CI (workflow License Guard). Les licences et droits de chaque composant sont dans `compliance/license-registry.json` ; les SBOM SPDX 2.3 et CycloneDX 1.6 sont dans `compliance/sbom/`.

| Produit | Notices | Générées par | Livrées |
|---|---|---|---|
| API (Node.js) et moteur Prisma | `apps/api/THIRD-PARTY-NOTICES.txt`, `apps/api/THIRD-PARTY-NOTICES.rust.txt` | `scripts/license-guard.mjs`, `scripts/crate-notices.mjs` | dans le dépôt seulement : l'API est un service exploité par GPUbnb, son image n'est pas distribuée et ne copie pas ces fichiers |
| Host Desktop (Tauri) | `apps/host-desktop/THIRD-PARTY-NOTICES.txt`, `apps/host-desktop/THIRD-PARTY-NOTICES.rust.txt` | `scripts/license-guard.mjs`, `scripts/crate-notices.mjs` | dans les installeurs (`bundle.resources` de `tauri.conf.json`) |
| Programme Solana `gpu_escrow` | `programs/gpu_escrow/THIRD-PARTY-NOTICES.rust.txt` | `scripts/crate-notices.mjs` | dans le dépôt ; le programme déployé sur la chaîne ne peut pas porter de fichier, et le registre traite ce contexte comme une distribution |
| GPUbnb OS (ISO) | `/usr/share/doc/<paquet>/copyright` de chaque paquet Debian, présence vérifiée en CI | `scripts/os-sbom-compare.mjs` | dans l'image ; la source correspondante n'est pas encore publiée (`docs/compliance/LEGAL_BLOCKERS.md`, B-04) |
| Images Workspace | `/usr/share/doc/<paquet>/copyright` pour les paquets Debian ou Ubuntu ; les autres composants ne sont pas couverts | workflow « Workspace licence inventory » | voir `docs/compliance/WORKSPACE_LICENSE_MATRIX.md` |

Les notices et copyrights des projets tiers sont reproduits tels que leurs archives les fournissent ; aucun n'est modifié. Le code propre à GPUbnb n'a pas de licence déclarée (`docs/compliance/INTELLECTUAL_PROPERTY_AUDIT.md`).
