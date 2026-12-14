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

The benchmark copies only source files, manifests and tests into disposable
repositories. Each live task gets a separate SQLite file outside its worktree.
You can keep using the local café while the benchmark runs.
