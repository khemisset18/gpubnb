# GPUbnb Zero Royalty · plan directeur

Objectif : rendre GPUbnb indépendant des licences propriétaires payantes, des redevances et des autorisations commerciales individuelles, sans contourner aucune licence ni aucun verrou.

## Ce qui est en place (branche `claude/zero-royalty-independence`)

1. **Profil OPEN_ZERO_ROYALTY** (`compliance/open-policy.json`) :
   - douze droits par composant ;
   - toute valeur inconnue refuse le composant ;
   - aucune version future n'est qualifiée d'avance ;
   - revue des preuves au plus tard un an après leur consultation ;
   - aucun repli vers Licensed ou Experimental.
2. **Preuves** (`compliance/evidence/`) : 37 sources, chaque fichier nommé par son SHA-256 et conservé octet par octet (`-text` dans .gitattributes). Les 18 sources inaccessibles sont listées avec leur motif.
3. **Registre des droits** (`compliance/license-registry.json`), généré à partir de trois entrées :
   - les inventaires npm, Cargo et PyPI, dont les licences sont lues dans les archives vérifiées ;
   - les décisions curées (`compliance/curated-components.json`) ;
   - les analyses du dépôt : images de base, images d'exécution, téléchargements, actions de CI.

   Il produit aussi les listes `approved-artifacts.json` et `blocked-artifacts.json`, ainsi que les SBOM CycloneDX 1.6 et SPDX 2.3 (`compliance/sbom/`).
4. **Garde CI** : job `zero-royalty` du workflow License Guard. Il échoue sur :
   - un composant non inventorié ;
   - un lockfile, une épingle, une image de base ou un téléchargement modifié ;
   - une preuve altérée ou expirée ;
   - une modification manuelle du registre ou des listes ;
   - une offre d'admission citant un composant non ALLOWED.

   Aucune exception silencieuse n'est possible : tout composant non ALLOWED figure dans la liste bloquée, avec ses motifs.
5. **Notices** :
   - les installateurs du Host Desktop embarquent désormais leurs notices npm et les nouvelles notices Rust (459 crates) ;
   - le programme d'escrow a ses notices (213 crates) ;
   - les notices de l'API sont régénérées.
6. **Admission** : offre commerciale Zero Royalty, avec ces règles :
   - seul le profil OPEN est admis, sans repli ;
   - la combinaison doit être exacte : matériel, firmware, pilote, système, moteur, image, modèles, codecs, mode de virtualisation, usage ;
   - chaque composant porte son empreinte et sa décision APPROVED ;
   - une décision expirée ou révoquée refuse la combinaison.

   Le registre livré active l'offre sans combinaison, donc toute réservation payante est refusée.
7. **GPUbnb OS Open** : l'ISO démarrée en CI est inventoriée paquet par paquet. Le job refuse :
   - un paquet hors `main` ;
   - un paquet sans fichier copyright ;
   - un écart avec la liste de référence (`compliance/os/`) ;
   - un changement de licence ;
   - une autre archive pour une même version.

   La liste de référence vient de l'image du run 49181784171 : 290 paquets, tous dans `main`, tous avec copyright et empreinte `.deb`. Au registre : 15 ALLOWED, 83 CONDITIONAL (source à publier), 192 UNKNOWN (LICENSE_AUDIT.md).
8. **Images Workspace sans empreinte publiée** : elles sont reconstruites en CI depuis leur Dockerfile, sans publication, avec un SBOM et un inventaire dpkg (workflow « Workspace licence inventory »).

## Prochaines étapes, par ordre

1. Décision firmware du propriétaire (LEGAL_BLOCKERS.md, B-02). Sans elle, aucun GPU AMD ni Intel récent n'est admissible.
2. Essai matériel d'un iGPU Intel Gen9 à Gen12 sans GuC sur GPUbnb OS Open (Mesa Rusticl / Compute Runtime), puis d'un GPU AMD si l'exception firmware est retenue.
3. Lecture des licences Mesa, QEMU et libvirt dans l'inventaire ISO ; image source de l'ISO (B-04, B-05).
4. Image Compute ouverte (Debian main, OpenCL/Vulkan) qui remplace l'image CUDA, et image Mobile issue de `Dockerfile.open-tools`. Chacune doit avoir une empreinte publiée, un SBOM, des notices, la source correspondante et une décision au registre.
5. Épinglage des images de base et des actions de CI. Chargement de supabase-js sans CDN. Passage de Redis à Valkey.
6. Ajout de la première combinaison au registre d'admission, uniquement quand tous ses composants sont ALLOWED.

## Tableau final

