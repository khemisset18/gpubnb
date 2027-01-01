# Espace Gaming (essai privé, pas encore sur le site)

Un bureau dans le navigateur, un jeu libre, et un bouton « Installer Steam ». Steam et ses jeux ne sont pas dans l'image :
le locataire les télécharge chez Valve, avec son compte, et accepte lui-même leurs règles (usage personnel et non commercial).
Ces règles ne disent rien des ordinateurs loués ; l'accord de Valve reste une précaution avant de faire payer.

| Partie | Comment |
|---|---|
| Dessin | carte louée, OpenGL par Mesa `d3d12` ; Vulkan 1.2 par Mesa `dzn`, trop limité pour DXVK récent |
| Image | VP8 (libre de redevance), `picture.py` ; `gpubnb_flow.py` suit le débit de la connexion |
| Liaison directe | WebRTC sans le relais, `direct.js` et `agent/gpubnb_agent/direct_link.py` ; relais si elle manque ou casse |
| Jeux de Steam | `gpubnb-game-box.py` montre le pilote de la carte, en lecture seule, dans la boîte où Steam lance un jeu |
| Son | Opus, `sound-and-mouse.py` |
| Clavier, souris du bureau | noVNC, sans son image |
| Souris de jeu, manette | mouvements relatifs, `page.js` et `gamepad.js` |
| Réseau | Internet passe ; box, réseau local, Docker et partages Windows refusés (`network-guard.sh`) |
| Lancement par le Host | `agent/gpubnb_agent/gaming_space.py` et `gaming_seccomp.py` |

Mesuré le 28 décembre 2026 sur le PC 1 (GTX 1650), par une location complète à deux comptes à travers tout le relais, en
local, 1280×720, jeu libre Extreme Tux Racer :

- le jeu dessine à environ 58 images/s ; le navigateur en reçoit 23 à 28 sans limite de débit ;
- 20 à 28 images/s avec une connexion montante simulée de 4 Mbit/s ; retard aller-retour de 170 à 260 ms ;
- l'ancien affichage noVNC n'en donnait que 4 à 6 ;
- à la fin : espace, garde, réseau et fichiers effacés, carte de nouveau louable.

Pas encore vérifié : depuis un autre PC par Internet, vraie manette, vrai jeu Steam, jeux Windows. Steam affiche un
avertissement « direct rendering » : son programme 32 bits dessine avec le processeur. Le tout premier lancement 3D d'un
espace est parfois refusé ; le bouton du jeu libre réessaie. Carte refusée si l'ordinateur a plusieurs cartes NVIDIA.

## Liaison directe

C'est le mode normal pour jouer. Le propriétaire l'autorise avec `"gamingDirectLink": true` dans la configuration du Host ; le
locataire l'accepte une fois, à l'ouverture. Chacun peut alors voir l'adresse Internet de l'autre. Si elle est refusée ou
impossible, l'image passe par le site, allégée à 2,5 Mbit/s et dans la limite d'une part mensuelle. L'offre et la réponse passent
par le relais, qui sait déjà qui est le locataire ; les adresses privées du propriétaire (box, Docker, VPN) sont refusées
dans l'offre et retirées de la réponse, sauf celle du PC lui-même, utile entre deux PC de la même maison. Un serveur STUN
public (Cloudflare) indique à chacun son adresse. `aiortc` (BSD) est installé sans PyAV, donc sans FFmpeg ni x264.

Mesuré le 28 décembre 2026, tout sur le PC 1 (page, jeu et vidéo sur le même ordinateur, donc sans le vrai Internet),
1280×720, pendant une course du jeu libre : 53 à 60 images/s, retard de 4 à 7 ms en liaison directe ; en 1920×1080, 40 à
45 images/s fabriquées. Liaison coupée exprès : l'image et le son reviennent par le relais en moins de 2 secondes. Location complète avec l'image publiée et un navigateur
sans carte graphique : 16 à 26 images/s par le relais, 23 à 49 en direct.

Vulkan dans la boîte des jeux de Steam : `vkCreateInstance` échouait (-9), car `libd3d12.so` et le pilote n'y étaient pas ;
avec `gpubnb-game-box.py`, `vkcube` dessine sur la GTX 1650. Vulkan reste limité à 1.2 : les jeux Windows passent par OpenGL
(`PROTON_USE_WINED3D=1`). Aucun vrai jeu Steam n'a encore été vérifié.

## Vrais jeux Steam, essayés le 29 décembre 2026 sur la GTX 1650 (sur le PC 1 seulement)

- Endless Sky (Linux) : s'installe, s'ouvre et s'affiche avec la carte.
- FPS Chess (Windows, Direct3D 11) : son menu s'affiche avec la carte, par Proton Experimental et OpenGL. Aucune partie jouée.

Trois défauts trouvés et corrigés pendant ces essais :

