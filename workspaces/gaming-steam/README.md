# Espace Gaming (essai privé, pas encore sur le site)

Un bureau dans le navigateur, un jeu libre, et un bouton « Installer Steam ». Steam et ses jeux ne sont pas dans l'image :
le locataire les télécharge chez Valve, avec son compte, et accepte lui-même leurs règles (usage personnel et non commercial).
Ces règles ne disent rien des ordinateurs loués ; l'accord de Valve reste une précaution avant de faire payer.

| Partie | Comment |
|---|---|
| Dessin | carte louée, OpenGL par Mesa `d3d12` ; Vulkan 1.2 par Mesa `dzn`, trop limité pour DXVK récent |
| Image | VP8 (libre de redevance), `picture.py` ; `gpubnb_flow.py` suit le débit de la connexion |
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
