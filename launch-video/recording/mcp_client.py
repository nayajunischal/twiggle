"""Drive `twiggle mcp` over stdio the way any MCP client does.

Usage: mcp_client.py SCRIPT.json OUT.json [RECEIPTS.json]
SCRIPT is a list of {"tool": name, "arguments": {...}}. A string value
"$receipt:BRANCH" is replaced by the receipt twiggle_acquire returned for
BRANCH. Every request and reply is saved to OUT, receipts redacted.
RECEIPTS, if given, keeps receipts between runs, as a client that restarts
would: the server keeps no state, so a saved receipt keeps working.
"""
import json
import subprocess
import sys

script = json.load(open(sys.argv[1]))
proc = subprocess.Popen(["twiggle", "mcp"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
ids = iter(range(1, 10000))


def call(method, params=None, notify=False):
    msg = {"jsonrpc": "2.0", "method": method}
    if params is not None:
        msg["params"] = params
    if not notify:
        msg["id"] = next(ids)
    proc.stdin.write(json.dumps(msg) + "\n")
    proc.stdin.flush()
    if notify:
        return None
    return json.loads(proc.stdout.readline())


init = call("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                           "clientInfo": {"name": "your-agent", "version": "1"}})
call("notifications/initialized", notify=True)
tools = call("tools/list")
store = sys.argv[3] if len(sys.argv) > 3 else None
try:
    receipts = json.load(open(store)) if store else {}
except FileNotFoundError:
    receipts = {}
log = []
for step in script:
    args = {k: (receipts[v.split(":", 1)[1]] if isinstance(v, str) and v.startswith("$receipt:") else v)
            for k, v in step["arguments"].items()}
    reply = call("tools/call", {"name": step["tool"], "arguments": args})
    result = reply.get("result", {})
    text = "".join(c.get("text", "") for c in result.get("content", []))
    try:
        data = json.loads(text)
    except ValueError:
        data = text
    if step["tool"] == "twiggle_acquire" and isinstance(data, dict) and "receipt" in data:
        receipts[step["arguments"]["branch"]] = data["receipt"]
    shown = {k: ("‹receipt›" if k == "receipt" else v) for k, v in step["arguments"].items()}
    if isinstance(data, dict) and "receipt" in data:
        data = {**data, "receipt": "‹receipt›"}
    log.append({"tool": step["tool"], "arguments": shown, "error": bool(result.get("isError")), "result": data})
if store:
    json.dump(receipts, open(store, "w"))
proc.stdin.close()
proc.wait(timeout=30)
json.dump({"server": init.get("result", {}).get("serverInfo"),
           "tools": [t["name"] for t in tools["result"]["tools"]], "calls": log},
          open(sys.argv[2], "w"), indent=1, ensure_ascii=False)
