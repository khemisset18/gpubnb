# Étude : location par le propriétaire d'une carte NVIDIA, GPUbnb simple intermédiaire

Mise à jour : 14 décembre 2026. Étude gratuite, fondée uniquement sur des textes publics déjà épinglés dans `compliance/evidence/` et sur des sources publiques citées. **Ce n'est pas un avis juridique.** Chaque point est marqué **Établi** (le texte le dit), **Argument** (lecture défendable, non tranchée) ou **Inconnu**. Complète `NVIDIA_TURING_QUALIFICATION.md` (PR #443) sans la refaire.

## 1. Question

Si chaque propriétaire d'une carte NVIDIA récente (Maxwell 2 et suivants : GTX 1660, RTX…) loue lui-même sa carte, et que GPUbnb n'est qu'une place de marché qui met en relation, les licences NVIDIA bloquent-elles encore ?

Contexte de l'objection (k, 14 décembre 2026) : « on ne force rien si le propriétaire accepte qu'on utilise la carte graphique qu'il a achetée ».

## 2. Réponse courte

| Pile sur l'hôte | Ce que change le modèle « le propriétaire loue » | Verdict |
|---|---|---|
| Pilote propriétaire GeForce (+ CUDA) | **Rien.** La clause vise précisément ce que fait le propriétaire : « provide commercial hosting services with the SOFTWARE » (2.7), usage « for your own use » (1.1c). | **Toujours refusé** (Établi) |
| nouveau + NVK, avec firmware `LICENCE.nvidia` (GSP ou non) | Le licencié devient clairement le propriétaire, et l'argument « louer du temps de calcul n'est pas louer le firmware » devient défendable. Mais le texte ne le dit pas, et 2.1.1 limite l'usage à l'« Enterprise » du propriétaire. | **Toujours non qualifiable** sous la règle Zero Royalty (Inconnu, pas Refusé de manière certaine) |
| nouveau + NVK sur Kepler / GM107 / GM108 (aucun fichier NVIDIA) | Sans objet : aucune licence NVIDIA en jeu. | Candidat, inchangé |

Conclusion : le modèle intermédiaire **ne lève pas** le blocage du pilote propriétaire. Pour la pile ouverte, il **déplace et affaiblit** le blocage sans le lever : il reste une question d'interprétation que seul un juriste, une clarification publique de NVIDIA ou un changement de licence peut trancher.

## 3. Pourquoi l'accord du propriétaire ne suffit pas

- **Établi.** Le propriétaire a acheté le matériel, pas le logiciel. `LICENCE.nvidia`, préambule : le matériel « is sold », le logiciel « is not sold, and instead is only licensed for use, strictly in accordance with this document » (`bc5225a57f49`).
- **Établi.** Le licencié (« Customer ») est « the entity or individual that downloads or otherwise obtains the SOFTWARE » (1.1). Le propriétaire peut consentir pour ce qui lui appartient (sa carte, son électricité, son temps machine), pas étendre une licence dont NVIDIA reste le concédant. La licence ne peut être modifiée que « in writing signed by an authorized officer of NVIDIA » (7).
- **Établi.** En cas de manquement, la licence « will automatically terminate » (3) : c'est le propriétaire qui perd le droit d'utiliser le firmware, donc sa carte sous nouveau ou sous le pilote propriétaire.

## 4. Analyse par licence

### 4.1 Pilote propriétaire GeForce 620.73.04 (`d088d505751b`)

| Clause | Texte | Effet si le propriétaire loue lui-même |
|---|---|---|
| 1.1c | « Deploy, for your own use, the SOFTWARE on infrastructure you own or lease » | Le renter n'est pas « you ». Le droit de déploiement est pour l'usage propre du licencié (Établi). |
| 2.7 | « you may not sell, rent, sublicense, distribute or transfer the SOFTWARE or provide commercial hosting services with the SOFTWARE » | Un propriétaire qui loue sa machine via une place de marché fournit un service d'hébergement commercial avec le pilote. Le texte vise l'hébergement, pas seulement la remise d'une copie (Établi, lecture directe). |
| 2.8 | GeForce/Titan « is not licensed for datacenter deployment » | « Datacenter » n'est pas défini. Un PC chez un particulier n'en est probablement pas un (Argument), mais 2.7 suffit à bloquer. |
| 3 | « Authorized Users » : employés et sous-traitants, « from your secure network », « on your behalf » | Un client externe n'est pas un utilisateur autorisé (Établi). |

Le texte épinglé ne contient plus l'exception « blockchain processing » de la version de fin 2017 rapportée par la presse (TechPowerUp, Phoronix ci-dessous) (Établi pour 620.73.04).

Le modèle intermédiaire ne change rien : la clause 2.7 interdit l'acte du propriétaire lui-même, quel que soit le rôle de GPUbnb.

### 4.2 EULA CUDA (`ad6f5853fba0`)

