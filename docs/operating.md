# Service operation

Run `python3 -m app demo` from the project directory for the deterministic example. It uses a disposable store. Use `python3 -m app --database ./data/local.sqlite3 seed` to install the sample records into a store that will survive process exits.

`python3 -m app commands --role operator` lists the available local commands. To submit one, pass its name and a JSON object to `python3 -m app call`. The command writes JSON to standard output. Input errors write a structured error to standard error and exit with status 2.

`python3 -m app opening-check` runs the deterministic 500-inspection / 5000-wayfinding opening acceptance in a disposable store and prints a JSON report with every reconciliation, freeze and idempotency invariant plus timings (the checked workload must finish inside ten seconds). Use `--policy crew|range` to select the duty supervisor's legacy-width backfill rule and `--database PATH` to keep the scenario store. The command contracts are documented in [width-reconciliation.md](width-reconciliation.md).

Compose exposes only the gateway on loopback. The application, worker, snapshot process and audit process use the same SQLite volume. For a persistent local setup, set a unique secret and passwords before first exposing the gateway to a shared host.
