# Tester GPUbnb de A à Z

État au 27 décembre 2026. Paiements de la location en mode test, sans vraie monnaie. L'échange peut se faire en argent réel, en test. PC A : celui avec la carte GTX 1650. PC B : l'autre.

## 1. Préparer le PC A

1. Démarrez Docker Desktop et attendez qu'il soit prêt.
2. Sur https://gpubnb.netlify.app, connectez-vous avec le compte propriétaire.
3. Ouvrez « Mes machines » et créez un code de liaison.
4. Dans le dossier « GPUbnb - relier ce PC » du bureau, double-cliquez sur RELIER-CE-PC, acceptez la demande de Windows et collez le code.
5. Attendez une à deux minutes. « Mes machines » doit montrer la GTX 1650 en ligne.

## 2. Louer

1. PC A : « Publier un GPU », choisissez la GTX 1650, publiez.
2. PC B : connectez-vous avec un **autre** compte et réservez pour une courte durée, tout de suite.
3. La réservation doit passer toute seule à payée (mode test), puis la preuve GPU se lance.
4. PC B : « Ouvrir mon espace », puis dans le terminal : `nvidia-smi`. La GTX 1650 doit apparaître.
5. Arrêtez la location. L'annonce doit redevenir disponible.

## 3. Minage

« Minage », choisissez la machine et enregistrez un réglage. Déjà validé sur le matériel du propriétaire (`PERSONAL_MINING_HARDWARE_VALIDATION.md`) : Monero avec XMRig, Alephium avec lolMiner, parts acceptées par le pool.

GPUbnb ne prend rien et ne doit rien. Les auteurs des mineurs prélèvent leur part sur le minage de la personne qui mine : 1 % pour XMRig, 0,7 à 2 % pour lolMiner, affichés avant l'activation. Décision du propriétaire, 27 décembre 2026 : ces frais sont à la charge des utilisateurs, les mineurs sont gardés.

## 4. Échange, avec deux ordinateurs

En test : personne d'indépendant n'a encore vérifié ce programme. Vous pouvez perdre ce que vous envoyez. Quelques euros au plus.

Monnaies ouvertes : BTC, LTC, DOGE, BCH, ZEC, PRL. ETH et SOL s'ouvriront quand leurs contrats seront installés. Monero est bloqué.

Montants les plus petits : 0,00009 BTC, 0,003 LTC, 15 DOGE, 0,0003 BCH, 0,0012 ZEC, 0,006 PRL, 0,0005 ETH, 0,01 SOL. Plus bas, les frais de réseau pourraient manger les pièces.

Celui qui reçoit a le montant exact de l'offre : celui qui donne ajoute les frais de réception (0,0000118 BTC, 0,000056 LTC, 0,0126 DOGE, 0,0001052 BCH, 0,001 ZEC, 0,0000092 PRL). Si un réseau est encombré, le montant reçu peut baisser un peu.

Payer avec Trust Wallet : sur le téléphone, scanner le code « Trust Wallet sur le téléphone », puis comparer l'adresse et le montant. Dans Chrome, copier l'adresse et le montant. PRL : bouton « Connecter » avec Keshi ou Oyster dans Chrome.

Sur **chaque** ordinateur :

1. Installer la dernière version de GPUbnb Host. Il faut aussi Ubuntu (`wsl --install -d Ubuntu`).
2. Host > Échange > « Argent réel (en test) » > accepter le risque.
3. Choisir un pseudo et un mot de passe. Noter le code de sauvegarde sur papier : sans lui et sans mot de passe, les pièces sont perdues.

Puis :

4. PC A : onglet « Créer une offre », vérifier, publier. Tout le monde voit cette offre.
5. PC B : l'offre apparaît dans le carnet. « Accepter ».
6. PC A : la demande arrive dans « Mes échanges ». Confirmer dans les 60 minutes ; le PC B doit alors rester allumé.
7. Laisser les deux ordinateurs allumés jusqu'à « terminé » des deux côtés. Si l'autre disparaît, votre dépôt vous revient tout seul après le délai, ordinateur allumé.

Le carnet commun est sur le serveur gratuit du site. Il s'endort quand personne ne s'en sert : la première connexion peut prendre une minute. Un échange commencé n'a plus besoin de lui.

Une offre peut donner des PRL, pas en demander. Pour recevoir des PRL, accepter une offre qui en donne.

## Vérifié avant de vous donner ce guide

- PC A : Docker, carte NVIDIA, runtime et agent 0.6.6 répondent (`gpubnb-agent diagnose`).
- Site : API prête, passage des workspaces ouvert (`/ws-health`), téléchargement de l'agent disponible.
- Fichier de liaison : essayé quatre fois avec un faux agent, dont trois refus où l'ancien réglage est bien revenu.

Pas vérifié : la liaison réelle, la location entre les deux PC et les workspaces sur cette version. C'est le but de ce test.
