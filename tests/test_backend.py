import os,tempfile,unittest,subprocess
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit, parse_qs

# Importing the ASGI entry point must not write fixtures into the repository.
_module_tmp=tempfile.TemporaryDirectory()
os.environ.setdefault("PUBLISHER_DATA_DIR",_module_tmp.name)
from fastapi.testclient import TestClient
from cryptography.fernet import Fernet
from publisher.main import create_app
from publisher.config import Settings
from publisher.db import now
from publisher.tiktok import TikTokError,TikTok

PASSWORD="correct-horse-battery-74"
class FakeProvider:
    def __init__(self):
        self.init_count=0;self.unknown=False;self.media_url=None
        self.creator_options=["SELF_ONLY"];self.calls=[]
    def authorize_url(self,state):return "https://www.tiktok.com/v2/auth/authorize/?state="+state
    def exchange(self,code):
        self.calls.append("exchange")
        return {"open_id":"fake-"+code,"access_token":"fake-access","refresh_token":"fake-refresh","scope":"video.publish","expires_in":7200,"refresh_expires_in":86400}
    def creator(self,access):
        self.calls.append("creator")
        return {"username":"creator","nickname":"Creator","privacy_level_options":self.creator_options,"max_video_post_duration_sec":180,"comment_disabled":False,"duet_disabled":True,"stitch_disabled":True}
    def initialize(self,access,post,url):
        self.init_count+=1;self.media_url=url
        if self.unknown:raise TikTokError("network_or_invalid_response",ambiguous=True)
        return "mock-publish-123"
    def status(self,access,publish_id):return {"status":"PUBLISH_COMPLETE"}
    def revoke(self,access):self.calls.append("revoke");return {}

class BackendTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture=tempfile.TemporaryDirectory()
        path=Path(cls.fixture.name)/"video.mp4"
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=c=black:s=360x640:r=30","-t","1.5","-c:v","libx264","-pix_fmt","yuv420p","-an","-y",str(path)],check=True)
        cls.mp4=path.read_bytes()
    @classmethod
    def tearDownClass(cls):cls.fixture.cleanup()
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.s=Settings(public_base_url="http://testserver",data_dir=Path(self.tmp.name),max_upload_bytes=1048576)
        self.app=create_app(self.s)
        self.client=TestClient(self.app,base_url=self.s.public_base_url)
    def tearDown(self):
        self.client.close();self.tmp.cleanup()
    def test_public_brand_consistency(self):
        for route in ("/", "/app", "/privacy", "/terms", "/docs"):
            with self.subTest(route=route):
                r=self.client.get(route)
                self.assertEqual(r.status_code,200)
                self.assertIn("Secret Site",r.text)
                self.assertNotRegex(r.text,r'aria-label="Publisher home"|>Publisher</a>|<title>[^<]*Publisher')
        self.assertEqual(self.client.get("/api/openapi.json").json()["info"]["title"],"Secret Site")
        self.assertIn("#cbfc83",self.client.get("/static/icon.svg").text)

    def register(self,client=None,email="alice@example.com"):
        client=client or self.client
        r=client.post("/api/v1/auth/register",json={"email":email,"password":PASSWORD})
        self.assertEqual(r.status_code,201,r.text)
        return r.json()["csrf_token"]
    def connect(self,csrf,client=None):
        client=client or self.client
        r=client.post("/api/v1/tiktok/connect",headers={"X-CSRF-Token":csrf})
        self.assertEqual(r.status_code,200,r.text)
        if self.s.mode!="demo":
            state=parse_qs(urlsplit(r.json()["url"]).query)["state"][0]
            rr=client.get("/oauth/tiktok/callback",params={"state":state,"code":"user123"},follow_redirects=False)
            self.assertEqual(rr.status_code,303,rr.text)
            self.assertEqual(rr.headers["location"],"/app?connected=tiktok")
        rows=client.get("/api/v1/tiktok/accounts").json()["accounts"]
        self.assertEqual(len(rows),1)
        return rows[0]["id"]
    def draft(self,account,headers,client=None,**meta):
        client=client or self.client
        r=client.post("/api/v1/posts",headers=headers,data={"account_id":account,"caption":"Original clip",**meta},files={"video":("original.mp4",self.mp4,"video/mp4")})
        self.assertEqual(r.status_code,201,r.text)
        return r.json()["post"]["id"]
    def test_registration_password_session_and_origin(self):
        self.assertEqual(self.client.get("/api/v1/auth/me").status_code,401)
        self.assertEqual(self.client.post("/api/v1/auth/register",json={"email":"bad@gmail.com","password":"short"}).status_code,400)
        csrf=self.register()
        self.assertEqual(self.client.get("/api/v1/auth/me").json()["csrf_token"],csrf)
        self.assertEqual(self.client.post("/api/v1/tiktok/connect").status_code,403)
        self.assertEqual(self.client.post("/api/v1/tiktok/connect",headers=[(b"x-csrf-token",b"\xff")]).status_code,403)
        self.assertEqual(self.client.post("/api/v1/tiktok/connect",headers=[(b"x-csrf-token",csrf.encode()),(b"origin",b"\xff")]).status_code,403)
        self.assertEqual(self.client.post("/api/v1/tiktok/connect",headers={"X-CSRF-Token":csrf,"Origin":"http://evil.example"}).status_code,403)
        self.assertEqual(self.client.post("/api/v1/auth/logout",headers={"X-CSRF-Token":csrf}).status_code,200)
        self.assertEqual(self.client.get("/api/v1/auth/me").status_code,401)
        self.assertEqual(self.client.post("/api/v1/auth/login",json={"email":"alice@example.com","password":"wrong"}).status_code,401)
        self.assertEqual(self.client.post("/api/v1/auth/login",json={"email":"alice@example.com","password":PASSWORD}).status_code,200)
        with self.app.state.db.connect() as c:
            self.assertNotEqual(c.execute("SELECT password FROM users").fetchone()[0],PASSWORD)
    def test_draft_token_approval_and_demo_idempotency(self):
        headers={"X-CSRF-Token":self.register()};account=self.connect(headers["X-CSRF-Token"])
        r=self.client.post("/api/v1/tokens",headers=headers,json={"name":"Studio"})
        self.assertEqual(r.status_code,201)
        bearer={"Authorization":"Bearer "+r.json()["token"]}
        post=self.draft(account,bearer)
        self.assertEqual(self.client.post(f"/api/v1/posts/{post}/publish",headers=bearer).status_code,409)
        self.assertEqual(self.client.post(f"/api/v1/posts/{post}/approve",headers=bearer,json={"consent":True}).status_code,403)
        self.assertEqual(self.client.post(f"/api/v1/posts/{post}/approve",headers=headers,json={"consent":True}).status_code,400)
        r=self.client.patch(f"/api/v1/posts/{post}",headers=bearer,json={"privacy_level":"SELF_ONLY"})
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(self.client.post(f"/api/v1/posts/{post}/approve",headers=headers,json={"consent":False}).status_code,400)
        self.assertEqual(self.client.post(f"/api/v1/posts/{post}/approve",headers=headers,json={"consent":True}).json()["post"]["status"],"approved")
        self.assertEqual(self.client.patch(f"/api/v1/posts/{post}",headers=bearer,json={"caption":"Changed"}).status_code,409)
        for _ in range(2):
            r=self.client.post(f"/api/v1/posts/{post}/publish",headers=bearer)
            self.assertEqual(r.status_code,200,r.text)
            self.assertEqual(r.json()["post"]["status"],"simulated")
        self.assertEqual(self.client.get(f"/api/v1/posts/{post}/status",headers=bearer).json()["post"]["provider_status"],"DEMO_SIMULATION")
        with self.app.state.db.connect() as c:
            self.assertNotEqual(bearer["Authorization"].removeprefix("Bearer "),c.execute("SELECT token_hash FROM api_tokens").fetchone()[0])
    def test_tenant_isolation_and_preview_ranges(self):
        h={"X-CSRF-Token":self.register()};account=self.connect(h["X-CSRF-Token"]);post=self.draft(account,h)
        r=self.client.get(f"/api/v1/posts/{post}/video",headers={"Range":"bytes=0-15"})
        self.assertEqual(r.status_code,206);self.assertEqual(r.content,self.mp4[:16])
        with TestClient(self.app,base_url=self.s.public_base_url) as second:
            h2={"X-CSRF-Token":self.register(second,"bob@example.com")}
            self.assertEqual(second.get("/api/v1/posts").json()["posts"],[])
            for endpoint in [f"/api/v1/posts/{post}",f"/api/v1/posts/{post}/video",f"/api/v1/tiktok/accounts/{account}/creator",f"/api/v1/posts/{post}/status"]:
                self.assertEqual(second.get(endpoint).status_code,404,endpoint)
            self.assertEqual(second.delete(f"/api/v1/posts/{post}",headers=h2).status_code,404)
            self.assertEqual(second.post("/api/v1/posts",headers=h2,data={"account_id":account},files={"video":("x.mp4",self.mp4,"video/mp4")}).status_code,404)
        self.assertEqual(self.client.delete(f"/api/v1/posts/{post}",headers=h).status_code,200)
        self.assertFalse(self.app.state.db.path_for(post).exists())
    def test_invalid_upload_and_privacy(self):
        h={"X-CSRF-Token":self.register()};account=self.connect(h["X-CSRF-Token"])
        r=self.client.post("/api/v1/posts",headers=h,data={"account_id":account},files={"video":("fake.mp4",b"not mp4","video/mp4")})
        self.assertEqual(r.status_code,422,r.text)
        r=self.client.post("/api/v1/posts",headers=h,data={"account_id":account,"privacy_level":"PUBLIC_TO_EVERYONE"},files={"video":("x.mp4",self.mp4,"video/mp4")})
        self.assertEqual(r.status_code,400,r.text)
        r=self.client.post("/api/v1/posts",headers=h,data={"account_id":account},files={"video":("big.mp4",b"x"*1200000,"video/mp4")})
        self.assertEqual(r.status_code,413,r.text)
        self.assertEqual(list(self.app.state.db.media.iterdir()),[])
    def test_account_delete_tokens_data(self):
        h={"X-CSRF-Token":self.register()};account=self.connect(h["X-CSRF-Token"]);post=self.draft(account,h)
        raw=self.client.post("/api/v1/tokens",headers=h,json={"name":"Studio"}).json()["token"]
        self.assertEqual(self.client.request("DELETE","/api/v1/auth/account",headers=h,json={"password":PASSWORD}).status_code,200)
        self.assertEqual(self.client.get("/api/v1/auth/me").status_code,401)
        self.assertEqual(self.client.get("/api/v1/auth/me",headers={"Authorization":"Bearer "+raw}).status_code,401)
        self.assertFalse(self.app.state.db.path_for(post).exists())
    def real_mode(self):
        self.client.close()
        self.s=Settings(mode="sandbox",public_base_url="https://testserver",data_dir=Path(self.tmp.name)/"sandbox",fernet_key=Fernet.generate_key().decode(),tiktok_client_key="fake-key",tiktok_client_secret="fake-secret")
        self.provider=FakeProvider()
        self.app=create_app(self.s,self.provider);self.client=TestClient(self.app,base_url=self.s.public_base_url)
    def test_sandbox_state_media_status_and_encryption(self):
        self.real_mode();h={"X-CSRF-Token":self.register()}
        self.assertTrue(next(iter(self.client.cookies.jar)).secure)
        self.assertEqual(self.client.get("/oauth/tiktok/callback?state=bad&code=x").status_code,403)
        account=self.connect(h["X-CSRF-Token"])
        with self.app.state.db.connect() as c:
            cipher=bytes(c.execute("SELECT oauth_cipher FROM accounts").fetchone()[0])
            self.assertNotIn(b"fake-access",cipher);self.assertNotIn(b"fake-refresh",cipher)
        post=self.draft(account,h,privacy_level="SELF_ONLY")
        self.assertEqual(self.client.post(f"/api/v1/posts/{post}/approve",headers=h,json={"consent":True}).status_code,200)
        self.assertEqual(self.client.post(f"/api/v1/posts/{post}/publish",headers=h).json()["post"]["status"],"processing")
        self.assertEqual(self.client.post(f"/api/v1/posts/{post}/publish",headers=h).json()["post"]["status"],"processing")
        self.assertEqual(self.provider.init_count,1)
        path=urlsplit(self.provider.media_url).path
        anonymous=TestClient(self.app,base_url=self.s.public_base_url)
        self.assertEqual(anonymous.get(path,headers={"Range":"bytes=0-15"}).content,self.mp4[:16])
        self.assertEqual(anonymous.head(path).status_code,200)
        self.assertEqual(anonymous.get(f"/media/{post}/{'a'*43}.mp4").status_code,404)
        self.assertEqual(self.client.get(f"/api/v1/posts/{post}/status").json()["post"]["status"],"published")
        self.assertEqual(anonymous.get(path).status_code,404)
        anonymous.close()
    def test_unknown_not_retried_and_creator_restrictions(self):
        self.real_mode();h={"X-CSRF-Token":self.register()};account=self.connect(h["X-CSRF-Token"])
        post=self.draft(account,h,privacy_level="SELF_ONLY",allow_duet="true")
        self.assertEqual(self.client.post(f"/api/v1/posts/{post}/approve",headers=h,json={"consent":True}).status_code,400)
        self.assertEqual(self.client.patch(f"/api/v1/posts/{post}",headers=h,json={"allow_duet":False}).status_code,200)
        self.assertEqual(self.client.post(f"/api/v1/posts/{post}/approve",headers=h,json={"consent":True}).status_code,200)
        self.provider.unknown=True
        for _ in range(2):
            r=self.client.post(f"/api/v1/posts/{post}/publish",headers=h)
            self.assertEqual(r.json()["post"]["status"],"unknown",r.text)
        self.assertEqual(self.provider.init_count,1)
    def test_production_requires_review(self):
        with self.assertRaises(ValueError):
            Settings(mode="production",public_base_url="https://testserver",fernet_key=Fernet.generate_key().decode()).validate()
    def test_expired_approval_cannot_publish(self):
        h={"X-CSRF-Token":self.register()};account=self.connect(h["X-CSRF-Token"]);post=self.draft(account,h,privacy_level="SELF_ONLY")
        self.assertEqual(self.client.post(f"/api/v1/posts/{post}/approve",headers=h,json={"consent":True}).status_code,200)
        with self.app.state.db.connect(write=True) as c:c.execute("UPDATE posts SET approval_expires_at=? WHERE id=?",(now()-1,post))
        self.assertEqual(self.client.post(f"/api/v1/posts/{post}/publish",headers=h).status_code,409)

