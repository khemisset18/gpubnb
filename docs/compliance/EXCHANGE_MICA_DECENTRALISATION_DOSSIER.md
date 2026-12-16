# Exchange gpu.k.p2p : dossier MiCA et décentralisation

**Document préparatoire, pas un avis juridique.**

16 décembre 2026. Dossier destiné à un avocat qualifié en droit financier (France et UE). Il complète `docs/compliance/EXCHANGE_GO_NO_GO.md` (15/12/2026), dont la décision reste valable pour un exchange opéré avec commission. Le détail technique des protocoles tiers est dans `docs/asset-exchange/P2P_PROTOCOLS_COMPARISON_2026-12-16.md`.

## 0. Objet, méthode et limites

### 0.1 Ce que veut le propriétaire

Un exchange de crypto-actifs :
- gratuit : aucune commission, aucun abonnement, aucun revenu indirect obligatoire ;
- entièrement décentralisé, open source, non custodial ;
- sans serveur central nécessaire, sans contrôle des clés des utilisateurs, sans pouvoir d'administration sur les transactions ;
- découverte des offres en P2P, carnet d'ordres distribué, appariement décentralisé, exécution directe entre utilisateurs, remboursements sûrs ;
- qui continue de fonctionner si GPUbnb s'arrête ;
- indépendant de la marketplace GPU.

Il espère ainsi sortir du champ de MiCA. Il demande explicitement de **ne jamais supposer** que la gratuité, l'open source ou l'absence de garde suffisent à exclure MiCA. Ce dossier suit cette consigne : aucun de ces critères n'est traité comme décisif.

### 0.2 Méthode

- Code GPUbnb lu sur la branche distante `origin/claude/project-thread-ufditx` (lecture seule, aucun commit).
- Logiciels tiers : dépôts publics clonés et lus (voir le document de comparaison).
- Textes et commentaires : recherche web le 16/12/2026.

### 0.3 Limites importantes

L'environnement de travail bloque la plupart des sites. **Aucun texte officiel n'a pu être ouvert.** Les hôtes suivants ont échoué à la résolution DNS (« getaddrinfo ENOTFOUND ») le 16/12/2026 :
- eur-lex.europa.eu
- www.esma.europa.eu
- www.amf-france.org
- cms.law
- blogs.law.ox.ac.uk
- legal.pwc.de
- www.springlex.eu
- www.hsfkramer.com

L'API GitHub a aussi refusé l'accès au dépôt BasicSwap (HTTP 403), mais le clone Git public a fonctionné.

Par conséquent :
- les citations littérales de textes officiels sont limitées aux fragments confirmés par plusieurs sources secondaires, et marquées comme telles ;
- le reste est **paraphrasé**, avec la mention « paraphrase, texte officiel non relu » ;
- chaque source porte un code de consultation :
  - **[R]** : vue seulement dans un résumé de moteur de recherche (page non ouverte) ;
  - **[L]** : lue directement ;
  - **[I]** : reprise d'un document interne GPUbnb, non revérifiée ;
- toutes les dates de consultation sont le **16/12/2026**, sauf mention contraire ;
- **NON VÉRIFIÉ** signale une affirmation qu'aucune source consultée ne confirme.

**Avant toute décision, l'avocat doit relire au Journal officiel de l'UE et sur Légifrance chaque texte cité ici.**

## 1. Résumé

1. **Seule la décentralisation complète peut faire sortir l'activité de MiCA.** Le texte retient le critère d'un service fourni « de manière entièrement décentralisée, sans aucun intermédiaire ». Ce critère figure seulement dans un considérant (22), sans définition dans le dispositif. L'ESMA et l'ABE disent qu'il s'apprécie au cas par cas. Elles constatent que très peu de systèmes y satisfont et mettent en garde contre le « decentralisation washing » (section A.2).
2. **La gratuité aide sans être décisive.** La définition de prestataire de services sur crypto-actifs (CASP) vise une activité exercée « à titre professionnel ». La gratuité est un indice. MiCA ne fait pas de la rémunération une condition explicite (paraphrase, à vérifier). C'est une question centrale pour l'avocat (Q-1).
3. **Distinguer publier un logiciel et opérer un service.** D'après les commentaires de leur rapport conjoint de janvier 2025, l'ABE et l'ESMA considèrent que créer ou vendre un outil logiciel ne fait pas automatiquement de son auteur un CASP [R]. Sept éléments feraient basculer GPUbnb du côté de l'opérateur :
   - interface web hébergée ;
   - serveur de carnet d'ordres ou d'appariement ;
   - frais ;
   - clés d'administration ou de mise à jour ;
   - interrupteurs d'arrêt ;
   - contrôle des relais ;
   - marketing d'un « service ».
4. **Le code actuel est celui d'un service opéré.** Il comprend :
   - un serveur API avec sessions et SSO émis par la marketplace ;
   - une base PostgreSQL qui stocke les offres ;
   - un service d'administration des frais protégé par authentification forte ;
   - un état « opérateur » qui peut couper les nouvelles offres ;
   - des offres liées à un `deploymentId` unique ;
   - une politique de frais signée dans chaque offre.

   Tel quel, le code ferait de GPUbnb un intermédiaire, même avec des frais à zéro (section C.1).
5. **XMR et ZEC.** L'article 79 de l'AMLR vise les CASP et les établissements financiers, pas les utilisateurs ni les éditeurs de logiciels, à partir du 10 juillet 2027 (date selon des sources secondaires). Si GPUbnb était requalifié en CASP, il ne pourrait plus traiter XMR ni ZEC (section A.5).
6. **Sanctions et pénal.** Trois affaires montrent qu'un éditeur de logiciel non custodial n'est pas à l'abri de poursuites pénales :
   - Tornado Cash aux États-Unis : radiation par l'OFAC en mars 2025 après l'arrêt *Van Loon* ; condamnation de Roman Storm en août 2025 sur le chef de transmission d'argent sans licence ; nouveau procès fixé à avril 2027 ;
   - Pertsev aux Pays-Bas : 64 mois de prison en mai 2024, appel en cours ;
   - Samourai Wallet : peines de prison en 2025 pour ses développeurs.

   Le risque principal tient à la connaissance et à l'intention, et au contrôle effectif (section A.7).
7. **BasicSwap (licence MIT, v0.19.6 du 10/12/2026) ne gère ni XMR/DOGE ni ZEC.** Le code refuse XMR/DOGE (« not currently supported ») parce que DOGE y est une chaîne sans script, comme XMR. Aucune interface ZEC n'existe (document de comparaison, section 2.3).

## A. Réglementation

### A.1 MiCA : périmètre et définitions

**Considérant 22.** Ce qui est confirmé par plusieurs sources secondaires [R] :
- la phrase anglaise contient « **provided in a fully decentralised manner without any intermediary** » ;
- dans ce cas, les services de crypto-actifs « should not fall within the scope of this Regulation ».

Une autre traduction circule : « completely decentralised manner and thus without an intermediary » (PwC, Legal500). La version française officielle n'a pas été lue. Formulation probable : « de manière entièrement décentralisée, sans aucun intermédiaire » (**NON VÉRIFIÉ**).

Selon CMS [R], le même considérant précise que le règlement s'applique quand **seule une partie** de l'activité est exercée de manière décentralisée. La phrase exacte n'a pas été lue.

