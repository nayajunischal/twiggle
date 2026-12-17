"""The MCP server speaks JSON-RPC over stdio and never reveals private leases."""

import json
import subprocess
import unittest

from test_twiggle import CLI, RepoCase


class McpServer(RepoCase):
    def setUp(self):
        super().setUp()
        self.proc = subprocess.Popen([CLI, "-C", self.repo, "mcp"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     env=self.env, text=True)
        self.addCleanup(self.close)
        self.next_id = 0
        reply = self.rpc("initialize", {"protocolVersion": "2025-03-26", "capabilities": {},
                                        "clientInfo": {"name": "test", "version": "0"}})
        self.assertEqual(reply["result"]["protocolVersion"], "2025-03-26")
        self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def close(self):
        if self.proc.poll() is None:
            self.proc.stdin.close()
            self.proc.wait(timeout=30)
        self.proc.stdout.close()

    def send(self, message):
        self.proc.stdin.write(json.dumps(message) + "\n")
        self.proc.stdin.flush()

    def rpc(self, method, params=None):
        self.next_id += 1
        self.send({"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params or {}})
        reply = json.loads(self.proc.stdout.readline())
        self.assertEqual(reply["id"], self.next_id)
        return reply

    def tool(self, name, error=None, **arguments):
        result = self.rpc("tools/call", {"name": name, "arguments": arguments})["result"]
        text = result["content"][0]["text"]
        if error:
            self.assertTrue(result["isError"], text)
            self.assertIn(error, text)
            return None
        self.assertFalse(result["isError"], text)
        return result["structuredContent"]

    def test_lifecycle_by_branch_without_exposing_the_lease(self):
        names = [tool["name"] for tool in self.rpc("tools/list")["result"]["tools"]]
        self.assertIn("twiggle_acquire", names)
        task = self.tool("twiggle_acquire", branch="task/one", cold=True)
        self.assertEqual(task["branch"], "task/one")
        registry = json.loads((self.repo / ".git/twiggle/registry.json").read_text())
        lease = registry["slots"][task["id"]]["lease"]
        self.assertNotIn(lease, json.dumps(task))
        checked = self.tool("twiggle_check", branch="task/one")
        self.assertEqual(checked["path"], task["path"])
        self.assertNotIn(lease, json.dumps(checked))
        self.assertNotIn(lease, json.dumps(self.tool("twiggle_status")))

        with open(f"{task['path']}/new.txt", "w") as stream:
            stream.write("draft\n")
        self.tool("twiggle_release", branch="task/one", error="still reserved")
        ran = self.tool("twiggle_run", branch="task/one", command=["git", "status", "--porcelain"])
        self.assertEqual((ran["exit_code"], ran["stdout"]), (0, "?? new.txt\n"))
        self.tool("twiggle_run", branch="task/one", command=["git", "add", "new.txt"])
        self.tool("twiggle_run", branch="task/one", command=["git", "commit", "-qm", "draft"])
        listed = self.tool("twiggle_list")
        self.assertEqual([row["branch"] for row in listed["workspaces"]], ["task/one"])
        self.assertEqual(self.tool("twiggle_release", branch="task/one")["action"], "released")
        self.assertEqual(self.git("show", "task/one:new.txt"), "draft")
        self.tool("twiggle_check", branch="task/one", error="was reserved by this server")

    def test_only_own_reservations_are_actionable(self):
        other = self.acquire("task/other")
        self.tool("twiggle_release", branch="task/other", error="was reserved by this server")
        self.tool("twiggle_run", branch="task/other", command=["true"], error="was reserved by this server")
        self.assertEqual(self.cli("check", other["lease"])["branch"], "task/other")
        self.tool("twiggle_acquire", branch="--upload-pack=x", error="cannot start with '-'")
        self.tool("twiggle_acquire", branch="task/x", repo="relative", error="absolute path")

    def test_protocol_errors_keep_the_session_alive(self):
        self.send({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {}})
        self.assertEqual(self.rpc("nope")["error"]["code"], -32601)
        self.proc.stdin.write("not json\n")
        self.proc.stdin.flush()
        self.assertEqual(json.loads(self.proc.stdout.readline())["error"]["code"], -32700)
        self.assertEqual(self.rpc("ping")["result"], {})
        self.tool("missing_tool", error="unknown tool")


if __name__ == "__main__":
    unittest.main()
