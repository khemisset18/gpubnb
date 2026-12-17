# Propriété intellectuelle du code GPUbnb

Audit factuel du dépôt au 13 décembre 2026. Ce n'est pas un avis juridique.

## Constats

- **Aucune licence n'est déclarée** pour le code de GPUbnb :
  - pas de fichier LICENSE, COPYING ou NOTICE à la racine ;
  - pas de champ `license` dans `package.json`, `apps/api/package.json`, `apps/host-desktop/package.json` ;
  - pas de champ `license` dans les `Cargo.toml` de `gpubnb-host-desktop`, `gpu_escrow`, `gpubnb-control-gateway`, ni dans `agent/pyproject.toml` ;
  - aucun en-tête SPDX.

  Par défaut, le code est donc « tous droits réservés » au profit de ses auteurs.
- L'historique compte quatre identités d'auteur :
  - le compte propriétaire du dépôt (378 commits) ;
  - un second compte contributeur (20 commits) ;
  - des commits rédigés avec l'assistance de Claude (17) ;
  - le robot GitHub Actions (10).

  La titularité des 20 commits du second compte suppose un accord de cession ou de licence de contribution, qui n'est pas dans le dépôt.
- Les crates propres (`gpubnb-host-desktop`, `gpu_escrow`, `gpubnb-control-gateway`) sont exclues des inventaires tiers : `ownCrates` dans `compliance/inventory/cargo-*.json`.
- Les notices tierces existantes sont préservées et complétées. Aucune notice ni aucun copyright existant n'a été retiré.
- Les marques tierces (NVIDIA, AMD, Intel, Docker, Android) apparaissent seulement de manière descriptive dans la documentation.

## Décisions réservées au propriétaire (rien n'a été changé)

1. Choisir une licence pour le code GPUbnb (propriétaire, ou open source) : le profil Zero Royalty ne l'impose pas. Cette PR ne modifie aucune licence.
2. Obtenir et archiver l'accord du second contributeur.
3. Décider s'il faut ajouter des en-têtes SPDX et viser la conformité REUSE ; la spécification reuse.software n'a pas été consultée, faute d'accès réseau.
4. Si le Host Desktop ou l'agent sont distribués sous une licence propriétaire, vérifier qu'aucun composant distribué n'impose une licence réciproque sur le code GPUbnb. Aujourd'hui, les seules licences copyleft distribuées sont MPL-2.0 (au niveau des fichiers), donc compatibles.
