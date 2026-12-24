"""Exercise the MCP protocol against a non-TikTok, loopback HTTP fixture."""

from __future__ import annotations

import asyncio
import json
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


class ProtocolTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_stdio_initialize_tools_list_and_call(self):
        hits: list[tuple[str, str | None]] = []
        token = "fixture-only-bearer"
        class Fixture(BaseHTTPRequestHandler):
            def do_GET(self):
                hits.append((self.path, self.headers.get("Authorization")))
                if self.path != "/api/v1/config" or self.headers.get("Authorization") != "Bearer " + token:
                    self.send_error(404); return
                payload = json.dumps({"mode": "demo", "max_upload_bytes": 1024}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers(); self.wfile.write(payload)
            def log_message(self, *_): pass
        fixture = ThreadingHTTPServer(("127.0.0.1", 0), Fixture)
        thread = threading.Thread(target=fixture.serve_forever, daemon=True); thread.start()
        try:
            root = Path(__file__).resolve().parents[1]
            params = StdioServerParameters(command=sys.executable, args=["-m", "mcp_client"], cwd=root,
                env={"PUBLISHER_URL": f"http://127.0.0.1:{fixture.server_port}", "PUBLISHER_API_TOKEN": token,
                     "PYTHONUNBUFFERED": "1"})
            # sdk subprocess needs a real file descriptor for stderr: use the test runner's stderr.
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await asyncio.wait_for(session.initialize(), timeout=12)
                    tools = await asyncio.wait_for(session.list_tools(), timeout=12)
                    names = {tool.name for tool in tools.tools}
                    self.assertIn("publisher_create_draft", names)
                    self.assertIn("publisher_publish_approved_draft", names)
                    self.assertNotIn("publisher_approve", names)
                    result = await asyncio.wait_for(session.call_tool("publisher_config", {}), timeout=12)
                    self.assertFalse(result.isError)
                    self.assertIn("demo", str(result.structuredContent or result.content))
                    denied = await asyncio.wait_for(session.call_tool("publisher_publish_approved_draft", {"post_id": "draft1"}), timeout=12)
                    self.assertTrue(denied.isError)
        finally:
            fixture.shutdown(); fixture.server_close(); thread.join(timeout=3)
        self.assertEqual(hits, [("/api/v1/config", "Bearer " + token)])


if __name__ == "__main__":
    unittest.main()
