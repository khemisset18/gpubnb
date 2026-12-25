#!/usr/bin/env node
// Writes docs/asset-exchange/DIRECT_PAIRS_MATRIX.md from the registry of the engine, so that the two cannot differ.
//   node tools/pairs-matrix.mjs [check]
import { readFileSync, writeFileSync } from "node:fs";
import { listPairProtocols } from "../core/src/pair-protocols.mjs";
import { directPairAdmission } from "../core/src/exchange-policy.mjs";

const NAMES = { bitcoin: "BTC", litecoin: "LTC", dogecoin: "DOGE", zcash: "ZEC", "bitcoin-cash": "BCH", pearl: "PRL", ethereum: "ETH", solana: "SOL", monero: "XMR" };
const REASONS = { HELD_RISK_OF_LOSS: "suspendue : une personne absente trop longtemps peut perdre ses pièces", NO_DIRECT_PROTOCOL: "aucun échange direct assez sûr" };
const pairs = listPairProtocols();
const rows = pairs.map((p) => {
  const lab = directPairAdmission(p.a, p.b, { pair: p });
  return `| ${NAMES[p.a]}/${NAMES[p.b]} | ${p.protocol.startsWith("HTLC") ? "contrat à secret" : p.protocol === "NONE" ? "aucun" : "signature adaptatrice"} | ${lab.admissible ? "**oui**" : "non"} | ${directPairAdmission(p.a, p.b, { pair: p, environment: "PUBLIC_TEST" }).admissible ? "oui" : "non"} | non | ${lab.admissible ? "" : REASONS[lab.reason] ?? lab.reason} |`;
});
const open = pairs.filter((p) => directPairAdmission(p.a, p.b, { pair: p }).admissible).length;
const text = `# Paires directes

Fichier généré par \`asset-exchange/tools/pairs-matrix.mjs\`. Ne pas modifier à la main.

${pairs.length} paires possibles entre 9 monnaies : **${open} ouvertes en laboratoire**, ${pairs.length - open} fermées. Aucune en argent réel.
Une paire fermée est refusée par le moteur, le carnet, l'API et la page. Aucun détour par une autre monnaie n'est proposé.

| Paire | Méthode | Laboratoire | Réseau public de test | Argent réel | Motif si fermée |
|---|---|---|---|---|---|
${rows.join("\n")}
`;
const path = new URL("../../docs/asset-exchange/DIRECT_PAIRS_MATRIX.md", import.meta.url);
if (process.argv[2] === "check") {
  if (readFileSync(path, "utf8").replaceAll("\r\n", "\n") !== text) { console.error("DIRECT_PAIRS_MATRIX.md is out of date"); process.exit(1); }
} else writeFileSync(path, text);
console.log(`${open} of ${pairs.length} pairs open in the laboratory`);
