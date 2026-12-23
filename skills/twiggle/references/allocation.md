# Decide before allocating

Read before costly setup, a live preview, shared services, an explicit
`acquire`, a batch of npm tasks, or lending the current checkout.

Use the smallest level: read in place, edit with `--cold`, test selected
components, preview one app or run the full stack. For explicit checks use
`preflight --level test|preview|full` with the same keys and services as the
eventual `run --level` command. Use `--level test --prepare-part PART` only
for authorized missing setup. A matching record skips the command. When
`provisioning.headroom` is false, defer setup and new live commands. A
prepared targeted test can still run. For `preview` or `full`, declare
`--services none` only for service-free apps. Use `--isolated` with named
engines only after verifying the app's routing. Never bypass a deferral.

Before costly setup, run `twiggle preflight --json` with the relevant task
hint or `--needs` keys. For previews add `--live`, for example
`twiggle preflight "full stack preview" --live --json`. For a new reservation, review
`workspace.candidates` for competing slots. For an existing lease, add `--lease LEASE`.
Declare required services with `--services postgres,redis` and known shared mutable
endpoints with e.g. `--shared queue`. Use `--services none` only for a known
service-free preview. Read `decision`, `issues`, `setup_required` and
`review_required`. Check each requested key in `matching_components`:
`preparation_matches` describes the project record only. `unrecorded` and
`revalidation_required` mean check before considering an install. Explain
each ranked alternative from its own `components` and `comparison`. On
`defer_live`, prefer a targeted check without services. Resolve isolation and
resource issues before launch. The report does not verify application routing,
reserve the predicted slot or authorize an install. Never infer a dependency hit
from workspace reuse alone.

`workspace.reclaim` lists missing, released workspaces Twiggle can replace
automatically at reservation time. No manual cleanup is needed. Follow the
same resource and isolation checks.

1. Run `twiggle inspect`. Read the relevant project instructions, code and test setup.
   For investigation or review, stop at read-only work. No allocation, installs or services.
2. If the host already created a dedicated checkout for this task, use it within the
   host's ownership rules. Do not nest a second worktree, recycle the host's directory,
   or claim an arbitrary clean checkout. Another session can be actively using clean files.
3. On a resumed managed task run `twiggle check LEASE` before writing. Check the
   returned branch and path against the task. If the lease is invalid, stop using that
   path immediately, even if it exists. Recover from the preserved task branch.
4. Only for an explicit manual or scripted allocation outside ordinary chat routing,
   use `twiggle acquire task/short-name --owner tool:session-id`. In an opted-in chat
   use `work` from SKILL.md instead; never run both.
   Preview a local allocation with `plan "short description" --base REF`.
   `--task TEXT` applies that hint to `acquire` or `start`. A terminal
   `start` without explicit preferences uses its prompt. Check the inferred
   components, and choose explicit flags when you know the required checks.
   For a mixed project, choose `--needs node` for frontend tasks, `--needs python`
   for backend tasks or `--needs node,python` for both. These preferences also
   work with `start`. Use `--cold` for source-only work. Base the choice on
   the checks you will run, not on which agent is writing.
   For independently locked npm or uv subprojects, use exact keys from
   `profile.component_fingerprints`, e.g. `--needs node:apps/web,python:services/api`.
   Choose the lockfile owner for a workspace, not each linked member.
   Include repository-relative paths in `plan` or `--task` to infer those
   roots. Verify that sibling imports and shared build inputs are covered.
   Choose a fresh branch and a unique session label. The default base is the fetched
   default branch of origin, or local main/master for repositories without origin.
   Use `--base REF` for an explicitly selected local commit, stacked work, or offline use.
   Never silently fall back to a stale base after a fetch failure.

When coordinating a batch of npm tasks with time before dispatch, run
`twiggle prewarm --base REF` **once** for the batch. It estimates idle slots
from recent concurrent `deps` usage (one to four); use `--count N` for a known
batch size. Check `low_disk` and `predicted_npm_slots` in `inspect` first.
Prewarm only compatible projects that need dependencies. It does not assign
leases. For immediate tasks skip this step and use `acquire` and `deps`.

Only add `--handoff` when the user explicitly lends this checkout for the task. This
switches its branch and may trigger file watchers. A dirty or busy checkout is a reason
to use a separate slot, not to stash, reset, clean, or patch someone else's work.
