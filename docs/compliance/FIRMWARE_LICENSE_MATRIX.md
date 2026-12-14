# Matrice des firmwares · profil OPEN_ZERO_ROYALTY

Source : dépôt linux-firmware au commit `bccca66f16378bc0097dccadf42b64cf08afb8f5` (gitlab.com/kernel-firmware/linux-firmware, consulté le 13 décembre 2026). Les sections GPU du fichier WHENCE sont conservées en extrait (`dbe824003738`) et les critères d'acceptation du projet le sont en entier (`a421f468e754`).

GPUbnb OS est construit avec `--archive-areas main` (live-build). Aucun paquet `non-free-firmware` n'y est installé. Le job « GPUbnb OS diagnostic » le vérifie sur l'image démarrée (`scripts/os-sbom-compare.mjs` : refus de tout paquet hors `main`).

## Droits par licence de firmware GPU

| Licence | Usage commercial | Hébergement / location | Redistribution | Modification | Redevance | Autorisation | Décision stricte |
|---|---|---|---|---|---|---|---|
| LICENCE.nvidia (`bc5225a57f49`) | limité à l'entreprise du client | **refusé** (« No Rental ») | binaires non modifiés, pour un OS sous licence OSI | **refusée** | aucune | aucune | DENIED |
| LICENSE.amdgpu (`572872598565`) | permis à toute personne | aucune restriction écrite | binaire, avec notices | **refusée** (binaire seul, pas d'ingénierie inverse) | « free of any license fees » | aucune | DENIED (modification) |
| LICENSE.radeon (`fc6223d4bfe9`) | identique en substance à amdgpu | aucune restriction écrite | binaire | refusée | aucune | aucune | DENIED (modification) |
| LICENSE.i915 / LICENSE.xe (`8542aeabf276`, `26b3c946f1f3`) | usage binaire permis | aucune restriction écrite | binaire sans modification | **refusée** | licence de brevets gratuite, limitée à l'usage seul ou avec un OS sous licence OSI | aucune | DENIED (modification) |

Le profil strict exige les douze droits, y compris la modification et la redistribution des modifications. Un firmware distribué en binaire seul ne les accorde jamais. Le registre le refuse donc, sans exception silencieuse.

## Décision à prendre par le propriétaire

Trois voies existent. Aucune n'est activée par ce travail :

1. **Rester strict** : aucun GPU moderne n'est admissible. Seuls les iGPU Intel Gen9 à Gen12 sans GuC peuvent tourner sans firmware ; leur qualification exige encore un essai matériel.
2. **Exception firmware documentée** : accepter un firmware binaire dont la licence donne gratuitement à toute personne l'usage et la redistribution, sans restriction d'usage, d'hébergement ni de location, en renonçant aux seuls droits de modification. AMD (LICENSE.amdgpu) remplit ces conditions selon le texte lu ; Intel GuC/HuC aussi, avec une licence de brevets limitée aux OS OSI ; NVIDIA ne les remplit pas (« No Rental »). Cette exception serait un nouveau profil, versionné dans `compliance/open-policy.json` et approuvé par le propriétaire. Il est préférable de la faire relire par un juriste. Elle ne doit pas être ajoutée en silence au registre.
3. **Matériel à firmware ouvert** : aucune solution GPU de calcul grand public n'existe aujourd'hui.

## Ce qui reste à établir même avec l'exception

- La version exacte et l'empreinte de chaque fichier de firmware chargé : il faut un paquet `firmware-amd-graphics` ou `firmware-intel-graphics` épinglé, qui viendrait de non-free-firmware. Son ajout à l'ISO demande de modifier les zones d'archive, donc une décision explicite.
- Les obligations de notice : reproduire la licence avec le firmware dans l'ISO.
- La conformité export (clause « export laws » d'AMD), selon le pays du fournisseur et du locataire.