| Composant actuel | Problème | Alternative | Droits établis | Redevance | Obligations | Preuve | Statut |
|---|---|---|---|---|---|---|---|
| Pilote NVIDIA 620.73.04 | Location et hébergement commercial interdits ; GeForce exclu du datacenter | nouveau + NVK (bloqué aussi par le firmware) ; AMD ou Intel | aucun pour la location | aucune | — | `d088d505751b` | DENIED |
| Firmware GSP NVIDIA | « No Rental », usage interne seulement | aucune pour Turing et ultérieurs | aucun pour la location | aucune | — | `bc5225a57f49` | DENIED |
| CUDA (images Compute et AI) | Location et modification interdites ; distribution restreinte | Mesa Rusticl, PoCL, Vulkan compute sur Debian main | aucun | aucune | — | `ad6f5853fba0` | DENIED |
| cuDNN, TensorRT, NCCL, NVENC, vGPU | Textes non lus ; vGPU sous licence payante | exclus | aucun | inconnue | — | inaccessible | UNKNOWN |
| Firmware amdgpu | Binaire sans droit de modification | aucune ; exception firmware à décider | 10/12 (ni modification ni redistribution modifiée) | aucune | notice | `572872598565` | DENIED (strict) |
| Firmware Intel GuC/HuC | Binaire sans droit de modification | iGPU Gen9 à Gen12 sans GuC | 10/12 | aucune | notice | `8542aeabf276` | DENIED (strict) |
| ROCm | Composants propriétaires présents, non inventoriés | Mesa Rusticl / RADV | non établis | inconnue | — | `0cfb96900df0` | UNKNOWN |
| Intel Compute Runtime | Non épinglé, dépendances non inventoriées | — | 12/12 au niveau licence (MIT) | aucune | notice | `987a002c6c9e` | UNKNOWN (non épinglé) |
| Mesa | Licence non lue (hôte inaccessible) | — | non établis | inconnue | — | inaccessible | UNKNOWN |
| Noyau Linux (nouveau, amdgpu, i915, KVM, VFIO) | Source correspondante non fournie avec l'ISO | image source live-build | 12/12 (GPL-2.0) | aucune | notice, source | `fb5a425bd3b3` | UNKNOWN (non épinglé, source manquante) |
| Docker Engine (moby) | Non épinglé dans le registre | — | 12/12 (Apache-2.0) | aucune | notice | `7c87873291f2` | UNKNOWN (non épinglé) |
| Docker Desktop (agent Windows) | Abonnement payant au-delà des seuils | GPUbnb OS Linux ; Docker Engine | — | conditionnelle | contrat | `44c39c5e346d` | DENIED |
| SDK Android Google (image Mobile) | Redistribution interdite | `Dockerfile.open-tools` (Debian) | non établis | aucune | — | `3013df6b7133` | DENIED |
| Images data/video/audio/api (Jupyter) | Contenu conda-forge non inventorié ; FFmpeg inconnu | reconstruction Debian | non établis | inconnue | — | — | UNKNOWN |
| Images developer, security-lab | Couches non inventoriées | reconstruction Debian | non établis | inconnue | — | — | UNKNOWN |
| Images cloud-desktop, creator, cad, gaming (webtop) | Couches non inventoriées ; images non publiées | bureau Debian (Xfce, TigerVNC, noVNC) | non établis | inconnue | — | `3972dc9744f6` (scripts seulement) | UNKNOWN |
| lolMiner 1.98a | Binaire fermé, frais de 1 à 2 % | retrait de l'offre | aucun | **oui** | — | `b505355c4ec2` | DENIED |
| XMRig 6.26.0 (binaire officiel) | Donation minimale de 1 % | build GPL depuis la source (décision du propriétaire) | 11/12 | **oui (en nature)** | notice, source | `43db798a411d` | DENIED |
| H.264/HEVC/AAC | Pools de brevets | AV1, VP9, Opus | non établis | inconnue | — | `98e5606cf275` | UNKNOWN |
| AV1, VP8/VP9 | Encodeurs non épinglés | — | licences de brevets gratuites | aucune | notice | `20678ab10402`, `cc3273e0694e` | UNKNOWN (non épinglés) |
| supabase-js via CDN | Téléchargement sans version ni `integrity` | paquet npm verrouillé | non établis | — | — | registre `download:` | UNKNOWN |
| Redis `7-alpine` | Tag mobile ; Redis 8 sous RSALv2/SSPL/AGPL | Valkey 8.1.12 (BSD-3) | — | — | — | `8681e4962ed3`, `9a67d40ae907` | UNKNOWN |
| 236 paquets npm, 670 crates, 12 distributions PyPI | — | — | 12/12 | aucune | notices livrées ; source MPL accessible | inventaires | ALLOWED |
