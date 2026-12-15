"""Choose a pool entry without reserving it or creating the pool directory."""

import components
from policy import POOL_LIMIT


def exclusion(key, slot, skipped, fresh):
    if slot.get("borrowed"):
        return "borrowed checkout"
    if slot.get("pending"):
        return "transition in progress"
    if slot.get("lease"):
        return "reserved"
    if key in skipped:
        return skipped[key] if isinstance(skipped, dict) else "already considered"
    if fresh:
        return "fresh workspace requested"
    return None


def rank(slot, summary, context, cold, requested, npm, row):
    recorded = slot.get("components", {}).keys()
    managed = bool(slot.get("npm_key"))
    warm = bool(slot.get("prepared") or managed or recorded)
    if cold:
        return {"unprepared slot preferred": not warm, "fewer recorded components": -len(recorded)}
    if managed:
        if slot.get("npm_fingerprint", slot.get("prepared")) != summary["fingerprint"]:
            row["reason"] = "npm inputs changed"
            return None
        if slot.get("npm_context", context["node"]) != context["node"]:
            row["reason"] = "npm context changed"
            return None

    invalid, row["python_checks"] = components.assess(slot, summary, context)
    matches = recorded - invalid.keys()
    complete = components.prepared(slot, summary, invalid)
    row.update(matching_components=sorted(matches), invalidated=invalid, preparation_matches=complete)
    if requested:
        # Keep broader setups free for other writers. On equivalent coverage
        # prefer refreshing a stale requested tree over expanding a specialist.
        return {"more requested matches": len(requested & matches),
                "fewer unrelated components": -len(recorded - requested),
                "whole setup matches": complete,
                "refresh existing components": len(recorded & requested),
                "unprepared slot preferred": not warm}
    # A valid partial setup must beat an empty directory even without a hint.
    # A whole-project mark is only useful if all its recorded trees still match.
    return {"managed npm preferred": npm and managed and not invalid, "whole setup matches": complete,
            "more matching components": len(matches), "fewer stale components": -len(invalid),
            "compatible npm setup": managed and not invalid,
            "unprepared slot preferred": not warm}


def pick(slots, summary, skipped, *, cold=False, fresh=False, needs=(), npm=False, explain=True):
    requested = set(needs)
    rows, scores = {}, {}
    context = None
    for key, slot in slots.items():
        row = rows[key] = {}
        reason = exclusion(key, slot, skipped, fresh)
        if reason:
            row["reason"] = reason
            continue
        if context is None and not cold and (slot.get("components") or slot.get("npm_key")):
            context = components.contexts()
        priorities = rank(slot, summary, context, cold, requested, npm, row)
        if priorities is not None:
            priorities["more recently used"] = slot["updated"]
            priorities["slot ID tie-break"] = key
            scores[key] = priorities

    full = sum(not s.get("borrowed") for s in slots.values()) >= POOL_LIMIT
    order = sorted(scores, key=lambda key: tuple(scores[key].values()), reverse=True)
    best = order[0] if order else None
    if best is not None and cold and not scores[best]["unprepared slot preferred"] and not full:
        best = None  # Preserve every prepared slot when room remains.
    action = "reuse" if best is not None else "blocked" if full else "create"
    if not explain:
        return {"action": action, "id": best}

    for key, score in scores.items():
        if best is None:
            rows[key]["reason"] = "preserve prepared slot"
        elif key == best:
            rows[key]["reason"] = "selected"
        else:
            rows[key]["reason"] = "winner: " + next(k for k, value in score.items() if scores[best][k] != value)

    if best is not None:
        reason = rows[order[1]]["reason"].removeprefix("winner: ") if len(order) > 1 else "only eligible workspace"
    else:
        reason = ("pool full" if full else "fresh workspace requested" if fresh else
                  "preserve prepared slots" if scores else "no eligible workspace")
    matched = rows[best].get("matching_components", []) if best is not None else []
    return {"action": action, "id": best, "reason": reason, "candidates": rows,
            "unmatched_components": sorted(requested.difference(matched))}
