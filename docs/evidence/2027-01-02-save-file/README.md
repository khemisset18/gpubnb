# Fichier introuvable sur le PC 2, 2 janvier 2027

Location réelle de l'espace Vidéo depuis le PC 2 : image, son et YouTube bons ; un fichier demandé n'a pas été trouvé sur le PC 2. Le message vu sur le PC 2 n'a pas été relevé, la cause exacte de ce cas n'est donc pas prouvée.

Reproduit dans un vrai Chrome (`essai-chrome.mjs`) avec l'ancienne page : un fichier qui arrive 8 s après le clic n'est pas écrit sur le disque, et un seul fichier passe si Chrome bloque les téléchargements du site. La page affichait pourtant « est dans les téléchargements ».

Avec la nouvelle page : bouton « Enregistrer sur cet ordinateur », puis choix du dossier. Écriture, annulation, disque plein et secours par simple téléchargement vérifiés, Chrome normal et Chrome bloquant. La vraie fenêtre de Windows reste à essayer par une personne.

## Avec l'image publiée

Image `sha256:03883b7f…18b8`, essais sur le PC 1 seul (`location-jeux-puis-arret-video.txt`, `location-quatre-espaces.txt`, captures `space-*.png`) : Jeux, Vidéo, Audio, Bureau et Création réussis. Dans les quatre derniers, un fichier de 30 Mo est retrouvé entier sur le disque.

Le premier essai s'est arrêté dans l'espace Vidéo : le navigateur d'essai écrivait dans le dossier Téléchargements du PC et non dans le dossier lu par l'essai. L'essai est corrigé, l'image n'a pas changé.
