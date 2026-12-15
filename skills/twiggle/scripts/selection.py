"""Choose a pool entry without reserving it or creating the pool directory."""

import components
from policy import POOL_LIMIT, npm_context


def pick(slots, summary, skipped, *, cold=False, fresh=False, needs=()):
    fingerprint = summary["fingerprint"]
    requested = set(needs)
    contexts = {} if cold else components.contexts() if requested else {"node": npm_context()}

    def rank(slot):
        warm = bool(slot.get("prepared") or slot.get("npm_key") or slot.get("components"))
        if cold:
            return (int(not warm), -len(slot.get("components", {})))
        if slot.get("npm_key") and (
            slot.get("npm_fingerprint", slot.get("prepared")) != fingerprint
            or slot.get("npm_context", contexts["node"]) != contexts["node"]
        ):
            return None
        if requested:
            matches = components.matching(slot, summary, contexts)
            # Even an invalidated install occupies disk. On equivalent matches
            # prefer a specialist, then refresh in place before growing another tree.
            recorded = set(slot.get("components", {}))
            return (len(requested & matches), -len(recorded - requested),
                    len(recorded & requested), int(not warm))
        if slot.get("npm_key"):
            return (3,)
        if slot.get("prepared") == fingerprint:
            return (2,)
        return (int(not slot.get("prepared")),)

    size = sum(not s.get("borrowed") for s in slots.values())
    if not fresh:
        candidates = [(score, s["updated"], k) for k, s in slots.items() if k not in skipped and
                      not (s.get("lease") or s.get("pending") or s.get("borrowed"))
                      and (score := rank(s)) is not None]
        if candidates:
            score, _, key = max(candidates)
            if not cold or score[0] or size >= POOL_LIMIT:
                return {"action": "reuse", "id": key}
    return {"action": "blocked" if size >= POOL_LIMIT else "create", "id": None}
