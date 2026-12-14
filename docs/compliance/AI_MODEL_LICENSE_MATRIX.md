# Modèles d'IA · matrice des licences

## État du dépôt

- Aucun poids de modèle, tokenizer ou jeu de données n'est versionné ni téléchargé par le dépôt. La recherche des motifs `.gguf`, `.safetensors`, `.onnx`, `.pt`, `huggingface`, `ollama` dans le code (hors docs) ne trouve aucun téléchargement de modèle.
- AgentOS (espace `models`) lit un registre de modèles fourni par l'opérateur (`apps/api/src/agentos-model-runtime.ts`) : identifiant, modèle, **révision épinglée par SHA-256**, port. Le catalogue livré est vide. Aucun modèle n'est donc qualifié.
- Les images AI et Compute ne contiennent pas de poids ; elles contiennent CUDA, refusé (voir GPU_DRIVER_LICENSE_MATRIX.md).

## Règle Zero Royalty pour un modèle

Un modèle n'entre dans une combinaison d'admission (`models[]` de l'offre Zero Royalty) que si le registre le porte avec :

1. la révision exacte et l'empreinte SHA-256 de chaque fichier de poids et du tokenizer ;
2. la licence du modèle et celle du code d'inférence, lues dans le dépôt du modèle à cette révision ;
3. les douze droits établis, en particulier l'usage commercial, l'hébergement pour des tiers et l'absence de seuil d'utilisateurs ;
4. l'absence de politique d'usage acceptable qui exigerait une autorisation individuelle ou une redevance ;
5. une décision sur les jeux de données d'entraînement quand la licence du modèle en dépend.

## Familles de licences (aucune n'a été lue dans cette campagne)

| Famille | Exemples | Décision a priori |
|---|---|---|
| Apache-2.0 ou MIT sur les poids | certains modèles publiés sous Apache-2.0 | Candidat. Chaque révision est à lire avant ajout ; hugging­face.co n'est pas accessible depuis ce réseau. |
| Licences communautaires avec seuil d'utilisateurs actifs ou politique d'usage | licences « community » de grands éditeurs | Refusé : autorisation individuelle au-delà d'un seuil, licence personnalisée non qualifiée. |
| Licences « responsible AI » (OpenRAIL et dérivées) | divers | Refusé tant qu'aucune qualification juridique n'est faite : restrictions d'usage à propager aux locataires. |
| Non commercial (CC-BY-NC, recherche seulement) | divers | Refusé (`blockedLicenses`). |

Décision : **aucun modèle qualifié** (catalogue vide, aucune preuve lue).
