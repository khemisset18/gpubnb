# Qualification des dépendances npm · 13 décembre 2026

## Résultat

Le contrôle intégral `License Guard` en mode `release` passe : **0 entrée bloquée sur 448** entrées des trois fichiers de verrouillage (`package-lock.json` 185, `apps/api/package-lock.json` 185, `apps/host-desktop/package-lock.json` 78). Au départ, 540 entrées héritées étaient bloquées.

Ce résultat couvre uniquement les dépendances npm. Il ne qualifie ni les images, ni les pilotes, ni le matériel, ni le reste de l'offre commerciale (voir [la qualification Open](2026-12-13-open.md)).

## Méthode

1. **Déduplication.** Les 448 entrées correspondent à 236 archives uniques identifiées par leur intégrité SHA-512. Un même `nom@version` avec deux intégrités différentes est un conflit bloquant. Chaque archive est téléchargée uniquement depuis `registry.npmjs.org`, vérifiée contre l'intégrité du verrou, puis lue en mémoire. Le lecteur tar refuse les chemins absolus et les `..`. L'empreinte de l'arborescence est enregistrée.
2. **Licences.** Chaque texte de licence est comparé mot à mot aux modèles de la [SPDX License List 3.28.0](../../config/license-guard/spdx/SOURCE.json), dont les fichiers sont épinglés par SHA-256. La zone de copyright reconnue ne doit contenir aucune clause juridique : une condition ajoutée au texte, à la ligne de copyright ou au titre (« Non-Commercial License ») empêche la reconnaissance. Les fichiers composites sont segmentés et chaque segment doit être reconnu. Les phrases de liaison admises sont listées. Les dérogations sont interdites.
   - 164 archives : texte de l'archive reconnu.
   - 65 archives sans texte de licence (paquets de plateforme esbuild, rollup, Tauri, AWS) : texte du dépôt amont au commit publié, épinglé par SHA-256 dans [`npm-upstream-licenses.json`](../../config/license-guard/npm-upstream-licenses.json).
   - 7 archives : détermination écrite et liée aux SHA-256 des fichiers examinés, dans [`npm-determinations.json`](../../config/license-guard/npm-determinations.json).
3. **Choix de licence.** Pour une expression `A OR B`, la licence retenue figure dans la revue (`electedLicense`). Ses obligations sont exigées. Pour `A AND B`, chaque licence doit être approuvée et toutes les obligations s'appliquent.
4. **Binaires.** 62 archives contiennent des binaires. Chacun est épinglé par SHA-256 dans [`npm-binary-components.json`](../../config/license-guard/npm-binary-components.json).
   - esbuild : graphe de modules Go embarqué limité à `golang.org/x/sys`, compilé avec go1.26.4. Les licences de Go et de `x/sys` sont ajoutées à la notice.
   - rollup, Tauri CLI, WebAssembly de Prisma : inventaire des crates Rust atteignables depuis le `Cargo.lock` amont, vérifiées par somme de contrôle dans `config/license-guard/components/`. Seules des licences permissives ou MPL-2.0 sont présentes.
   - fsevents : liens limités aux bibliothèques système de macOS.
5. **Scripts d'installation.** Quatre paquets exécutent un script à l'installation. Chaque fichier exécuté est épinglé par SHA-256 et revu.
   - Pour `@prisma/engines`, les moteurs natifs téléchargés depuis `binaries.prisma.sh` sont épinglés dans [`prisma-engines-c2990dca-downloads.json`](../../config/license-guard/components/prisma-engines-c2990dca-downloads.json) pour Linux x86-64 et arm64 avec OpenSSL 3.
   - `scripts/prisma-engines-verify.mjs fetch` vérifie les deux empreintes, le commit `c2990dca` intégré au binaire et l'appartenance de chaque chemin de crate compilé à l'inventaire revu. 127 et 124 crates ont été trouvées, aucune hors inventaire.
   - Après `npm ci`, `installed` refuse tout autre moteur. Ce contrôle a lieu dans la construction de l'image API.