- FPS Chess est annoncé pour Linux par la boutique mais livré avec un programme Windows : Steam le lance sans Proton et il se
  ferme. `gpubnb-game-box.py` le signale, la fenêtre de l'espace propose d'activer Proton (`gpubnb-proton.py`).
- Steam laisse sa mémoire partagée derrière lui quand il se ferme. `/dev/shm` pleine (1 Gio), il ne s'ouvrait plus jamais.
  `install-steam.sh` la vide avant chaque ouverture, seulement si Steam est fermé.
- La recherche de `srt-bwrap` suivait les lecteurs `z:` et `s:` de Proton, donc tout le disque : plusieurs minutes perdues.

La fenêtre qui propose Proton et le redémarrage en un clic ont été essayés avec le vrai Steam : le jeu revient en 72 s.

### Vitesse, mesurée le 29 décembre 2026 sur le menu de FPS Chess

L'ancien compteur montrait 60 images/s, mais comptait aussi les images répétées. Vraies nouvelles images par seconde :

| Pilote OpenGL | Images/s |
|---|---|
| Mesa 25.2.8 d'Ubuntu | 3 à 5 |
| Mesa de décembre 2026 (`5ebfd870b9`) | 7 à 8 |
| le même, avec `mesa-deferred-fences.patch` | 11 à 15 |

Avant ce correctif, chaque `glFenceSync` de Proton envoyait un paquet à la carte : environ 64 envois par image, 4 après.
La qualité graphique du jeu n'y change presque rien (15 en qualité basse) : la carte attend, elle n'est pas pleine.
Essayé sans gain ou rejeté : carte présentée comme AMD, `PROTON_HIDE_NVIDIA_GPU`, `PROTON_FORCE_NVAPI` (le menu ne s'ouvre plus).

La vidéo change les couleurs avec `libyuv` (BSD) au lieu de GStreamer et n'envoie plus deux fois la même image. Sur une
animation à 60 images/s : 59 envoyées, comme avant, pour 57 à 74 % d'un cœur au lieu de 73 à 82 %. Une première version, qui
copiait les images en Python, n'en envoyait que 50. Quand rien ne bouge, la page affiche « écran immobile ».

La vidéo est compressée sur deux fils et monte à 12 Mbit/s en réglage automatique. Essayés et non retenus : 8 Mbit/s (image
refusée par le joueur) et 25 Mbit/s (plus nette, mais 32 à 35 images/s en jeu contre 37 à 38).

C'est la version préférée du joueur le 29 décembre 2026 : 30 à 40 images/s dans Muck (version Linux), pas encore 60. FPS Chess
(Windows, par Proton) : 8 à 14 mesurées sur le plateau.

`mesa-descriptor-lock.patch` corrige les images noires ou blanches et les icônes échangées. Mesa ferme la liste des textures quand
il en ajoute une, mais pas quand il en retire une : deux textures pouvaient recevoir la même place. Mesa d'origine a ce défaut.
Muck, tous effets actifs, deux parties de chaque, captures noires sur environ 890 et images nouvelles par seconde :

| Pilote | Au sol | À l'horizon |
|---|---|---|
| sans la correction | 117 et 86 (31 et 30 images/s) | 119 et 168 (17 et 17 images/s) |
| avec la correction | 0 et 0 (32 et 33 images/s) | 0 et 0 (19 et 21 images/s) |

Au menu, suivi de 6 minutes : 0 défaut sur 3 passages avec la correction, défaut dès la première minute sur 4 passages sans elle.
`mesa-no-swap-wait.patch` retire une attente de la carte graphique avant chaque image affichée (6 à 8 ms). Il étend aussi
`mesa-delayed-present.patch`, réservé avant aux programmes `.exe`, aux jeux Linux installés par Steam : l'image montrée est la
précédente, donc une image de retard. La fenêtre de Steam n'est pas concernée. Muck, réglages du joueur, méthode changée toutes
les 4 secondes dans la même partie : 42 images/s en moyenne contre 34, meilleur dans 10 manches sur 10. D'un lancement à l'autre
la vitesse varie trop (32 à 44 images/s) pour mesurer ce gain. Le retrait de l'attente seul n'apporte rien de sûr.
Tous effets actifs, en partie : 0 capture noire sur 1754 ; au menu, 0 défaut sur 66 relevés en 5 minutes et demie. 60 images/s n'est pas atteint.

`quiet-steam.py` réduit la fenêtre de Steam tant qu'un jeu couvre tout l'écran, et la remet quand il se ferme : la boutique animée,
cachée derrière le jeu, prenait 59 % d'un cœur, contre 3 % réduite. Muck, même partie, trois manches après stabilisation :
35, 36 et 24 images/s avec Steam visible, 36, 37 et 38 réduit. Le gain habituel est petit ; ce sont surtout des chutes évitées.