- **Établi.** « you may not copy, sell, rent, sublicense, transfer, distribute […] any portion of the SDK » (1.2.2) ; utilisateurs autorisés limités à « your secure network » « on your behalf » (1.1.3).
- **Argument.** Si c'est le client (renter) qui apporte CUDA dans son conteneur, c'est lui le licencié CUDA ; l'EULA CUDA pèse alors sur lui, pas sur l'hôte. Les places de marché placent d'ailleurs cette charge sur le client (Vast.ai, section 5).
- **Sans objet pour Zero Royalty** : CUDA exige `libcuda`, fournie par le pilote propriétaire (4.1), qui reste bloqué. La pile ouverte (NVK, Rusticl, IREE, CubeCL) n'utilise pas CUDA.

### 4.3 Firmware `LICENCE.nvidia` (linux-firmware, y compris GSP) (`bc5225a57f49`)

C'est le seul composant bloquant de la pile ouverte sur Turing et suivants (`NVIDIA_TURING_QUALIFICATION.md`, section 1). Le texte est court et ne définit ni « rent » ni « lease ».

| Point | Pour la location par le propriétaire | Contre | Statut |
|---|---|---|---|
| Qui est « Customer » | Le propriétaire qui obtient le firmware (via GPUbnb OS ou sa distribution) est le licencié, pas GPUbnb ni le client. | — | Établi |
| 2.1.3 « No Rental » : « Customer may not rent or lease the SOFTWARE to someone else » | Le client ne reçoit jamais de copie du firmware, n'y a pas accès, et ne peut pas l'exécuter ailleurs : il loue l'usage d'une machine, pas le logiciel. Le firmware s'exécute dans les microcontrôleurs de la carte, chez le propriétaire, qui garde la possession. | La valeur louée (le calcul) n'existe que grâce au firmware : sur Turing, sans lui, aucun calcul (`45e36f384792`). Un tribunal pourrait voir une location indirecte. | Inconnu |
| Comparaison avec le pilote | Le pilote dit explicitement « provide commercial hosting services » (2.7) ; `LICENCE.nvidia` ne le dit pas. NVIDIA sait rédiger une interdiction d'hébergement et ne l'a pas fait ici : lecture a contrario. | Une lecture a contrario n'est pas une permission ; la règle Zero Royalty exige un droit accordé explicitement. | Argument |
| Ambiguïté et droit applicable | Droit de Californie (5). Le Code civil de Californie, §1654, interprète une ambiguïté contre la partie qui l'a causée, ici NVIDIA. | §1654 ne joue qu'après l'échec des autres règles d'interprétation, et seulement devant un juge. | Argument |
| 2.1.1 « solely for Customer's use within Customer's Enterprise » ; « Enterprise » = « individual use by Customer » ou une entité et ses filiales | C'est bien le propriétaire qui utilise le firmware : il fait tourner sa carte, dans son logement ou son entreprise. | Le calcul est exécuté pour un tiers extérieur à l'« Enterprise ». « Individual use » peut être lu comme un usage personnel, non commercial, d'un particulier. C'est l'obstacle le moins discuté et peut-être le plus fort. | Inconnu |
| 2.1.2 redistribution | GPUbnb OS peut distribuer les fichiers non modifiés avec la licence (OS sous licence OSI). | Le droit de distribuer ne donne pas le droit d'usage locatif. | Établi |
| Redevance, contrat, autorisation | Aucune exigée. | — | Établi |
| Contournement | Interdit et exclu : la signature est vérifiée par le matériel ; aucun firmware modifié. | — | Établi |

**Droit européen, pour mémoire (Argument).** La directive 2009/24/CE (art. 4.1.c) réserve au titulaire le droit de location d'un programme, et la directive 2006/115/CE (art. 2.1.a) définit la location comme la mise à disposition « pour l'usage, pour un temps limité et pour un avantage économique ». Ces textes visent la mise à disposition du programme ou de ses copies ; l'accès à distance à un service de calcul n'y est pas clairement assimilé. Cela ne règle pas la question contractuelle, qui relève du droit californien choisi par la licence.

### 4.4 Exposition de GPUbnb comme intermédiaire

- **Établi.** GPUbnb n'est pas partie à la licence du propriétaire ; seul le propriétaire risque la résiliation (3).
- **Inconnu.** GPUbnb distribue le firmware dans GPUbnb OS **en vue de** la location. Si la location est un manquement, NVIDIA pourrait chercher la responsabilité de GPUbnb pour incitation (concepts de « inducement » ou de « tortious interference » en droit américain). Plus la plateforme organise la location (OS, image, facturation), plus l'argument « simple intermédiaire » s'affaiblit.
- **Établi.** La responsabilité de GPUbnb ne disparaît pas en la transférant par contrat aux hôtes : une clause de garantie entre GPUbnb et l'hôte n'engage pas NVIDIA.

## 5. Pratiques des places de marché existantes

