# Exchange : textes officiels MiCA, AMLR et TFR lus le 19 décembre 2026

Ce document rapporte ce que disent les textes. **Ce n'est pas un avis juridique.** Il se termine par les questions à poser à un professionnel. Le statut reste NO-GO.

Il complète `EXCHANGE_MICA_DECENTRALISATION_DOSSIER.md`, rédigé le 16 décembre sans accès aux textes officiels.

## Sources

Versions anglaises publiées au Journal officiel, téléchargées depuis l'Office des publications de l'UE. Le site EUR-Lex renvoie une page vide aux outils automatiques. Les versions consolidées ultérieures, les actes délégués et les orientations ESMA ou ABE n'ont pas été lus.

| Texte | Adresse | SHA-256 du fichier lu |
|---|---|---|
| MiCA, règlement (UE) 2023/1114 | https://publications.europa.eu/resource/celex/32023R1114 | `c694819af2efbd715735cacf4bb65eade4685f88b30787197658122ff04c26fb` |
| AMLR, règlement (UE) 2024/1624 | https://publications.europa.eu/resource/celex/32024R1624 | `83a2e2e277276cc26b2b0a980382e38f2beee4b6c06446710e8bf2d4f56f3512` |
| TFR, règlement (UE) 2023/1113 | https://publications.europa.eu/resource/celex/32023R1113 | `2d662c058f4675dbdaa205850940950175b5f7af48d6dee6b6a8bfd26d12f001` |

## MiCA

| Référence | Ce que dit le texte | Lien avec le projet |
|---|---|---|
| Considérant 22 | Le règlement vise les services « performed, provided or controlled, directly or indirectly », y compris si une partie est décentralisée. « Where crypto-asset services are provided in a fully decentralised manner without any intermediary, they should not fall within the scope » | L'exclusion suppose une décentralisation **complète** et **aucun** intermédiaire. Les éléments centraux encore présents (serveur API, worker, SSO) comptent dans l'appréciation |
| Art. 3(1)(15) | Prestataire : personne dont l'activité est de fournir des services à des clients « on a professional basis » | La gratuité n'est pas citée comme critère d'exclusion dans cette définition |
| Art. 3(1)(18) | Plateforme de négociation : gérer un système multilatéral qui réunit « or facilitate the bringing together of » des intérêts acheteurs et vendeurs, d'une façon qui aboutit à un contrat | Un carnet d'ordres géré par GPUbnb s'en rapproche. Pour un carnet pair à pair, la question est de savoir qui le « gère » |
| Art. 3(1)(20) | Échange de crypto-actifs contre d'autres : conclure des contrats avec des clients « by using proprietary capital » | GPUbnb n'engage pas son capital dans le modèle actuel |
| Art. 59(1) | Aucun service dans l'Union sans agrément, ou sans statut d'établissement listé à l'article 60 | Condition préalable si GPUbnb est qualifié de prestataire |
| Art. 76(3) | Une plateforme doit empêcher l'admission des actifs ayant « an inbuilt anonymisation function », sauf si détenteurs et historique sont identifiables | Concerne XMR. À faire préciser pour ZEC |
| Art. 143(3) | La période transitoire s'arrête au plus tard le 1er juillet 2026 | Cette période est terminée |

## AMLR

| Référence | Ce que dit le texte | Lien avec le projet |
|---|---|---|
| Art. 2(1), point 25 | « anonymity-enhancing coins » : crypto-actifs ayant des fonctions intégrées destinées à rendre anonymes les informations de transfert, « either systematically or optionally » | Le mot « optionally » **semble viser ZEC même utilisé en transparent**. Le dossier du 16 décembre marquait ce point « NON VÉRIFIÉ » : le texte est maintenant lu, son application à ZEC reste à confirmer |
| Art. 79(1) | Interdit aux établissements de crédit, établissements financiers et CASP de tenir des comptes permettant l'anonymisation, « including through anonymity-enhancing coins » | Vise ces entités. Ne vise pas directement un particulier |
| Considérant 160 | Cette interdiction « does not apply to providers of hardware and software or providers of self-hosted wallets insofar as they do not possess access to or control over those crypto-asset wallets » | Point important pour un logiciel sans garde : la condition est l'absence d'accès **et** de contrôle |
| Art. 40 | Les CASP doivent évaluer et atténuer les risques des transferts avec une adresse auto-hébergée | S'appliquerait si GPUbnb était CASP |
| Art. 90 | Application à partir du **10 juillet 2027** (10 juillet 2029 pour certaines entités) | Confirme la date, incertaine dans le dossier précédent |

## TFR

| Référence | Ce que dit le texte | Lien avec le projet |
|---|---|---|
| Art. 2(4), troisième alinéa, point (b) | Ne s'applique pas à un transfert « person-to-person » effectué « without the involvement of a crypto-asset service provider » | Correspond à un échange direct entre deux portefeuilles, si aucun CASP n'intervient |
| Considérant 39 | Au-delà de 1 000 EUR vers ou depuis une adresse auto-hébergée, le CASP devrait vérifier que son client la contrôle | S'appliquerait si GPUbnb était CASP |

## Questions pour un professionnel

1. Un logiciel libre et gratuit, où chaque utilisateur fait tourner son nœud et garde ses clés, entre-t-il dans l'exclusion du considérant 22 ? Quels éléments centraux la font perdre : site de téléchargement, mises à jour, page d'aide, nœud d'amorçage ?
2. Qui « gère » un carnet d'ordres pair à pair au sens de l'article 3(1)(18) ? L'auteur du protocole peut-il être visé ?
3. La gratuité et l'absence de capital propre ont-elles un effet, alors que GPUbnb vend par ailleurs un service de location ? Le lien commercial entre les deux activités change-t-il la réponse ?
4. L'exception du considérant 160 de l'AMLR couvre-t-elle un logiciel d'échange, ou seulement un portefeuille ?
5. ZEC en adresses transparentes uniquement est-il une « anonymity-enhancing coin » et un actif à « inbuilt anonymisation function » ?
6. Si XMR et ZEC sont retirés, que reste-t-il de risque pour BTC, LTC, DOGE, BCH et PRL ?
7. Le veilleur de verrou et la récupération après panne, s'ils tournent chez GPUbnb, donnent-ils un « contrôle » sur les fonds ?
8. Quelles obligations pour l'éditeur en matière de sanctions, de consommation, de responsabilité et de fiscalité (DAC8) ?
9. Faut-il bloquer l'usage dans certains pays, et comment le faire dans un logiciel sans serveur ?
10. PRL est un projet récent : son inscription dans le logiciel peut-elle être vue comme une offre ou une promotion ?

## Décision

Rien n'est activé. La décision appartient au propriétaire après réponse écrite d'un professionnel.
