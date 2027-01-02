# Secours des remboursements DOGE et LTC

Cette branche modifie le moteur local pour les dépôts DOGE et LTC du profil main-private. Elle ne rend pas les paiements réels accessibles dans la simulation web. Aucun abonnement ni nouveau service Render n’est créé.

## Préparer le relais

1. Installer la même version du gardien sur deux machines de confiance. Utiliser des répertoires persistants et des identités distinctes. Éviter une alimentation, une connexion ou un hébergeur communs. Deux noms différents ne prouvent pas que les machines sont indépendantes.
2. Relier le portefeuille au premier gardien. Dans la section des gardiens, ajouter le code de liaison privé du second. Vérifier les identités sur les machines d’origine. Ne jamais publier ces codes.
3. Vérifier que les deux machines peuvent lire les réseaux et fonctionner sans le site. Les liaisons distantes existantes utilisent TLS et vérifient le certificat enregistré. La transmission du dossier révèle aux gardiens des données de l’échange.
4. Sauvegarder le portefeuille local et vérifier sa restauration avant de le financer. Le QR de réception encode son adresse personnelle. Ce transfert est distinct du dépôt de l’échange, avec ses propres frais réseau. Le portefeuille local existant réutilise une adresse par monnaie. Cette adresse ne garantit aucune confidentialité entre opérations.

## Comportement attendu

Le moteur relit la transaction de financement signée et vérifie son identifiant, le script de verrouillage et le montant. Il prépare le remboursement pour la sortie exacte et transmet le dossier aux gardiens. Il exige un reçu actif de chaque gardien configuré puis contrôle à nouveau les chaînes, le délai et la validité des reçus avant diffusion ou rediffusion.

Si le premier gardien tombe avant cet accord, le nouveau dépôt reste bloqué. Après diffusion, un gardien disposant du dossier et d’une connexion aux réseaux peut présenter le remboursement à échéance si la sortie reste disponible. L’indisponibilité du carnet Render peut toujours empêcher la consultation des offres ou une nouvelle négociation.

## Vérification sans fonds

Depuis asset-exchange/app, exécuter `python3 test/test_wallet.py PeerRescue LateDeposit`.
Les tests utilisent des nœuds simulés, des transactions de financement synthétiques et les classes réelles du moteur et du gardien. Ils couvrent les deux rôles et les deux monnaies, une identité dupliquée, deux adresses de boucle locale, une référence de transaction incorrecte, un gardien absent, des observations divergentes et la reprise autonome du second gardien.

## Limites de preuve

Il reste à tester sur deux machines physiquement indépendantes, avec une coupure réelle du service, une restauration vérifiée du portefeuille, la politique de frais, un changement d’identifiant de transaction, une réorganisation et les confirmations de remboursement. Les tests ne valident pas une transaction Trust Wallet réelle. Si le dépôt confirmé diffère de la sortie présignée, ce dossier seul ne suffit pas. Ne pas considérer les reçus comme une garantie de remboursement.
