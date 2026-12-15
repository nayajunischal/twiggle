# Finch Coffee

A local café order rail used by [Twiggle's full-stack benchmark](../../benchmarks/README.md).
The browser talks to an Express API, Zod validates requests, and `node:sqlite`
stores tickets on disk. The font and artwork are served locally.

From this directory, with Node.js 22.13+ and npm:

```sh
npm ci --ignore-scripts
npm test
npm start
```

Open [127.0.0.1:4310](http://127.0.0.1:4310). Add a drink, mark it ready, then
use **Ready → Return to queue** to reopen it. Refresh the rail to pick up changes
from another tab. A stale ticket update returns HTTP 409 instead of overwriting
the other tab's change.

The server seeds eight tickets on first launch and saves orders in `finch.sqlite`.
Use `PORT=0 FINCH_DB=:memory: npm start` for a temporary preview on a port chosen
by the OS. The server prints the URL. Stop it with Ctrl+C.

Under `twiggle run --live`, Finch uses the assigned `TWIGGLE_DB_PATH` unless
`FINCH_DB` is explicitly set, and reports its port to `TWIGGLE_PORT_FILE` so
`twiggle inspect` can display the preview URL.

From the Twiggle root, `./twiggle status --port 4310` can identify a
standalone server in this checkout as unmanaged. Stop it in the terminal
that launched it. To supervise a preview in a disposable Finch repo with
the app at its root and a prepared managed lease:

```sh
./twiggle -C "$repo" run --live "$lease" -- node server.js
# From another terminal with the same lease:
./twiggle -C "$repo" status
./twiggle -C "$repo" stop "$lease"
./twiggle -C "$repo" check "$lease"
```

Leave `PORT` and `FINCH_DB` unset for a private port and database. See
the [three-server test](../../benchmarks/lifecycle.md) for an example
that also simulates a lost CLI. The [performance tests](../../benchmarks/performance.md)
use the same fixture to profile the CLI and compare six-writer batches.

The benchmarks copy only source files, manifests and tests into disposable
repositories. The full-stack driver uses separate SQLite files outside the
worktrees; the process-lifecycle driver uses private in-memory databases.
You can keep using the local café while the benchmark runs.
