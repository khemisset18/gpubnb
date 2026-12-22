#!/usr/bin/env node
// Writes the route plan as JSON, for runners without Node.js (the Python route runner reads it).
//   node tools/plan-route.mjs <from chain> <to chain> [comma-separated chains at hand]
import { planRoute } from "../core/src/swap-routes.mjs";

const [from, to, only] = process.argv.slice(2);
if (!from || !to) {
  console.error("usage: plan-route.mjs <from> <to> [chain,chain,...]");
  process.exit(2);
}
const plan = planRoute(from, to, only ? { only: only.split(",") } : {});
console.log(JSON.stringify({ from, to, only: only ? only.split(",") : null, plan }, null, 1));
process.exit(plan.kind === "NONE" ? 1 : 0);
