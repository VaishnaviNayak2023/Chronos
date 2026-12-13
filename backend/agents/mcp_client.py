"""Minimal Tiger MCP client.

Speaks JSON-RPC over stdio to the official MCP server bundled with Tiger CLI
(`tiger mcp start`). Tool names/parameters were verified against the installed
CLI v0.31.0 (`tiger mcp list` / `tiger mcp get db_query`):
  - tools/list, tools/call
  - db_query   {service_id*, query, parameters?, timeout_seconds?, pooled?, role?}
  - db_schema  {service_id*, schema?, ...}
  - service_list {}

If the CLI is missing, unauthenticated, or no service_id is configured, the
client reports an honest disconnected status with setup instructions — it
never fabricates a connection.
"""
from __future__ import annotations
import json, logging, os, queue, shutil, subprocess, threading, time

log = logging.getLogger("chronos.mcp")

class TigerMCPClient:
    def __init__(self):
        self.enabled = os.environ.get("TIGER_MCP_ENABLED", "true").lower() in ("1", "true", "yes")
        self.service_id = os.environ.get("TIGER_SERVICE_ID", "").strip()
        self.cli_path = os.environ.get("TIGER_CLI_PATH", "").strip() or shutil.which("tiger") or ""
        if not self.cli_path:
            for cand in (r"C:\Users\nayak\AppData\Local\Programs\TigerCLI\tiger.exe",):
                if os.path.exists(cand):
                    self.cli_path = cand
                    break
        self._proc = None
        self._queue: queue.Queue[str] = queue.Queue()
        self._lock = threading.Lock()
        self._id = 0
        self._tools: list[str] = []
        self._status_cache: dict = {}
        self._status_at = 0.0
        self._error: str | None = None

    # --------------------------------------------------------------- process
    def _start(self):
        if self._proc and self._proc.poll() is None:
            return True
        if not self.cli_path or not os.path.exists(self.cli_path) and shutil.which(self.cli_path) is None:
            self._error = f"Tiger CLI binary not found (looked for {self.cli_path or 'tiger'} on PATH)."
            return False
        try:
            self._proc = subprocess.Popen(
                [self.cli_path, "mcp", "start"],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, bufsize=1)
        except Exception as e:
            self._error = f"failed to launch `tiger mcp start`: {e}"
            return False
        def reader():
            assert self._proc and self._proc.stdout
            for line in self._proc.stdout:
                line = line.strip()
                if line:
                    self._queue.put(line)
        threading.Thread(target=reader, daemon=True).start()
        resp = self._request("initialize", {
            "protocolVersion": "2024-11-05", "capabilities": {},
            "clientInfo": {"name": "chronos-intelligence", "version": "1.0.0"}}, timeout=8)
        if resp is None:
            self._error = "Tiger MCP `initialize` timed out or failed (is `tiger auth login` completed?)."
            self._stop()
            return False
        self._notify("notifications/initialized", {})
        return True

    def _stop(self):
        try:
            if self._proc:
                self._proc.kill()
        except Exception:
            pass
        self._proc = None

    def _send(self, payload: dict):
        assert self._proc and self._proc.stdin
        self._proc.stdin.write(json.dumps(payload) + "\n")
        self._proc.stdin.flush()

    def _notify(self, method, params):
        try:
            self._send({"jsonrpc": "2.0", "method": method, "params": params})
        except Exception:
            pass

    def _request(self, method, params, timeout=10):
        with self._lock:
            self._id += 1
            my_id = self._id
            try:
                self._send({"jsonrpc": "2.0", "id": my_id, "method": method, "params": params})
            except Exception:
                return None
            deadline = time.time() + timeout
            while time.time() < deadline:
                try:
                    line = self._queue.get(timeout=max(0.1, deadline - time.time()))
                except queue.Empty:
                    break
                try:
                    msg = json.loads(line)
                except Exception:
                    continue
                if msg.get("id") == my_id:
                    return msg
            return None

    # --------------------------------------------------------------- public
    def call_tool(self, name: str, arguments: dict, timeout=25):
        if not self._start():
            return None, self._error or "MCP server unavailable"
        resp = self._request("tools/call", {"name": name, "arguments": arguments}, timeout=timeout)
        if resp is None:
            self._error = f"MCP tool {name} timed out"
            return None, self._error
        if "error" in resp:
            return None, str(resp["error"].get("message", resp["error"]))
        result = resp.get("result", {})
        if result.get("isError"):
            txt = _content_text(result)
            return None, txt or f"MCP tool {name} returned an error"
        return result, None

    def status(self, force: bool = False) -> dict:
        now = time.time()
        if not force and self._status_cache and now - self._status_at < 60:
            return self._status_cache
        st: dict = {
            "enabled": self.enabled,
            "cli_path": self.cli_path or None,
            "cli_present": bool(self.cli_path),
            "service_id_configured": bool(self.service_id),
            "service_id": self.service_id or None,
            "connected": False, "authenticated": False,
            "tools": [], "error": None,
            "setup": [
                "irm https://cli.tigerdata.com/install.ps1 | iex   # Windows; or brew install --cask timescale/tap/tiger-cli",
                "tiger auth login                                   # browser OAuth into Tiger Cloud",
                "tiger service list                                 # find/create your TimescaleDB service",
                "tiger config set read_only all                     # lock MCP to read-only",
                "tiger mcp install                                  # registers `tiger mcp start` with your agent",
                "Set TIGER_SERVICE_ID and TIGER_MCP_ENABLED=true in .env",
            ],
        }
        if not self.enabled:
            st["error"] = "TIGER_MCP_ENABLED is false."
        elif not self.cli_path:
            st["error"] = "Tiger CLI not found on PATH. Install it (see setup steps)."
        elif not self.service_id:
            st["error"] = "TIGER_SERVICE_ID is not set. Run `tiger service list` after login."
            # still probe tools/list to prove the local server binary works
            if self._start():
                resp = self._request("tools/list", {}, timeout=8)
                if resp and "result" in resp:
                    st["tools"] = [t.get("name") for t in resp["result"].get("tools", [])]
                    st["server_reachable"] = True
                    st["error"] = ("Tiger MCP server reachable locally, but unauthenticated/idle: "
                                   "complete `tiger auth login` and set TIGER_SERVICE_ID.")
                self._stop()
        else:
            if self._start():
                resp = self._request("tools/list", {}, timeout=8)
                if resp and "result" in resp:
                    st["tools"] = [t.get("name") for t in resp["result"].get("tools", [])]
                    st["server_reachable"] = True
                    # authenticated + queryable?
                    res, err = self.call_tool("service_list", {}, timeout=15)
                    if err:
                        st["error"] = f"MCP reachable but service_list failed: {err} (run `tiger auth login`)."
                    else:
                        st["connected"] = True
                        st["authenticated"] = True
                        st["services"] = _content_text(res)[:2000]
                else:
                    st["error"] = "Tiger MCP server did not respond to tools/list."
            else:
                st["error"] = self._error
        self._status_cache = st
        self._status_at = now
        return st

def _content_text(result: dict) -> str:
    parts = []
    for c in result.get("content", []) or []:
        if isinstance(c, dict) and c.get("type") == "text":
            parts.append(c.get("text", ""))
    return "\n".join(parts)

_client: TigerMCPClient | None = None

def get_mcp_client() -> TigerMCPClient:
    global _client
    if _client is None:
        _client = TigerMCPClient()
    return _client
