import sqlite3, time, secrets, hashlib, hmac
from contextlib import contextmanager
from pathlib import Path
from cryptography.fernet import Fernet
from threading import BoundedSemaphore
from fastapi import HTTPException

def now(): return int(time.time())
def token(): return secrets.token_urlsafe(32)
def digest(value): return hashlib.sha256(value.encode()).hexdigest()
def compare(a,b): return hmac.compare_digest(a.encode("utf-8"),b.encode("utf-8"))
_hash_slots=BoundedSemaphore(2)

def password_hash(password):
    salt=secrets.token_bytes(16)
    with _hash_slots:
        value=hashlib.scrypt(password.encode(),salt=salt,n=2**15,r=8,p=3,dklen=32,maxmem=64*1024*1024)
    return salt.hex()+":"+value.hex()

def password_verify(password,stored):
    try:
        salt,val=stored.split(":")
        with _hash_slots:
            raw=hashlib.scrypt(password.encode(),salt=bytes.fromhex(salt),n=2**15,r=8,p=3,dklen=32,maxmem=64*1024*1024)
        return compare(raw.hex(),val)
    except (ValueError,TypeError):return False

SCHEMA="""
CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY,email TEXT NOT NULL UNIQUE,password TEXT NOT NULL,created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY,user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,csrf TEXT NOT NULL,expires_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS api_tokens(id TEXT PRIMARY KEY,user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,name TEXT NOT NULL,token_hash TEXT NOT NULL UNIQUE,created_at INTEGER NOT NULL,expires_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS rate_limits(bucket TEXT PRIMARY KEY,window INTEGER NOT NULL,count INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS oauth_states(state_hash TEXT PRIMARY KEY,user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,session_hash TEXT NOT NULL,expires_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS accounts(id TEXT PRIMARY KEY,user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,open_id TEXT NOT NULL UNIQUE,username TEXT NOT NULL,nickname TEXT NOT NULL,provider_mode TEXT NOT NULL,oauth_cipher BLOB NOT NULL,expires_at INTEGER NOT NULL,refresh_expires_at INTEGER NOT NULL,created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS posts(id TEXT PRIMARY KEY,user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,account_id TEXT NOT NULL,provider_mode TEXT NOT NULL,caption TEXT NOT NULL DEFAULT '',privacy_level TEXT NOT NULL DEFAULT '',is_aigc INTEGER NOT NULL DEFAULT 0,allow_comment INTEGER NOT NULL DEFAULT 0,allow_duet INTEGER NOT NULL DEFAULT 0,allow_stitch INTEGER NOT NULL DEFAULT 0,brand_organic INTEGER NOT NULL DEFAULT 0,brand_content INTEGER NOT NULL DEFAULT 0,video_cover_timestamp_ms INTEGER,video_hash TEXT NOT NULL,size_bytes INTEGER NOT NULL,duration_seconds REAL NOT NULL,created_at INTEGER NOT NULL,updated_at INTEGER NOT NULL,expires_at INTEGER NOT NULL,status TEXT NOT NULL,approval_expires_at INTEGER,approved_at INTEGER,approval_digest TEXT,submission_started_at INTEGER,publish_id TEXT,provider_status TEXT,provider_error TEXT,last_polled_at INTEGER,media_hash TEXT,media_expires_at INTEGER,video_deleted INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS posts_user ON posts(user_id, created_at);
CREATE INDEX IF NOT EXISTS posts_account ON posts(account_id,submission_started_at);
CREATE INDEX IF NOT EXISTS oauth_expiry ON oauth_states(expires_at);
"""
class Database:
    def __init__(self,settings):
        self.settings=settings
        self.root=Path(settings.data_dir).resolve()
        self.root.mkdir(parents=True,exist_ok=True,mode=0o700)
        self.media=self.root/"videos"; self.media.mkdir(exist_ok=True,mode=0o700)
        self.path=self.root/"publisher.sqlite3"
        self.path.touch(exist_ok=True,mode=0o600)
        self.cipher=Fernet(settings.fernet_key.encode() if settings.fernet_key else Fernet.generate_key())
        with self.connect() as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript(SCHEMA)
    @contextmanager
    def connect(self,write=False):
        c=sqlite3.connect(self.path,timeout=10,isolation_level=None)
        c.row_factory=sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("PRAGMA busy_timeout=10000")
        try:
            if write:c.execute("BEGIN IMMEDIATE")
            yield c
            if write:c.commit()
        except BaseException:
            if write:c.rollback()
            raise
        finally:c.close()
    def rate(self,key,limit,seconds):
        at=now()
        # Hash bucket inputs to avoid keeping raw client addresses or usernames.
        bucket=digest(key)
        with self.connect(write=True) as c:
            row=c.execute("SELECT window,count FROM rate_limits WHERE bucket=?",(bucket,)).fetchone()
            if row and row["window"]+seconds>at:
                if row["count"]>=limit: raise HTTPException(429,"Rate limit reached. Try later.")
                c.execute("UPDATE rate_limits SET count=count+1 WHERE bucket=?",(bucket,))
            else:
                c.execute("INSERT INTO rate_limits VALUES(?,?,1) ON CONFLICT(bucket) DO UPDATE SET window=excluded.window,count=1",(bucket,at))
    def path_for(self,post_id):
        # IDs are generated by the service; never use uploaded filenames.
        if len(post_id)!=32 or any(ch not in "0123456789abcdef" for ch in post_id):raise HTTPException(404,"Not found")
        path=self.media/(post_id+".mp4")
        if path.is_symlink() or path.resolve().parent!=self.media.resolve():raise HTTPException(404,"Not found")
        return path
