# Browser prototype

Not used by the application. Checks that the vault module gives the same results under Pyodide as under CPython.

    npm install --ignore-scripts pyodide@0.29.0   # in a separate folder, with these files; packages from the Pyodide lock file next to it
    node run.mjs <path of asset-exchange> | grep ^OUT   # must equal expected.txt
    python3 probe.py <path of asset-exchange> | grep ^OUT   # same, natively (Linux)

Fixed test keys only. See `docs/asset-exchange/BROWSER_ONLY_PLAN.md`.