Sources : https://cms.law/en/chl/legal-updates/performing-services-in-a-decentralised-manner-under-micar [R, site bloqué] ; https://legal.pwc.de/en/news/articles/demystifying-defi-in-micar [R, site bloqué] ; https://blogs.law.ox.ac.uk/oblb/blog-post/2026/08/decentralization-search-legal-definition [R, site bloqué].

**Interprétation.** Le billet d'Oxford (août 2026) [R] relève que la décentralisation n'apparaît dans MiCA **que** dans un considérant. Aucune disposition du dispositif ne la reprend et aucune définition n'est donnée. Un considérant éclaire l'interprétation mais n'a pas de force normative autonome (principe général du droit de l'UE ; à confirmer par l'avocat).

Le critère est double et cumulatif :
- « entièrement » décentralisé ;
- « sans aucun intermédiaire ».

Questions pratiques qui en découlent :
- Qui, dans le système, fait quelque chose « pour » les utilisateurs ?
- Quelqu'un peut-il modifier, arrêter, filtrer ou orienter les échanges ?
- Quelqu'un perçoit-il une valeur ?

**Définitions** (article 3, paragraphe 1, de MiCA ; paraphrase, texte officiel non relu ; numérotation confirmée par ESMA Q&A citée en [R]) :
- point 15, **CASP** : personne morale ou autre entreprise dont l'occupation ou l'activité consiste à fournir un ou plusieurs services sur crypto-actifs à des clients, **à titre professionnel**, et autorisée conformément à l'article 59 ;
- point 16, **liste des services** :
  - a) conservation et administration pour le compte de clients ;
  - b) exploitation d'une plateforme de négociation ;
  - c) échange contre des fonds ;
  - d) échange contre d'autres crypto-actifs ;
  - e) exécution d'ordres pour le compte de clients ;
  - f) placement ;
  - g) réception et transmission d'ordres pour le compte de clients ;
  - h) conseil ;
  - i) gestion de portefeuille ;
  - j) services de transfert ;
- point 18, **plateforme de négociation** : gestion d'un ou plusieurs systèmes multilatéraux qui réunissent ou facilitent la rencontre de multiples intérêts acheteurs et vendeurs de tiers, d'une manière qui aboutit à un contrat (échange contre fonds ou contre crypto-actifs). La notion de « système multilatéral » vient de MiFID II [R : https://www.esma.europa.eu/publications-and-data/interactive-single-rulebook/mica/article-3-definitions, site bloqué] ;
- point 20, **échange contre d'autres crypto-actifs** : conclure avec des clients des contrats d'achat ou de vente de crypto-actifs contre d'autres crypto-actifs **en utilisant des fonds propres**. Selon le Q&A ESMA [R], la plateforme apparie des ordres de tiers, alors que l'exchange agit pour son propre compte ;
- point 23, **réception et transmission d'ordres** : recevoir d'une personne un ordre d'achat ou de vente et le transmettre à un tiers pour exécution. Selon le Q&A ESMA [R], il y a réception et transmission quand le CASP se contente de transmettre l'ordre du client à un tiers qui conclut le contrat. Formulation officielle non lue.

Sources [R] : https://www.esma.europa.eu/node/221381 ; https://www.fsc.bg/?p=68180 ; https://www.klgates.com/MiCA-Overview-of-the-New-EU-Crypto-Asset-Regulatory-Framework-Part-3-11-29-2022.

**Article 59** (paraphrase, texte officiel non relu). Nul ne peut fournir de services sur crypto-actifs dans l'Union s'il n'est :
- soit une personne morale ou autre entreprise agréée comme CASP (article 63) ;
- soit une entité financière déjà réglementée qui a notifié son activité (article 60).

Le CASP doit avoir son siège statutaire dans un État membre, où il exerce une partie de ses services. L'article 61 (sollicitation à l'initiative exclusive du client) est une exception étroite, sans intérêt ici.

**Application à GPUbnb** (analyse, pas un avis) :

| Service MiCA | Ce qui le déclencherait chez GPUbnb |
|---|---|
| b) plateforme de négociation | Un système, opéré par GPUbnb, qui réunit des intérêts acheteurs et vendeurs de tiers : serveur de carnet d'ordres, appariement côté serveur, interface hébergée qui oriente les ordres. Le code actuel (`routes.mjs`, `postgres-offer-repository.mjs`, `matching.mjs` exécuté côté serveur) s'en approche |
| d) échange contre crypto-actifs | GPUbnb contrepartie avec ses fonds propres (teneur de marché, maker automatique) : à exclure |
| g) réception et transmission | GPUbnb reçoit les offres et acceptations signées et les transmet à la contrepartie (`/v1/offers/{id}/accept`) |
| a) conservation | Clés détenues par GPUbnb. Exclu par conception (aucun secret côté API), mais le « veilleur » qui garde un verrou signé et le rediffuse doit tourner chez l'utilisateur, pas chez GPUbnb |
| j) transfert | Si GPUbnb transfère des crypto-actifs pour le compte d'un utilisateur. Exclu si l'utilisateur diffuse lui-même |

### A.2 ESMA et ABE

