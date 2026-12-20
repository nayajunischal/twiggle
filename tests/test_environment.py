"""Check the actual CLI, Git hook, and program environments with fixture values."""

import sys
import uuid

from test_twiggle import RepoCase


class ChildEnvironment(RepoCase):
    def test_restricted_chat_keeps_ownership_and_filters_before_git(self):
        for key in ("OPENCODE_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "TWIGGLE_SESSION"):
            self.env.pop(key, None)
        self.env.update(CODEX_THREAD_ID=str(uuid.uuid4()), BUILD_TARGET="fixture",
                        APP_TOKEN="fixture", GH_TOKEN="fixture", OPENAI_API_KEY="fixture",
                        AWS_SECRET_ACCESS_KEY="fixture", SSH_AUTH_SOCK="fixture", PYTHONPATH="fixture")
        self.cli("enable")
        flags = ("--restricted-env", "--pass-env", "BUILD_TARGET")
        marker = self.repo.parent / "hook"
        hook = self.repo / ".git/hooks/post-checkout"
        hook.write_text('#!/bin/sh\nprintf "%s" "$BUILD_TARGET:$GH_TOKEN:$CODEX_THREAD_ID" > '
                        f'"{marker}"\n')
        hook.chmod(0o700)
        task = self.cli(*flags, "work", "codex", "task/restricted", "--cold", "--compact")
        self.assertEqual(marker.read_text(), "fixture::")
        self.assertEqual(task["lease"], self.cli(*flags, "current")["lease"])
        show = ("run", task["lease"], "--", sys.executable, "-EBS", "-c",
                "import os,json;print(json.dumps(sorted(set(os.environ)&"
                "{'APP_TOKEN','GH_TOKEN','OPENAI_API_KEY','CODEX_THREAD_ID','AWS_SECRET_ACCESS_KEY',"
                "'SSH_AUTH_SOCK','PYTHONPATH','BUILD_TARGET','HOME','PATH'})))")
        self.assertEqual(self.cli(*flags, *show), ["BUILD_TARGET", "HOME", "PATH"])
        default = self.cli(*show)
        self.assertIn("APP_TOKEN", default)
        self.assertNotIn("OPENAI_API_KEY", default)
        self.assertNotIn("CODEX_THREAD_ID", default)
        self.cli(*flags, "release", task["lease"])

    def test_restricted_setup_and_live_child_keep_only_selected_project_settings(self):
        self.env.update(APP_TOKEN="fixture", BUILD_TARGET="test", TWIGGLE_POSTGRES_URL="private")
        task = self.acquire("setup")
        for mode in ("--prepare", "--live"):
            seen = self.cli("--restricted-env", "--pass-env", "BUILD_TARGET", "run", mode, task["lease"], "--",
                            sys.executable, "-c", "import os,json; print(json.dumps([os.getenv('BUILD_TARGET'), "
                            "'APP_TOKEN' in os.environ, 'TWIGGLE_POSTGRES_URL' in os.environ, "
                            "'TWIGGLE_NAMESPACE' in os.environ]))")
            self.assertEqual(seen, ["test", False, False, mode == "--live"])
        self.cli("release", task["lease"])

    def test_invalid_exceptions_fail_before_discovery(self):
        self.cli("--pass-env", "X", "inspect", error="requires --restricted-env")
        for name in ("VAR=value", "*", "TWIGGLE_SESSION", "CODEX_THREAD_ID", "ANTHROPIC_API_KEY"):
            self.cli("--restricted-env", "--pass-env", name, "inspect", error="project variable name")
        self.assertFalse((self.repo / ".git/twiggle").exists())
