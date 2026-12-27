"""Normal chats opt in per clone and never own the user's working directory."""

import json
import subprocess
from pathlib import Path

from test_twiggle import CLI, RepoCase


class ChatRouting(RepoCase):
    def setUp(self):
        super().setUp()
        self.home = self.repo.parent / "fake home"
        self.home.mkdir()
        self.env.update(HOME=str(self.home))
        for key in ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "XDG_CONFIG_HOME", "XDG_STATE_HOME", "TWIGGLE_SESSION"):
            self.env.pop(key, None)

    def setup_cli(self, *args, fail=False):
        result = subprocess.run([CLI, "setup", *args], env=self.env, cwd=self.home,
                                text=True, capture_output=True, timeout=30, check=False)
        self.assertEqual(result.returncode, int(fail), result.stderr)
        return result

    def test_setup_preserves_personal_content_and_opencode_fallback(self):
        claude = self.home / ".claude/CLAUDE.md"
        codex = self.home / ".codex/AGENTS.md"
        opencode = self.home / ".config/opencode/AGENTS.md"
        original = b"# Other skills\r\nDo not edit this text."
        for path in (claude, codex):
            path.parent.mkdir()
            path.write_bytes(original)
        self.setup_cli("--check", fail=True)
        self.assertEqual(claude.read_bytes(), original)
        self.setup_cli()
        self.setup_cli()
        self.setup_cli("--check")
        self.assertFalse(opencode.exists())
        for folder in (".agents", ".claude"):
            link = self.home / folder / "skills/twiggle"
            self.assertTrue((link / "SKILL.md").samefile(CLI.parent / "skills/twiggle/SKILL.md"))
        for path in (claude, codex):
            self.assertEqual(path.read_bytes().count(b"twiggle:begin"), 1)
            with path.open("ab") as stream:
                stream.write(b"\nLater edits")
        self.setup_cli("--remove")
        for path in (claude, codex):
            self.assertEqual(path.read_bytes(), original + b"\nLater edits")
        self.assertFalse((self.home / ".agents/skills/twiggle").is_symlink())

    def test_remove_finds_the_rule_in_a_codex_file_that_is_no_longer_used(self):
        codex = self.home / ".codex"
        codex.mkdir()
        self.setup_cli()
        self.assertIn(b"twiggle:begin", (codex / "AGENTS.md").read_bytes())
        (codex / "AGENTS.override.md").write_text("mine\n")
        self.setup_cli("--remove")
        self.assertEqual((codex / "AGENTS.md").read_bytes(), b"")
        self.assertEqual((codex / "AGENTS.override.md").read_text(), "mine\n")
        # An unrelated link there is never Twiggle's to judge.
        (codex / "AGENTS.md").unlink()
        (codex / "AGENTS.md").symlink_to(codex / "AGENTS.override.md")
        self.setup_cli("--remove")
        self.assertEqual((codex / "AGENTS.override.md").read_text(), "mine\n")

    def test_a_rule_whose_surrounding_blank_lines_changed_still_works(self):
        claude = self.home / ".claude/CLAUDE.md"
        for before, after, left in ((b"", b"", b""), (b"# Mine\n", b"", b"# Mine\n"), (b"", b"\nLater\n", b"Later\n"),
                                    (b"# Mine\n\n", b"\nLater\n", b"# Mine\nLater\n")):
            with self.subTest(before=before, after=after):
                claude.unlink(missing_ok=True)
                self.setup_cli()
                claude.write_bytes(before + claude.read_bytes().strip() + after)
                trimmed = claude.read_bytes()
                self.setup_cli("--check")
                self.setup_cli()
                self.assertEqual(claude.read_bytes(), trimmed)
                self.setup_cli("--remove")
                self.assertEqual(claude.read_bytes(), left)

    def test_permissions_keep_other_settings_readable(self):
        settings = self.home / ".claude/settings.json"
        settings.parent.mkdir()
        settings.write_text('{"language": "fran\u00e7ais"}', encoding="utf-8")
        self.setup_cli("--permissions")
        self.assertIn("fran\u00e7ais", settings.read_text(encoding="utf-8"))
        settings.write_text(r'{"odd": "\ud800"}')
        self.setup_cli("--permissions")
        self.assertEqual(json.loads(settings.read_text())["odd"], "\ud800")

    def test_claude_permissions_are_opt_in_and_reversible(self):
        settings = self.home / ".claude/settings.json"
        settings.parent.mkdir()
        original = {"model": "x", "permissions": {"allow": ["Bash(npm test:*)"], "deny": ["Read(.env)"]}}
        settings.write_text(json.dumps(original))
        self.setup_cli()
        self.assertEqual(json.loads(settings.read_text()), original)
        self.assertNotIn("settings.json", self.setup_cli("--check").stdout)
        self.setup_cli("--permissions")
        self.setup_cli("--permissions")
        data = json.loads(settings.read_text())
        allow = data["permissions"]["allow"]
        self.assertEqual(allow[0], "Bash(npm test:*)")
        self.assertIn("Bash(twiggle work:*)", allow)
        self.assertEqual(len(allow), len(set(allow)))
        self.assertFalse(any("twiggle run" in rule or rule == "Bash(twiggle:*)" for rule in allow))
        self.assertEqual((data["model"], data["permissions"]["deny"]), ("x", ["Read(.env)"]))
        self.assertIn("Ready    " + str(settings), self.setup_cli("--check").stdout)
        self.setup_cli("--remove")
        self.assertEqual(json.loads(settings.read_text()), original)

    def test_claude_permissions_refuse_malformed_settings(self):
        settings = self.home / ".claude/settings.json"
        settings.parent.mkdir()
        for text in ("{not json", '{"permissions": null}', '{"permissions": {"allow": "x"}}',
                     '{"permissions": {"allow": [1]}}', "[]"):
            with self.subTest(text=text):
                settings.write_text(text)
                self.setup_cli("--permissions", fail=True)
                self.assertFalse((self.home / ".agents").exists())
                self.assertEqual(settings.read_text(), text)
        self.setup_cli()
        self.setup_cli("--remove")
        self.assertEqual(settings.read_text(), "[]")

    def test_claude_permissions_keep_rules_the_user_wrote(self):
        settings = self.home / ".claude/settings.json"
        settings.parent.mkdir()
        mine = {"permissions": {"allow": ["Bash(twiggle status:*)"]}}
        settings.write_text(json.dumps(mine))
        self.setup_cli()
        self.assertNotIn("settings.json", self.setup_cli("--check").stdout)
        self.setup_cli("--remove")
        self.assertEqual(json.loads(settings.read_text()), mine)
        self.setup_cli("--permissions")
        allow = json.loads(settings.read_text())["permissions"]["allow"]
        self.assertEqual(allow.count("Bash(twiggle status:*)"), 1)
        self.assertIn("Bash(twiggle work:*)", allow)
        self.setup_cli("--remove")
        self.assertEqual(json.loads(settings.read_text()), mine)
        self.assertNotIn("settings.json", self.setup_cli("--check", fail=True).stdout)  # Links removed too.

    def test_claude_permission_records_are_kept_per_profile(self):
        default = self.home / ".claude/settings.json"
        work = self.home / "work profile/settings.json"
        for path in (default, work):
            path.parent.mkdir()
            path.write_text(json.dumps({"permissions": {"allow": []}}))
        self.setup_cli("--permissions")
        self.env["CLAUDE_CONFIG_DIR"] = str(work.parent)
        self.setup_cli("--permissions")
        self.setup_cli("--remove")
        self.assertEqual(json.loads(work.read_text())["permissions"]["allow"], [])
        del self.env["CLAUDE_CONFIG_DIR"]
        self.assertIn("Bash(twiggle work:*)", json.loads(default.read_text())["permissions"]["allow"])
        self.setup_cli("--remove")  # The default profile's record survived the other removal.
        self.assertEqual(json.loads(default.read_text())["permissions"]["allow"], [])
        state = self.home / ".local/state/twiggle/claude-permissions.json"
        self.assertFalse(state.exists())

        # A record in the earlier single-profile format is still honored.
        self.setup_cli("--permissions")
        added = json.loads(state.read_text())["profiles"][str(default.resolve())]
        state.write_text(json.dumps({"settings": str(default), "added": added}))
        self.setup_cli("--remove")
        self.assertEqual(json.loads(default.read_text())["permissions"]["allow"], [])

    def test_unreadable_permission_record_is_reported_not_ignored(self):
        settings = self.home / ".claude/settings.json"
        settings.parent.mkdir()
        settings.write_text("{}")
        self.setup_cli("--permissions")
        installed = settings.read_text()
        state = self.home / ".local/state/twiggle/claude-permissions.json"
        state.write_text("{not json")
        self.assertIn("could not be checked", self.setup_cli("--check", fail=True).stderr)
        removed = self.setup_cli("--remove", fail=True).stderr
        self.assertIn("could not be removed", removed)
        self.assertIn("unreadable Twiggle permission record", removed)
        self.assertEqual(settings.read_text(), installed)  # Nothing guessed or deleted.
        self.assertFalse((self.home / ".agents/skills/twiggle").is_symlink())
        state.unlink()  # The user deletes the record: their rules are then theirs.
        self.setup_cli("--remove")
        self.assertEqual(settings.read_text(), installed)

    def test_setup_conflict_is_detected_before_writing(self):
        other = self.home / ".agents/skills/twiggle"
        other.mkdir(parents=True)
        self.setup_cli(fail=True)
        self.assertFalse((self.home / ".claude").exists())
        self.assertTrue(other.is_dir())
        other.rmdir()
        file = self.home / ".config/opencode/AGENTS.md"
        file.parent.mkdir(parents=True)
        file.write_text("Other instructions")
        self.setup_cli()
        self.assertIn("twiggle.enabled", file.read_text())
        file.write_text(file.read_text().replace("twiggle.enabled", "modified"))
        self.setup_cli("--remove", fail=True)
        self.assertIn("modified", file.read_text())
        self.assertTrue(other.is_symlink())

    def test_upgrade_only_replaces_the_intact_legacy_block(self):
        path = self.home / ".claude/CLAUDE.md"
        path.parent.mkdir()
        old = b"""

<!-- twiggle:begin -->
## Twiggle (opted-in Git clones only)

Before editing for a coding task in Git, check `git config --local --bool --default false --get twiggle.enabled`.
Only if true, load the `twiggle` skill even for ordinary build/fix requests.
Use the existing chat. Check its existing lease first; never nest a host worktree.
For new independent edits from the primary checkout, use `twiggle work HOST task/short-name`
and edit and test only at the returned path. Keep the lease private.
If blocked, stop and explain rather than editing the primary checkout.
Read-only questions need no workspace. Never enable a clone on the user's behalf unless asked.
<!-- twiggle:end -->
"""
        prefix, suffix = b"Keep this rule.\r\n", b"\nLater notes"
        original = prefix + old + suffix
        edited = original.replace(b"Keep the lease", b"Keep my lease")
        path.write_bytes(edited)
        self.setup_cli(fail=True)
        self.assertEqual(path.read_bytes(), edited)
        path.write_bytes(original)
        self.assertIn("Update", self.setup_cli("--check", fail=True).stdout)
        self.assertEqual(path.read_bytes(), original)
        self.setup_cli()
        self.setup_cli("--check")
        self.assertEqual(path.read_bytes().count(b"twiggle:begin"), 1)
        self.assertIn(b"twiggle release", path.read_bytes())
        self.setup_cli("--remove")
        self.assertEqual(path.read_bytes(), prefix + suffix)
        path.write_bytes(original)
        self.setup_cli("--remove")
        self.assertEqual(path.read_bytes(), prefix + suffix)

    def test_work_respects_an_explicit_handoff(self):
        self.cli("enable")
        handoff = self.acquire("borrowed", "--handoff")
        self.cli("work", "codex", "nested", error="primary checkout already leased")
        self.assertEqual(self.cli("check", handoff["lease"])["branch"], "borrowed")
        self.cli("release", handoff["lease"])

    def test_chat_uses_the_default_branch_and_does_not_nest_or_claim_other_worktrees(self):
        base = self.git("rev-parse", "main")
        self.git("switch", "-qc", "feature")
        self.git("commit", "--allow-empty", "-qm", "feature starting point")
        (self.repo / "README").write_text("unfinished developer notes")
        self.cli("work", "claude", "task/one", error="off for this clone")
        self.assertTrue(self.cli("enable")["enabled"])
        self.assertFalse((self.repo / ".git/twiggle").exists())
        first = self.cli("work", "claude", "task/one", "--task", "fix README typo")
        self.assertEqual(first["base"], base)
        self.assertTrue(first["plan"]["cold"])
        path = Path(first["path"])
        self.assertEqual((path / "README").read_text(), "base")
        self.cli("work", "codex", "nested", cwd=path, error="existing task checkout")
        other = self.home / "host"
        self.git("worktree", "add", "-qb", "native", other)
        self.cli("work", "codex-app", "nested", cwd=other, error="existing task checkout")
        self.env["TWIGGLE_SESSION"] = "@inherited"
        self.cli("work", "codex", "nested", error="existing session")
        del self.env["TWIGGLE_SESSION"]
        second = self.cli("work", "opencode", "task/two", "--task", "greeting typo", "--cold")
        self.assertIsNone(second["plan"])
        self.assertNotEqual(first["path"], second["path"])
        self.assertFalse(self.cli("disable")["enabled"])
        self.cli("work", "codex", "task/three", error="off for this clone")
        self.assertEqual(self.cli("check", first["lease"])["path"], str(path))
        for task in (first, second):
            self.cli("release", task["lease"])
        self.assertEqual((self.repo / "README").read_text(), "unfinished developer notes")
        self.assertEqual(self.git("status", "--porcelain"), "M README")
        self.assertEqual(self.git("branch", "--show-current"), "feature")