class ProviderContractTests(unittest.TestCase):
    def setUp(self):
        import httpx
        self.httpx=httpx;self.requests=[]
        s=Settings(mode="sandbox",public_base_url="https://publisher.example",fernet_key=Fernet.generate_key().decode(),tiktok_client_key="fake-key",tiktok_client_secret="fake-secret")
        self.provider=TikTok(s)
        self.client_factory=httpx.Client
    def transport(self,handler):
        transport=self.httpx.MockTransport(handler)
        return patch("publisher.tiktok.httpx.Client",side_effect=lambda **kw:self.client_factory(transport=transport,**kw))
    def test_exact_provider_paths_and_payload(self):
        import json
        def handler(req):
            self.requests.append(req)
            if req.url.path.endswith("creator_info/query/"):
                return self.httpx.Response(200,json={"error":{"code":"ok"},"data":{"creator_username":"demo","creator_nickname":"Demo Creator","privacy_level_options":["PUBLIC_TO_EVERYONE","SELF_ONLY"],"max_video_post_duration_sec":180,"comment_disabled":False,"duet_disabled":True,"stitch_disabled":True}})
            if req.url.path.endswith("video/init/"):
                body=json.loads(req.content)
                self.assertEqual(body["source_info"],{"source":"PULL_FROM_URL","video_url":"https://publisher.example/media/fake.mp4"})
                self.assertEqual(body["post_info"]["privacy_level"],"SELF_ONLY")
                self.assertEqual(body["post_info"]["title"],"Example")
                self.assertTrue(body["post_info"]["is_aigc"])
                self.assertTrue(body["post_info"]["disable_duet"])
                return self.httpx.Response(200,json={"error":{"code":"ok"},"data":{"publish_id":"mock"}})
            if req.url.path.endswith("status/fetch/"):
                return self.httpx.Response(200,json={"error":{"code":"ok"},"data":{"status":"PUBLISH_COMPLETE"}})
            if req.url.path.endswith("oauth/token/"):
                self.assertEqual(parse_qs(req.content.decode())["redirect_uri"],["https://publisher.example/oauth/tiktok/callback"])
                return self.httpx.Response(200,json={"access_token":"fake-access"})
            raise AssertionError(req.url.path)
        with self.transport(handler):
            self.assertEqual(self.provider.exchange("fake-code")["access_token"],"fake-access")
            self.assertEqual(self.provider.creator("fake-access")["privacy_level_options"],["SELF_ONLY"])
            post={"caption":"Example","privacy_level":"SELF_ONLY","allow_comment":False,"allow_duet":False,"allow_stitch":False,"brand_content":False,"brand_organic":False,"is_aigc":True,"video_cover_timestamp_ms":None}
            self.assertEqual(self.provider.initialize("fake-access",post,"https://publisher.example/media/fake.mp4"),"mock")
            self.assertEqual(self.provider.status("fake-access","mock")["status"],"PUBLISH_COMPLETE")
        self.assertEqual([x.url.path for x in self.requests],["/v2/oauth/token/","/v2/post/publish/creator_info/query/","/v2/post/publish/video/init/","/v2/post/publish/status/fetch/"])
    def test_malformed_write_response_is_ambiguous(self):
        with self.transport(lambda request:self.httpx.Response(200,json=["bad"])):
            with self.assertRaises(TikTokError) as caught:self.provider._call("post/publish/video/init/",write=True)
            self.assertTrue(caught.exception.ambiguous)
