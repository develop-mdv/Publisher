"""Isolated real Chrome verification of API-origin disclosure. No TikTok calls."""
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright, expect


def run():
    chrome = shutil.which("google-chrome") or shutil.which("chromium")
    if chrome is None:
        raise RuntimeError("Chrome/Chromium is required for this browser test.")
    with tempfile.TemporaryDirectory(prefix="publisher-browser-") as work:
        clip = Path(work) / "original.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        "color=c=teal:s=360x640:r=30", "-t", "1.5", "-c:v",
                        "libx264", "-pix_fmt", "yuv420p", "-an", str(clip)], check=True)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        base = f"http://127.0.0.1:{port}"
        env = dict(os.environ, PUBLISHER_MODE="demo", PUBLISHER_PUBLIC_BASE_URL=base,
                   PUBLISHER_DATA_DIR=str(Path(work) / "data"), PUBLISHER_REGISTRATION_OPEN="true",
                   PUBLISHER_PRODUCTION_APPROVED="false", PUBLISHER_TIKTOK_CLIENT_KEY="",
                   PUBLISHER_TIKTOK_CLIENT_SECRET="", PUBLISHER_FERNET_KEY="")
        server = subprocess.Popen([sys.executable, "-m", "uvicorn", "publisher.main:app",
                                   "--host", "127.0.0.1", "--port", str(port),
                                   "--workers", "1", "--no-access-log"], env=env)
        try:
            for _ in range(100):
                try:
                    health = httpx.get(base + "/healthz", timeout=1)
                    if health.is_success:
                        assert health.json()["mode"] == "demo"
                        break
                except httpx.RequestError:
                    pass
                time.sleep(0.1)
            else:
                raise RuntimeError("Local demo server failed to start.")
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=chrome, headless=True,
                                               args=["--no-sandbox"])
                try:
                    page = browser.new_page(viewport={"width": 1440, "height": 900})
                    errors = []
                    page.on("pageerror", lambda e: errors.append(str(e)))
                    page.on("dialog", lambda dialog: dialog.accept())
                    api = page.request
                    prefix = base + "/api/v1"
                    reg = api.post(prefix + "/auth/register",
                                   data={"email":"qa@example.com", "password":"test-qa-passphrase-2026"})
                    assert reg.status == 201, reg.text()
                    headers = {"X-CSRF-Token":reg.json()["csrf_token"]}
                    con = api.post(prefix + "/tiktok/connect", headers=headers, data={})
                    assert con.ok, con.text()
                    acct = api.get(prefix + "/tiktok/accounts").json()["accounts"][0]["id"]
                    tk = api.post(prefix + "/tokens", headers=headers, data={"name":"Test bridge"})
                    assert tk.status == 201, tk.text()
                    bearer = {"Authorization":"Bearer " + tk.json()["token"]}

                    def draft():
                        response = api.post(prefix + "/posts", headers=bearer, multipart={
                            "account_id":acct, "caption":"Synthetic owned test",
                            "brand_organic":"true",
                            "video":{"name":"original.mp4","mimeType":"video/mp4","buffer":clip.read_bytes()}})
                        assert response.status == 201, response.text()
                        return response.json()["post"]["id"]

                    def reviewed(post):
                        page.goto(base + "/app?post=" + post)
                        expect(page.locator("#commercial-suggestion")).to_be_visible(timeout=15000)
                        expect(page.locator("#commercial-suggestion")).to_contain_text("Your brand")
                        expect(page.locator("#review-commercial")).not_to_be_checked()
                        expect(page.locator("#commercial-no-row")).to_be_visible()
                        expect(page.locator("#review-privacy")).to_have_value("")
                        page.locator("#review-privacy").select_option("SELF_ONLY")
                        page.locator("#review-consent").check()
                        expect(page.locator("#approve-draft")).to_be_disabled()

                    first = draft()
                    reviewed(first)
                    page.locator("#review-commercial").check()
                    expect(page.locator("#commercial-no-row")).not_to_be_visible()
                    expect(page.locator("#approve-draft")).to_be_disabled()
                    page.locator("#review-organic").check()
                    expect(page.locator("#approve-draft")).to_be_enabled()
                    page.locator("#approve-draft").click()
                    expect(page.locator("#publish-draft")).to_be_visible(timeout=10000)
                    expect(page.locator("#review-commercial")).to_be_checked()
                    expect(page.locator("#review-commercial")).to_be_disabled()
                    p = api.get(prefix + "/posts/" + first).json()["post"]
                    assert p["status"] == "approved" and p["brand_organic"] is True, p

                    second = draft()
                    reviewed(second)
                    page.locator("#review-no-commercial").check()
                    expect(page.locator("#approve-draft")).to_be_enabled()
                    page.locator("#approve-draft").click()
                    expect(page.locator("#publish-draft")).to_be_visible(timeout=10000)
                    expect(page.locator("#review-commercial")).not_to_be_checked()
                    p = api.get(prefix + "/posts/" + second).json()["post"]
                    assert p["status"] == "approved" and p["brand_organic"] is False, p
                    assert not errors, errors
                    print("Real browser: both explicit disclosure decisions passed; no publication.")
                finally:
                    browser.close()
        finally:
            server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()


if __name__ == "__main__":
    run()
