"""Optional end-to-end integration against the actual Publisher Demo backend.

Uses a fresh temporary database and a synthetic silent MP4; no TikTok network.
"""

from __future__ import annotations

import asyncio
import importlib.util
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import httpx

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from mcp_client.client import PublisherClient, PublisherError, Settings


@unittest.skipUnless(importlib.util.find_spec("fastapi") and importlib.util.find_spec("uvicorn") and shutil.which("ffmpeg") and shutil.which("ffprobe"), "Actual backend dependencies and ffmpeg/ffprobe required")
class RealDemoTests(unittest.TestCase):
    def test_create_review_and_simulate_via_backend(self):
        root = Path(__file__).resolve().parents[1]
        if not (root / "publisher" / "main.py").is_file():
            self.skipTest("Backend is not installed")
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0)); port = sock.getsockname()[1]
            base = f"http://127.0.0.1:{port}"
            env = dict(os.environ, PUBLISHER_MODE="demo", PUBLISHER_PUBLIC_BASE_URL=base,
                       PUBLISHER_DATA_DIR=str(tmp / "data"), PUBLISHER_REGISTRATION_OPEN="true",
                       PUBLISHER_TIKTOK_CLIENT_KEY="", PUBLISHER_TIKTOK_CLIENT_SECRET="", PUBLISHER_FERNET_KEY="")
            # Keep all server state in the temporary directory.
            with (tmp / "server.log").open("wb") as log:
                process = subprocess.Popen([sys.executable, "-m", "uvicorn", "publisher.main:app", "--host", "127.0.0.1", "--port", str(port), "--no-access-log"],
                                           cwd=root, env=env, stdout=log, stderr=subprocess.STDOUT)
                try:
                    with httpx.Client(base_url=base, trust_env=False, timeout=5) as browser:
                        end = time.monotonic() + 15
                        while True:
                            try:
                                if browser.get("/healthz").status_code == 200: break
                            except httpx.TransportError: pass
                            if process.poll() is not None or time.monotonic() > end:
                                self.fail("Demo server failed to start (see backend verification).")
                            time.sleep(.15)
                        auth = browser.post("/api/v1/auth/register", json={"email": "fixture@example.com", "password": "synthetic-test-password-2026"}, headers={"Origin": base})
                        self.assertEqual(auth.status_code, 201)
                        csrf = browser.get("/api/v1/auth/me").json()["csrf_token"]
                        headers = {"Origin": base, "X-CSRF-Token": csrf}
                        linked = browser.post("/api/v1/tiktok/connect", headers=headers)
                        self.assertEqual(linked.status_code, 200)
                        token_response = browser.post("/api/v1/tokens", headers=headers, json={"name": "integration test"})
                        self.assertEqual(token_response.status_code, 201)
                        api_key = token_response.json()["token"]
                        clip = tmp / "synthetic.mp4"
                        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=white:s=360x640:r=30", "-t", "1.5", "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-y", str(clip)], check=True, timeout=20)
                        settings = Settings.validate(base, api_key)
                        with PublisherClient(settings) as client:
                            self.assertEqual(client.config()["mode"], "demo")
                            account = client.list_accounts()["accounts"][0]["id"]
                            self.assertEqual(client.creator(account)["creator"]["privacy_level_options"], ["SELF_ONLY"])
                            draft = client.create_draft(str(clip), account, caption="Synthetic test only")
                            post_id = draft["post"]["id"]
                            self.assertEqual(draft["post"]["status"], "draft")
                            self.assertEqual(draft["review_url"], f"{base}/app?post={post_id}")
                            with self.assertRaises(PublisherError): client.publish_approved(post_id)
                            # Browser-only approval is enforced separately by the backend.
                            token_headers = {"Authorization": "Bearer " + api_key}
                            with httpx.Client(base_url=base, trust_env=False) as direct:
                                denied = direct.post(f"/api/v1/posts/{post_id}/approve", json={"consent": True}, headers=token_headers)
                                self.assertIn(denied.status_code, (401, 403))
                            edited = client.edit_draft(post_id, privacy_level="SELF_ONLY", is_aigc=False)
                            self.assertEqual(edited["post"]["privacy_level"], "SELF_ONLY")
                            approved = browser.post(f"/api/v1/posts/{post_id}/approve", headers=headers, json={"consent": True})
                            self.assertEqual(approved.status_code, 200)
                            self.assertEqual(approved.json()["post"]["status"], "approved")
                            # Actual execution against DEMO backend, never a real platform post.
                            self.assertEqual(client.publish_approved(post_id)["post"]["status"], "simulated")
                            self.assertEqual(client.status(post_id)["post"]["status"], "simulated")
                            with self.assertRaises(PublisherError): client.publish_approved(post_id)
                        # A second DEMO-only draft exercises the actual stdio tools end to end.
                        async def mcp_demo_flow():
                            params = StdioServerParameters(command=sys.executable, args=["-m", "mcp_client"], cwd=root,
                                env={"PUBLISHER_URL": base, "PUBLISHER_API_TOKEN": api_key})
                            async with stdio_client(params) as (read, write):
                                async with ClientSession(read, write) as mcp_session:
                                    await mcp_session.initialize()
                                    async def tool(name, args):
                                        result = await mcp_session.call_tool(name, args)
                                        self.assertFalse(result.isError, name)
                                        self.assertIsInstance(result.structuredContent, dict)
                                        return result.structuredContent
                                    accounts = await tool("publisher_list_accounts", {})
                                    self.assertEqual(accounts["accounts"][0]["id"], account)
                                    draft = await tool("publisher_create_draft", {"video_path": str(clip), "account_id": account, "caption": "Synthetic MCP test", "privacy_level": "SELF_ONLY"})
                                    mcp_post_id = draft["post"]["id"]
                                    self.assertEqual(draft["post"]["status"], "draft")
                                    denied = await mcp_session.call_tool("publisher_publish_approved_draft", {"post_id": mcp_post_id, "execute_approved": True})
                                    self.assertTrue(denied.isError)
                                    approval = browser.post(f"/api/v1/posts/{mcp_post_id}/approve", headers=headers, json={"consent": True})
                                    self.assertEqual(approval.status_code, 200)
                                    sent = await tool("publisher_publish_approved_draft", {"post_id": mcp_post_id, "execute_approved": True})
                                    self.assertEqual(sent["post"]["status"], "simulated")
                                    status = await tool("publisher_publication_status", {"post_id": mcp_post_id})
                                    self.assertEqual(status["post"]["status"], "simulated")
                        asyncio.run(mcp_demo_flow())
                finally:
                    process.terminate()
                    try: process.wait(timeout=5)
                    except subprocess.TimeoutExpired: process.kill(); process.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
