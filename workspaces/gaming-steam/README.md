# Espace Gaming privé (en construction, pas sur le site)

Un bureau dans le navigateur, un jeu libre, et un bouton « Installer Steam ». Steam et ses jeux ne sont pas dans l'image :
le locataire les télécharge chez Valve et accepte lui-même leurs règles (usage personnel et non commercial).
Essais privés du propriétaire uniquement ; ouvrir à d'autres ou faire payer demande l'accord écrit de Valve.

Mesuré le 28 décembre 2026 sur le PC 1 (Windows, Docker Desktop) :

- la GTX 1650 dessine en OpenGL 4.6 dans le conteneur (`/dev/dxg` et `/usr/lib/wsl` du PC, pilote Mesa `d3d12`) ;
- environ 28 images par seconde en 1280×720 dans le bureau ; le jeu libre Extreme Tux Racer s'affiche dans le navigateur ;
- pas de Vulkan : les jeux qui en ont besoin ne marcheront pas ainsi ;
- Internet passe ; la box, le réseau local, Docker et les partages du PC sont refusés (`network-guard.sh`), alors qu'ils
  sont joignables sans ce garde ;
- Steam se télécharge depuis Valve ; sa protection interne demande les espaces de noms utilisateur (`seccomp.json`, le
  profil de Docker plus huit appels système).
- Steam s'installe (3,3 Go, environ 9 minutes mesurées) et affiche sa fenêtre de connexion, avec un code QR.

Pas encore fait : connexion d'un compte, vrai jeu Steam, son, manette, souris de jeu, liaison avec le Host et le site.
