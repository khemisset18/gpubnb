# Exchange : dossier pour l'audit indépendant

Pour la personne qui fera l'audit. Branche `qualification/exchange-finish`. Tout est en laboratoire et désactivé : aucun fonds réel n'a jamais été utilisé.

## Ce qu'il faut relire en premier

Tous les chemins sont sous `asset-exchange/qualification/`.

| Ordre | Fichier | Question à trancher |
|---|---|---|
| 1 | `litecoin/candidate_htlc.py` | Le contrat permet-il autre chose que l'encaissement avec le secret ou le remboursement après la date ? |
| 2 | `pairs/swap_engine.py` | Une suite d'événements peut-elle faire perdre ses fonds à une partie restée active ? |
| 3 | `pairs/external_signer.py`, `pairs/signer_service.py` | Peut-on obtenir une signature hors de la politique ? |
| 4 | `pairs/legs.py`, `pairs/taproot.py`, `litecoin/segwit_v0.py` | Les calculs de signature suivent-ils BIP 143, 340-342, ZIP 244 et FORKID ? |
| 5 | `pairs/ledger_signer.py` | La passerelle peut-elle faire signer autre chose que ce que l'écran montre ? |
| 6 | `zcash/pair_htlc.rs`, `zcash/fixture.rs` | Même contrat que le point 1 ? |
| 7 | `xmr-swaps/` | Scénarios ajoutés autour de BasicSwap, dont le protocole n'est pas modifié |

## Règles que le moteur doit toujours tenir

1. Chaque partie finit réglée ou remboursée, si elle reste active et si un de ses nœuds est juste.
2. Aucune partie ne finance deux fois.
3. Alice ne révèle son secret que s'il reste au moins 3 blocs avant le remboursement de Bob, et si tous ses nœuds sont d'accord.
4. Le remboursement de Bob s'ouvre au moins 30 minutes avant celui d'Alice, même avec des blocs irréguliers d'un tiers.
5. La clé privée n'est jamais dans le moteur, l'API ou le carnet.
6. La commission est de 0 : des conditions avec frais sont refusées.

## Points faibles connus

- **Bob absent trop longtemps** : après la date d'Alice, elle peut se rembourser et avoir aussi encaissé. C'est une propriété de tout HTLC.
- **Option gratuite** : Alice peut attendre, puis renoncer si le cours change. Aucune garantie n'est prévue contre cela.
- **Marges de temps** : 3 blocs, 30 minutes et un tiers d'irrégularité sont des choix, pas des résultats mesurés. Seuls quatre échanges ont eu lieu sur réseau public de test (`evidence/2026-12-19-public-test-networks/`, `evidence/2026-12-20-public-ltc-btc/`).
- **Nœuds tous en retard** : le moteur compare ses nœuds entre eux, pas à l'heure réelle. S'ils redémarrent ensemble, il peut s'engager sur une vieille hauteur. Vu lors d'un essai public, corrigé seulement dans `pairs/public_swap.py`.
- **Frais** : échelle fixe, sans estimation du marché. BCH et ZEC n'ont pas de seconde chance.
- **Confirmations** : 2 avant d'agir et 3 pour conclure. Trop peu pour de fortes sommes, et identique pour toutes les chaînes.
- **Écran Ledger** : montant, destinataire et frais sont visibles ; date de remboursement et rôle ne le sont pas. Cette partie repose sur la passerelle.
- **Pearl** : signature Schnorr en Python pur, sans protection contre les mesures de temps. Laboratoire seulement.
- **Vie privée** : le même hachage apparaît sur les deux chaînes, ce qui permet de relier les deux paiements.
- **Interface** : le moteur n'est pas relié au site. Ce raccordement devra être audité à part.

## Défauts déjà trouvés et corrigés

| Défaut | Correction | Test |
|---|---|---|
| ZEC : un secret de 33 octets permettait de garder les deux côtés | `d1240ef1` | `pairs/preimage_size.py` |
| ZEC : délais calculés avec 75 s par bloc au lieu de 25 s | `05440c63` | `pairs/test_zec_ltc_swap.py` |
| Signataire : dépenses à plusieurs entrées acceptées, plafond de frais contourné | `01f0eeef` | `pairs/test_external_signer.py` |
| Moteur : frais jamais relevés après la perte du journal | `df064d27` | `pairs/test_swap_engine.py` |

## Rejouer les essais

Linux, sans droits administrateur, sans accès réseau pendant les essais :

```sh
NODE=/chemin/node asset-exchange/qualification/pairs/run_campaign.sh nodes.json sortie 2
python3 -I asset-exchange/qualification/evidence/summarize.py asset-exchange/qualification/evidence/2026-12-19/htlc check
```

`nodes.json` donne les chemins des binaires. Versions et empreintes : `evidence/2026-12-19/node-binaries.sha256`. Avec `OWN_NODES=1`, chaque partie a ses propres nœuds.

## Indépendance

- La personne ne doit pas avoir écrit ce code. Son nom, la date, le commit relu et ses constats doivent figurer dans le rapport.
- Le code et les essais ont été écrits avec l'aide d'une IA (Claude). Les erreurs de conception peuvent donc se retrouver dans les deux : il faut chercher des scénarios absents des essais, pas seulement relire ceux qui existent.
- Une seule relecture ne suffit pas pour ouvrir au public avec de fortes sommes.
