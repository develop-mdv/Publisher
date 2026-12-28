from __future__ import annotations
import asyncio, json, os, re, secrets, hashlib, subprocess, math, uuid, logging
from pathlib import Path
from contextlib import asynccontextmanager
from fractions import Fraction
from threading import RLock, Lock
from fastapi import FastAPI, Request, Response, HTTPException, UploadFile, File, Form, Body
from fastapi.responses import FileResponse, RedirectResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.openapi.utils import get_openapi
from pydantic import BaseModel, Field, ConfigDict
from starlette.concurrency import run_in_threadpool
from .config import load_settings, Settings
from .db import Database, now, token, digest, compare, password_hash, password_verify
from .tiktok import TikTok, TikTokError

API="/api/v1"
COOKIE="publisher_session"
WEB=Path(__file__).resolve().parents[1]/"web"
PRIVACIES={"","SELF_ONLY","PUBLIC_TO_EVERYONE","MUTUAL_FOLLOW_FRIENDS","FOLLOWER_OF_CREATOR"}
BOOL_META=("is_aigc","allow_comment","allow_duet","allow_stitch","brand_organic","brand_content")
META=("caption","privacy_level",*BOOL_META,"video_cover_timestamp_ms")
POST_COLS=("id","account_id","caption","privacy_level",*BOOL_META,"video_cover_timestamp_ms","size_bytes","duration_seconds","created_at","updated_at","expires_at","status","approval_expires_at","publish_id","provider_status","provider_error","video_deleted")

class Credentials(BaseModel):
    model_config=ConfigDict(extra="forbid")
    email:str=Field(min_length=3,max_length=254)
    password:str=Field(min_length=1,max_length=128)
class TokenName(BaseModel):
    name:str=Field(min_length=1,max_length=80)
class PasswordConfirm(BaseModel):
    password:str=Field(min_length=1,max_length=128)
class Consent(BaseModel):
    model_config=ConfigDict(extra="forbid")
    consent:bool
class Metadata(BaseModel):
    model_config=ConfigDict(extra="forbid")
    caption:str|None=None
    privacy_level:str|None=None
    is_aigc:bool|None=None
    allow_comment:bool|None=None
    allow_duet:bool|None=None
    allow_stitch:bool|None=None
    brand_organic:bool|None=None
    brand_content:bool|None=None
    video_cover_timestamp_ms:int|None=None

def uid():return uuid.uuid4().hex

def invalid(message,status=400): raise HTTPException(status,message)
def normalize_email(email):
    email=email.strip().lower()
    if not re.fullmatch(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-z0-9.-]+\.[a-z]{2,63}",email):invalid("Enter a valid email address.")
    return email
def valid_password(value):
    if len(value)<12 or len(value.encode("utf-8"))>512:invalid("Password must contain 12–128 characters.")
def meta_valid(post):
    if len(post["caption"].encode("utf-16-le"))//2>2200:invalid("Caption max 2200 UTF-16 code units.")
    if post["privacy_level"] not in PRIVACIES:invalid("Invalid privacy level.")
    if post["brand_content"] and post["privacy_level"] and post["privacy_level"]!="PUBLIC_TO_EVERYONE":invalid("Paid partnership requires public visibility.")
    cover=post["video_cover_timestamp_ms"]
    if cover is not None and not 0<=cover<=int(post["duration_seconds"]*1000)-1:invalid("Choose a cover timestamp within the video.")
def creator_valid(post,creator,mode):
    meta_valid(post)
    if not post["privacy_level"] or post["privacy_level"] not in creator["privacy_level_options"]:invalid("Select a currently available privacy level.")
    if mode!="production" and post["privacy_level"]!="SELF_ONLY":invalid("This environment only allows private tests.")
    if post["duration_seconds"]>creator["max_video_post_duration_sec"]:invalid("Video exceeds this creator's duration limit.")
    for name in ("comment","duet","stitch"):
        if post["allow_"+name] and creator[name+"_disabled"]:invalid(f"{name.capitalize()} is disabled by TikTok for this creator.")
def approval_digest(post,creator):
    approved={k:post[k] for k in ("account_id","video_hash",*META,"provider_mode")}
    approved["creator_username"]=creator["username"]
    return hashlib.sha256(json.dumps(approved,sort_keys=True,ensure_ascii=False).encode()).hexdigest()

def validate_video(path):
    # Reject anything except actual MP4 containers and strictly limited streams.
    with path.open("rb") as f:
        header=f.read(12)
    if len(header)<12 or header[4:8]!=b"ftyp":invalid("Only MP4 video files are accepted.",422)
    try:
        p=subprocess.run(["ffprobe","-v","error","-protocol_whitelist","file,pipe","-format_whitelist","mov,mp4,m4a,3gp,3g2,mj2",
             "-show_entries","format=format_name,duration:stream=codec_type,codec_name,width,height,avg_frame_rate",
             "-of","json",str(path)],capture_output=True,timeout=20,check=True)
        data=json.loads(p.stdout)
        streams=data["streams"]; video=[s for s in streams if s["codec_type"]=="video"]
        if len(video)!=1 or len([s for s in streams if s["codec_type"]=="audio"])>1:raise ValueError()
        if any(s["codec_type"] not in ("audio","video") for s in streams):raise ValueError()
        v=video[0]; duration=float(data["format"]["duration"]); fps=float(Fraction(v["avg_frame_rate"]))
        if ("mp4" not in data["format"]["format_name"] or v["codec_name"] not in {"h264","hevc"}
            or not math.isfinite(duration) or not 1<=duration<=600 or not 23<=fps<=60
            or not 360<=int(v["width"])<=4096 or not 360<=int(v["height"])<=4096):raise ValueError()
        return duration
    except FileNotFoundError:invalid("Video validator unavailable; contact administrator.",503)
    except (subprocess.SubprocessError,ValueError,TypeError,KeyError,ZeroDivisionError):invalid("Invalid MP4. Use H.264/H.265, 23–60 fps, 360–4096 px, 1–600 seconds.",422)