| Acteur | Modèle public | Ce que ses textes disent des licences NVIDIA | Source |
|---|---|---|---|
| Vast.ai | Place de marché ; l'hôte installe lui-même le pilote NVIDIA et le logiciel Vast | Les conditions d'utilisation font déclarer au **client** qu'il a les droits sur le logiciel qu'il exécute ; aucune clause trouvée sur la licence du pilote de l'hôte. Les hôtes datacenter signent un accord distinct, non lu (domaine hors liste réseau) | [docs.vast.ai/host/hosting-overview](https://docs.vast.ai/host/hosting-overview), [vast.ai/terms](https://vast.ai/terms), [vast.ai/data-center-application](https://vast.ai/data-center-application) |
| Salad (SaladCloud) | Particuliers (« Chefs ») qui prêtent leur GPU de jeu, conteneurs sous WSL | Aucune clause sur la licence NVIDIA trouvée dans les pages publiques lues | [support.salad.com](https://support.salad.com/article/333-chopping-power), [docs.salad.com FAQ](https://docs.salad.com/products/sce/faqs) |
| RunPod Community Cloud, autres loueurs de RTX 4090 | Location de cartes GeForce par des tiers | Un comparateur note seulement que la RTX 4090 est soumise à l'EULA grand public, qui « may restrict data center use » | [getdeploying.com](https://getdeploying.com/gpus/nvidia-rtx-4090) |

Ce que ces pratiques prouvent et ne prouvent pas :

- **Établi (public).** Ces places de marché fonctionnent ouvertement avec des cartes GeForce et le pilote propriétaire, depuis des années.
- **Inconnu.** Aucune autorisation publique de NVIDIA en leur faveur n'a été trouvée, ni aucune action publique de NVIDIA contre elles. Leur existence montre une **tolérance de fait**, pas un **droit**. Elles utilisent d'ailleurs le pilote propriétaire, que le texte 2.7 interdit explicitement : elles ne sont pas un modèle de conformité.
- **Établi (presse).** NVIDIA a déjà fait valoir la clause datacenter : en décembre 2017, Sakura Internet (Japon) a suspendu une offre GeForce/TITAN après une notification écrite de NVIDIA invoquant une atteinte au droit d'auteur ([TechPowerUp](https://techpowerup.com/239994/nvidia-forbids-geforce-driver-deployment-in-data-centers), [Lowyat](https://www.lowyat.net/2017/151279/nvidia-revokes-geforce-driver-license-use-data-centres/), [Netzwoche](https://www.netzwoche.ch/news/2018-01-04/nvidia-verbietet-geforce-und-titan-karten-in-rechenzentren), [Phoronix](https://www.phoronix.com/news/GeForce-No-Datacenters)). Le risque n'est donc pas théorique.

Limite de l'étude : `cloud.vast.ai`, `nvidia.com` et les conditions complètes de Salad n'ont pas pu être lus depuis cet environnement (domaines hors liste réseau, voir D-7). Les constats de cette section reposent sur les pages publiques indexées ci-dessus.

## 6. Décision

| Combinaison | Avant | Après cette étude |
|---|---|---|
| Pilote propriétaire / CUDA, propriétaire loueur, GPUbnb intermédiaire | Refusé | **Refusé, inchangé** : 2.7 vise l'acte du propriétaire |
| nouveau + firmware `LICENCE.nvidia`, propriétaire loueur, GPUbnb intermédiaire | Refusé | **Non qualifié (Inconnu)** : le blocage n'est plus certain mais n'est pas levé ; la règle « un droit non accordé explicitement est un refus » s'applique toujours |
| nouveau sans fichier NVIDIA (Kepler, GM107, GM108) | Inconnu (candidat) | Inchangé |

Le profil Zero Royalty ne change pas. Aucune configuration NVIDIA Maxwell 2+ n'est déclarée qualifiée.

## 7. Voies gratuites pour trancher

1. **Clarification publique demandée à NVIDIA** (gratuite) : demander, par les canaux publics (dépôt linux-firmware, liste nouveau, contact licences), si « rent or lease the SOFTWARE » couvre la location de temps de calcul par le propriétaire d'une carte sous nouveau. Une réponse publique ou une nouvelle version de `LICENCE.nvidia` vaudrait pour tous, sans autorisation individuelle. **Message sortant : à approuver par k avant tout envoi** (D-9).
2. **Consultation juridique gratuite** : cliniques juridiques universitaires ou réseaux de juristes du logiciel libre. Pas de dépense ; résultat non garanti.
3. **Voies déjà ouvertes**, inchangées : Kepler et GM107/GM108 sans firmware ; AMD et Intel sous FW_R1 (D-1).

Option non retenue par défaut : un profil « risque assumé par l'hôte » qui admettrait le firmware NVIDIA aux seuls risques du propriétaire. Il ne serait pas Zero Royalty qualifié, exposerait GPUbnb (4.4), et ne peut être ouvert que sur décision explicite de k.

## 8. Preuves

| Empreinte | Texte |
|---|---|
| `bc5225a57f49` | `LICENCE.nvidia` (linux-firmware), lue en entier |
| `d088d505751b` | Licence du pilote NVIDIA 620.73.04 (paquet Ubuntu) |
| `ad6f5853fba0` | EULA CUDA |
| `caca232b7d04` | WHENCE linux-firmware : fichiers `nvidia/*` sous `LICENCE.nvidia` |
| `45e36f384792` | nouveau : pas de calcul Turing sans firmware |
