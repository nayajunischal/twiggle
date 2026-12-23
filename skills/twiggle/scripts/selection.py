"""Choose a pool entry without reserving it or creating the pool directory."""

import os

import components
from policy import pool_limit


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
    # Avoid journaling a trial reservation and scanning listeners for every
    # missing checkout. This hint alone can never authorize reclamation.
    if not os.path.isdir(slot["path"]):
        return "checkout needs review"
    return None


def rank(slot, summary, context, cold, requested, npm, row, keys):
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

    row.update(components.evidence(slot, summary, context, keys))
    invalid = row["invalidated"]
    matches = set(row["matching_components"])
    if requested:
        # A project stamp says nothing about an explicitly requested component.
        # Prefer checking an intact requested tree to installing into an empty one.
        return {"more requested matches": len(requested & matches),
                "existing requested setup to recheck": sum(
                    invalid.get(k) == "tool context changed" for k in requested),
                "fewer unrelated components": -len(recorded - requested),
                "more existing requested records": len(recorded & requested),
                "unprepared slot preferred": not warm}
    # A valid partial setup must beat an empty directory even without a hint.
    # A whole-project mark is only useful if all its recorded trees still match.
    return {"managed npm preferred": npm and managed and not invalid,
            "matching project record": row["preparation_matches"],
            "more matching components": len(matches), "fewer stale components": -len(invalid),
            "compatible npm setup": managed and not invalid,
            "unprepared slot preferred": not warm}


def recovery(reg, needed):
    # A lowered limit can require more than one slot. Never partly
    # reclaim a pool that would still be full.
    keys = []
    for key, slot in reg.slots.items():
        if reg.reclaimable(key, slot):
            keys.append(key)
            if len(keys) == needed:
                return keys
    return []


def pick(reg, summary, skipped, *, env, cold=False, fresh=False, needs=(), npm=False, explain=True):
    slots = reg.slots
    requested = set(needs)
    rows, scores = {}, {}
    context = None
    keys = components.roots(summary) | requested if explain and not cold else set()
    for key, slot in slots.items():
        row = rows[key] = {}
        reason = exclusion(key, slot, skipped, fresh)
        if reason:
            row["reason"] = reason
            continue
        if context is None and not cold and (slot.get("components") or slot.get("npm_key")):
            context = components.contexts(env)
        priorities = rank(slot, summary, context, cold, requested, npm, row, keys)
        if priorities is not None:
            priorities["more recently used"] = slot["updated"]
            priorities["slot ID tie-break"] = key
            scores[key] = priorities

    needed = sum(not s.get("borrowed") for s in slots.values()) + 1 - pool_limit(reg.root)
    full = needed > 0
    order = sorted(scores, key=lambda key: tuple(scores[key].values()), reverse=True)
    best = order[0] if order else None
    if best is not None and cold and not scores[best]["unprepared slot preferred"] and not full:
        best = None  # Preserve every prepared slot when room remains.
    reclaim = recovery(reg, needed) if best is None and full else []
    action = "reuse" if best is not None else "blocked" if full and not reclaim else "create"
    choice = {"action": action, "id": best}
    if reclaim:
        choice["reclaim"] = reclaim
        for key in reclaim:
            rows[key]["reason"] = "missing released workspace"
    if not explain:
        return choice

    for key, score in scores.items():
        if best is None:
            rows[key]["reason"] = "preserve prepared slot"
        elif key == best:
            rows[key]["reason"] = "selected"
        else:
            criterion = next(k for k, value in score.items() if scores[best][k] != value)
            rows[key]["comparison"] = {"winner": best, "criterion": criterion}
            rows[key]["reason"] = f"not selected; {best} ranked higher: {criterion}"

    if best is not None:
        reason = rows[order[1]]["comparison"]["criterion"] if len(order) > 1 else "only eligible workspace"
    elif reclaim:
        reason = "reclaim missing workspace" if len(reclaim) == 1 else "reclaim missing workspaces"
    else:
        reason = ("pool full" if full else "fresh workspace requested" if fresh else
                  "preserve prepared slots" if scores else "no eligible workspace")
    matched = rows[best].get("matching_components", []) if best is not None else []
    available = {key for row in rows.values() for key in row.get("matching_components", [])}
    return {"reason": reason, **choice, "candidates": rows,
            "unavailable_components": sorted(requested - available),
            "unmatched_components": sorted(requested.difference(matched))}
