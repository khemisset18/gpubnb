# Liaison directe entre deux PC — 29 décembre 2026

Location gratuite, paiements coupés. PC 1 : GTX 1650, Host `host-v0.2.0-beta.100`, image Gaming
`sha256:cfc75ec0908861bcc2014d7a5e0d95d0d4c03d4c779e18d9b60b124a5f1d18b1`. Heures de Paris.

| Heure | Fait | Source |
|---|---|---|
| 00:11:39 | La demande du PC 2 atteint le PC 1 : la correction #462 fonctionne | journal du Host |
| 00:12:04 | Liaison non établie après 25 s (`direct_link_not_reached`) | journal du Host |
| vers 00:12 | Par le relais : 18 images/s, 760 ms | locataire |
| 00:14 | Règle ajoutée au pare-feu Windows du PC 1, avec l'accord du propriétaire | PC 1 |
| 00:14:28 | **Liaison établie en une seconde** (`direct_link_connected`) | journal du Host |
| ensuite | **En direct : 60 images/s, 5 ms** | locataire |

Règle : entrée UDP, seulement `gpubnb-agent.exe`, seulement depuis le réseau local (`LocalSubnet`), profil privé.
L'installateur du Host ne la crée pas : elle a été ajoutée à la main sur ce PC.

## Limites de cette preuve

- Les deux PC sont sur le même réseau domestique. **Rien n'est prouvé pour un locataire sur une autre connexion Internet.**
- Chiffres lus sur la page par le locataire ; les ms sont mesurées sur le canal de la souris, pas sur l'image.
- Non vérifiés ici : durée longue, manette, vrai jeu Steam.
