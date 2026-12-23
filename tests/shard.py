"""Run one deterministic slice of unittest discovery under the requested Python."""

import fcntl
import sys
import unittest

# Rounded seconds from individual macOS test runs. Only outliers
# need hints; an unknown or renamed test still runs at the default weight.
SECONDS = {
    "test_dependency_sync.DependencySync.test_poetry": 30,
    "test_dependency_sync.DependencySync.test_pnpm": 9,
    "test_dependency_sync.DependencySync.test_yarn": 9,
    "test_sensitive.SensitiveFaults.test_sweep_every_backup_step_keeps_both_files_recoverable": 9,
    "test_mcp.McpInProcess.test_escaped_process_keeps_the_workspace_busy_until_it_exits": 8,
    "test_dependency_sync.DependencySync.test_npm_snapshot_and_reuse": 7,
    "test_dependency_sync.DependencySync.test_uv": 7,
    "test_mcp.McpInProcess.test_run_shutdown_is_bounded_for_stubborn_processes": 7,
    "test_components.Components.test_concurrent_assignments_preserve_specialists_and_full_stack": 6,
    "test_sensitive.SensitiveFaults.test_label_branches_follow_git_branch_rules": 6,
    "test_sensitive.SensitiveFaults.test_sweep_restore_and_delete_never_hide_what_happened": 6,
    "test_twiggle.Workspaces.test_concurrent_npm_snapshot_is_isolated_and_invalidated": 6,
    "test_twiggle.Workspaces.test_prewarm_predicts_demand_and_preserves_task_branches": 6,
    "test_agents.Agents.test_five_simultaneous_writers_and_desktop_handoff": 5,
    "test_dependency_sync.DependencySync.test_killed_uv_refresh_excludes_other_writers_and_recovers": 5,
    "test_dependency_sync.DependencySync.test_pressure_defers_without_replacing_the_environment": 5,
    "test_orchestration.Scheduling.test_queue_order_dead_supervisor_timeout_and_branch_revalidation": 5,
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


def guarded_result(gate):
    """On macOS, lsof -p can fail the entire scan if one listener exits
    between the socket and cwd probes. Only tests with short-lived listener
    processes need exclusive access. Other tests can scan concurrently."""
    class Result(unittest.TextTestResult):
        def startTest(self, test):
            name = test.id()
            exclusive = (name.startswith("test_processes.Lifecycle.") or
                         name == "test_twiggle.Workspaces.test_live_limit_and_cleanup_while_running")
            # A waiting writer must be able to drain the current readers
            # without another shard immediately starting its next test.
            with open(f"{gate.name}.queue", "a") as queue:
                fcntl.flock(queue, fcntl.LOCK_EX)
                fcntl.flock(gate, fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
            super().startTest(test)

        def stopTest(self, test):
            try:
                super().stopTest(test)
            finally:
                fcntl.flock(gate, fcntl.LOCK_UN)

    return Result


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
    if len(sys.argv) > 3:
        with open(sys.argv[3], "a") as gate:
            result = unittest.TextTestRunner(resultclass=guarded_result(gate), **options).run(selected)
    else:
        result = unittest.TextTestRunner(**options).run(selected)
    sys.exit(0 if result.wasSuccessful() else 1)
