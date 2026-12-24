#!/usr/bin/env node
// Writes the route plan as JSON, for runners without Node.js (the Python route runner reads it).
//   node tools/plan-route.mjs <from chain> <to chain> [comma-separated chains at hand] [--indirect-historical]
// DIRECT_ONLY unless the flag is given; the flag only replays the two-swap research of 2026-12-22.
import { planRoute } from "../core/src/swap-routes.mjs";

const HISTORICAL = "--indirect-historical";
const policy = process.argv.includes(HISTORICAL) ? "INDIRECT_HISTORICAL" : "DIRECT_ONLY";
const [from, to, only] = process.argv.slice(2).filter((a) => a !== HISTORICAL);
if (!from || !to) {
  console.error("usage: plan-route.mjs <from> <to> [chain,chain,...]");
  process.exit(2);
}
const plan = planRoute(from, to, { policy, ...(only ? { only: only.split(",") } : {}) });
console.log(JSON.stringify({ from, to, only: only ? only.split(",") : null, plan }, null, 1));
process.exit(plan.kind === "NONE" ? 1 : 0);
