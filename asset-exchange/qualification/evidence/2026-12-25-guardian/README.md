# Guardian campaign, 25 December 2026

Private networks, coins without value, except `refund-bitcoin-signet.jsonl` (public Bitcoin Signet).

| Directory | What | Result |
|---|---|---|
| `first-run` | guardian, 56 directions, 4 scenarios each | 42 pass, **14 fail**: Ethereum or Solana deposited first, depositor gone at once |
| `after-fix` | the 14 failed directions, all 4 scenarios again, commit 77de7536 | 14 pass |
| `older-pairs` | crash, faults, blackout, upgrade and mutations on the older pairs, commit 658a56ee | 42 pass, **2 fail**: the mutation script no longer matched the engine |
| `mutations` | the 2 failed ones, script corrected in 77de7536 | 8 of 8 mutations caught on each pair |

The 42 directions of `first-run` were not played again after the fix: it only changes what happens when `long` is
Ethereum or Solana, and those 14 are exactly the ones of `after-fix`.

`refund-bitcoin-signet.jsonl`: time-lock 336745, refund sent at 336746 while Dogecoin did not answer, mined in 336747, final at 336749.
