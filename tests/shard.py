"""Run one deterministic slice of unittest discovery under the requested Python."""

import sys
import unittest

# Rounded seconds from individual macOS dependency runs. Only outliers
# need hints; an unknown or renamed test still runs at the default weight.
SECONDS = {
    "test_dependency_sync.DependencySync.test_poetry": 29,
    "test_dependency_sync.DependencySync.test_pnpm": 10,
    "test_dependency_sync.DependencySync.test_yarn": 10,
    "test_dependency_sync.DependencySync.test_npm_snapshot_and_reuse": 8,
    "test_dependency_sync.DependencySync.test_uv": 7,
    "test_twiggle.Workspaces.test_concurrent_npm_snapshot_is_isolated_and_invalidated": 7,
    "test_twiggle.Workspaces.test_prewarm_predicts_demand_and_preserves_task_branches": 6,
    "test_dependency_sync.DependencySync.test_killed_uv_refresh_excludes_other_writers_and_recovers": 5,
    "test_twiggle.Workspaces.test_dependencies_changed_during_a_lease_are_not_handed_to_the_next_task": 5,
    "test_twiggle.Workspaces.test_gc_retires_only_pristine_owned_dependencies": 4,
}


def cases(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from cases(item)
        else:
            yield item


def select(suite, index, count):
    # Give long cases to the lightest shard first. Use the same IDs, including
    # skips, on every worker. Run the selected cases in original fixture order.
    tests = list(cases(suite))
    ids = [test.id() for test in tests]
    if len(set(ids)) != len(tests):
        raise ValueError("duplicate test IDs in discovery")
    if not 1 <= index <= count <= len(tests):
        raise ValueError(f"invalid or empty shard {index}/{count} for {len(tests)} tests")
    loads = [0] * count
    selected = set()
    weights = {name: SECONDS.get(name, 2) for name in ids}
    for name in sorted(ids, key=lambda name: (-weights[name], name)):
        worker = loads.index(min(loads))
        loads[worker] += weights[name]
        if worker == index - 1:
            selected.add(name)
    return unittest.TestSuite(test for test in tests if test.id() in selected)


if __name__ == "__main__":
    loader = unittest.TestLoader()
    suite = loader.discover("tests")
    if loader.errors:
        sys.exit("\n".join(loader.errors))
    try:
        selected = select(suite, int(sys.argv[1]), int(sys.argv[2]))
    except ValueError as error:
        sys.exit(str(error))
    options = {"durations": 5} if sys.version_info >= (3, 12) else {}
    result = unittest.TextTestRunner(**options).run(selected)
    sys.exit(0 if result.wasSuccessful() else 1)
