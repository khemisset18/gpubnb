# Viabilité juridique de GPUbnb en place de marché

Mise à jour : 14 décembre 2026. Étude gratuite, fondée sur des textes publics. **Ce n'est pas un avis juridique** : la section 9 liste les questions à soumettre à un avocat spécialisé. Chaque constat est marqué **Établi** (le texte le dit), **Argument** (lecture défendable, non tranchée) ou **Inconnu**. Les licences citées par empreinte sont stockées dans `compliance/evidence/`. La matrice machine est `compliance/marketplace/admission-matrix.json`, vérifiée par `node scripts/marketplace-matrix.mjs check`.

Prolonge, sans les refaire : `NVIDIA_TURING_QUALIFICATION.md` (PR #443), `NVIDIA_OWNER_RENTAL_STUDY.md` (PR #444), `FIRMWARE_LICENSE_MATRIX.md`, `GPU_DRIVER_LICENSE_MATRIX.md`, `COMMERCIAL_HOSTING_RIGHTS.md`.

## 1. Réponse courte

1. **Le modèle économique change le résultat, pas seulement le discours.** Les licences NVIDIA interdisent au licencié de louer *le logiciel* (`LICENCE.nvidia` 2.1.3) ou de fournir un *service d'hébergement commercial* avec le pilote (licence du pilote 2.7). Elles ne disent rien de la location du *matériel*, dont NVIDIA écrit lui-même qu'il « is sold, but this agreement does not cover that sale » (`bc5225a57f49`, préambule). La question décisive est donc : **qui obtient et exécute le logiciel NVIDIA, et pour l'usage de qui ?**
2. **Deux modèles rendent NVIDIA admissible sur le texte, toutes générations, sans autorisation individuelle** : la location physique du matériel (modèle 1) et la location à distance d'une machine complète **où le client installe lui-même son système et ses firmwares** (modèle 2, « bare metal » ou VM avec la carte entière en VFIO). Le propriétaire ne fournit alors que du matériel et un hyperviseur libre ; le client est le licencié NVIDIA et l'utilise pour sa propre « Enterprise ». C'est un **Argument fort, non une certitude** : aucun texte ni décision ne le confirme expressément.
3. **Le pilote propriétaire GeForce reste exclu même dans ces modèles** : 2.8 le limite aux produits GeForce « you own ». Le client locataire ne possède pas la carte. Avec la pile libre (nouveau + NVK + Rusticl/IREE/CubeCL), cette clause ne s'applique pas.
4. **AMD et Intel sont admissibles dans les cinq modèles** sur le texte de leurs firmwares (aucune restriction d'usage, d'hébergement ni de location), sous le profil FW_R1 déjà accepté (D-1). Restent l'essai matériel et une relecture juridique.
5. **Vendre de la puissance de calcul ou exécuter des tâches (modèles 3 et 4) avec du matériel NVIDIA Maxwell 2+** : le propriétaire exécute lui-même le firmware pour le compte d'un tiers. Le blocage devient une question d'interprétation (`NVIDIA_OWNER_RENTAL_STUDY.md`) : **non qualifiable** sans avis écrit.
6. **La mise en relation décentralisée (modèle 5) ne change aucune licence** : elle hérite du modèle choisi par les parties. Elle ne supprime pas les obligations de plateforme de GPUbnb (DSA, Code de la consommation, DAC7).

Aucune configuration n'est déclarée qualifiée : la décision globale reste **NO-GO** jusqu'aux essais matériels et à la relecture juridique (section 8).

## 2. Les cinq modèles et les droits de chacun

| # | Modèle | Qui exécute le firmware et le pilote | Qui est licencié NVIDIA/AMD/Intel | Contrat principal |
|---|---|---|---|---|
| 1 | Location de matériel physique | Le client, sur sa propre machine | Le client | Louage de chose (C. civ. art. 1709) entre propriétaire et client |
| 2 | Location à distance d'une machine complète | Le client, dans son système (bare metal) ou sa VM (carte entière en VFIO) ; l'hôte ne charge aucun firmware GPU | Le client | Louage de chose à distance ou prestation d'infrastructure (IaaS) |
| 3 | Vente de puissance de calcul | Le propriétaire (son OS, son firmware), le client envoie un conteneur | Le propriétaire | Prestation de service |
| 4 | Exécution de tâches pour le client | Le propriétaire, avec ses logiciels, sur les données du client | Le propriétaire | Prestation de service (contrat d'entreprise, C. civ. art. 1710) |
| 5 | Mise en relation décentralisée | Selon le modèle 1 à 4 retenu par les parties | Selon ce modèle | Contrat direct propriétaire-client ; GPUbnb tiers intermédiaire |

### 2.1 Obligations de chaque acteur, communes aux modèles

| Acteur | Droits | Obligations |
|---|---|---|
| **GPUbnb** (commission) | Facturer l'intermédiation ; fixer les conditions d'admission sur la plateforme | Plateforme en ligne : information loyale sur le classement, les liens et la rémunération (C. consom. L111-7, D111-6 s.) ; si des consommateurs achètent à des professionnels, traçabilité des vendeurs (DSA, règl. (UE) 2022/2065, art. 30) ; déclaration annuelle des revenus des vendeurs (DAC7, CGI art. 1649 ter A à E), sous réserve que la location de GPU entre dans son champ (Inconnu, Q-8) ; relations avec les propriétaires professionnels (règl. (UE) 2019/1150, P2B) ; licences de tout ce que GPUbnb distribue (ISO, images, agent) ; refus serveur des combinaisons non admises |
| **Propriétaire** | Disposer de son matériel et le louer (C. civ. art. 544, 1709) | Respecter les licences des logiciels **qu'il** exécute ; ne fournir au client aucun logiciel qu'il n'a pas le droit de lui fournir ; délivrer le matériel annoncé ; obligations fiscales sur ses revenus |
| **Client** | Utiliser le matériel loué ou le service acheté | Respecter les licences des logiciels **qu'il** apporte ou installe (déjà imposé par Vast.ai et Clore.ai, section 6) |

### 2.2 Modèle 1 : location de matériel physique

- **Établi.** Le firmware NVIDIA n'est pas stocké sur la carte : nouveau le charge depuis `/lib/firmware` de la machine hôte (WHENCE `caca232b7d04`, code `fbc51944c095`). Une carte livrée seule ne contient que son VBIOS.
- **Établi.** `LICENCE.nvidia` exclut expressément la vente du matériel de son objet (préambule). La location d'un bien meuble relève du louage de choses (C. civ. art. 1709).
- **Argument.** Le propriétaire ne loue aucun logiciel ; le client obtient lui-même le firmware (il est « Customer », 1.1) et l'utilise pour son propre compte (2.1.1). Aucune clause n'est enfreinte. En droit d'auteur, l'ADPIC (art. 11) et le traité OMPI WCT (art. 7.2.i) excluent le droit de location des programmes « where the program itself is not the essential object of the rental ».
- **Inconnu.** La licence du VBIOS (code exécuté sur la carte, livré avec le matériel) : aucun texte public trouvé. À poser à un avocat (Q-3).
- Limite : modèle peu adapté au marché (logistique, assurance, caution), mais juridiquement le plus propre.

### 2.3 Modèle 2 : location à distance d'une machine complète

Variante retenue : **l'hôte GPUbnb OS ne charge aucun pilote ni firmware GPU**. La carte est liée à `vfio-pci` et passée entière à la VM du client (KVM, QEMU, VFIO, GPL-2.0), ou la machine est louée nue et le client y installe son système.

- **Argument fort.** Le client obtient lui-même le firmware (par exemple le paquet de sa distribution) : il est « Customer » et l'utilise « within Customer's Enterprise » (2.1.1). Le propriétaire ne fournit que du matériel et un hyperviseur libre : il ne loue pas le logiciel (2.1.3).
- **Établi, pilote propriétaire.** 1.1c permet de « Deploy, for your own use, the SOFTWARE on infrastructure you own **or lease** » : le texte vise expressément l'infrastructure louée. Mais 2.8 limite le logiciel GeForce/Titan aux produits « you own » : le client locataire ne possède pas la carte, donc **GeForce/Titan avec pilote propriétaire reste exclu**. Pour les cartes non GeForce (RTX professionnelles, datacenter), 2.8 ne s'applique pas ; 1.1c semble le permettre (Argument), sous réserve des conditions propres à ces gammes, non lues (Q-4).
- **Condition décisive.** Si GPUbnb ou le propriétaire **fournit** le firmware au client dans une image payante à durée limitée, on retombe dans la question « rent the SOFTWARE » (GPUbnb ou le propriétaire étant alors le Customer qui remet le logiciel). La redistribution gratuite et non modifiée pour un OS libre est permise (2.1.2), mais son articulation avec une location payante est **Inconnue** (Q-2). Règle de conception : le firmware NVIDIA arrive dans la VM depuis une source choisie par le client (dépôt de sa distribution), jamais depuis une image facturée par GPUbnb.
- **Technique.** Déjà en place côté libre : KVM/VFIO (registre ALLOWED). À construire : provisionnement VFIO « carte entière » sans chargement de nouveau sur l'hôte, réinitialisation et effacement de la VRAM entre locations, preuve que l'hôte n'a lu aucun fichier `nvidia/*` (le banc de la PR #443 journalise déjà les firmwares lus).

### 2.4 Modèle 3 : vente de puissance de calcul

Le propriétaire fait tourner son système, ses pilotes et son firmware ; le client envoie des conteneurs.

- **NVIDIA pilote propriétaire : Établi, refusé** (2.7 « commercial hosting services », 1.1c « for your own use »).
- **NVIDIA nouveau + firmware : Inconnu** (`NVIDIA_OWNER_RENTAL_STUDY.md` : 2.1.1 « Enterprise » et 2.1.3 non tranchés).
- **NVIDIA Kepler, GM107, GM108 : candidats** (aucun fichier NVIDIA).
- **AMD, Intel : candidats** (FW_R1).

### 2.5 Modèle 4 : exécution de tâches pour le compte du client

Le propriétaire exécute des tâches définies (rendu, inférence d'un modèle libre, transcodage) et livre le résultat ; le client n'exécute pas de code arbitraire.

- **Argument.** C'est le modèle le plus favorable à l'usage par le propriétaire « within Customer's Enterprise » : il utilise le logiciel dans sa propre activité et ne vend que le résultat, comme un studio de rendu. `LICENCE.nvidia` n'a pas de clause « service bureau ».
- **Contre-argument.** Le calcul est fait pour un tiers, à la demande. Le pilote propriétaire interdit « commercial hosting services » : un service d'exécution de tâches clientes pourrait y être assimilé. **Pilote propriétaire : refusé par prudence ; nouveau + firmware : Inconnu, mais mieux placé qu'au modèle 3** (Q-1).

### 2.6 Modèle 5 : mise en relation décentralisée

- **Établi.** La décentralisation (annuaire pair à pair, paiement direct) ne modifie aucune licence : le propriétaire et le client restent soumis aux mêmes textes selon le modèle 1 à 4 qu'ils pratiquent.
- **Établi.** Un opérateur qui met en relation des parties à titre professionnel, même gratuitement, est « opérateur de plateforme en ligne » (C. consom. L111-7). Une commission rend cette qualification certaine.
- **Argument.** Moins GPUbnb distribue et opère de logiciel (ISO, images), moins sa responsabilité pour incitation (`NVIDIA_OWNER_RENTAL_STUDY.md` 4.4) est exposée. Mais un intermédiaire qui organise la location (OS, admission, facturation) ne peut pas se dire étranger à ce qu'il organise.

## 3. Licences par constructeur et génération

### 3.1 NVIDIA

| Génération | Pile libre : firmware nécessaire au calcul | Licence | Pilote propriétaire |
|---|---|---|---|
| Tesla (G80-GT200), Fermi | Microcode écrit par nouveau ; pas de NVK (Kepler minimum) | Libre | Branches legacy, hors support |
| Kepler (GK10x, GK110, GK208), Maxwell 1 (GM107, GM108) | **Aucun fichier NVIDIA** (`82e3f794c8a8`, `dbf3d62b04a0`) | MIT (nouveau) | 2.7, 2.8 |
| Maxwell 2, Pascal, Volta | Firmware signé `acr/gr/sec2` ; pas de reclocking | `LICENCE.nvidia` (`bc5225a57f49`) | 2.7, 2.8 |
| Turing, Ampere, Ada, Blackwell (GSP) | Firmware signé ou GSP (`45e36f384792`, `3e280f44490c`) | `LICENCE.nvidia` | 2.7, 2.8 |
| Hopper, cartes datacenter | GSP | `LICENCE.nvidia` ; conditions datacenter non lues | Non lu (Q-4) |

Règles du texte, toutes générations : `LICENCE.nvidia` 2.1.1 (usage dans l'« Enterprise » du Customer), 2.1.2 (redistribution non modifiée pour un OS libre), 2.1.3 (« No Rental », pas d'ingénierie inverse, NVIDIA seulement). Pilote 620.73.04 (`d088d505751b`) : 1.1c, 2.6 (pas de contournement), 2.7, 2.8. CUDA (`ad6f5853fba0`) : ni location, ni distribution hors portions désignées.

### 3.2 AMD

| Génération | Pilote | Firmware | Licence du firmware | Restriction de location |
|---|---|---|---|---|
| GCN 1 (Southern Islands) | radeon ou amdgpu | obligatoire | `LICENSE.radeon` (`fc6223d4bfe9`) | aucune écrite |
| GCN 1.2+ à RDNA 4, CDNA | amdgpu | obligatoire | `LICENSE.amdgpu` (`572872598565`) : « free of any license fees », toute personne, binaire seul | aucune écrite |

Obligations : reproduire la notice ; pas d'ingénierie inverse ; contrôle des exportations (clause « export laws », EAR). Espace utilisateur : Mesa (RADV, RadeonSI, Rusticl), ROCm en partie propriétaire (sous-répertoire « proprietary », non retenu).

### 3.3 Intel

| Génération | Firmware nécessaire | Licence | Restriction de location |
|---|---|---|---|
| Gen9 à Gen12 avant Alder Lake-P (i915, execlists) | aucun pour le calcul (GuC/HuC/DMC facultatifs) | — | — |
| Alder Lake-P et suivants, Arc (GuC obligatoire), xe | GuC/HuC/GSC | `LICENSE.i915`, `LICENSE.xe` (`8542aeabf276`, `26b3c946f1f3`) : usage et redistribution binaires sans modification | aucune écrite |

Point d'attention, **Établi** : la licence de brevets Intel ne couvre le firmware que « alone, or in combination with an operating system licensed under an approved Open Source license ». Un hôte sous Windows sort de cette licence de brevets. GPUbnb OS (Linux) y reste.

## 4. Droit français et européen

| Sujet | Texte | Portée pour GPUbnb | Statut |
|---|---|---|---|
| Propriété du matériel | C. civ. art. 544 (propriété), 1709 (louage de choses), 1710 (louage d'ouvrage) | Le propriétaire peut louer sa carte ; la licence logicielle est un contrat distinct, qui ne suit pas le matériel | Établi |
| Droit de location du logiciel | Directive 2009/24/CE art. 4.1.c ; CPI L122-6 3° | L'auteur contrôle la location des **exemplaires** du programme. L'accès à distance à un service n'est pas clairement une location d'exemplaire | Argument |
| Location d'un matériel contenant un programme | ADPIC art. 11 ; WCT art. 7.2.i (UE partie) | Pas de droit de location quand le programme n'est pas « l'objet essentiel » de la location | Argument (transposition UE à confirmer, Q-5) |
| Épuisement | CJUE C-128/11 *UsedSoft*, 3 juillet 2012 | Le droit de distribution d'une copie vendue pour une durée illimitée s'épuise ; mais l'épuisement ne couvre pas la location, et le firmware NVIDIA est concédé, non vendu | Argument limité |
| Utilisateur légitime, correction d'erreurs, interopérabilité | Directive 2009/24/CE art. 5, 6 et 8 ; CPI L122-6-1 ; CJUE C-13/20 *Top System*, 6 octobre 2021 | Les clauses « no reverse engineering » ne peuvent pas interdire la décompilation nécessaire à l'interopérabilité (art. 6, clause contraire nulle, art. 8). **Cela n'autorise ni à modifier un firmware signé, ni à contourner la signature, ni à lever « No Rental »** | Établi (principe) ; sans effet sur le blocage |
| Opposabilité de la licence | C. civ. art. 1119 (conditions générales) | Un propriétaire particulier qui installe un paquet de firmware sans voir la licence y est-il lié en France ? Le choix du droit californien vaut-il contre un consommateur ? | Inconnu (Q-6). GPUbnb ne s'appuiera pas sur cette faille |
| Concurrence | TFUE art. 102 ; C. com. L420-2 | Une clause d'un acteur dominant qui interdit aux acheteurs d'exploiter le matériel acheté peut être discutée comme abus. L'Autorité de la concurrence enquête sur le secteur des cartes graphiques (visites de septembre 2023, CUDA cité) | Argument ; voie de saisine gratuite (D-10) |
| Plateformes | Règl. (UE) 2022/2065 (DSA) art. 6 et 30 ; C. consom. L111-7 et L111-7-1 ; règl. (UE) 2019/1150 (P2B) | Obligations de transparence et de traçabilité ; l'exemption de l'hébergeur ne couvre pas une plateforme qui présente l'offre comme la sienne | Établi (principe) |
| Fiscalité des plateformes | Directive (UE) 2021/514 (DAC7) ; CGI art. 1649 ter A à E | Déclaration annuelle des revenus des vendeurs ; champ pour la location de GPU à confirmer | Inconnu (Q-8) |
| Exportations | Clause export AMD ; EAR (États-Unis) ; règl. (UE) 2021/821 (double usage) | Filtrage des pays et des clients pour certaines cartes et certains usages | Inconnu (Q-9) |

Sources des textes : Légifrance et EUR-Lex n'étaient pas lisibles depuis cet environnement (domaines hors liste réseau, D-7). Les dispositions sont citées par leur numéro officiel ; les résumés de jurisprudence s'appuient sur les commentaires publics listés en section 10. Une relecture sur les textes officiels est nécessaire avant toute décision.

## 5. Ce que GPUbnb ne fera pas

- Aucun contournement de signature, aucun firmware modifié, aucune extraction de clé (`LICENCE.nvidia` 2.1.3, pilote 2.6, directive 2009/24/CE art. 7.1.c).
- Aucune lecture opportuniste d'une incertitude comme une permission : une case **Inconnu** n'est jamais admise.
- Aucune admission fondée sur l'existence des concurrents (section 6).

## 6. Plateformes concurrentes (conditions publiques, sans valeur de preuve de légalité)

| Plateforme | Modèle | Ce que disent leurs conditions | Source |
|---|---|---|---|
| Vast.ai | Place de marché (2 et 3) ; l'hôte installe le pilote NVIDIA | Fournisseurs « independent contractors » ; le client déclare avoir les droits sur les logiciels qu'il exécute ; rien trouvé sur la licence du pilote de l'hôte | [vast.ai/terms](https://vast.ai/terms), [docs.vast.ai](https://docs.vast.ai/host/hosting-overview) |
| Clore.ai | Place de marché (2 et 3), location « bare metal » | Se présente comme « marketplace only », ne possède ni n'opère les serveurs ; le client doit détenir les licences de ce qu'il installe ; Windows Server fourni « with licensing » | [clore.ai/terms-and-conditions](https://clore.ai/terms-and-conditions), [docs.clore.ai/legal/terms-of-service](https://docs.clore.ai/legal/terms-of-service), [bare metal](https://docs.clore.ai/for-renters/bare-metal-rental) |
| Salad | Particuliers (« Chefs ») qui prêtent leur PC de jeu (3) | Le Chef supporte électricité et usure, s'engage à ne pas accéder aux charges des clients ; rien trouvé sur les licences NVIDIA | [salad.com/terms/chefs](https://salad.com/terms/chefs/), [docs.salad.com](https://docs.salad.com/products/sce/faqs) |
| Akash | Réseau décentralisé (5 sur 3) | Documentation : le pilote NVIDIA est installé par le NVIDIA GPU Operator dans Kubernetes, pas sur l'hôte ; aucune clause de licence trouvée | [akash.network GPU support](https://akash.network/docs/providers/setup-and-installation/kubespray/gpu-support/) |
| io.net | Réseau décentralisé (5 sur 3) | Conditions non trouvées par la recherche publique | — |

Constat : aucune de ces plateformes n'affiche d'autorisation NVIDIA ni ne traite publiquement la clause 2.7 ou 2.8 ; toutes reportent sur le client la responsabilité de ses propres logiciels. NVIDIA a déjà fait suspendre une offre GeForce/TITAN chez Sakura Internet en décembre 2017 ([TechPowerUp](https://techpowerup.com/239994/nvidia-forbids-geforce-driver-deployment-in-data-centers)). Leur existence prouve une tolérance, pas un droit.

### 6.1 Comment ils montent concrètement leur offre (recherche du 14 décembre 2026)

Deux familles techniques coexistent. Elles ne sont pas équivalentes au regard des licences.

**Famille A : conteneur sur le pilote de l'hôte.** L'hôte installe lui-même le pilote propriétaire NVIDIA ; le client apporte son image Docker avec son propre CUDA.

| Plateforme | Ce qui est documenté | Source |
|---|---|---|
| Vast.ai (mode Docker) | L'hôte installe le pilote NVIDIA avec l'OS ; les images de base sont `nvidia/cuda` ou `rocm`, le pilote vient donc de l'hôte | [docs.vast.ai hosting overview](https://docs.vast.ai/host/hosting-overview), [templates](https://docs.vast.ai/instances/templates) |
| Clore.ai | Sous HiveOS ou Ubuntu, l'hôte installe le pilote (versions 580/590 recommandées) ; l'installateur Clore ne l'installe pas et exige `nvidia-smi` fonctionnel ; le client apporte CUDA dans son image | [docs.clore.ai, installation](https://docs.clore.ai/gpu-marketplace/install-clore.ai-hosting) |
| RunPod Community Cloud | Hôtes soumis à KYC ; **le programme n'accepte plus de nouveaux hôtes**, RunPod oriente vers son « Secure Cloud » en datacenter | [docs.runpod.io/hosting](https://docs.runpod.io/hosting) |
| Salad | Conteneurs sous WSL sur des PC de jeu Windows : pilote Windows de l'hôte | [support.salad.com](https://support.salad.com/article/333-chopping-power) |
| io.net | Guide Windows : installer Docker puis le pilote NVIDIA de la carte | [developers.io.net](https://developers.io.net/docs/installing-on-windows) |
| Akash | Le pilote est déployé par le NVIDIA GPU Operator dans Kubernetes plutôt qu'installé à la main ; c'est toujours le pilote NVIDIA, sur l'hôte | [akash.network GPU support](https://akash.network/docs/providers/setup-and-installation/kubespray/gpu-support/) |

Lecture : c'est exactement l'acte que visent les clauses 2.7 (« commercial hosting services ») et 2.8 (datacenter, « you own ») du pilote. Ces plateformes ne le résolvent pas : elles font déclarer au client qu'il détient les licences de **ses** logiciels (Vast.ai, Clore.ai), se présentent comme simples places de marché (Clore.ai : « marketplace only ») et comptent sur la tolérance de NVIDIA. La seule évolution visible va vers les datacenters sous contrat : RunPod a fermé son programme communautaire, Vast.ai certifie des datacenters (au moins 5 serveurs, société enregistrée, accord signé). **GPUbnb ne peut pas reprendre la famille A sous Zero Royalty.**

**Famille B : machine virtuelle avec la carte entière (VFIO).** L'hôte n'utilise pas la carte : il la lie à `vfio-pci` et la passe à une VM. Le pilote tourne dans la VM.

| Plateforme | Ce qui est documenté | Source |
|---|---|---|
| Vast.ai (mode VM) | Fonction optionnelle, testée automatiquement par le logiciel hôte ; **réservée aux GPU grand public** (RTX 4090, 5090), refusée sur les GPU datacenter ; accès root du client | [docs.vast.ai/host/vms](https://docs.vast.ai/host/vms), [vast.ai/papers](https://vast.ai/papers) |
| TensorDock | Hyperviseur maison basé sur libvirt/KVM installé par l'hôte (Ubuntu 22.04) ; VM isolées, GPU dédié en passthrough ; le client n'accède pas à la machine nue | [tensordock.com/host](https://tensordock.com/host) |
| Golem Network | Image live USB (`golem-gpu-live`) : QEMU/KVM et VFIO passent la carte NVIDIA à la VM du fournisseur ; l'image contient OS, pilotes et logiciel Golem ; runtime `vm-nvidia` côté client | [docs.golem.network](https://docs.golem.network/docs/providers/gpu/gpu-golem-live), [blog Golem](https://blog.golem.network/ai-gpu-roadmap-spotlight-gpu-provider/) |

Lecture : c'est la base technique du modèle 2 (section 2.3), déjà pratiquée à l'échelle sur des cartes GeForce. Mais **aucune de ces plateformes ne documente que le pilote ou le firmware de la VM vient du client** : chez Golem, l'image fournie contient les pilotes ; chez Vast.ai et TensorDock, rien de public ne le précise. Elles résolvent l'isolation, pas la licence.

### 6.2 Ce que GPUbnb reprend, et la différence qui compte

| Reprendre | Origine | Pourquoi c'est compatible |
|---|---|---|
| Carte entière en VFIO, hôte sans pilote GPU | Vast.ai VM, TensorDock, Golem | Libre (KVM, QEMU, VFIO, GPL-2.0) ; déjà ALLOWED au registre |
| Clé USB live qui ne touche pas au disque de l'hôte | Golem `golem-gpu-live` | GPUbnb OS et l'ISO de banc de la PR #443 le font déjà |
| Test automatique d'éligibilité VFIO de la machine | Vast.ai | À ajouter au banc (`gpubnb_gpu_bench.py`) : groupes IOMMU, reset de la carte |
| Client responsable des licences de ses logiciels ; plateforme « simple intermédiaire » ; hôtes indépendants | Vast.ai, Clore.ai | Clause utile, mais qui ne suffit pas seule (`NVIDIA_OWNER_RENTAL_STUDY.md` 4.4) |
| KYC des hôtes ; engagement de ne pas accéder aux charges des clients | RunPod, Salad | Exigé de toute façon par le DSA (art. 30) en B2C et par la sécurité |

**La différence GPUbnb** : dans la famille B, le pilote et le firmware NVIDIA de la VM doivent venir **d'une source choisie par le client** (dépôt de sa distribution), jamais d'une image fournie et facturée par GPUbnb ou par l'hôte. C'est ce qui fait du client le licencié qui utilise le logiciel pour son propre compte, et c'est ce que les concurrents ne garantissent pas publiquement. Ne pas reprendre : le pilote installé par l'hôte (famille A), et toute image GPU préinstallée par GPUbnb avec des fichiers NVIDIA.

Limite : `docs.vast.ai`, `cloud.vast.ai`, `nvidia.com`, `eur-lex.europa.eu` ne sont pas lisibles depuis cet environnement ; les constats viennent des pages publiques indexées par la recherche, et de miroirs pour `golem-gpu-live`. Aucune réponse publique de NVIDIA à ces plateformes n'a été trouvée, hormis l'affaire Sakura Internet de 2017.

## 7. Matrice d'admission

Fichier : `compliance/marketplace/admission-matrix.json`. Une ligne = modèle × constructeur × génération × pile logicielle × juridiction, avec la licence déterminante, les preuves (empreintes) et un statut parmi :

- `CANDIDATE` : le texte des licences permet la combinaison ; reste l'essai matériel et la relecture juridique. **Ce n'est pas une qualification.**
- `UNCERTAIN` : le texte ne tranche pas ; refusée par l'admission tant qu'elle n'est pas levée.
- `DENIED` : le texte l'interdit.

Le script `scripts/marketplace-matrix.mjs check` refuse toute ligne sans preuve existante, toute empreinte inconnue, tout statut hors de ces trois valeurs, et tout statut `QUALIFIED`. Synthèse (juridiction FR/UE, droit californien du contrat NVIDIA) :

| Constructeur · génération · pile | M1 matériel | M2 machine à distance (client installe) | M3 puissance | M4 tâches | M5 décentralisé |
|---|---|---|---|---|---|
| NVIDIA Kepler, GM107, GM108 · nouveau + NVK, sans firmware NVIDIA | CANDIDATE | CANDIDATE | CANDIDATE | CANDIDATE | = modèle choisi |
| NVIDIA Maxwell 2 à Blackwell · nouveau + NVK, firmware `LICENCE.nvidia` | CANDIDATE | CANDIDATE (firmware obtenu par le client) | UNCERTAIN | UNCERTAIN | = modèle choisi |
| NVIDIA GeForce/Titan · pilote propriétaire | DENIED (2.8 : le client locataire ne possède pas la carte) | DENIED (2.8) | DENIED (2.7) | DENIED (2.7) | = modèle choisi |
| NVIDIA professionnel/datacenter · pilote propriétaire | UNCERTAIN (conditions non lues) | UNCERTAIN (1.1c favorable, Q-4) | DENIED (2.7) | DENIED (2.7) | = modèle choisi |
| AMD GCN à RDNA 4, CDNA · amdgpu + Mesa | CANDIDATE | CANDIDATE | CANDIDATE | CANDIDATE | = modèle choisi |
| Intel Gen9-Gen12 sans GuC · i915 + Mesa | CANDIDATE | CANDIDATE | CANDIDATE | CANDIDATE | = modèle choisi |
| Intel Arc, Alder Lake-P+ · i915/xe + Mesa, GuC | CANDIDATE | CANDIDATE | CANDIDATE | CANDIDATE | = modèle choisi |

Effet : avec les modèles 1 et 2, **toutes les générations NVIDIA deviennent candidates avec la pile libre**, au lieu des seules Kepler/GM107/GM108. C'est le principal gain de cette étude.

## 8. Solutions et plan

1. **Modèle 2 « carte entière, client souverain »** (prioritaire) : profil d'hôte où GPUbnb OS lie le GPU à `vfio-pci` dès le démarrage, ne charge jamais nouveau, amdgpu ou i915 pour la carte louée, et journalise qu'aucun fichier de firmware GPU n'a été lu sur l'hôte. Le client démarre sa VM depuis une image de sa distribution et y installe ses firmwares. Admission serveur : combinaison `model=remote-machine`, `hostGpuFirmware=none`. À développer et tester sur la GTX 1660 (banc PR #443) et sur une carte AMD.
2. **Conditions générales** : séparer clairement location du matériel (propriétaire) et logiciels (client) ; le client déclare installer et licencier ses propres logiciels ; interdiction pour l'hôte de fournir un firmware NVIDIA au client.
3. **Modèles 3 et 4 en NVIDIA Maxwell 2+** : rester fermés jusqu'à un avis écrit ou une clarification publique de NVIDIA (D-9).
4. **AMD et Intel** : ouverts dans les cinq modèles sous FW_R1, après essai matériel.
5. **Saisine gratuite de l'Autorité de la concurrence** (D-10) : signaler qu'une clause de licence de firmware empêche les acheteurs d'exploiter commercialement le matériel acheté. Action externe : à approuver par k.

## 9. Questions à soumettre à un avocat spécialisé

- **Q-1.** Sous `LICENCE.nvidia` (droit californien), vendre du temps de calcul (M3) ou exécuter des tâches pour un client (M4) est-il « rent or lease the SOFTWARE to someone else », ou un usage « within Customer's Enterprise » ?
- **Q-2.** Le modèle 2 tient-il si le firmware est fourni dans une image proposée par GPUbnb (2.1.2) plutôt que téléchargé par le client depuis sa distribution ?
- **Q-3.** Le VBIOS d'une carte est-il couvert par une licence quelconque lors de la location du matériel ?
- **Q-4.** Quelles conditions s'appliquent aux pilotes NVIDIA des gammes professionnelles et datacenter, et 1.1c « infrastructure you own or lease » permet-il au locataire d'une machine nue d'installer le pilote ?
- **Q-5.** En droit de l'UE et français, l'exclusion du droit de location quand le programme n'est pas « l'objet essentiel » (ADPIC 11, WCT 7.2.i) s'applique-t-elle à la location d'une machine équipée d'un GPU ?
- **Q-6.** Une licence de firmware non présentée à l'installation est-elle opposable à un propriétaire consommateur en France (C. civ. art. 1119, clause de droit applicable californien) ?
- **Q-7.** Quelle est l'exposition de GPUbnb, intermédiaire rémunéré à la commission, si un propriétaire enfreint une licence (incitation, complicité, responsabilité contractuelle) ? Le statut d'hébergeur du DSA (art. 6) s'applique-t-il ?
- **Q-8.** La location de GPU et la vente de calcul entrent-elles dans le champ de DAC7 (CGI art. 1649 ter A) ?
- **Q-9.** Quelles obligations de contrôle des exportations (EAR, règl. (UE) 2021/821) pèsent sur GPUbnb et sur les propriétaires selon les cartes et les pays des clients ?
- **Q-10.** Une clause interdisant aux acheteurs de matériel d'en louer l'usage pourrait-elle être jugée abusive (TFUE art. 102, C. com. L420-2), et une saisine de l'Autorité est-elle opportune ?

## 10. Sources

Licences (dépôt) : `bc5225a57f49` LICENCE.nvidia ; `d088d505751b` pilote NVIDIA 620.73.04 ; `ad6f5853fba0` EULA CUDA ; `572872598565` LICENSE.amdgpu ; `fc6223d4bfe9` LICENSE.radeon ; `8542aeabf276` LICENSE.i915 ; `26b3c946f1f3` LICENSE.xe ; `caca232b7d04` WHENCE linux-firmware ; code nouveau `45e36f384792`, `82e3f794c8a8`, `dbf3d62b04a0`, `fbc51944c095`, `3e280f44490c`.

Jurisprudence et commentaires publics : *UsedSoft* C-128/11 ([curia, communiqué](https://curia.europa.eu/jcms/jcms/P_89099/fr)) ; *Top System* C-13/20 ([Stibbe](https://www.stibbe.com/publications-and-insights/digital-law-uptodate-cjeu-allows-decompilation-of-computer-programs-to), [Cuatrecasas](https://www.cuatrecasas.com/en/spain/article/decompilation-of-software-for-error-correction-cjeu-judgment-in-top-system)) ; CPI L122-6-1 ([CMS](https://cms.law/en/fra/news-information/decompilation-partielle-d-un-logiciel)) ; WCT art. 7 ([OMPI](https://tind.wipo.int/record/21306/files/wipo_pub_226_en_wipo_copyright_treaty.pdf)) ; Autorité de la concurrence et NVIDIA ([Next](https://next.ink/brief_article/lautorite-de-la-concurrence-confirme-enqueter-sur-nvidia/), [PC Gamer](https://www.pcgamer.com/hardware/graphics-cards/nvidia-could-face-antitrust-charges-in-france-as-the-risk-of-abuse-by-chip-providers-scrutinised-by-competition-authority/)) ; DSA art. 30 ([Springlex](https://www.springlex.eu/fr/packages/dsa/dsa-regulation/article-30/)) ; L111-7 ([CMS](https://cms.law/fr/fra/a-la-une/plates-formes-numeriques-la-start-up-nation-ne-se-fera-pas-au-detriment-des-consommateurs)) ; DAC7 ([impots.gouv.fr](https://www.impots.gouv.fr/transfert-dinformations-en-application-des-dispositifs-dpi-dac7-plateformes-deconomie-collaborative), [BOFiP BOI-INT-AEA-30](https://bofip.impots.gouv.fr/bofip/13742-PGP.html/identifiant=BOI-INT-AEA-30-20230111)) ; Sakura Internet 2017 ([TechPowerUp](https://techpowerup.com/239994/nvidia-forbids-geforce-driver-deployment-in-data-centers)).
