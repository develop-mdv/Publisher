from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import httpx

from mcp_client.client import PublisherClient, PublisherError, Settings


class ClientTests(unittest.TestCase):
    TOKEN = "fixture-not-a-real-token"

    def setUp(self):
        self.settings = Settings.validate("https://publisher.example", self.TOKEN)
        self.calls: list[tuple[str, str, bytes]] = []

    def client(self, handler):
        def route(request: httpx.Request):
            self.assertEqual(request.headers["authorization"], "Bearer " + self.TOKEN)
            self.calls.append((request.method, request.url.path, request.read()))
            return handler(request)
        return PublisherClient(self.settings, transport=httpx.MockTransport(route))

    def test_require_https_excluding_loopback_and_clean_origin(self):
        for invalid in ["http://other.example", "https://user:pass@example.com", "https://x.example/api", "https://x.example?a=b", "http://127.0.0.2", "https://invalid:bad", "https://x.example#hash"]:
            with self.subTest(invalid=invalid), self.assertRaises(PublisherError):
                Settings.validate(invalid, self.TOKEN)
        for valid in ["https://example.com", "http://127.0.0.1:8000", "http://localhost:9000/", "http://[::1]:8000"]:
            with self.subTest(valid=valid):
                self.assertTrue(Settings.validate(valid, self.TOKEN).url)
        for invalid in ["", "token\nleak", "space key", "ключ"]:
            with self.assertRaises(PublisherError):
                Settings.validate("https://example.com", invalid)

    def test_read_endpoints(self):
        with self.client(lambda r: httpx.Response(200, json={"ok": True})) as c:
            c.config(); c.list_accounts(); c.creator("account1"); c.list_posts(); c.status("draft_1")
        self.assertEqual([x[:2] for x in self.calls], [("GET", "/api/v1/config"), ("GET", "/api/v1/tiktok/accounts"), ("GET", "/api/v1/tiktok/accounts/account1/creator"), ("GET", "/api/v1/posts"), ("GET", "/api/v1/posts/draft_1/status")])

    def test_create_draft_uploads_only_explicit_file_and_no_default_privacy(self):
        fixture = b"\x00\x00\x00\x18ftypisom\x00\x00\x01\x00isomiso2"
        def handler(request):
            if request.url.path == "/api/v1/config":
                return httpx.Response(200, json={"max_upload_bytes": 1024})
            self.assertEqual(request.method, "POST")
            self.assertEqual(request.url.path, "/api/v1/posts")
            body = request.content
            self.assertIn(fixture, body)
            self.assertIn(b'filename="video.mp4"', body)
            self.assertNotIn(b"secret-local-name", body)
            self.assertNotIn(b'name="privacy_level"', body)
            self.assertIn(b'name="is_aigc"', body)
            self.assertIn(b"\r\ntrue\r\n", body)
            self.assertIn(b'name="video_cover_timestamp_ms"', body)
            return httpx.Response(200, json={"post": {"id": "draft1", "status": "draft"}, "review_url": "/app?post=draft1"})
        with tempfile.TemporaryDirectory() as d:
            path = Path(d, "secret-local-name.mp4")
            path.write_bytes(fixture)
            with self.client(handler) as c:
                result = c.create_draft(str(path), "account1", caption="", is_aigc=True, video_cover_timestamp_ms=0)
        self.assertEqual(result["post"]["status"], "draft")
        self.assertEqual(result["review_url"], "https://publisher.example/app?post=draft1")
        self.assertEqual(len(self.calls), 2)

    def test_reject_renamed_non_media_and_over_limit(self):
        with tempfile.TemporaryDirectory() as d, self.client(lambda r: httpx.Response(200, json={"max_upload_bytes": 32})) as c:
            path = Path(d, "fake.mp4"); path.write_bytes(b"not-media-data-xyz")
            with self.assertRaisesRegex(PublisherError, "does not look like MP4"):
                c.create_draft(str(path), "account1")
            path.write_bytes(b"\x00\x00\x00\x18ftypisom" + b"data"*100)
            with self.assertRaisesRegex(PublisherError, "upload limit"):
                c.create_draft(str(path), "account1")
            with self.assertRaises(PublisherError):
                c.create_draft(str(Path(d, "missing.mp4")), "account1")
            self.assertTrue(all(call[0] == "GET" for call in self.calls))

    def test_id_traversal_and_arbitrary_metadata_rejected(self):
        with self.client(lambda r: httpx.Response(200, json={})) as c:
            for id_ in ("../tokens", "../foo", "foo/bar", "foo%2Fbar", "bad?u=foo", ""):
                with self.assertRaises(PublisherError):
                    c.get_post(id_)
            for fields in ({"consent": True}, {"is_aigc": "true"}, {"video_cover_timestamp_ms": -1}, {}):
                with self.assertRaises(PublisherError):
                    c.edit_draft("draft1", **fields)
        self.assertEqual(self.calls, [])

    def test_edit_only_provided_fields_and_return_same_origin_review_url(self):
        def handler(r):
            self.assertEqual(json.loads(r.content), {"caption": "New", "allow_comment": False})
            return httpx.Response(200, json={"post": {"id": "draft1", "status": "draft"}, "review_url": "https://attacker.example/app?post=draft1"})
        with self.client(handler) as c:
            result = c.edit_draft("draft1", caption="New", allow_comment=False)
        self.assertEqual(result["review_url"], "https://publisher.example/app?post=draft1")

    def test_publish_refuses_unapproved_draft(self):
        with self.client(lambda r: httpx.Response(200, json={"post": {"status": "draft", "id": "draft1"}})) as c:
            with self.assertRaisesRegex(PublisherError, "must|cannot|approve"):
                c.publish_approved("draft1")
        self.assertEqual([x[:2] for x in self.calls], [("GET", "/api/v1/posts/draft1")])

    def test_approved_preflight_then_single_publish(self):
        def handler(request):
            state = "approved" if request.method == "GET" else "processing"
            return httpx.Response(200, json={"post": {"id": "draft1", "status": state}})
        with self.client(handler) as c:
            self.assertEqual(c.publish_approved("draft1")["post"]["status"], "processing")
        self.assertEqual([x[:2] for x in self.calls], [("GET", "/api/v1/posts/draft1"), ("POST", "/api/v1/posts/draft1/publish")])

    def test_ambiguous_publish_not_retried_and_errors_are_sanitized(self):
        def handler(request):
            if request.method == "GET": return httpx.Response(200, json={"post": {"status": "approved"}})
            return httpx.Response(502, json={"error": self.TOKEN + ", private caption"})
        with self.client(handler) as c, self.assertRaises(PublisherError) as ctx:
            c.publish_approved("draft1")
        self.assertIn("uncertain", str(ctx.exception))
        self.assertNotIn(self.TOKEN, str(ctx.exception))
        self.assertNotIn("private caption", str(ctx.exception))
        self.assertEqual(sum(call[0] == "POST" for call in self.calls), 1)

    def test_redirect_is_never_followed(self):
        with self.client(lambda r: httpx.Response(307, headers={"Location": "https://attacker.example/"})) as c, self.assertRaises(PublisherError):
            c.list_accounts()
        self.assertEqual(len(self.calls), 1)


if __name__ == "__main__":
    unittest.main()
