# Reproduire les remboursements Pearl à frais plafonnés

Le code testé est `a3f646d0c75967934c9933fa5f8d3b6d41909dd2`. Utiliser le checkout de la PR qui contient également les archives. Le nœud officiel Pearl v1.5.8 Linux amd64 a pour SHA-256 `bd025be5b17dbe9b1f224f5bd5aadd1bd74406073e956a7847dc9d07782bcca9`. Les commandes de provenance décrivent la vérification de la release et la compilation des trois outils avec Go 1.26.10. [Provenance et compilation](../../2026-11-24/prl-native/REPRODUCE.md) · [Rapport technique](../../../PEARL_PRL_REFUND_FEES_2026-11-29.md)

## Rejouer les archives publiées

Définir `LAB` comme un répertoire temporaire privé, `NODE` comme le chemin absolu de `pearld`, et utiliser un checkout propre de Pearl v1.5.8 dans `$LAB/pearl`. Chaque commande lance ses propres nœuds sur loopback. Le lecteur revalide quatre branches de 106 blocs par réseau et leurs huit sorties confirmées.

```bash
set -euo pipefail
Q="$PWD/asset-exchange/qualification/pearl/native"
E="$PWD/docs/asset-exchange/research/2026-11-29/prl-fee-plan"
export PYTHONDONTWRITEBYTECODE=1
bash "$Q/build_helpers.sh" "$LAB/pearl" "$LAB/bin"
(cd "$E" && sha256sum -c SHA256SUMS)
for NET in regtest simnet; do
  case "$NET" in
    regtest) H=d8f97ea198a09ae3d2cea1aa8cef29c386ca22ae49bf51bd2aac6136e7a76b48 ;;
    simnet) H=b6cb5ffd452a0b4cd399f06a7d098d8ce7e79b919b8237952518ee822e0d8e76 ;;
  esac
  python3 "$Q/check_fee_plan_inputs.py" --network "$NET" --plan "$E/$NET-plan.json" \
    --commitment "$H" --verify-refund "$LAB/bin/verifyrefund"
  python3 -u "$Q/qualify_fee_plan.py" --network "$NET" --plan "$E/$NET-plan.json" \
    --commitment "$H" --verify-refund "$LAB/bin/verifyrefund" --pearld "$NODE" \
    --replay --archive "$E/$NET-public.zip"
  python3 -u "$E/check_resume_prefix.py" --network "$NET" --commitment "$H" \
    --verifier "$LAB/bin/verifyrefund" --pearld "$NODE"
done
```

Les deux registres de préparation contiennent les engagements d'origine. Les archives ne contiennent que des blocs publics de laboratoire. Le rejeu des blocs établit les confirmations. Les refus de mempool et le remplacement de la transaction en attente sont documentés dans les sorties des essais actifs. [Archive Regtest](regtest-public.zip) · [Archive Simnet](simnet-public.zip) · [Journal Regtest](regtest-native.jsonl) · [Journal Simnet](simnet-native.jsonl) · [SHA-256](SHA256SUMS)

Le dernier contrôle part d'un nœud au bloc 2. Il vérifie qu'un hash de bloc différent et une archive trop courte déclenchent chacun un refus sans changer le bloc courant. Le même nœud progresse ensuite au bloc 4 avec l'historique valide. [Résultat Regtest](regtest-prefix.jsonl) · [Résultat Simnet](simnet-prefix.jsonl)

## Refaire l'expérience avec de nouvelles clés éphémères

```bash
NET=regtest
python3 -u "$Q/prepare_chain.py" --network "$NET" --pearld "$NODE" \
  --fixture-signer "$LAB/bin/fixture" --recipient-signer "$LAB/bin/recipient" --fee-plan \
  --output "$LAB/$NET-material" >"$LAB/$NET-preparation.jsonl"
H=$(python3 -c 'import json,sys; print(next(r["sha256"] for line in open(sys.argv[1]) if (r:=json.loads(line))["case"]=="presigned-fee-plan"))' "$LAB/$NET-preparation.jsonl")
python3 -u "$Q/qualify_fee_plan.py" --network "$NET" --plan "$LAB/$NET-material/recovery-plan.json" \
  --commitment "$H" --verify-refund "$LAB/bin/verifyrefund" --pearld "$NODE" \
  --blocks "$LAB/$NET-material/blocks.jsonl" --archive "$LAB/$NET-new.zip"
```

Pour tester Simnet, reprendre cette séquence avec `NET=simnet`. Les signataires génèrent de nouvelles clés, ce qui change les txid et les blocs. Si la préparation s'arrête après un bloc complet et l'émission des deux engagements, relancer `prepare_chain.py` sur le même répertoire avec `--resume-commitment` pour la ligne `recovery-intent-commitment` et `--resume-plan-commitment` pour la ligne `presigned-fee-plan`. Utiliser les engagements conservés au moment de la préparation. [Reprise Regtest observée](regtest-resumed.jsonl) · [Double engagement revalidé](regtest-checkpoint.jsonl)

## Matériel logiciel et non-régressions

Les deux signataires reconstruits sur le code testé ont été comparés octet par octet à ceux employés lors de la préparation. Le vérificateur final a contrôlé les deux plans puis l'ancienne capsule. [Empreintes des exécutables](helpers-sha256.txt) · [Anciennes capsules](historical-inputs.txt) · [Ancien Regtest](historical-regtest-passive.jsonl)

Les commandes Node, Python et PostgreSQL figurent dans les rapports de la campagne précédente. Pour cette révision, les sorties comptent 343 tests Node étendus, 283 dans la commande standard, 94 tests Python et 111 modules contrôlés. [Commandes PostgreSQL 16.16 et pilote épinglé](../../2026-11-25/prl-native/README.md) · [Node étendu](node-extended.txt) · [Node standard](node-standard.txt) · [Python](python.txt) · [Syntaxe](syntax.txt) · [PostgreSQL seul](postgres-default.txt) · [API et PostgreSQL](postgres-api.txt)
