# Audit des licences · état au 13 décembre 2026

## Outillage

| Outil | Rôle | CI |
|---|---|---|
| `scripts/npm-qualify.mjs`, `scripts/license-guard.mjs` (existant) | npm : archives vérifiées, textes de licence comparés aux modèles SPDX, binaires, scripts d'installation, notices | License Guard · `npm-licenses` |
| `scripts/zero-royalty-inventory.mjs` (nouveau) | Cargo : licence lue dans le Cargo.toml de chaque archive vérifiée contre Cargo.lock. PyPI : licence lue dans le METADATA de chaque wheel vérifiée contre l'empreinte de l'index | License Guard · `zero-royalty` (Cargo re-dérivé à chaque exécution) |
| `scripts/zero-royalty.mjs` (nouveau) | Registre des droits, listes approuvée et bloquée, SBOM CycloneDX 1.6 et SPDX 2.3 du registre, contrôles du dépôt | License Guard · `zero-royalty` |
| `scripts/crate-notices.mjs` (étendu) | Notices Rust du Host Desktop et du programme d'escrow | License Guard · `zero-royalty` (`--check`) |
| `scripts/os-sbom-compare.mjs` (nouveau) | Paquets réellement présents dans l'ISO démarrée : zone d'archive, fichier copyright, licences DEP-5 | GPUbnb OS diagnostic |
| syft (SPDX) | SBOM de l'ISO, des images Workspace et du dépôt | GPUbnb OS diagnostic, Workspace licence inventory, License Guard |

ScanCode, ORT et FOSSology n'ont pas été intégrés : ils ne sont pas installables depuis ce réseau dans un délai raisonnable. Leur rôle (lecture des textes dans les archives) est couvert pour npm, Cargo et PyPI par les outils ci-dessus, et pour Debian par les fichiers copyright DEP-5. Il n'est **pas** couvert pour les binaires sans métadonnées des images de bureau (webtop) : ils restent UNKNOWN.

## Résultat du registre (`compliance/license-registry.json`)

| Écosystème | Composants | ALLOWED | Autres |
|---|---|---|---|
| npm (3 lockfiles) | 236 | 236 | — |
| Cargo · 3 inventaires (Host Desktop 459, escrow Solana 213, passerelle de contrôle 184), 670 crates distinctes | 670 | 670 | — |
| PyPI · agent | 12 | 12 | — |
| Décisions curées (pilotes, firmware, images, mineurs, codecs, plateformes, services) | 56 | 0 | 15 DENIED, 41 UNKNOWN |
| Actions GitHub | 22 | 0 | 22 UNKNOWN (licence non lue ; tags mobiles sauf anchore/sbom-action) |
| Téléchargements dynamiques | 5 | 0 | 5 UNKNOWN, dont 3 sans empreinte vérifiée |
| Paquets Debian de l'ISO GPUbnb OS Open (`compliance/os/gpubnb-os-open.packages.json`, mesurés dans l'image démarrée en CI, run 49181784171) | 290 | 15 | 83 CONDITIONAL, 192 UNKNOWN (voir ci-dessous) |

Total : 1 291 composants, dont 933 ALLOWED, 83 CONDITIONAL, 15 DENIED et 260 UNKNOWN. Les paquets ALLOWED le sont parce que leur licence est permissive (ou MPL-2.0 avec obligations remplies), lue dans l'archive à l'empreinte exacte, et que les notices sont livrées là où le composant est distribué. **Ce chiffre ne mesure pas la conformité du produit** : un seul composant refusé dans une combinaison suffit à la refuser.

### Paquets de l'ISO

L'ISO démarrée contient 290 paquets. Tous viennent de la zone `main` de Debian 13 et tous ont un fichier `/usr/share/doc/<paquet>/copyright` : aucun firmware, aucun paquet `non-free`. Le SHA-256 de chaque `.deb` est lu dans les index apt conservés dans l'image. Aucun paquet n'est présumé qualifié :

