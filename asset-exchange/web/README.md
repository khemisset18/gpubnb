# asset-exchange-web
G5 skeleton only.

Future UI must provide WYSIWYS signing intent, explicit network/asset identity, platform fee, network fee, recovery state and risk status.

No user-facing settlement flow is implemented yet.

`preview/direct-pairs.html` lists the direct pairs that `GET /v1/pairs` returns for the selected test environment, and nothing when the answer is refused or malformed. An unavailable pair is never replaced by a route through another coin.
