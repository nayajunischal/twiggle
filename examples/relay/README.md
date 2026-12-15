# Relay — a disposable support desk

Relay is the multi-service fixture for [Twiggle's Phase 5 benchmark](../../benchmarks/relay.md).
Create an urgent ticket, generate a shift handoff, then resolve the ticket
and generate another sheet. Each handoff is a real Celery job that queries
PostgreSQL. Redis holds the queue and caches results for ten minutes.

## Run locally

Use a local Docker engine with Compose v2 or newer, Node 22.12+ and npm,
Python 3.13 and `uv`. The Python and Node processes run on the host.
From `examples/relay/`:

```sh
docker pull postgres:17-bookworm
docker pull redis:7-alpine
python3 prepare.py full
.venv/bin/python dev.py full
```

Open the loopback `url` printed after the API responds and a worker finishes a
test job. Ctrl+C stops the children and removes this launch's Compose project.
Each launch starts with six sample tickets. **Local changes to tickets disappear
on shutdown.** Source edits and installed packages stay on disk.

| Goal | Setup | Check or launch |
| --- | --- | --- |
| Documentation | None | Check the relevant files with Git |
| UI only | `python3 prepare.py ui` | `npm run build` (TypeScript + Vite) |
| Migration | `python3 prepare.py migrate` | `.venv/bin/python dev.py migrate` |
| API + PostgreSQL | `python3 prepare.py api` | `.venv/bin/python dev.py api` then open `/docs` on that URL |
| Full application | `python3 prepare.py full` | `.venv/bin/python dev.py full` |

`prepare.py` runs `uv sync --locked` for Python roles. For frontend roles it
uses script-free `npm ci` and stores an input digest in `node_modules`. The
digest covers the npm manifests, platform, Node and npm versions. It assumes
the benchmark's fixed npm settings and intact installed files. This is a
fixture-specific shortcut, not a general package manager.

## What runs where

```mermaid
flowchart LR
    browser["Browser"] --> vite["Vite · React + TypeScript"]
    vite -->|"/api"| api["FastAPI · loopback"]
    api -->|"tickets"| db[("PostgreSQL")]
    api -->|"enqueue and read result"| cache[("Redis")]
    cache -->|"job"| worker["Celery · solo"]
    worker -->|"open tickets"| db
    worker -->|"report with TTL"| cache
    subgraph project["One disposable Compose project"]
        db
        cache
    end
```

- [dev.py](dev.py) generates a random project name and database password.
  Compose publishes only dynamic loopback ports and stores data in tmpfs.
  No source tree or local database is mounted. The API and migration roles
  start just PostgreSQL. The full role adds Redis, a worker and Vite.
- [store.py](store.py) applies numbered SQL files in one transaction under
  a PostgreSQL advisory lock. Duplicate, missing or changed versions are
  errors. To try a migration, add `migrations/002_description.sql`.
- [api.py](api.py) validates input and checks a ticket version on each update.
  An outdated write returns HTTP 409. The API-only mode has no handoff routes.
- [jobs.py](jobs.py) uses the launch namespace for its queue and Redis key
  prefixes. [The client](src/main.tsx) discards the displayed sheet after a
  queue change. Refresh to see edits made by a second browser.

When launched through Twiggle, run the fixture as **the root of a disposable
Git repository**, as the benchmark does. The foreground process reports its
port in `TWIGGLE_PORT_FILE` and uses `TWIGGLE_NAMESPACE`. `--until-eof` lets a
test hold the environment until it closes the input pipe. The first JSON
line on stdout is the readiness record. Diagnostics go to stderr.

If the supervisor was forcibly killed or Docker stopped responding, inspect
the exact `relay-…` project printed at startup. Once the corresponding
processes have stopped, remove only that disposable project:

```sh
project=relay-REPLACE_WITH_THE_PRINTED_SUFFIX
docker ps -a --filter "label=com.docker.compose.project=$project"
RELAY_PASSWORD=unused docker compose --env-file /dev/null -f compose.yaml -p "$project" down --volumes
```