- **15 ALLOWED.** Leur fichier copyright ne nomme que des licences permissives SPDX, par exemple zlib1g, libexpat1, tini, libvulkan1 et ocl-icd-libopencl1.
- **83 CONDITIONAL** (`MISSING_SOURCE`). Leurs licences sont toutes SPDX, mais au moins l'une est GPL ou LGPL, et l'ISO n'est pas accompagnée de ses paquets source (B-04).
- **192 UNKNOWN** (`UNKNOWN_LICENSE`). 55 fichiers copyright sont en texte libre, par exemple python3.13, busybox-static et seabios. 137 nomment au moins une licence propre à Debian (`BSD-3-clause-Generic`, `GPL` sans version, `Khronos`, `SGI`, `public-domain`…) ou une licence que la politique ne classe pas encore (Artistic-1.0-Perl, BSD-4-Clause avec sa clause de publicité, GFDL). Exemples : linux-image, mesa, systemd, docker.io, containerd et qemu-system-x86.

La politique classe désormais LGPL-2.0 (copyleft faible), GPL-1.0-or-later (copyleft fort) et curl (permissive). Ces trois identifiants SPDX standard figuraient dans l'ISO sans classe.

Même pour les paquets ALLOWED, une reconstruction de l'ISO peut prendre d'autres versions, car le miroir Debian est mobile. Le comparateur le signale (`DIGEST_CHANGED`), et le refus est bloquant en mode publication.

## Codes de refus et tests

Chaque code a un cas positif et un cas négatif dans `scripts/zero-royalty.test.mjs` (22 tests) et `scripts/os-sbom-compare.test.mjs` (5 tests). Les refus d'admission sont dans `apps/api/test/admission-zero-royalty.test.ts` (10 tests).

| Code | Déclencheur |
|---|---|
| `UNKNOWN_LICENSE` | licence absente, illisible ou non classée |
| `BLOCKED_LICENSE` | licence non commerciale ou source-available (SSPL, BUSL, Elastic, Commons Clause, PolyForm-NC, CC-NC, RSALv2, propriétaire) |
| `RIGHT_UNKNOWN`, `RIGHT_DENIED`, `RIGHT_UNJUSTIFIED`, `RIGHT_CONDITIONAL` | droit inconnu, refusé, non applicable sans justification, conditionnel sans obligation |
| `HOSTING_RESTRICTED` | hébergement, location, charges des locataires ou accès distant refusés |
| `ROYALTY` | redevance, y compris en nature (frais de développeur, donation) |
| `EXTRA_AUTHORIZATION` | contrat, abonnement ou autorisation individuelle |
| `MISSING_NOTICE` | notice absente dans un contexte distribué, ou non embarquée par l'installateur |
| `MISSING_SOURCE` | copyleft distribué sans archive source conservée ; AGPL servi sans offre |
| `UNPINNED` | composant sans empreinte SHA-256 (ou sans commit pour une action) |
| `UNQUALIFIED_DOWNLOAD` | téléchargement sans empreinte ni attribut `integrity` vérifié |
| `EVIDENCE_MISSING`, `EVIDENCE_EXPIRED`, `REVOKED` | preuve absente, date de revue dépassée, révocation |
| `DIGEST_CHANGED`, `NOT_IN_REGISTRY`, `REMOVED`, `LICENCE_CHANGED`, `NON_FREE_AREA` | dépôt ou ISO différent de l'inventaire ; paquet hors `main` |
| fichier « stale or edited » | registre ou liste modifié à la main, ou devenu obsolète |

## Limites connues

- Les dépendances transitives Python ne sont pas verrouillées par le dépôt : seules les dépendances de premier niveau sont épinglées. Un `pip install` ultérieur peut résoudre d'autres versions que celles de l'inventaire. Correctif : un fichier de contraintes avec empreintes.
- Les inventaires Cargo sont des sur-ensembles : Cargo.lock ne distingue ni les dépendances de build ni les features.
- Les images de base référencées par tag (node, debian, rust, playwright) ne sont pas épinglées par empreinte.
