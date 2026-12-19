# Reprise d'un échange HTLC interrompu

Vaut pour `asset-exchange/qualification/pairs/swap_engine.py`, en **Regtest uniquement**. Le moteur refuse tout autre réseau.

## Règle principale

Relancer le moteur sur le même dossier, et continuer jusqu'à un état final :

```
python3 swap_engine.py tick <dossier de l'échange>
```

| État affiché | Signification | Action |
|---|---|---|
| `running` | L'échange continue | Relancer régulièrement |
| `settled` | Les deux côtés sont réglés | Terminé |
| `refunded` | Les fonds sont revenus | Terminé |
| `unexposed` | Rien n'a été verrouillé | Terminé |
| `LOST` | L'autre partie a tout pris | Ne doit jamais arriver. Conserver le dossier et ouvrir un incident |

## À sauvegarder avant de verrouiller

| Fichier | Contenu | Perte |
|---|---|---|
| `terms.json` | Conditions signées, sans secret | **Grave** : sans lui, le verrou ne peut pas être reconstruit |
| `secret` (Alice seulement) | Le secret de l'échange | Alice ne peut plus encaisser. Elle récupère sa mise à l'expiration |
| `runtime.json` | Adresses des nœuds, du signataire et de retour | À reconstruire |
| `journal.jsonl` | Suite des actions | Sans gravité, voir plus bas |
| Clé du signataire | Dans le signataire, jamais dans le moteur | **Définitive** : ni encaissement, ni remboursement |

## Pannes

| Panne | Que faire | Comportement du moteur | Scénario de test |
|---|---|---|---|
| Arrêt brutal à n'importe quel moment | Relancer | Renvoie les mêmes octets, ne finance jamais deux fois | `crash` |
| Journal coupé en pleine écriture | Relancer | Met la ligne incomplète de côté et reprend à la dernière ligne valide | `crash … torn:` |
| Journal perdu | Mettre `"fresh": false` dans `runtime.json`, relancer | Retrouve le verrou sur la chaîne. N'a plus le droit de financer | `loses … journal` |
| Journal modifié | Ne pas le réparer. L'écarter et traiter comme un journal perdu | Refuse de démarrer | `test_swap_engine.py` |
| Carnet d'ordres perdu | Rien | Il ne sert plus après la signature des conditions | `order book lost` |
| Un nœud arrêté ou en retard | Le remettre en route | Encaisse et rembourse avec l'autre nœud. Aucun nouvel engagement tant que les deux ne sont pas d'accord | `kill -9`, `observer …` |
| Réorganisation | Rien | Renvoie ce qui a disparu de la chaîne | `reorg …` |
| Signataire débranché | Le rebrancher avant l'expiration | Attend | `signer unplugged` |
| Blocs pleins | Rien | Augmente les frais : remplacement (BTC, DOGE, PRL ; blocs pleins non essayés pour PRL) ou transaction enfant (LTC). Frais élevés dès le départ pour ZEC et BCH | `congestion.py` |
| Mise à niveau du réseau Zcash | Mettre Zebra à jour **avant** la date | Signe à nouveau pour la nouvelle version | `upgrade` |

## Limites

- Les deux parties doivent rester joignables. Bob, qui ne revient qu'après l'expiration du verrou long d'Alice, peut perdre sa part : Alice a alors le droit de se rembourser. Garder le moteur actif pendant tout l'échange.
- Deux nœuds gérés par la même personne peuvent se tromper ensemble.
- Le signataire du laboratoire garde sa clé dans un fichier. Ce n'est pas un signataire matériel.
- En laboratoire, les deux parties utilisent les mêmes deux nœuds.
- Les échanges XMR passent par BasicSwap, qui a sa propre base de données et sa propre reprise. Ce document ne les couvre pas.