- **Rapport conjoint ABE/ESMA du 16/01/2025** (article 142 MiCA) [R] : https://www.eba.europa.eu/node/17653 ; https://www.esma.europa.eu/node/215601.
  - Les DEX représentent environ 10 % des volumes au comptant mondiaux.
  - Une source secondaire (https://globallawexperts.com/?p=1453665, [R]) résume le rapport ainsi : très peu de systèmes DeFi atteignent la décentralisation complète du considérant 22. Des entités identifiables exercent souvent un contrôle sur la gouvernance, les mises à jour, le déploiement des contrats et les frais. Les entités qui ne font que créer ou vendre des outils logiciels ne sont pas automatiquement des CASP.
  - Ces formulations n'ont **pas** été vérifiées dans le rapport.
- **Réponse de l'ESMA à la consultation de la Commission sur la revue de MiCA** (30/09/2026, selon HSF Kramer [R] : https://www.hsfkramer.com/notes/madrid/2026-posts/note-esma-response-ce-mica-october-2026).
  - L'absence de définition plus précise produirait des interprétations divergentes et un risque de « decentralisation washing ».
  - L'ESMA suggère d'adapter MiCA aux services DeFi.
  - Le texte de l'ESMA n'a pas été lu.
- **Analyse LegalBison (juillet 2026)** [R] : https://legalbison.com/blog/study-we-are-defi-so-mica-does-not-apply-to-us-eba-and-esma-disagree/.
  - Se dire décentralisé ne suffit pas. Seule la substance compte.
  - Exemple cité : un gel par le « Security Council » d'Arbitrum en avril 2026 montre un contrôle discrétionnaire.
- **Questions-réponses ESMA.** Aucun Q&A ESMA consacré à la décentralisation ou aux éditeurs de logiciels non custodiaux n'a été trouvé. Le Q&A 2932 (portefeuille chaud transitoire chez une entité non CASP) est voisin [R] : https://www.esma.europa.eu/node/235576. Réponse non lue.
- **Pas d'orientations** (« guidelines ») de l'ESMA sur la décentralisation trouvées à ce jour. **NON VÉRIFIÉ** faute d'accès au site de l'ESMA.
- **Paquet « Market Integration & Supervision »** de la Commission (04/12/2025) [R] : https://www.bakermckenzie.com/en/insight/publications/alerts/2025/12/eu-commission-publishes-market-integration-supervision-package-of-reforms ; https://www.dlapiper.com/insights/publications/2025/12/eu-capital-markets-overhaul.
  - Il propose de confier à l'ESMA l'agrément et la supervision directe des CASP.
  - Les négociations devraient durer au moins jusqu'en 2027.
  - Les sources ne disent pas si le paquet traite de la DeFi.

### A.3 France : AMF et Code monétaire et financier

- **Fin de la période transitoire.** Selon le communiqué de l'AMF [R], depuis le 2 juillet 2026 seuls les CASP (PSCA) autorisés sous MiCA peuvent opérer en France :
  - après agrément de l'AMF pour les entités établies en France ;
  - ou par la notification de l'article 60.

  Les PSAN enregistrés pouvaient continuer jusqu'au 1er juillet 2026 (article 143 MiCA ; article 8 III de la loi DDADUE du 9 mars 2023). L'AMF suit, avec l'ESMA, les plans de cessation ordonnée des acteurs non agréés (communication ESMA du 23/06/2026). Sources [R, site bloqué] :
  - https://www.amf-france.org/fr/actualites-publications/communiques/communiques-de-lamf/crypto-actifs-la-fin-de-la-periode-de-transition-entre-la-loi-pacte-et-le-reglement-europeen-mica
  - https://www.amf-france.org/fr/actualites-publications/actualites/lamf-rappelle-que-la-periode-transitoire-pour-les-psan-pour-continuer-de-fournir-des-services-sur
- **Sanctions pénales.** Le dossier interne `EXCHANGE_GO_NO_GO.md` [I] retient 2 ans d'emprisonnement et 30 000 € d'amende, avec blocage possible du site. Une recherche [R] rattache ce quantum aux articles L.54-10-4 et L.572-23 du CMF, mais une autre source associe L.572-23 à 1 an et 15 000 €. **Contradiction non résolue : vérifier sur Légifrance** quel article réprime aujourd'hui la fourniture de services MiCA sans agrément, et avec quelle peine. Sources [R] :
  - https://www.amf-france.org/fr/actualites-publications/communiques/communiques-de-lamf/lamf-et-lacpr-rappellent-que-la-periode-transitoire-pour-exercer-une-activite-sur-actifs-numeriques
  - https://french-business-law.com/french-legislation/legiscta000038612143-legiscta000038509769-section-4-digital-asset-service-providers
- **Articles L.54-10-1 et suivants du CMF** (régime PSAN, loi PACTE de 2019).
  - L.54-10-2 définissait les services sur actifs numériques. L.54-10-3 imposait l'enregistrement. L.54-10-5 prévoyait l'agrément optionnel.
  - Leur rédaction en vigueur après MiCA (abrogation, renvoi à MiCA, maintien pour les seuls jetons hors MiCA ?) n'a **pas** pu être vérifiée : Légifrance n'a pas été consulté.
  - Question Q-10 pour l'avocat.
- **Position de l'AMF sur la DeFi.**
  - Papier de discussion sur la finance décentralisée (2023) et synthèse des réponses [R] : https://www.amf-france.org/fr/actualites-publications/actualites/lamf-publie-la-synthese-des-reponses-son-papier-de-discussion-sur-la-finance-decentralisee.
  - Groupe de travail ACPR-AMF sur la certification des smart contracts (rapport du 03/02/2025, synthèse de juillet 2025) [R] : https://acpr.banque-france.fr/system/files/2025-02/20250203_Document_reflexion_GT_Certification_smart_contracts_synthese_et_consultation_0.pdf. Le groupe indique que son rapport n'est ni une proposition réglementaire ni une position officielle. Ses principes techniques incluent :
    - une compilation déterministe et reproductible ;
    - la publication du code ;
    - le moindre privilège ;
    - la séparation des tâches critiques.
  - D'après la mémoire de l'équipe (**NON VÉRIFIÉ**), le papier de 2023 évoquait la régulation des interfaces (« front-ends ») et une certification des smart contracts.
  - Aucune position AMF propre au cas « logiciel P2P sans opérateur » n'a été trouvée.

### A.4 TFR (règlement (UE) 2023/1113) : règle de voyage et adresses auto-hébergées

- Le TFR s'applique depuis le 30/12/2024. Le CASP de l'émetteur ou du bénéficiaire doit collecter et transmettre les informations sur l'émetteur et le bénéficiaire.
- Pour un transfert depuis ou vers une **adresse auto-hébergée**, le CASP collecte ces informations, en principe auprès de son client. Au-delà de **1 000 €**, il vérifie que l'adresse est détenue ou contrôlée par son client (articles 14, paragraphe 5, et 16, paragraphe 2 ; paraphrase).
- Les orientations de l'ABE sur la règle de voyage ont été publiées le 04/07/2024 et s'appliquent depuis le 30/12/2024. Le projet prévoyait « au moins deux méthodes » de vérification ; ce point n'a pas été confirmé dans la version finale.
- Un rapport de la Commission sur les risques des adresses auto-hébergées était prévu pour le 01/07/2026. Non trouvé.
- Sources [R] : https://www.eba.europa.eu/eba-response/73543 ; https://cryptoslate.com/crypto-laws/eu-regulation-2023-1113-transfer-of-funds-crypto-assets/ ; https://notabene.id/post/key-takeaways-from-the-ebas-consultation-on-travel-rule-guidelines.
- **Conséquences.** Dans un échange direct entre deux portefeuilles auto-hébergés sans CASP, le TFR ne s'applique à aucun maillon de l'échange lui-même. Il s'applique en amont et en aval : quand un utilisateur retire ses fonds d'un CASP vers son portefeuille ou l'inverse, c'est ce CASP qui l'applique. Si GPUbnb était requalifié en CASP, chaque jambe de l'échange (vers l'adresse auto-hébergée de la contrepartie) déclencherait le TFR. Or les adresses de verrou 2-sur-2 ou HTLC ne sont « détenues » par personne au sens simple : question Q-6.

### A.5 AMLR (règlement (UE) 2024/1624), article 79 : « anonymity-enhancing coins »

- **Contenu** (paraphrase, sources secondaires et reproduction allemande [R]). Les établissements de crédit, les établissements financiers et les CASP ne peuvent pas tenir de comptes anonymes, ni de comptes de crypto-actifs permettant l'anonymisation ou l'obscurcissement accru des transactions, y compris par des « anonymity-enhancing coins ». Sources :
  - https://www.springlex.eu/en/packages/aml/amlr-regulation/article-79/ [R, site bloqué]
  - https://lxgesetze.de/amlr/79 [R]
  - https://www.mondaq.com/uk/fin-tech/1633296/eu-vs-crypto-anonymity-what-you-need-to-know [R]
- **Définition.** Le dossier interne indique que la définition couvre les crypto-actifs dont l'anonymisation est intégrée « de manière systématique ou optionnelle » [I]. Si c'est exact, ZEC est visé même utilisé en mode transparent. Article de définition non relu : **NON VÉRIFIÉ**.
- **Date d'application : 10 juillet 2027** selon Blockspot et Didit [R], qui relèvent que d'autres articles disent à tort 1er juillet 2027. Sources : https://blockspot.io/are-privacy-coins-being-banned-in-europe/ ; https://didit.me/blog/amlr-crypto-casp-requirements/. À confirmer dans l'article final de l'AMLR au JO.
- **Adresses auto-hébergées.** Selon les mêmes sources [R], l'AMLR n'interdit pas les portefeuilles auto-hébergés et vise les entités assujetties, pas les particuliers. Les CASP doivent appliquer des mesures aux transactions avec des adresses auto-hébergées. Article exact non identifié.
- **Effet pour GPUbnb.**
  - Un logiciel libre sans opérateur n'est pas une « entité assujettie ». L'article 79 ne s'appliquerait donc pas à son éditeur, sous réserve de Q-1 et Q-7.
  - Si GPUbnb était requalifié en CASP, XMR et ZEC devraient disparaître de toute offre à partir du 10/07/2027.
  - Risque pratique indépendant de la qualification : les banques et les CASP partenaires de GPUbnb peuvent refuser des flux liés à XMR et ZEC.

### A.6 DAC8 (directive (UE) 2023/2226)

- Obligations de déclaration fiscale depuis le **01/01/2026**, pour les « prestataires de services sur crypto-actifs déclarants » (RCASP). Ce sont les CASP au sens de MiCA et les « opérateurs de crypto-actifs » hors MiCA qui effectuent des opérations d'échange **pour le compte** d'utilisateurs déclarables. Sources [R] :
  - https://www.deloitte.com/mt/en/services/tax/perspectives/tax-alerts/2025/Gearing-up-for-crypto-asset-tax-reporting-requirements-in-2026--.html
  - https://maples.com/en/knowledge-centre/2023/6/dac8-eu-tax-reporting-framework-for-crypto-asset-income-and-revenue
  - https://www.revenue.ie/en/tax-professionals/ebrief/2026/no-1212026.aspx
- Aucune source consultée ne tranche le cas des DEX ou des éditeurs de logiciels.
- La notion d'« opérateur » est plus large que celle de CASP. Le CARF de l'OCDE, dont DAC8 s'inspire, contient un critère de contrôle ou d'influence suffisante sur la plateforme (**NON VÉRIFIÉ**, texte non lu).
- Question Q-8.

### A.7 Sanctions et risque pénal pour un éditeur de logiciel

| Affaire | Fait établi (sources [R]) | Portée pour GPUbnb |
|---|---|---|
| *Van Loon v. Department of the Treasury*, 5th Cir., 26/11/2024 | Les smart contracts immuables de Tornado Cash ne sont pas des « property » au sens de l'IEEPA, car ils ne peuvent être possédés, contrôlés ni exclus de l'usage. L'OFAC a excédé ses pouvoirs. Les commentateurs notent que la décision ne touche pas aux poursuites pénales du DOJ (complot, etc.). Sources : https://www.bclplaw.com/en-US/events-insights-news/fifth-circuit-rules-ofac-cannot-sanction-tornado-cash.html ; https://jdsupra.com/legalnews/fifth-circuit-rejects-ofac-designation-3248351 | Protège un **code immuable** que personne ne contrôle, pas des **personnes**. Un logiciel GPUbnb avec clés d'administration ou serveur opéré n'aurait pas cet argument. Droit américain seulement |
| Radiation par l'OFAC, mars 2025 | Le Trésor a retiré Tornado Cash et plus de 100 adresses de la liste SDN (intention annoncée le 18/03/2025, effective le 21/03/2025 selon une source), en exerçant son « discretion ». Roman Semenov reste sanctionné. Sources : https://www.theblock.co/post/347519/treasury-department-removes-economic-sanctions-against-crypto-mixer-tornado-cash ; https://www.fxstreet.com/cryptocurrencies/news/torn-skyrockets-as-us-treasury-removes-tornado-cash-from-ofac-sanctions-list-202503211650 | Une radiation discrétionnaire peut être révoquée |
| Roman Storm (S.D.N.Y.) | Août 2025 : condamné pour complot d'exploitation d'une entreprise de transmission d'argent sans licence (18 U.S.C. § 1960). Le jury n'a pas tranché le blanchiment ni les sanctions. Mars 2026 : le parquet demande un nouveau procès. Août 2026 : la juge Failla le fixe au 26/04/2027 ; la requête en acquittement (Rule 29) n'était pas tranchée. Rien de plus récent trouvé. Sources : https://www.theblock.co/post/392937 ; https://decrypt.co/376577 ; https://cointelegraph.com/news/us-prosecutors-seek-retrial-tornado-cash-roman-storm-after-mixed-verdict | Le parquet a soutenu que Storm exerçait un **contrôle effectif** (interface, relais, gouvernance). C'est précisément la liste des points centraux à supprimer |
| Déclaration DOJ (M. Galeotti), 21/08/2025 | « merely writing code without ill intent is not a crime ». Pour un logiciel « truly decentralized » qui automatise seulement des transactions P2P, sans tiers ayant la garde et le contrôle, le DOJ n'approuverait plus de nouvelles poursuites fondées sur § 1960(b)(1)(C). Les poursuites restent possibles en cas de connaissance de fraude, de blanchiment ou de contournement de sanctions. Source : https://www.theblock.co/post/367858/writing-code-without-ill-intent-is-not-a-crime-says-us-doj-official-following-tornado-cash-verdict | Politique de poursuite américaine, révocable, sans effet en UE |
| Alexey Pertsev (Pays-Bas) | 14/05/2024 : 64 mois de prison pour blanchiment (environ 1,2 milliard de dollars via Tornado Cash). Appel devant la cour d'appel de 's-Hertogenbosch. Détention provisoire suspendue sous bracelet électronique en février 2025. Aucune issue d'appel trouvée pour 2026. Sources : https://www.theblock.co/post/305177/dutch-court-denies-bail-for-tornado-cash-dev-alexey-pertsev-while-appeal-process-is-ongoing ; https://www.theblock.co/post/339401/tornado-cash-developer-alexey-pertsev-gets-nod-for-conditional-release-from-prison-to-work-on-appeal | **Précédent européen.** Un développeur a été condamné pour blanchiment sur le fondement de son rôle dans le logiciel et de sa connaissance des usages illicites. Risque à évaluer en droit pénal français (blanchiment, complicité) |
| Samourai Wallet (S.D.N.Y.) | Plaider-coupable en juillet 2025 pour complot de transmission d'argent sans licence. K. Rodriguez : 5 ans. W. Hill : 4 ans (19/11/2025). Sources : https://decrypt.co/347601/developer-bitcoin-app-samourai-sentenced-5-years-prison ; https://decrypt.co/349305 | Portefeuille dit non custodial, mais avec un service de coordination (« whirlpool ») opéré par les développeurs (**NON VÉRIFIÉ** dans ces sources) |
| UE, règlement 833/2014, article 5 *ter*, paragraphe 2 | Interdiction de fournir des services de portefeuille, de compte ou de conservation de crypto-actifs aux ressortissants et résidents russes, sans plafond depuis l'amendement 2022/1909. Une lecture (Skadden) vise les prestataires qui détiennent les actifs ou les clés. Aucune FAQ officielle trouvée sur les logiciels non custodiaux. Sources : https://smb.gov.mt/gn-final-crypto-faqs/ ; https://www.skadden.com/-/media/files/publications/2022/04/us-uk-and-eu-impose-new-sanctions-and-export-controls/faqssanctionsrussiacryptoassets_en.pdf | Question Q-9 (gel des avoirs, articles L.562-1 et suivants du CMF, mise à disposition de ressources économiques) |

**Ce que ces affaires impliquent pour un éditeur** (analyse) :
1. L'absence de garde n'empêche pas les poursuites pour transmission d'argent sans licence (droit américain) ou pour blanchiment (Pays-Bas). Le critère décisif est le **contrôle** et la **connaissance**.
2. Plus le logiciel est immuable et sans opérateur, plus l'argument de *Van Loon* et de la politique DOJ d'août 2025 est fort. Ces arguments ne sont pas transposables tels quels en droit français.
3. Le comportement de l'éditeur compte :
   - pas de promotion d'usages illicites ;
   - pas de support à des utilisateurs identifiés comme fraudeurs ;
   - réaction documentée aux signalements, sans pouvoir technique de censure ;
   - pas de revenus liés aux volumes.

### A.8 Publier un logiciel ou opérer un service

| Élément | Logiciel publié (indice d'exclusion) | Service opéré (indice de CASP) |
|---|---|---|
| Code | Publié sous licence libre ; chacun l'exécute chez soi | Exécuté sur des serveurs GPUbnb |
| Interface | Application locale ; ou interface statique distribuée par plusieurs miroirs, y compris IPFS ou tiers | Site web hébergé par GPUbnb qui construit, relaie ou filtre les ordres |
| Carnet d'ordres | Diffusé en P2P ou sur des relais choisis par l'utilisateur ; GPUbnb n'en opère aucun, ou l'un parmi beaucoup, remplaçable | Base de données GPUbnb (PostgreSQL) |
| Appariement | Calculé localement par chaque client | Calculé par un serveur GPUbnb |
| Frais | Aucun, ni direct ni indirect ; pas de jeton | Commission, abonnement, écart, « tip » par défaut, jeton |
| Clés | Aucune clé d'administration, de mise à jour, de filtre ni d'arrêt | Clés d'administration (`admin-fee-service.mjs`), interrupteurs (`operator_state`) |
| Mises à jour | Versions reproductibles ; l'utilisateur choisit d'installer ; fork possible | Mise à jour forcée, serveur qui refuse les anciennes versions |
| Identité | Pas de compte ; clés éphémères par échange | Comptes, sessions, SSO de la marketplace |
| Marketing | Documentation technique, sans promesse de service ni de rendement | « Plateforme d'échange GPUbnb », support client, conditions d'utilisation de service |
| Relais et nœuds | Choisis et modifiables par l'utilisateur, publics et tiers | Relais par défaut contrôlés par GPUbnb, sans alternative |
| Continuité | Fonctionne si GPUbnb disparaît | S'arrête si GPUbnb s'arrête |

Un seul élément de la colonne de droite peut suffire à faire de GPUbnb un intermédiaire. L'appréciation est globale et au cas par cas (A.2).

## B. Protocoles existants (résumé)

Le détail figure dans `docs/asset-exchange/P2P_PROTOCOLS_COMPARISON_2026-12-16.md`.

| Projet | Licence | Partie centrale | Frais | Paires prioritaires |
|---|---|---|---|---|
| BasicSwap v0.19.6 | MIT | Aucune ; SMSG Particl, relais Nostr et SimpleX tiers | Aucun | XMR/BTC, XMR/LTC, LTC/BTC ; LTC/DOGE autorisé par le code. **XMR/DOGE refusé, ZEC absent** |
| Bisq 1 | AGPL-3.0 | Médiateurs, arbitres, DAO BSQ | Oui (BTC ou BSQ) | Aucune |
| Bisq 2 | AGPL-3.0 | Rôles « bonded », MuSig en développement | Bisq Easy NON VÉRIFIÉ ; MuSig en discussion | Aucune |
| Haveno | AGPL-3.0 | Arbitre (3e clé), clé « developer » de filtre, opérateur de réseau | Oui (maker 0,15 %, taker 0,5 % par défaut dans le code) | Aucune atomique |
| eigenwallet 5.1.0 | GPL-3.0 | Points de rendez-vous, makers | Pas de frais protocole ; « developer_tip » optionnel | XMR/BTC |
| Farcaster | MIT | Aucune | Aucun | XMR/BTC (inactif depuis 2024) |
| Serai | MIT ou AGPL | Validateurs à seuil (garde) | NON VÉRIFIÉ | Hors modèle |
| Mostro | GPL-3.0 | Nœud coordinateur et escrow Lightning | NON VÉRIFIÉ | Aucune |

**Réutilisation légale.**
- Toutes ces licences permettent la réutilisation sans redevance.
- MIT (BasicSwap, Farcaster) impose seulement la notice.
- GPL-3.0 et AGPL-3.0 imposent que le code dérivé distribué soit publié sous la même licence. C'est compatible avec l'objectif open source du propriétaire.
- La licence du code GPUbnb lui-même n'est pas fixée : aucun fichier `LICENSE` à la racine de la branche, blocage B-14 de `EXCHANGE_GO_NO_GO.md`.

## C. Architecture cible recommandée

### C.1 Points centraux trouvés dans le code (branche `origin/claude/project-thread-ufditx`)

| # | Élément | Fichiers | Pourquoi c'est central | Action |
|---|---|---|---|---|
| C-1 | **Serveur API HTTP** | `asset-exchange/api/src/server.mjs`, `routes.mjs`, `config.mjs` | Point unique de publication, d'annulation et d'acceptation d'offres (`/v1/offers`, `/v1/offers/{id}/cancel`, `/v1/offers/{id}/accept`). Liste d'origines autorisées ; hôtes autorisés ; limitation de débit par sujet | **Supprimer du chemin critique.** Au plus, un relais optionnel parmi d'autres, sans état propre |
| C-2 | **Service d'administration des frais** | `api/src/admin-fee-service.mjs`, `postgres-admin-repository.mjs`, migration `006_admin_fee_policy.sql`, routes `/v1/admin/fee-policy/challenge` et `/activate` | Un administrateur authentifié (assertion forte, WebAuthn) active une politique de frais pour le déploiement. `maxOperatorRateBps` jusqu'à 10 000 pb (100 %). Journal d'audit `admin_audit_events`. Pouvoir d'administration direct sur l'économie des échanges | **Supprimer entièrement** |
| C-3 | **Politique de frais dans chaque offre** | `core/src/fee-policy.mjs`, `core/src/offer.mjs` (champ `feePolicy` obligatoire), `core/src/matching.mjs` (`feeFor`, champ `fees` du match) | Chaque offre porte un `recipient` de frais et un `rateBps` ; l'appariement calcule `feeAtomic` | Retirer le champ, ou le figer à `rateBps = 0` sans destinataire, et refuser toute offre avec des frais non nuls. Les frais de réseau (mineurs) restent payés par chaque partie |
| C-4 | **Sessions et SSO de la marketplace GPUbnb** | `api/src/session.mjs` (cookie `__Host-gpubnb-ae-session`), `sso-ticket.mjs` (domaine `GPUBNB:ASSET-EXCHANGE:SSO:v1`, clé publique Ed25519 de l'émetteur, `expectedIssuer`), `postgres-session-store.mjs`, `postgres-sso-replay-store.mjs`, migrations `004`, `005`, route `/v1/session/exchange` | Les utilisateurs doivent avoir un compte GPUbnb (sujet émis par la marketplace). Lien direct avec la marketplace et identification centrale | **Supprimer.** Identité = clé éphémère par offre ou clé de réseau choisie par l'utilisateur. Aucun lien avec la marketplace |
| C-5 | **PostgreSQL et Redis** | `api/src/postgres-*.mjs`, `asset-exchange/db/migrations/001` à `012`, `config.mjs` (`ASSET_EXCHANGE_DATABASE_URL`, `ASSET_EXCHANGE_REDIS_URL`) | Le carnet d'ordres, l'état des offres, l'anti-rejeu et les termes d'échange vivent dans une base GPUbnb | Remplacer par un stockage local (par exemple SQLite) dans chaque client, et un carnet d'ordres répliqué en P2P |
| C-6 | **Interrupteurs opérateur** | `db/migrations/001_foundation.sql` : table `operator_state` (`mode` CONFORMITE, SOUVERAIN ou TRANSITION ; `new_offers_enabled`, `new_accepts_enabled`, `new_locks_enabled` ; `policy_epoch`) ; contrôles dans `002`, `003`, `011`, `012` | Un opérateur peut arrêter toutes les nouvelles offres, acceptations et verrous. Point positif : la récupération (redeem, refund) n'est pas désactivable (`db/README.md`) | **Supprimer** les interrupteurs de nouvelles offres. Garder le principe « la récupération ne dépend de personne » |
| C-7 | **`deploymentId` et `policyEpoch`** | `core/src/deployment.mjs`, `offer.mjs`, `offer-service.mjs` (`DEPLOYMENT_MISMATCH`), `matching.mjs` (même déploiement exigé) | Les offres sont liées à un déploiement unique, donc à un opérateur ; l'époque de politique est fixée par l'opérateur | Remplacer par un identifiant de **réseau ou de version de protocole** public, sans opérateur (comme « mainnet » ou « testnet »), et une version de protocole figée dans le code publié |
| C-8 | **Worker central** | `asset-exchange/worker/src/command-envelope.mjs`, `worker/README.md` (« PostgreSQL durable events are authoritative ») | Commandes `BROADCAST_A_LOCK`, `BROADCAST_B_LOCK`, `REDEEM`, `REFUND` prévues côté serveur. Si un serveur GPUbnb diffusait les transactions, GPUbnb exécuterait les échanges | Exécuter ces commandes **dans le client de l'utilisateur** (wallet-agent local) |
| C-9 | **Appariement côté serveur** | `core/src/matching.mjs` | La fonction est pure et déterministe, donc réutilisable, mais elle suppose un ensemble d'offres centralisé | L'exécuter **localement** sur le carnet répliqué de chaque client. Chaque utilisateur choisit lui-même d'accepter |
| C-10 | **Autorisation de règlement par paire** | `core/src/pair-protocols.mjs` (`pairSettlementAllowed` vrai seulement pour le statut `COMMERCIAL`, décidé par « owner + legal authorisation ») | Une décision centrale ouvre ou ferme le règlement | Remplacer par une liste de protocoles **figée dans chaque version publiée**, avec avertissements de maturité. Pas d'interrupteur à distance |
| C-11 | **Registre d'actifs `MARKETPLACE_ONLY`** | `core/src/asset-registry.mjs` | Lien conceptuel avec la marketplace GPU | Séparer : registre propre à l'exchange, publié dans le code, sans statut lié à la marketplace |
| C-12 | **Veilleur et sidecar de verrou XMR** | `qualification/xmr-swaps/gpubnb_lock_watcher.py`, `gpubnb_lock_sidecar.py` (« Usage (operator machine) ») | S'ils tournaient chez GPUbnb pour le compte des utilisateurs, GPUbnb garderait des transactions signées et les diffuserait | Les livrer comme composants **locaux** du client, ou les proposer en amont à BasicSwap |
| C-13 | **Relais SMSG et Nostr par défaut** | Pas encore dans le code GPUbnb ; BasicSwap fixe une liste de relais tiers | Si GPUbnb fournissait le seul relais par défaut, il contrôlerait la découverte | Plusieurs relais tiers, configurables. Un éventuel relais GPUbnb reste optionnel et remplaçable |
| C-14 | **CI et preuves hébergées sur GitHub au nom de GPUbnb** | `.github/workflows/asset-exchange-*.yml` | Pas un point central d'exécution, mais les builds de référence dépendent d'un compte GPUbnb | Builds reproductibles vérifiables par des tiers, plusieurs signataires indépendants (C.3) |

Remarque : la branche ne contient pas l'émetteur des tickets SSO côté marketplace. La recherche de `asset-exchange` ou `ASSET-EXCHANGE:SSO` dans `apps/`, `services/` et `packages/` ne donne aucun résultat. Le couplage reste à supprimer côté exchange (C-4).

### C.2 Architecture cible

Principe : **un logiciel client autonome, exécuté par chaque utilisateur. GPUbnb ne fait tourner aucun composant nécessaire.**

1. **Client local** (bureau ou CLI), un par utilisateur. Il contient :
   - le portefeuille et le signataire : clés locales, signataire externe possible ; reprise de `wallet-agent/` et du signataire externe déjà testé ;
   - des connecteurs de chaînes vers les nœuds de l'utilisateur ou vers des serveurs qu'il choisit (Bitcoin Core, Litecoin Core, Dogecoin Core, Zebra, monerod) ;
   - le moteur de règlement :
     - HTLC (`settlement/`, `zcash/pair_htlc.rs`) pour ZEC/LTC, ZEC/BTC, ZEC/DOGE, LTC/BTC, LTC/DOGE ;
     - signatures adaptatrices (BasicSwap, MIT) pour XMR/BTC et XMR/LTC ;
   - le veilleur de verrou et la rediffusion, en local ;
   - un outil de récupération indépendant (`recovery/`), utilisable sans réseau P2P.
2. **Découverte des offres en P2P.**
   - Option A, recommandée : réutiliser le réseau de BasicSwap (SMSG, Nostr, SimpleX). Le carnet est alors commun avec une communauté existante.
   - Option B : événements Nostr signés (type NIP-69) sur des relais publics multiples, choisis par l'utilisateur.
   - Dans les deux cas, les offres sont signées par une clé éphémère et aucun serveur GPUbnb n'est requis.
3. **Appariement local.** Chaque client applique `matchOffers` (ou l'équivalent BasicSwap) à sa copie du carnet. L'acceptation est un acte explicite de l'utilisateur. Pas d'appariement automatique imposé par un tiers.
4. **Négociation directe**, chiffrée de bout en bout entre les deux clients (SMSG ou messages Nostr chiffrés).
5. **Exécution directe.** Chaque partie diffuse elle-même ses transactions. Remboursements par verrou temporel (CLTV) ou transactions présignées, sans intervention de tiers.
6. **Frais.** Seuls les frais de réseau. Aucun champ de frais de plateforme.
7. **Paires.**
   - Ouvrables techniquement après audit : LTC/BTC, LTC/DOGE, ZEC/LTC, ZEC/BTC, ZEC/DOGE (HTLC GPUbnb) ; XMR/BTC, XMR/LTC (adaptateur).
   - Bloquées faute de protocole sûr : XMR/DOGE et ZEC/XMR. Aucune solution existante.
   - ZEC : transparent seulement (`ZEC_SHIELDED_STUDY_2026-12-15.md`, route S0).
8. **Indépendance de la marketplace.**
   - Dépôt, nom, site de documentation et distribution séparés.
   - Aucun lien de compte, aucune promotion croisée qui ferait de l'exchange un produit d'appel.
   - Les questions Q-3 et Q-4 portent sur ce point.

**Option préférée pour minimiser l'exposition** : contribuer en amont à BasicSwap plutôt que publier un exchange GPUbnb distinct. Contributions possibles :
- interface ZEC transparente ;
- rediffusion du verrou A après réorganisation ;
- outil de récupération.

GPUbnb serait alors contributeur d'un logiciel libre existant, non éditeur d'une « plateforme ». À valider avec l'avocat (Q-2).

### C.3 Gouvernance

1. **Aucune clé d'administration**, de filtre, de pause, de liste noire ou de mise à jour forcée. Les chaînes visées (UTXO et Monero) n'ont pas de contrat déployé à administrer. C'est un avantage net par rapport à la DeFi sur Ethereum.
2. **Versions reproductibles**, sur le modèle de BasicSwap (Guix) et de Bitcoin Core :
   - empreintes publiées ;
   - signatures par plusieurs mainteneurs indépendants, dont au moins un hors GPUbnb ;
   - aucune mise à jour automatique ;
   - les anciennes versions restent compatibles pendant une durée annoncée.
3. **Licence libre** pour tout le code de l'exchange : MIT ou Apache-2.0 si la base est BasicSwap ; GPL-3.0 si du code eigenwallet est intégré. Le fork est explicitement possible.
4. **Miroirs** du code et des binaires (plusieurs forges, IPFS, archives). La documentation explique comment construire et lancer sans aucun service GPUbnb.
5. **Pas de jeton**, pas de DAO, pas de trésorerie alimentée par les échanges. Les dons, s'il y en a, ne sont pas liés aux échanges et ne sont pas activés par défaut (question Q-5).
6. **Pas de télémétrie** ni de collecte de données personnelles par défaut.
7. **Communication** :
   - présenter le projet comme un logiciel, pas comme un service ;
   - pas de conditions d'utilisation d'un « service » ni de support client transactionnel ;
   - avertissements de risque et de conformité locale ;
   - séparer les contributeurs du projet de l'entité commerciale GPUbnb.
8. **Test d'arrêt.** Démontrer en CI qu'un échange complet aboutit sans aucun nom de domaine, serveur ni clé GPUbnb. Ce test sert de preuve pour le dossier.

## D. Questions pour l'avocat

- **Q-1 (qualification).** Le seul fait d'éditer et de distribuer gratuitement un logiciel client P2P non custodial peut-il constituer un service sur crypto-actifs fourni « à titre professionnel » au sens de l'article 3, paragraphe 1, point 15, de MiCA ?
  - La gratuité totale exclut-elle le caractère professionnel ?
  - Le fait que l'éditeur soit une société commerciale (GPUbnb) change-t-il l'analyse ?
- **Q-2 (contribution ou édition).** L'analyse diffère-t-elle si GPUbnb contribue au projet existant BasicSwap au lieu de publier son propre client ?
- **Q-3 (revenu indirect).** Le propriétaire exclut tout revenu indirect obligatoire. Une promotion de l'exchange sur le site de la marketplace GPU, ou l'usage d'un même nom commercial, peut-elle caractériser une contrepartie économique indirecte et donc une activité professionnelle ?
- **Q-4 (marque et entité).** Faut-il une entité ou une association distincte, ou un nom distinct, pour isoler GPUbnb SAS ? Quelle responsabilité garde GPUbnb en tant que premier auteur du code ?
- **Q-5 (dons).** Des dons volontaires au projet, non liés aux échanges, sont-ils compatibles avec l'exclusion du considérant 22 ? Même question pour une option « tip », désactivée par défaut, payée par un maker (modèle eigenwallet).
- **Q-6 (relais et interface).** Si GPUbnb fait tourner un relais Nostr, un nœud SMSG ou une interface web statique parmi d'autres :
  - devient-il un « intermédiaire » ?
  - devient-il un exploitant de « système multilatéral » ?
  - à quelles conditions (pas de filtrage, pas de journalisation, remplaçabilité) ce rôle reste-t-il neutre ?
- **Q-7 (considérant 22).** Comment l'AMF et l'ESMA appliquent-elles concrètement le considérant 22 ? Existe-t-il une doctrine, un rescrit ou une procédure d'échange préalable avec l'AMF permettant d'obtenir une position écrite avant publication ?
- **Q-8 (DAC8).** Un éditeur de logiciel sans contrôle peut-il être un « opérateur de crypto-actifs » déclarant au sens de DAC8 et de sa transposition française ?
- **Q-9 (sanctions et gel).** Le règlement 833/2014 (article 5 *ter*) et le gel des avoirs (CMF, articles L.562-1 et suivants) imposent-ils à un éditeur de logiciel non custodial des obligations : géoblocage, filtrage des adresses sanctionnées, rien ? Un filtrage introduirait un pouvoir de contrôle, contraire au modèle.
- **Q-10 (droit français).** Quelle est la rédaction en vigueur des articles L.54-10-1 à L.54-10-5 et des sanctions associées (L.572-23 ou autre) après l'entrée en application de MiCA ? Le régime PSAN subsiste-t-il pour une activité hors MiCA ?
- **Q-11 (pénal).** Quelle exposition en droit français pour l'éditeur (blanchiment, complicité, article 324-1 du Code pénal), à la lumière de l'affaire Pertsev ? Quelles mesures de conduite réduisent ce risque (documentation, absence de promotion d'usages illicites, procédure de signalement) ?
- **Q-12 (XMR et ZEC).** Publier un logiciel qui permet d'échanger XMR et ZEC entre particuliers pose-t-il un problème au regard de l'AMLR (article 79, application au 10/07/2027) ou d'autres textes, alors que l'éditeur n'est pas une entité assujettie ? Faut-il exclure ces actifs du code par prudence ?
- **Q-13 (droit étranger).** Faut-il restreindre la distribution vers les États-Unis (18 U.S.C. § 1960, OFAC) ou vers d'autres juridictions ?
- **Q-14 (responsabilité civile).** Quelle clause de licence et d'avertissement pour limiter la responsabilité en cas de perte de fonds due à un bug ? MIT et GPL excluent déjà la garantie.
- **Q-15 (offre actuelle).** Le code actuel de la branche (API, frais, SSO) n'est pas déployé. Faut-il le retirer ou l'archiver avant publication du client P2P, pour éviter toute ambiguïté sur l'intention d'opérer un service ?

## E. Risques résiduels

| # | Risque | Niveau estimé | Atténuation |
|---|---|---|---|
| R-1 | Le considérant 22 est interprété strictement : un éditeur identifiable, même sans contrôle, est jugé intermédiaire | Moyen à élevé ; doctrine inexistante | Q-1, Q-7 ; contribution en amont (Q-2) ; entité distincte |
| R-2 | Réforme de MiCA (revue de 2026-2027, supervision par l'ESMA) qui encadre la DeFi ou les interfaces | Moyen, horizon 2027 et après | Veille ; architecture sans interface hébergée |
| R-3 | Poursuites pénales pour blanchiment si le logiciel sert à des fonds illicites (précédent Pertsev) | Faible à moyen, impact très élevé | Q-11 ; conduite documentée ; pas de promotion d'anonymat |
| R-4 | Sanctions : adresse ou utilisateur sanctionné qui utilise le logiciel | Faible à moyen | Q-9 ; aucun service opéré |
| R-5 | XMR et ZEC : pression des banques et partenaires sur GPUbnb, même sans application juridique directe de l'AMLR | Élevé pour la relation bancaire | Séparer l'exchange de GPUbnb SAS ; Q-12 |
| R-6 | Perte de fonds des utilisateurs (bug de protocole, réorganisation, frais) | Moyen ; aucun audit indépendant à ce jour | Audit avant toute version Mainnet ; récupération indépendante ; testnets publics |
| R-7 | Dépendance à des tiers : réseau Particl SMSG, relais Nostr publics, fork Dogecoin de tecnovert dans BasicSwap | Moyen | Plusieurs transports ; audit du fork ou HTLC GPUbnb sur Dogecoin Core officiel |
| R-8 | « Decentralisation washing » de fait : GPUbnb reste le seul mainteneur, le seul signataire des versions et le seul relais | Élevé au lancement | Mainteneurs et signataires externes ; relais tiers ; test d'arrêt (C.3, point 8) |
| R-9 | Paires sans solution (XMR/DOGE, ZEC/XMR) : pression pour écrire une cryptographie maison | Moyen | Statut BLOQUÉ ou RECHERCHE maintenu dans `pair-protocols.mjs` ; pas d'ouverture sans audit |
| R-10 | Le code de la branche (frais, admin, SSO) est réutilisé tel quel par erreur | Moyen | Q-15 ; supprimer C-2 à C-6 avant publication |
| R-11 | Sources : aucun texte officiel n'a pu être relu dans l'environnement de travail | Certain | Relecture par l'avocat sur EUR-Lex, Légifrance, ESMA et AMF |

## Sources (consultées le 16/12/2026)

Code et documents internes [L] :
- `origin/claude/project-thread-ufditx` :
  - `docs/compliance/EXCHANGE_GO_NO_GO.md`
  - `docs/asset-exchange/AUDIT_CONSOLIDATION_2026-12-15.md`
  - `docs/asset-exchange/ZEC_SHIELDED_STUDY_2026-12-15.md`
  - `asset-exchange/core/src/{matching,pair-protocols,fee-policy,offer,deployment,asset-registry}.mjs`
  - `asset-exchange/api/src/{admin-fee-service,routes,session,sso-ticket,config,server,offer-service}.mjs`
  - `asset-exchange/db/migrations/001_foundation.sql`, `006_admin_fee_policy.sql`, `asset-exchange/db/README.md`
  - `asset-exchange/worker/src/command-envelope.mjs`
  - `asset-exchange/qualification/xmr-swaps/gpubnb_lock_sidecar.py`
- Dépôts tiers [L] : voir `docs/asset-exchange/P2P_PROTOCOLS_COMPARISON_2026-12-16.md`, section 11.

Réglementation et commentaires (toutes [R], vues seulement dans un résumé de moteur de recherche) :
- MiCA, considérant 22 :
  - https://cms.law/en/chl/legal-updates/performing-services-in-a-decentralised-manner-under-micar
  - https://legal.pwc.de/en/news/articles/demystifying-defi-in-micar
  - https://blogs.law.ox.ac.uk/oblb/blog-post/2026/08/decentralization-search-legal-definition
  - https://globallawexperts.com/?p=1453665
- MiCA, définitions :
  - https://www.esma.europa.eu/publications-and-data/interactive-single-rulebook/mica/article-3-definitions
  - https://www.esma.europa.eu/node/221381
  - https://www.fsc.bg/?p=68180
- ESMA et ABE :
  - https://www.eba.europa.eu/node/17653
  - https://www.esma.europa.eu/node/215601
  - https://www.hsfkramer.com/notes/madrid/2026-posts/note-esma-response-ce-mica-october-2026
  - https://legalbison.com/blog/study-we-are-defi-so-mica-does-not-apply-to-us-eba-and-esma-disagree/
  - https://www.esma.europa.eu/node/235576
- Commission, paquet MIS :
  - https://www.bakermckenzie.com/en/insight/publications/alerts/2025/12/eu-commission-publishes-market-integration-supervision-package-of-reforms
  - https://www.dlapiper.com/insights/publications/2025/12/eu-capital-markets-overhaul
- AMF et ACPR :
  - https://www.amf-france.org/fr/actualites-publications/communiques/communiques-de-lamf/crypto-actifs-la-fin-de-la-periode-de-transition-entre-la-loi-pacte-et-le-reglement-europeen-mica
  - https://www.amf-france.org/fr/actualites-publications/actualites/lamf-rappelle-que-la-periode-transitoire-pour-les-psan-pour-continuer-de-fournir-des-services-sur
  - https://www.amf-france.org/fr/actualites-publications/communiques/communiques-de-lamf/lamf-et-lacpr-rappellent-que-la-periode-transitoire-pour-exercer-une-activite-sur-actifs-numeriques
  - https://www.amf-france.org/fr/actualites-publications/actualites/lamf-publie-la-synthese-des-reponses-son-papier-de-discussion-sur-la-finance-decentralisee
  - https://acpr.banque-france.fr/system/files/2025-02/20250203_Document_reflexion_GT_Certification_smart_contracts_synthese_et_consultation_0.pdf
- CMF :
  - https://french-business-law.com/french-legislation/legiscta000038612143-legiscta000038509769-section-4-digital-asset-service-providers
- TFR :
  - https://www.eba.europa.eu/eba-response/73543
  - https://cryptoslate.com/crypto-laws/eu-regulation-2023-1113-transfer-of-funds-crypto-assets/
  - https://notabene.id/post/key-takeaways-from-the-ebas-consultation-on-travel-rule-guidelines
- AMLR :
  - https://www.springlex.eu/en/packages/aml/amlr-regulation/article-79/
  - https://lxgesetze.de/amlr/79
  - https://blockspot.io/are-privacy-coins-being-banned-in-europe/
  - https://didit.me/blog/amlr-crypto-casp-requirements/
  - https://www.mondaq.com/uk/fin-tech/1633296/eu-vs-crypto-anonymity-what-you-need-to-know
- DAC8 :
  - https://www.deloitte.com/mt/en/services/tax/perspectives/tax-alerts/2025/Gearing-up-for-crypto-asset-tax-reporting-requirements-in-2026--.html
  - https://maples.com/en/knowledge-centre/2023/6/dac8-eu-tax-reporting-framework-for-crypto-asset-income-and-revenue
  - https://www.revenue.ie/en/tax-professionals/ebrief/2026/no-1212026.aspx
- Tornado Cash, Samourai :
  - https://www.bclplaw.com/en-US/events-insights-news/fifth-circuit-rules-ofac-cannot-sanction-tornado-cash.html
  - https://jdsupra.com/legalnews/fifth-circuit-rejects-ofac-designation-3248351
  - https://www.theblock.co/post/347519/treasury-department-removes-economic-sanctions-against-crypto-mixer-tornado-cash
  - https://www.theblock.co/post/392937
  - https://decrypt.co/376577
  - https://www.theblock.co/post/367858/writing-code-without-ill-intent-is-not-a-crime-says-us-doj-official-following-tornado-cash-verdict
  - https://www.theblock.co/post/305177/dutch-court-denies-bail-for-tornado-cash-dev-alexey-pertsev-while-appeal-process-is-ongoing
  - https://www.theblock.co/post/339401/tornado-cash-developer-alexey-pertsev-gets-nod-for-conditional-release-from-prison-to-work-on-appeal
  - https://decrypt.co/347601/developer-bitcoin-app-samourai-sentenced-5-years-prison
  - https://decrypt.co/349305
- Sanctions UE :
  - https://smb.gov.mt/gn-final-crypto-faqs/
  - https://www.skadden.com/-/media/files/publications/2022/04/us-uk-and-eu-impose-new-sanctions-and-export-controls/faqssanctionsrussiacryptoassets_en.pdf

Textes primaires à relire par l'avocat (non accessibles depuis l'environnement) :
- Règlement (UE) 2023/1114 (MiCA)
- Règlement (UE) 2024/1624 (AMLR)
- Règlement (UE) 2023/1113 (TFR)
- Directive (UE) 2023/2226 (DAC8)
- Règlement (UE) 833/2014, article 5 *ter*
- Code monétaire et financier, articles L.54-10-1 et suivants, L.562-1 et suivants, L.572-23
- Code pénal, article 324-1