6. **Preuves et notices.** Chaque revue référence ses preuves par SHA-256 dans `config/license-guard/evidence/` : notice, revue NOTICE Apache, détermination, binaires et scripts. Les notices de production sont générées par application.
   - [API](../../apps/api/THIRD-PARTY-NOTICES.txt) et [crates Rust des moteurs Prisma](../../apps/api/THIRD-PARTY-NOTICES.rust.txt), copiées dans l'image.
   - [Host Desktop](../../apps/host-desktop/THIRD-PARTY-NOTICES.txt).

## Remplacement effectué

`@solana/web3.js@1.98.4` était le seul chemin vers des composants dont les droits n'étaient pas compatibles ou ne pouvaient pas être établis.

- `rpc-websockets` : LGPL-3.0-only.
- `text-encoding-utf-8` : algorithmes repris du standard WHATWG sans licence déterminable.
- `tr46@0.0.3` : table Unicode sans texte de licence.
- `bs58@4.0.1` et `es6-promisify@5.0.0` : sans texte de licence, y compris aux commits publiés.
- `utf-8-validate` et `bufferutil` : binaires natifs.

Il a été remplacé par `apps/api/src/solana-address.ts` et `apps/api/src/solana.ts`. Ce code est vérifié contre des vecteurs produits par web3.js 1.98.4 : 256 contrôles de courbe, 16 PDA et 6 transactions identiques octet pour octet. 46 entrées ont été retirées par fichier de verrouillage.

## Déterminations enregistrées

| Archive | Licence retenue | Motif |
|---|---|---|
| `abstract-logging@2.0.1` | MIT | Aucun fichier de licence dans l'archive ni à la racine amont. MIT est déclaré par l'auteur dans `package.json` et le Readme. La notice reproduit le texte SPDX attribué à l'auteur. |
| `bowser@2.14.1` | `LicenseRef-bowser-MIT-with-contact-clause` | Texte MIT avec une condition propre aux distributions modifiées, qui doivent remplacer ou retirer les contacts de l'auteur. Le paquet est redistribué sans modification. Licence ajoutée à la politique avec sa description. |
| `cluster-key-slot@1.1.1` | Apache-2.0 | En-tête Apache où « library » remplace « file ». Le texte Apache SPDX est ajouté à la notice. |
| `exsolve@1.1.0` | MIT | Quatre textes MIT : exsolve, import-meta-resolve, Node.js et Joyent. |
| `giget@2.0.0` | MIT | MIT, avec des textes ISC et BlueOak-1.0.0 pour le code intégré. |
| `glob@14.0.6` | BlueOak-1.0.0 | Le préambule renvoie `src/` à ses propres licences. Ce dossier ne contient que les sources de glob. |
| `source-map-js@1.2.1` | BSD-3-Clause | Clause 3 au libellé Mozilla. Dépendance de développement de Host Desktop. |

## Contrôles en CI

Le workflow `License Guard` exécute à chaque push et à chaque PR :

```bash
node --test scripts/license-guard.test.mjs scripts/npm-qualify.test.mjs
node scripts/npm-binary-review.mjs --check
node scripts/npm-qualify.mjs check --cache "$RUNNER_TEMP/npm-archives"
node scripts/license-guard.mjs release "$RUNNER_TEMP/npm-licenses"
node scripts/prisma-engines-verify.mjs fetch
node scripts/crate-notices.mjs apps/api/THIRD-PARTY-NOTICES.rust.txt … --check
```

`npm-qualify check` retélécharge chaque archive et refait toute l'analyse. Il échoue si l'inventaire, les revues, les preuves ou les notices changeraient. Un nouveau paquet sans preuve bloque donc la CI. Les preuves, références SPDX et notices sont exclues de la normalisation des fins de ligne de Git (`.gitattributes`), car elles sont adressées par SHA-256.

## Limites

- L'inventaire des crates est l'ensemble atteignable dans le `Cargo.lock` amont. C'est un sur-ensemble du code lié. Les obligations MPL-2.0 sont couvertes par l'indication de la source des crates dans la notice.
- Les moteurs Prisma ne sont épinglés que pour Linux x86-64 et arm64 avec OpenSSL 3. Toute autre cible est refusée.
- Les déterminations et la licence `LicenseRef` doivent être validées par une personne habilitée à la revue juridique avant exploitation commerciale.
