# Hardening of 26 December 2026

Private networks, coins without value; `solana-devnet.jsonl` reads the public Solana Devnet. Code under test: commit
a7821c1527732c7a3476fc7fc325f16dda3ba551. Report: `docs/asset-exchange/HARDENING_2026-12-26.md`.

| Path | What | Result |
|---|---|---|
| `guardian-56` | guardian campaign, all 56 directions on that one commit, 4 scenarios each | 56 pass |
| `failures/s1*`, `failures/s2*` | the whole application with two guardians, one failure in the middle of each swap; real sends | 8 of 8 pass, sends pass on 3 coins |
| `failures/s2-soldes-apres.txt` | balances of Alice read again after the Solana refund: e2e.mjs had looked too early | 2 SOL back, less fees and rent |
| `failures/first-commit-settle-two-guardians.log` | plain swap, code of the working tree before 54b422a4 | pass |
| `unit` | Python suites, summary of `npm test`, `mutations.py` (breaks each protection, a test must fail) | pass |
| `page` | `ui.mjs` clicks through the real page in Chrome as two users; three of its screenshots | pass |
| `solana-devnet.jsonl` | deployed program against `gpubnb_sol_htlc.so`, two servers (`solana_devnet.py`) | identical, no upgrade authority |

`guardian-56/sources.sha256`: every file the campaign ran, checked again after the last direction.
