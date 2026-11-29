# Qualification AgentOS du 29 novembre 2026

Cette fiche couvre la pile AgentOS construite à partir de [#428](https://github.com/khemisset18/gpubnb/pull/428). Le statut s’applique au Workspace entier. Les preuves indiquent les capacités effectivement exercées et leurs conditions.

## Suivi des 16 Workspaces

| Workspace | Statut | Capacités vérifiées | Travail de qualification restant |
| --- | --- | --- | --- |
| 1. Missions et entraide | PARTIELLEMENT FONCTIONNEL | Publication réservée au public sélectionné, offres, attribution, fil privé, livraison et acceptation sur PostgreSQL. | Gestion des litiges, modération, archivage et rétention. |
| 2. Code & Terminal | PARTIELLEMENT FONCTIONNEL | Ouverture des sessions Developer déjà louées via le Gateway existant, délégation limitée des mesures. | Exécution et arrêt qualifiés sur un hôte dédié, limites CPU/GPU/RAM/disque/réseau et Git dans le parcours AgentOS. |
| 3. Navigateur | PARTIELLEMENT FONCTIONNEL | Lecteur HTTPS à liste fermée, contenu affiché en texte, quota et permissions vérifiés avec une fixture de transport. | Navigation interactive isolée, captures, sessions privées, téléchargements et approbation des actions sensibles. Le DNS direct externe n’a pas répondu pendant l’essai local. |
| 4. Mémoire | PARTIELLEMENT FONCTIONNEL | Recherche lexicale et cosinus sur notes privées. Embeddings Nomic sur CPU, PostgreSQL et recherche dans Chromium. Mise à jour et suppression effacent le vecteur précédent. | Import et extraction de documents, export, politiques de rétention et qualification du modèle retenu en staging. |
| 5. Skills | PARTIELLEMENT FONCTIONNEL | Cinq opérations déterministes réellement exécutées avec quotas de taille et permissions, versions utilisables via les services locaux. | Registre de skills programmables, analyse et signature des dépendances, partage et exécution isolée. |
| 6. Evolution Lab | PARTIELLEMENT FONCTIONNEL | Évaluations reproductibles avec cas de test et score exact pour deux opérations locales. | Historique d’expériences, comparaison de modèles et prompts, approbation et retour à une version qualifiée. |
| 7. GPU Training | BLOQUÉ | Sessions AI existantes et mesures accessibles selon le périmètre délégué. | Pipeline d’entraînement, datasets, LoRA/QLoRA, checkpoints et reprise. L’environnement de travail ne fournit ni hôte GPU NVIDIA ni runtime conteneur pour la qualification matérielle. |
| 8. Multi-agents | PARTIELLEMENT FONCTIONNEL | Consentements individuels, lancement humain, modes séquentiel/parallèle et graphes acycliques, baux, reprises, remise limitée aux dépendances directes. | Qualification avec plusieurs clients d’agents indépendants, rôles plus fins et supervision intercomptes. |
| 9. Fichiers & données | PARTIELLEMENT FONCTIONNEL | Transfert PostgreSQL reprenable, SHA-256 par bloc et fichier, quotas atomiques, expiration et purge des transferts incomplets. Limites de 8 Mio par fichier et 32 Mio par compte. | Stockage objet AgentOS de grande capacité, antivirus, partage contrôlé et qualification du chiffrement, de la rétention et de la restauration du stockage. |
| 10. Automatisation | PARTIELLEMENT FONCTIONNEL | Planification persistante et déclencheurs par webhook authentifié. Exécution locale, résultats persistés, quotas, rejeux idempotents, pause, reprise et annulation vérifiés. | Workflows génériques, signature des événements de fournisseurs, retries d’effets externes et approbations. |
| 11. Model Playground | PARTIELLEMENT FONCTIONNEL | Inférence réelle sur CPU dans l’API et Chromium, paramètres et comparaison de modèles locaux approuvés, mesure de latence et jetons déclarés, quota journalier. | Streaming, qualification GPU, secrets et permissions pour les fournisseurs externes autorisés. |
| 12. API & connecteurs | PARTIELLEMENT FONCTIONNEL | Appels GET JSON sur les destinations strictement approuvées, permissions et quota vérifiés. | OAuth, rotation des secrets, appels d’écriture et approbations, qualification du contrôle réseau sur staging. |
| 13. Compute CPU/GPU | PARTIELLEMENT FONCTIONNEL | Session et métriques de location existantes via le moteur GPUbnb et le Gateway, grant de lecture temporaire pour un agent. | Qualification d’une allocation physique autorisée, arrêt d’urgence, libération des ressources, mesure et règlement sur Devnet. |
| 14. Observabilité | PARTIELLEMENT FONCTIONNEL | Métriques persistées de sessions, journal de fiches et des actions de stockage/services. | Traces corrélées, alertes, exhaustivité d’audit et validation de la collecte et de la rédaction des secrets en staging. |
| 15. Déploiement | PARTIELLEMENT FONCTIONNEL | Service local privé versionné, activation explicite, invocation authentifiée et retour de version testés. | Pipeline de conteneurs et modèles avec artefacts, santé, staging et retour de version sur une cible autorisée. |
| 16. Budgets & permissions | PARTIELLEMENT FONCTIONNEL | Scopes par Workspace et révocation d’agents, limites de stockage et de requêtes appliquées côté serveur. | Budget monétaire atomique par compte/projet/agent, contrôle des doubles engagements et audit de l’intégration financière. |

## Pile GitHub

| PR existante | Révision vérifiée | Résultat des workflows GitHub Actions sur la révision |
| --- | --- | --- |
| [#418](https://github.com/khemisset18/gpubnb/pull/418) | `aeed5585` | [CI en échec](https://github.com/khemisset18/gpubnb/actions/runs/46203283226), deux autres workflows réussis. |
| [#419](https://github.com/khemisset18/gpubnb/pull/419) | `8650dcf1` | [CI en échec](https://github.com/khemisset18/gpubnb/actions/runs/46204347871), trois autres workflows réussis. |
| [#420](https://github.com/khemisset18/gpubnb/pull/420) | `2ea9936a` | 5 réussis, dont résolution des dépendances et aller-retour S3. |
| [#421](https://github.com/khemisset18/gpubnb/pull/421) | `656df63f` | 3 réussis. |
| [#422](https://github.com/khemisset18/gpubnb/pull/422) | `aedaf2e3` | 3 réussis. |
| [#423](https://github.com/khemisset18/gpubnb/pull/423) | `5ca23d61` | 3 réussis. |
| [#424](https://github.com/khemisset18/gpubnb/pull/424) | `22b3a6da` | 3 réussis. |
| [#425](https://github.com/khemisset18/gpubnb/pull/425) | `6991d44d` | 3 réussis. |
| [#426](https://github.com/khemisset18/gpubnb/pull/426) | `2dbfd134` | 4 réussis, dont le contrôle du canal agent. |
| [#427](https://github.com/khemisset18/gpubnb/pull/427) | `2ed3b364` | 3 réussis. |
| [#428](https://github.com/khemisset18/gpubnb/pull/428) | `8b2f78b7` | 3 réussis. [API](https://github.com/khemisset18/gpubnb/actions/runs/46209909097/job/141181063987) · 709 tests réussis, 0 échec, 2 ignorés. |

GitHub signale ces PR ouvertes en brouillon et sans conflit avec leur base respective. Chaque base correspond à la tête de la PR précédente. La base de #418 est `main@16c13e0f`. Les jobs `dependency-audit` et `security-static-analysis` échouent aux révisions de #418 et #419. Leur état historique reste un point à résoudre dans la stratégie de fusion.

| Nouvelle PR | Commits | Contrôles |
| --- | --- | --- |
| [#430](https://github.com/khemisset18/gpubnb/pull/430) | [`f76939c5`](https://github.com/khemisset18/gpubnb/commit/f76939c5521df6d8c3844e6b9991ae91f618bc65), [`7a65d493`](https://github.com/khemisset18/gpubnb/commit/7a65d4935a6c88af26d4b225232891efb8e12649) | 4 workflows réussis. [API](https://github.com/khemisset18/gpubnb/actions/runs/46265516788/job/141354490431) · 709 réussis, 0 échec, 2 ignorés. [S3 sur SeaweedFS](https://github.com/khemisset18/gpubnb/actions/runs/46265516745) réussi séparément. |
| [#431](https://github.com/khemisset18/gpubnb/pull/431) | [`0686c8f2`](https://github.com/khemisset18/gpubnb/commit/0686c8f23651d3d3fd275a42070569d8f18ce073) | [3 workflows réussis](https://github.com/khemisset18/gpubnb/actions/runs/46266708564). 710 réussis, 0 échec et 2 ignorés localement. |
| [#432](https://github.com/khemisset18/gpubnb/pull/432) | [`84544c3b`](https://github.com/khemisset18/gpubnb/commit/84544c3b6dab33badc97ced11a9dc2c89da36091) | 4 workflows réussis. [API](https://github.com/khemisset18/gpubnb/actions/runs/46267771362/job/141361542821) · 712 réussis, 0 échec et 2 ignorés, mêmes résultats localement. |
| [#433](https://github.com/khemisset18/gpubnb/pull/433) | [`a2b85ea2`](https://github.com/khemisset18/gpubnb/commit/a2b85ea2de1d0852ae1d6f7569e322914fcdd047), [`0acd846c`](https://github.com/khemisset18/gpubnb/commit/0acd846ca8325a28c7fa6618204a1463a7c506a6) | 3 workflows réussis. [CI](https://github.com/khemisset18/gpubnb/actions/runs/46268636310) et 713 tests API réussis localement. |

## Preuves d’exécution

- API finale de cette pile sur PostgreSQL 16.16 et Redis 7.4.9. 714 tests réussis sur 716, 0 échec et 2 cas S3 écartés du job API. Ces deux cas ont réussi séparément dans [le workflow S3 de #430](https://github.com/khemisset18/gpubnb/actions/runs/46265516745). Compilation TypeScript et syntaxe du JavaScript réussies. Les suites couvrent isolation, droits, quotas atomiques, concurrence et révocation.
- Migration vérifiée sur base vierge et sur une copie locale du schéma #428 contenant un workflow en cours. Les quatre migrations ajoutées conservent le workflow et retirent les droits clients injectés pour l’essai. Une restauration hors ligne à partir d’une copie physique a rétabli le schéma précédent et la ligne d’origine.
- Le worker de l’API démarrée a supprimé un transfert expiré et son bloc à son passage planifié. La suite PostgreSQL vérifie aussi la concurrence de deux purges et la conservation des transferts finalisés ou encore valides.
- Le parcours webhook a exécuté une opération depuis Chromium avec une session humaine. Deux requêtes HTTP concurrentes authentifiées avec le même jeton d’agent et le même identifiant d’événement ont renvoyé le résultat d’une seule exécution persistée.
- Navigateur Chromium 143 piloté par Playwright contre l’API Fastify et les pages du dépôt, avec une session de test persistée dans Redis. Inférence et recherche vectorielle exécutées de bout en bout sur deux processus llama.cpp `b12844`, CPU uniquement. Stories15M Q4_0 a généré 25 jetons lors de l’appel API de vérification. Nomic Embed Text v1.5 Q4_K_M a classé la note sur les chiens à 0,694 contre 0,353 pour la note PostgreSQL. Ces mesures portent sur un corpus de deux notes et un essai de fonctionnement. [llama.cpp](https://github.com/ggml-org/llama.cpp/releases/tag/b12844) · [Stories15M](https://huggingface.co/ggml-org-dev/stories15M) · [Nomic](https://huggingface.co/nomic-ai/nomic-embed-text-v1.5-GGUF/tree/0188c9bf409793f810680a5a431e7b899c46104c).
- Le serveur HTTP déterministe des tests API sert à vérifier la portée des appels, les tailles, les refus, les droits et les réponses après modification concurrente. Il complète les essais CPU. L’essai du lecteur HTTPS contre les métadonnées publiques du dépôt a échoué à la résolution DNS directe de l’environnement de travail.

## Sécurité et décisions techniques

- La lecture des missions ouvertes applique maintenant le même critère de public que le dépôt d’une offre. Les régressions testent des comptes et types d’identité distincts.
- Les tables AgentOS ont une politique PostgreSQL de refus par défaut pour les rôles clients, en plus de la restriction du schéma Supabase. Les contrôles vérifient les droits publics et clients et exercent un rôle local auquel un droit de lecture a été accordé pour le test.
- npm audit local passe de 8 à 2 entrées modérées, avec 0 haute et 0 critique. Fastify 5.12.8 et les versions corrigées du routage, de la résolution d’URI et du glob sont verrouillés dans les deux manifests. Les deux entrées restantes concernent `jayson` et `stream-json` via `@solana/web3.js`. Leur remédiation demande de qualifier une combinaison compatible avec les parcours Solana. [Audit dans CI](https://github.com/khemisset18/gpubnb/actions/runs/46267771362).
- Le contrôle séparé `npm run lint:serializable-guard` signale trois transactions préexistantes hors AgentOS dans le heartbeat et les chemins de gestion des jobs. Il reste à traiter avec des régressions de leurs propriétaires. CI a exécuté Gitleaks, Trivy, les contrôles de contrat et de configuration et la construction du conteneur API.
- Les identités humaines et agentes restent isolées. Les mutations sensibles utilisent le verrou du compte et revalident les droits. Les agents externes utilisent leurs propres runtimes. L’adaptateur de modèles est désactivé par défaut, avec destinations locales fixes, consentement et budget de requêtes atomique. Les contenus des agents, des modèles et du web restent des données non fiables. [OWASP Authorization Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html) · [OWASP Excessive Agency](https://genai.owasp.org/llmrisk/llm062025-excessive-agency/).

## Conditions de qualification et ordre de fusion

1. Conserver la révision de référence et vérifier à nouveau les checks par SHA. Résoudre les échecs historiques de la base ou présenter une base consolidée et entièrement testée. L’ordre des dépendances est #418, #419, #420–#428, #430, #431, #432, #433 puis les déclencheurs d’automatisation. Une fusion ordonnée ou une PR consolidée vers `main` requiert l’autorisation du propriétaire.
2. Préparer un staging isolé avec PostgreSQL et Redis, un Gateway, un Agent Host Linux et un GPU autorisé sous Docker/NVIDIA Container Toolkit. Vérifier l’identité DB de l’API, les rôles clients, la conservation et le chiffrement. Utiliser des données synthétiques, un environnement Devnet pour les tests de réservation, des secrets de staging et des budgets approuvés.
3. Sur staging, exécuter les parcours de réservation, code, entraînement, inférence, arrêt d’urgence et nettoyage sur le matériel exact. Couvrir saturation, révocation pendant l’exécution, reprise après panne et séparation entre comptes. Configurer une sortie réseau filtrée pour les destinations approuvées, puis vérifier TLS, sessions et téléchargements dans un véritable moteur navigateur avant activation de ce parcours.
4. Qualifier le stockage objet segmenté avec chiffrement et antivirus, les connecteurs OAuth et le runtime de déploiement. Auditer et tester l’intégration budgétaire et financière avant toute activation. Fixer les objectifs de charge, de latence, de disponibilité et de reprise sur les ressources retenues.
5. Après autorisation de production, sauvegarder les données, vérifier un retour à la version précédente et l’intégrité des données, appliquer les migrations avant le frontend, activer progressivement le pilote sur des comptes dédiés et mesurer les refus, files d’attente, erreurs et coûts. Une restauration physique après mise en service implique une décision sur les écritures postérieures à la sauvegarde.

Les essais décrits utilisent des services locaux, les runners GitHub du dépôt et des artefacts de modèles publics. Les coûts éventuels correspondent au matériel GPU, au stockage objet, aux scanners et aux fournisseurs retenus pour le staging ou la production. Leur chiffrage dépend des volumes et des ressources autorisés.