class BodyLimit:
    """Bound streamed request bytes before multipart spooling, including chunked requests."""
    def __init__(self, app, limit):
        self.app=app;self.limit=limit
    async def __call__(self, scope, receive, send):
        if scope["type"]!="http":return await self.app(scope,receive,send)
        headers=dict(scope.get("headers",[]))
        # Never accept GET request bodies; small limits for JSON and credentials.
        limit=self.limit+65536 if scope["method"]=="POST" and scope["path"]==API+"/posts" else 65536
        if b"content-length" in headers:
            try:bad=int(headers[b"content-length"])>limit or int(headers[b"content-length"])<0
            except ValueError:bad=True
            if bad:
                return await JSONResponse({"detail":"Request body too large."},413)(scope,receive,send)
        total=0
        async def limited_receive():
            nonlocal total
            message=await receive()
            total+=len(message.get("body",b""))
            if total>limit:raise HTTPException(413,"Request body too large.")
            return message
        await self.app(scope,limited_receive,send)

def create_app(settings:Settings|None=None,provider=None):
    s=(settings or load_settings()).validate(); db=Database(s); tt=provider or TikTok(s)
    # Serialize account refresh/revoke/init to avoid rotating-token races and concurrent submit.
    provider_lock=RLock(); upload_lock=Lock()
    dummy_password=password_hash(secrets.token_hex(16))

    def cleanup():
        at=now()
        with upload_lock,db.connect(write=True) as c:
            c.execute("DELETE FROM sessions WHERE expires_at<=?",(at,))
            c.execute("DELETE FROM api_tokens WHERE expires_at<=?",(at,))
            c.execute("DELETE FROM oauth_states WHERE expires_at<=?",(at,))
            c.execute("DELETE FROM rate_limits WHERE window<?",(at-86400,))
            c.execute("UPDATE posts SET status='draft',approval_digest=NULL,approval_expires_at=NULL,approved_at=NULL WHERE status='approved' AND approval_expires_at<=? AND expires_at>?",(at,at))
            # Interrupted or timed out init must never be resubmitted without knowing provider outcome.
            c.execute("UPDATE posts SET status='unknown',provider_error='submission_interrupted' WHERE status='submitting' AND submission_started_at<?",(at-300,))
            c.execute("UPDATE posts SET status='expired' WHERE status IN ('draft','approved') AND expires_at<=?",(at,))
            for row in c.execute("""SELECT id FROM posts WHERE video_deleted=0 AND
               (status='expired' OR (status IN ('published','failed','simulated') AND updated_at<?)
               OR (status IN ('unknown','processing','submitting') AND media_expires_at IS NOT NULL AND media_expires_at<=?))""",(at-3600,at)).fetchall():
                try:db.path_for(row["id"]).unlink(missing_ok=True)
                except OSError:continue
                c.execute("UPDATE posts SET video_deleted=1,media_hash=NULL WHERE id=?",(row["id"],))
            # Recover files orphaned by interrupted upload/transaction or deletion, only generated names.
            known={x[0] for x in c.execute("SELECT id FROM posts WHERE video_deleted=0")}
            for file in db.media.iterdir():
                if file.is_file() and re.fullmatch("[0-9a-f]{32}\\.mp4",file.name) and file.stem not in known and at-file.stat().st_mtime>300:
                    try:file.unlink()
                    except OSError:pass

    @asynccontextmanager
    async def lifespan(app):
        await run_in_threadpool(cleanup)
        async def loop():
            while True:
                await asyncio.sleep(60)
                try:await run_in_threadpool(cleanup)
                except Exception:logging.getLogger(__name__).exception("Periodic cleanup failed")
        task=asyncio.create_task(loop())
        yield
        task.cancel()
        try:await task
        except asyncio.CancelledError:pass

    app=FastAPI(title="Secret Site",version="0.1.0",docs_url=None,redoc_url=None,openapi_url="/api/openapi.json",lifespan=lifespan)
    app.state.settings=s; app.state.db=db; app.state.provider=tt
    app.add_middleware(BodyLimit,limit=s.max_upload_bytes)
    @app.middleware("http")
    async def headers(request:Request,call_next):
        # Only configured same-origin site can cause browser mutations. No CORS allowlist.
        origin=request.headers.get("origin")
        if request.method not in {"GET","HEAD","OPTIONS"} and (origin and origin!=s.origin or request.headers.get("sec-fetch-site")=="cross-site"):
            return JSONResponse({"detail":"Cross-origin mutation denied."},403)
        # Do not let anonymous or already-limited clients spool multipart video bodies.
        if request.method=="POST" and request.url.path==API+"/posts":
            try:
                uploader=await run_in_threadpool(auth,request,mutation=True)
                await run_in_threadpool(db.rate,"upload:"+uploader["id"],20,3600)
            except HTTPException as exc:
                return JSONResponse({"detail":exc.detail},exc.status_code,headers={"Cache-Control":"no-store"})
        response=await call_next(request)
        response.headers["X-Content-Type-Options"]="nosniff"
        response.headers["Referrer-Policy"]="no-referrer"
        response.headers["X-Frame-Options"]="DENY"
        response.headers["Permissions-Policy"]="camera=(), microphone=(), geolocation=()"
        response.headers["Content-Security-Policy"]="default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; media-src 'self' blob:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
        if request.url.path.startswith(("/api/","/oauth/","/media/")):response.headers["Cache-Control"]="no-store"
        if s.secure_cookie:response.headers["Strict-Transport-Security"]="max-age=31536000"
        return response

    def browser_session(request):
        raw=request.cookies.get(COOKIE,"")
        if not raw:return None
        with db.connect() as c:
            row=c.execute("SELECT u.id,u.email,s.csrf,s.token_hash FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=? AND s.expires_at>?",(digest(raw),now())).fetchone()
        return dict(row) if row else None

    def auth(request:Request,*,browser=False,mutation=False):
        bearer=request.headers.get("authorization","")
        if bearer:
            if browser:invalid("Requires a browser session.",403)
            raw=bearer.removeprefix("Bearer ")
            if not bearer.startswith("Bearer ") or not raw.startswith("pub_"):invalid("Invalid API token.",401)
            with db.connect() as c:
                row=c.execute("SELECT u.id,u.email FROM api_tokens t JOIN users u ON u.id=t.user_id WHERE t.token_hash=? AND t.expires_at>?",(digest(raw),now())).fetchone()
            if not row:invalid("Invalid or expired API token.",401)
            return dict(row,kind="api")
        row=browser_session(request)
        if not row:invalid("Sign in first.",401)
        if mutation and not compare(request.headers.get("X-CSRF-Token",""),row["csrf"]):invalid("Invalid CSRF token.",403)
        return dict(row,kind="browser")

    def login_session(response, user, request):
        raw=token(); csrf=token(); at=now()
        previous=request.cookies.get(COOKIE)
        with db.connect(write=True) as c:
            if previous:c.execute("DELETE FROM sessions WHERE token_hash=?",(digest(previous),))
            # One session per sign-in, limit concurrent sessions per user to 20.
            c.execute("DELETE FROM sessions WHERE user_id=? AND rowid NOT IN (SELECT rowid FROM sessions WHERE user_id=? ORDER BY expires_at DESC,rowid DESC LIMIT 19)",(user["id"],user["id"]))
            c.execute("INSERT INTO sessions VALUES(?,?,?,?)",(digest(raw),user["id"],csrf,at+s.session_seconds))
        response.set_cookie(COOKIE,raw,httponly=True,secure=s.secure_cookie,samesite="lax",max_age=s.session_seconds,path="/")
        return {"user":{"id":user["id"],"email":user["email"]},"csrf_token":csrf}

    def owned_account(user_id,account_id):
        with db.connect() as c:
            row=c.execute("SELECT * FROM accounts WHERE id=? AND user_id=?",(account_id,user_id)).fetchone()
        if not row:invalid("Account not found.",404)
        if row["provider_mode"]!=s.mode:invalid("Reconnect your account in this environment.",409)
        return dict(row)
    def owned_post(user_id,post_id):
        with db.connect() as c:
            row=c.execute("SELECT * FROM posts WHERE id=? AND user_id=?",(post_id,user_id)).fetchone()
        if not row:invalid("Post not found.",404)
        return dict(row)
    def present(post):
        out={k:post[k] for k in POST_COLS}
        for k in (*BOOL_META,"video_deleted"):out[k]=bool(out[k])
        return out
    def review_url(post_id):return s.public_base_url.rstrip("/")+"/app?post="+post_id
    def provider_failure(exc):
        invalid("TikTok: "+exc.code,503 if exc.ambiguous or exc.code in ("provider_unavailable","network_or_invalid_response") else 409)

    def decode_oauth(row):
        try:return json.loads(db.cipher.decrypt(bytes(row["oauth_cipher"])))
        except Exception:invalid("Authorization store unavailable; reconnect account.",409)
    def oauth_values(data):
        try:
            if not all(isinstance(data[k],str) and data[k] for k in ("open_id","access_token","refresh_token","scope")):raise ValueError()
            if "video.publish" not in data["scope"].split(","):raise ValueError()
            expiry=now()+int(data["expires_in"]); refresh_exp=now()+int(data["refresh_expires_in"])
            if expiry<=now() or refresh_exp<=now():raise ValueError()
            cipher=db.cipher.encrypt(json.dumps({"access_token":data["access_token"],"refresh_token":data["refresh_token"]}).encode())
            return cipher,expiry,refresh_exp
        except (ValueError,TypeError,KeyError):raise TikTokError("incomplete_authorization") from None
    def access(user,account_id):
        row=owned_account(user,account_id)
        if s.mode=="demo":return "demo"
        vals=decode_oauth(row)
        if row["expires_at"]>now()+300:return vals["access_token"]
        if row["refresh_expires_at"]<=now():invalid("TikTok authorization expired; reconnect.",409)
        updated=tt.refresh(vals["refresh_token"])
        if updated.get("open_id")!=row["open_id"]:invalid("TikTok account changed; reconnect.",409)
        cipher,exp,r_exp=oauth_values(updated)
        with db.connect(write=True) as c:
            c.execute("UPDATE accounts SET oauth_cipher=?,expires_at=?,refresh_expires_at=? WHERE id=? AND user_id=?",(cipher,exp,r_exp,account_id,user))
        return updated["access_token"]
    def creator_info(user,account_id):
        row=owned_account(user,account_id)
        if s.mode=="demo":return {"username":row["username"],"nickname":row["nickname"],"privacy_level_options":["SELF_ONLY"],"max_video_post_duration_sec":180,"comment_disabled":False,"duet_disabled":True,"stitch_disabled":True,"simulated":True}
        db.rate("creator:"+account_id,18,60)
        try:
            with provider_lock:
                return tt.creator(access(user,account_id))
        except TikTokError as exc:provider_failure(exc)
    def expire_approval(user,post_id):
        with db.connect(write=True) as c:
            c.execute("UPDATE posts SET status='draft',approval_digest=NULL,approval_expires_at=NULL,approved_at=NULL WHERE user_id=? AND id=? AND status='approved' AND approval_expires_at<=? AND expires_at>?",(user,post_id,now(),now()))
            c.execute("UPDATE posts SET status='expired' WHERE user_id=? AND id=? AND status IN ('draft','approved') AND expires_at<=?",(user,post_id,now()))

    @app.get("/api/docs",include_in_schema=False)
    def local_api_docs():return RedirectResponse("/docs",status_code=307)

    @app.get("/healthz")
    def health():return {"ok":True,"mode":s.mode}
    @app.get(API+"/config")
    def config():
        return {"mode":s.mode,"registration_open":s.registration_open,"tiktok_configured":s.tiktok_configured,"public_base_url":s.public_base_url,"max_upload_bytes":s.max_upload_bytes}
    @app.post(API+"/auth/register",status_code=201)
    def register(data:Credentials,request:Request,response:Response):
        if not s.registration_open:invalid("Registration currently closed.",403)
        db.rate("register:"+str(request.client.host if request.client else "unknown"),5,3600)
        email=normalize_email(data.email);valid_password(data.password)
        hashed=password_hash(data.password); user={"id":uid(),"email":email}
        with db.connect(write=True) as c:
            if c.execute("SELECT COUNT(*) FROM users").fetchone()[0]>=s.max_users:invalid("Registration capacity reached.",403)
            if c.execute("SELECT 1 FROM users WHERE email=?",(email,)).fetchone():invalid("Account could not be created.",409)
            c.execute("INSERT INTO users VALUES(?,?,?,?)",(user["id"],email,hashed,now()))
        return login_session(response,user,request)
    @app.post(API+"/auth/login")
    def login(data:Credentials,request:Request,response:Response):
        email=normalize_email(data.email)
        db.rate("login-ip:"+str(request.client.host if request.client else "unknown"),30,900)
        db.rate("login-account:"+email,10,900)
        with db.connect() as c:row=c.execute("SELECT * FROM users WHERE email=?",(email,)).fetchone()
        valid=password_verify(data.password,row["password"] if row else dummy_password)
        if not valid or not row:invalid("Invalid email or password.",401)
        return login_session(response,row,request)
    @app.get(API+"/auth/me")
    def me(request:Request):
        a=auth(request)
        return {"user":{"id":a["id"],"email":a["email"]},"csrf_token":a.get("csrf")}
    @app.post(API+"/auth/logout")
    def logout(request:Request,response:Response):
        user=auth(request,browser=True,mutation=True)
        with db.connect(write=True) as c:
            c.execute("DELETE FROM sessions WHERE token_hash=?",(user["token_hash"],))
            c.execute("DELETE FROM oauth_states WHERE session_hash=?",(user["token_hash"],))
        response.delete_cookie(COOKIE,path="/",secure=s.secure_cookie,httponly=True,samesite="lax")
        return {"ok":True}
    @app.delete(API+"/auth/account")
    def delete_account(data:PasswordConfirm,request:Request,response:Response):
        user=auth(request,browser=True,mutation=True);user_id=user["id"]
        db.rate("delete:"+user_id,3,300)
        with provider_lock,upload_lock:
            with db.connect() as c:
                row=c.execute("SELECT password FROM users WHERE id=?",(user_id,)).fetchone()
                accounts=[dict(x) for x in c.execute("SELECT * FROM accounts WHERE user_id=?",(user_id,))]
            if not row or not password_verify(data.password,row["password"]):invalid("Invalid password.",403)
            revoke_failed=False
            if s.mode!="demo":
                for acc in accounts:
                    if acc["provider_mode"]!=s.mode:revoke_failed=True;continue
                    try:tt.revoke(access(user_id,acc["id"]))
                    except (TikTokError,HTTPException):revoke_failed=True
            with db.connect(write=True) as c:
                posts=[x[0] for x in c.execute("SELECT id FROM posts WHERE user_id=?",(user_id,))]
                c.execute("DELETE FROM users WHERE id=?",(user_id,))
            for post_id in posts:
                try:db.path_for(post_id).unlink(missing_ok=True)
                except OSError:pass
        response.delete_cookie(COOKIE,path="/",secure=s.secure_cookie,httponly=True,samesite="lax")
        return {"ok":True,"provider_revoke_failed":revoke_failed,"message":"Local account deleted. Published TikTok videos remain on TikTok; revoke any remaining connection in your TikTok settings."}
    @app.get(API+"/tokens")
    def tokens(request:Request):
        a=auth(request,browser=True)
        with db.connect() as c:
            return {"tokens":[dict(x) for x in c.execute("SELECT id,name,created_at,expires_at FROM api_tokens WHERE user_id=? AND expires_at>? ORDER BY created_at DESC",(a["id"],now()))]}
    @app.post(API+"/tokens",status_code=201)
    def issue_token(data:TokenName,request:Request):
        a=auth(request,browser=True,mutation=True)
        db.rate("token:"+a["id"],10,3600)
        raw="pub_"+token(); at=now(); record={"id":uid(),"name":data.name.strip(),"created_at":at,"expires_at":at+90*86400}
        if not record["name"]:invalid("Name required.")
        with db.connect(write=True) as c:
            if c.execute("SELECT COUNT(*) FROM api_tokens WHERE user_id=? AND expires_at>?",(a["id"],at)).fetchone()[0]>=20:invalid("Token limit reached.")
            c.execute("INSERT INTO api_tokens VALUES(?,?,?,?,?,?)",(record["id"],a["id"],record["name"],digest(raw),at,record["expires_at"]))
        return {**record,"token":raw}
    @app.delete(API+"/tokens/{token_id}")
    def revoke_token(token_id:str,request:Request):
        a=auth(request,browser=True,mutation=True)
        with db.connect(write=True) as c:changed=c.execute("DELETE FROM api_tokens WHERE user_id=? AND id=?",(a["id"],token_id)).rowcount
        if not changed:invalid("Token not found.",404)
        return {"ok":True}
    @app.get(API+"/tiktok/accounts")
    def list_accounts(request:Request):
        a=auth(request)
        with db.connect() as c:
            rows=c.execute("SELECT id,username,nickname FROM accounts WHERE user_id=? AND provider_mode=? ORDER BY created_at",(a["id"],s.mode)).fetchall()
        return {"accounts":[dict(x) for x in rows]}
    @app.post(API+"/tiktok/connect")
    def connect(request:Request):
        a=auth(request,browser=True,mutation=True)
        db.rate("connect:"+a["id"],10,600)
        if not s.tiktok_configured:invalid("TikTok credentials are not configured.",503)
        if s.mode=="demo":
            with db.connect(write=True) as c:
                c.execute("INSERT OR IGNORE INTO accounts VALUES(?,?,?,?,?,?,?,?,?,?)",(uid(),a["id"],"demo:"+a["id"],"demo_creator","Demo Creator (local simulation)",s.mode,b"demo",0,0,now()))
            return {"url":s.public_base_url+"/app?connected=demo"}
        state=token()
        with db.connect(write=True) as c:
            if c.execute("SELECT COUNT(*) FROM accounts WHERE user_id=?",(a["id"],)).fetchone()[0]>=10:invalid("Account connection limit reached.")
            c.execute("INSERT INTO oauth_states VALUES(?,?,?,?)",(digest(state),a["id"],a["token_hash"],now()+600))
        return {"url":tt.authorize_url(state)}
    @app.get("/oauth/tiktok/callback",include_in_schema=False)
    def callback(request:Request,state:str="",code:str="",error:str=""):
        if s.mode=="demo":invalid("No TikTok OAuth in demo mode.",404)
        a=browser_session(request)
        if not a or not state or len(state)>128 or len(code)>2048:invalid("Invalid or expired OAuth state.",403)
        with db.connect(write=True) as c:
            row=c.execute("SELECT * FROM oauth_states WHERE state_hash=? AND user_id=? AND session_hash=? AND expires_at>?",(digest(state),a["id"],a["token_hash"],now())).fetchone()
            if not row:invalid("Invalid or expired OAuth state.",403)
            c.execute("DELETE FROM oauth_states WHERE state_hash=?",(digest(state),))
        if error or not code:return RedirectResponse("/app?oauth=denied",status_code=303)
        try:
            with provider_lock:
                data=tt.exchange(code)
                cipher,exp,r_exp=oauth_values(data)
                creator=tt.creator(data["access_token"])
                with db.connect(write=True) as c:
                    old=c.execute("SELECT user_id,id FROM accounts WHERE open_id=?",(data["open_id"],)).fetchone()
                    if old and old["user_id"]!=a["id"]:return RedirectResponse("/app?oauth=account_already_connected",status_code=303)
                    if old:
                        c.execute("UPDATE accounts SET username=?,nickname=?,provider_mode=?,oauth_cipher=?,expires_at=?,refresh_expires_at=? WHERE id=?",(creator["username"],creator["nickname"],s.mode,cipher,exp,r_exp,old["id"]))
                    else:c.execute("INSERT INTO accounts VALUES(?,?,?,?,?,?,?,?,?,?)",(uid(),a["id"],data["open_id"],creator["username"],creator["nickname"],s.mode,cipher,exp,r_exp,now()))
        except TikTokError:return RedirectResponse("/app?oauth=failed",status_code=303)
        return RedirectResponse("/app?connected=tiktok",status_code=303)
    @app.get(API+"/tiktok/accounts/{account_id}/creator")
    def creator(account_id:str,request:Request):
        a=auth(request);return {"creator":creator_info(a["id"],account_id)}
    @app.delete(API+"/tiktok/accounts/{account_id}")
    def disconnect(account_id:str,request:Request):
        a=auth(request,browser=True,mutation=True)
        with provider_lock:
            owned_account(a["id"],account_id)
            revoke_failed=False
            if s.mode!="demo":
                try:tt.revoke(access(a["id"],account_id))
                except (TikTokError,HTTPException):revoke_failed=True
            with db.connect(write=True) as c:
                c.execute("DELETE FROM accounts WHERE user_id=? AND id=?",(a["id"],account_id))
                c.execute("UPDATE posts SET status='draft',approval_digest=NULL,approval_expires_at=NULL WHERE user_id=? AND account_id=? AND status='approved'",(a["id"],account_id))
        return {"ok":True,"provider_revoke_failed":revoke_failed}
    @app.get(API+"/posts")
    def list_posts(request:Request):
        a=auth(request)
        with db.connect() as c:
            rows=c.execute("SELECT * FROM posts WHERE user_id=? ORDER BY created_at DESC,id DESC LIMIT 100",(a["id"],)).fetchall()
        return {"posts":[present(x) for x in rows]}
    @app.post(API+"/posts",status_code=201)
    def create_post(request:Request, video:UploadFile=File(...),account_id:str=Form(...),caption:str=Form(""),privacy_level:str=Form(""),
                    is_aigc:bool=Form(False),allow_comment:bool=Form(False),allow_duet:bool=Form(False),allow_stitch:bool=Form(False),brand_organic:bool=Form(False),brand_content:bool=Form(False),video_cover_timestamp_ms:int|None=Form(None)):
        a=auth(request,mutation=True)
        owned_account(a["id"],account_id)
        if not upload_lock.acquire(blocking=False):invalid("Media storage busy. Try again shortly.",429)
        ident=uid();path=db.path_for(ident)
        try:
            with db.connect() as c:
                if c.execute("SELECT COUNT(*) FROM posts WHERE user_id=? AND status IN ('draft','approved')",(a["id"],)).fetchone()[0]>=s.max_drafts:invalid("Draft limit reached.",409)
                user_used=c.execute("SELECT COALESCE(SUM(size_bytes),0) FROM posts WHERE user_id=? AND video_deleted=0",(a["id"],)).fetchone()[0]
                total_used=c.execute("SELECT COALESCE(SUM(size_bytes),0) FROM posts WHERE video_deleted=0").fetchone()[0]
            max_size=min(s.max_upload_bytes,s.max_user_storage_bytes-user_used,s.max_total_storage_bytes-total_used)
            if max_size<=0:invalid("Storage quota exhausted.",413)
            n=0;h=hashlib.sha256()
            with path.open("xb") as f:
                while chunk:=video.file.read(1024*1024):
                    n+=len(chunk)
                    if n>max_size:invalid("File exceeds upload/storage quota.",413)
                    h.update(chunk);f.write(chunk)
            duration=validate_video(path)
            post={"id":ident,"user_id":a["id"],"account_id":account_id,"provider_mode":s.mode,"caption":caption,
                 "privacy_level":privacy_level,"is_aigc":int(is_aigc),"allow_comment":int(allow_comment),"allow_duet":int(allow_duet),"allow_stitch":int(allow_stitch),"brand_organic":int(brand_organic),"brand_content":int(brand_content),"video_cover_timestamp_ms":video_cover_timestamp_ms,
                 "video_hash":h.hexdigest(),"size_bytes":n,"duration_seconds":duration,"created_at":now(),"updated_at":now(),"expires_at":now()+s.draft_ttl_seconds,"status":"draft"}
            meta_valid(post)
            if s.mode!="production" and privacy_level not in ("","SELF_ONLY"):invalid("This environment only allows private tests.")
            with db.connect(write=True) as c:
                c.execute("INSERT INTO posts("+",".join(post)+") VALUES("+",".join("?" for _ in post)+")",tuple(post.values()))
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        finally:
            video.file.close();upload_lock.release()
        return {"post":present(owned_post(a["id"],ident)),"review_url":review_url(ident)}
    @app.get(API+"/posts/{post_id}")
    def get_post(post_id:str,request:Request):
        a=auth(request);expire_approval(a["id"],post_id)
        return {"post":present(owned_post(a["id"],post_id)),"review_url":review_url(post_id)}
    @app.patch(API+"/posts/{post_id}")
    def edit_post(post_id:str,data:Metadata,request:Request):
        a=auth(request,mutation=True);expire_approval(a["id"],post_id)
        change=data.model_dump(exclude_unset=True)
        if any(value is None for key,value in change.items() if key!="video_cover_timestamp_ms"):invalid("Metadata cannot be null.")
        with db.connect(write=True) as c:
            row=c.execute("SELECT * FROM posts WHERE user_id=? AND id=?",(a["id"],post_id)).fetchone()
            if not row:invalid("Post not found.",404)
            if row["status"]!="draft":invalid("Only drafts can be edited. Revoke approval before editing.",409)
            post=dict(row)|change
            meta_valid(post)
            if s.mode!="production" and post["privacy_level"] not in ("","SELF_ONLY"):invalid("This environment only allows private tests.")
            if change:
                c.execute("UPDATE posts SET "+",".join(k+"=?" for k in change)+",updated_at=? WHERE id=? AND user_id=?",(*change.values(),now(),post_id,a["id"]))
        return {"post":present(owned_post(a["id"],post_id))}
    @app.get(API+"/posts/{post_id}/video")
    @app.head(API+"/posts/{post_id}/video",include_in_schema=False)
    def video_preview(post_id:str,request:Request):
        a=auth(request); post=owned_post(a["id"],post_id)
        file=db.path_for(post_id)
        if post["video_deleted"] or not file.is_file():invalid("Video no longer available.",404)
        return FileResponse(file,media_type="video/mp4",headers={"Cache-Control":"no-store"})
    @app.post(API+"/posts/{post_id}/approve")
    def approve(post_id:str,data:Consent,request:Request):
        a=auth(request,browser=True,mutation=True)
        if not data.consent:invalid("Explicit consent is required.",400)
        expire_approval(a["id"],post_id);post=owned_post(a["id"],post_id)
        if post["status"]!="draft" or post["provider_mode"]!=s.mode:invalid("Only current environment drafts may be approved.",409)
        ci=creator_info(a["id"],post["account_id"]);creator_valid(post,ci,s.mode)
        ad=approval_digest(post,ci); at=now()
        with db.connect(write=True) as c:
            current=c.execute("SELECT * FROM posts WHERE id=? AND user_id=?",(post_id,a["id"])).fetchone()
            if not current or current["status"]!="draft" or approval_digest(current,ci)!=ad or current["expires_at"]<=at:invalid("Draft changed. Review it again.",409)
            c.execute("UPDATE posts SET status='approved',approved_at=?,approval_expires_at=?,approval_digest=?,updated_at=? WHERE id=?",(at,at+s.approval_seconds,ad,at,post_id))
        return {"post":present(owned_post(a["id"],post_id))}
    @app.post(API+"/posts/{post_id}/revoke-approval")
    def revoke_approval(post_id:str,request:Request):
        a=auth(request,browser=True,mutation=True)
        with db.connect(write=True) as c:
            change=c.execute("UPDATE posts SET status='draft',approval_digest=NULL,approval_expires_at=NULL,approved_at=NULL,updated_at=? WHERE id=? AND user_id=? AND status='approved'",(now(),post_id,a["id"])).rowcount
        if not change:invalid("Approval not found or posting already started.",409)
        return {"post":present(owned_post(a["id"],post_id))}
    @app.post(API+"/posts/{post_id}/publish")
    def publish(post_id:str,request:Request):
        a=auth(request,mutation=True);expire_approval(a["id"],post_id)
        db.rate("publish:"+a["id"],6,60)
        post=owned_post(a["id"],post_id)
        if post["status"] not in ("draft","approved"):
            # Repeated calls return last state, never re-initialize a remote post.
            return {"post":present(post)}
        if post["status"]!="approved" or post["provider_mode"]!=s.mode:invalid("Human approval in browser required.",409)
        with provider_lock:
            ci=creator_info(a["id"],post["account_id"]);creator_valid(post,ci,s.mode)
            ad=approval_digest(post,ci)
            file=db.path_for(post_id)
            if not file.is_file():invalid("Video no longer available.",409)
            with file.open("rb") as f:
                actual=hashlib.file_digest(f,"sha256").hexdigest()
            if actual!=post["video_hash"]:invalid("Video changed after approval. Recreate draft.",409)
            if s.mode!="demo":
                try:access_token=access(a["id"],post["account_id"])
                except TikTokError as exc:provider_failure(exc)
            at=now();media_secret=token()
            with db.connect(write=True) as c:
                current=c.execute("SELECT * FROM posts WHERE id=? AND user_id=?",(post_id,a["id"])).fetchone()
                if not current:invalid("Post not found.",404)
                if current["status"]!="approved":
                    return {"post":present(current)}
                if not current["approval_expires_at"] or current["approval_expires_at"]<=at or current["approval_digest"]!=ad:invalid("Approval expired or creator changed. Review again.",409)
                if c.execute("SELECT COUNT(*) FROM posts WHERE account_id=? AND submission_started_at>?",(post["account_id"],at-86400)).fetchone()[0]>=s.max_posts_per_day:invalid("Daily posting limit reached.",429)
                if c.execute("SELECT COUNT(*) FROM posts WHERE user_id=? AND submission_started_at>?",(a["id"],at-86400)).fetchone()[0]>=s.max_posts_per_day:invalid("Daily posting limit reached.",429)
                c.execute("UPDATE posts SET status='submitting',submission_started_at=?,updated_at=?,media_hash=?,media_expires_at=? WHERE id=?",(at,at,digest(media_secret),at+s.media_ttl_seconds,post_id))
            if s.mode=="demo":
                with db.connect(write=True) as c:c.execute("UPDATE posts SET status='simulated',updated_at=?,provider_status='DEMO_SIMULATION',media_hash=NULL,media_expires_at=NULL WHERE id=?",(now(),post_id))
                return {"post":present(owned_post(a["id"],post_id))}
            url=s.public_base_url+"/media/"+post_id+"/"+media_secret+".mp4"
            try:
                publish_id=tt.initialize(access_token,post,url)
            except TikTokError as exc:
                with db.connect(write=True) as c:
                    c.execute("UPDATE posts SET status=?,provider_error=?,updated_at=?,media_hash=CASE WHEN ? THEN media_hash ELSE NULL END WHERE id=?",("unknown" if exc.ambiguous else "failed",exc.code,now(),int(exc.ambiguous),post_id))
                # Return the actual terminal/unknown state, never retry initialization.
                return {"post":present(owned_post(a["id"],post_id))}
            with db.connect(write=True) as c:c.execute("UPDATE posts SET status='processing',publish_id=?,provider_status='PROCESSING_DOWNLOAD',updated_at=? WHERE id=?",(publish_id,now(),post_id))
        return {"post":present(owned_post(a["id"],post_id))}
    @app.get(API+"/posts/{post_id}/status")
    def status(post_id:str,request:Request):
        a=auth(request);post=owned_post(a["id"],post_id)
        if post["status"]!="processing" or not post["publish_id"] or s.mode=="demo":return {"post":present(post)}
        with provider_lock:
            post=owned_post(a["id"],post_id)
            if post["status"]!="processing":return {"post":present(post)}
            at=now()
            if post["last_polled_at"] and at-post["last_polled_at"]<5:return {"post":present(post)}
            if post["provider_mode"]!=s.mode:invalid("Reconnect to original environment.",409)
            db.rate("status:"+post["account_id"],28,60)
            with db.connect(write=True) as c:c.execute("UPDATE posts SET last_polled_at=? WHERE id=?",(at,post_id))
            try: result=tt.status(access(a["id"],post["account_id"]),post["publish_id"])
            except TikTokError as exc:provider_failure(exc)
            provider_status=result.get("status")
            if provider_status not in ("PUBLISH_COMPLETE","FAILED","PROCESSING_DOWNLOAD","PROCESSING_UPLOAD"):
                invalid("Unexpected TikTok post status; check account manually.",409)
            state={"PUBLISH_COMPLETE":"published","FAILED":"failed"}.get(provider_status,"processing")
            reason=str(result.get("fail_reason",""))[:100] if state=="failed" else None
            if reason and not re.fullmatch(r"[a-z0-9_]+",reason):reason="provider_failure"
            with db.connect(write=True) as c:
                c.execute("UPDATE posts SET status=?,provider_status=?,provider_error=?,updated_at=?,media_hash=CASE WHEN ? THEN NULL ELSE media_hash END WHERE id=?",(state,provider_status,reason,at,int(state in ("published","failed")),post_id))
        return {"post":present(owned_post(a["id"],post_id))}
    @app.delete(API+"/posts/{post_id}")
    def delete_post(post_id:str,request:Request):
        a=auth(request,mutation=True);expire_approval(a["id"],post_id)
        with db.connect(write=True) as c:
            row=c.execute("SELECT status FROM posts WHERE user_id=? AND id=?",(a["id"],post_id)).fetchone()
            if not row:invalid("Post not found.",404)
            if row["status"] not in ("draft","expired"):invalid("Only drafts or expired posts may be deleted. Revoke approval first.",409)
            c.execute("DELETE FROM posts WHERE id=? AND user_id=?",(post_id,a["id"]))
        db.path_for(post_id).unlink(missing_ok=True)
        return {"ok":True}
    @app.get("/media/{post_id}/{media_secret}.mp4",include_in_schema=False)
    @app.head("/media/{post_id}/{media_secret}.mp4",include_in_schema=False)
    def tiktok_media(post_id:str,media_secret:str):
        if s.mode=="demo" or not re.fullmatch(r"[A-Za-z0-9_-]{43}",media_secret):invalid("Not found.",404)
        file=db.path_for(post_id)
        with db.connect() as c:
            post=c.execute("SELECT status,media_hash,media_expires_at,video_deleted FROM posts WHERE id=?",(post_id,)).fetchone()
        if not post or not post["media_hash"] or not compare(digest(media_secret),post["media_hash"]) or post["media_expires_at"]<=now() or post["video_deleted"] or post["status"] not in ("submitting","processing","unknown") or not file.is_file():invalid("Not found.",404)
        # Starlette FileResponse supports HEAD and range requests without redirects.
        return FileResponse(file,media_type="video/mp4",headers={"Cache-Control":"private, no-store","X-Robots-Tag":"noindex, nofollow"})
    if WEB.is_dir():
        app.mount("/static",StaticFiles(directory=WEB,follow_symlink=False),name="static")
    def page_handler(page):
        def serve():
            f=WEB/(page+".html")
            if not f.is_file():return JSONResponse({"message":"Secret Site backend ready","page":page},200)
            return FileResponse(f,media_type="text/html")
        return serve
    for route,name in (("/","index"),("/app","app"),("/terms","terms"),("/privacy","privacy"),("/docs","docs")):
        app.add_api_route(route,page_handler(name),methods=["GET"],include_in_schema=False)
    def api_schema():
        if app.openapi_schema:return app.openapi_schema
        schema=get_openapi(title=app.title,version=app.version,routes=app.routes,description="Draft preparation and human-approved publishing. API tokens never approve drafts or manage identity.")
        schema.setdefault("components",{}).setdefault("securitySchemes",{})["PublisherToken"]={"type":"http","scheme":"bearer","description":"Personal Secret Site API token (pub_...). Cannot approve or manage accounts."}
        for path,operations in schema["paths"].items():
            if path.startswith(API+"/posts") and not path.endswith(("/approve","/revoke-approval")) or path in (API+"/auth/me",API+"/tiktok/accounts") or path.endswith("/creator"):
                for method,op in operations.items():
                    if method in {"get","post","patch","delete"} and not (path==API+"/tiktok/accounts" and method!="get"):
                        op["security"]=[{"PublisherToken":[]}]
        app.openapi_schema=schema
        return schema
    app.openapi=api_schema
    return app

app=create_app()
