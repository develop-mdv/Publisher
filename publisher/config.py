from dataclasses import dataclass
from pathlib import Path
import os
from urllib.parse import urlsplit
from cryptography.fernet import Fernet

def flag(name, default=False):
    return os.getenv(name, str(default)).lower() in {"1","true","yes","on"}

def integer(name, default, low, high):
    value=int(os.getenv(name,str(default)))
    if not low <= value <= high:
        raise ValueError(f"{name} must be {low}–{high}")
    return value

@dataclass(frozen=True)
class Settings:
    mode: str = "demo"
    public_base_url: str = "http://127.0.0.1:8000"
    data_dir: Path = Path("data")
    fernet_key: str = ""
    tiktok_client_key: str = ""
    tiktok_client_secret: str = ""
    registration_open: bool = True
    production_approved: bool = False
    max_upload_bytes: int = 104857600
    max_user_storage_bytes: int = 536870912
    max_total_storage_bytes: int = 4294967296
    max_posts_per_day: int = 5
    max_users: int = 100
    max_drafts: int = 30
    session_seconds: int = 86400
    draft_ttl_seconds: int = 86400
    approval_seconds: int = 900
    media_ttl_seconds: int = 7200
    @property
    def secure_cookie(self): return self.public_base_url.startswith("https://")
    @property
    def origin(self):
        p=urlsplit(self.public_base_url)
        return f"{p.scheme}://{p.netloc}"
    @property
    def tiktok_configured(self):
        return self.mode=="demo" or bool(self.tiktok_client_key and self.tiktok_client_secret)
    @property
    def redirect_uri(self): return self.public_base_url.rstrip("/")+"/oauth/tiktok/callback"
    def validate(self):
        p=urlsplit(self.public_base_url)
        if p.scheme not in {"https","http"} or not p.hostname or p.username or p.password or p.query or p.fragment or p.path not in ("","/"):
            raise ValueError("PUBLISHER_PUBLIC_BASE_URL must be an origin, without path or credentials")
        if self.mode not in {"demo","sandbox","production"}: raise ValueError("Invalid PUBLISHER_MODE")
        if self.mode!="demo" and not self.secure_cookie: raise ValueError("HTTPS required for real TikTok modes")
        if self.mode!="demo" and not self.fernet_key: raise ValueError("PUBLISHER_FERNET_KEY required outside demo")
        if self.mode=="production" and not self.production_approved: raise ValueError("Production requires completed TikTok review and Direct Post audit; explicitly set PUBLISHER_PRODUCTION_APPROVED=true only after that")
        if self.fernet_key: Fernet(self.fernet_key.encode())
        if self.max_user_storage_bytes<self.max_upload_bytes or self.max_total_storage_bytes<self.max_user_storage_bytes: raise ValueError("Storage limits must be >= upload limit")
        return self

def load_settings():
    mode=os.getenv("PUBLISHER_MODE","demo").lower()
    return Settings(
        mode=mode,
        public_base_url=os.getenv("PUBLISHER_PUBLIC_BASE_URL","http://127.0.0.1:8000").rstrip("/"),
        data_dir=Path(os.getenv("PUBLISHER_DATA_DIR","data")),
        fernet_key=os.getenv("PUBLISHER_FERNET_KEY",""),
        tiktok_client_key=os.getenv("PUBLISHER_TIKTOK_CLIENT_KEY",""),
        tiktok_client_secret=os.getenv("PUBLISHER_TIKTOK_CLIENT_SECRET",""),
        registration_open=flag("PUBLISHER_REGISTRATION_OPEN", mode=="demo"),
        production_approved=flag("PUBLISHER_PRODUCTION_APPROVED"),
        max_upload_bytes=integer("PUBLISHER_MAX_UPLOAD_BYTES",104857600,1048576,1073741824),
        max_user_storage_bytes=integer("PUBLISHER_MAX_USER_STORAGE_BYTES",536870912,1048576,4294967296),
        max_total_storage_bytes=integer("PUBLISHER_MAX_TOTAL_STORAGE_BYTES",4294967296,1048576,1099511627776),
        max_posts_per_day=integer("PUBLISHER_MAX_POSTS_PER_DAY",5,1,15),
        max_users=integer("PUBLISHER_MAX_USERS",100,1,100000),
        max_drafts=integer("PUBLISHER_MAX_DRAFTS",30,1,1000),
        session_seconds=integer("PUBLISHER_SESSION_SECONDS",86400,3600,604800),
        draft_ttl_seconds=integer("PUBLISHER_DRAFT_TTL_SECONDS",86400,3600,604800),
        approval_seconds=integer("PUBLISHER_APPROVAL_SECONDS",900,60,3600),
        media_ttl_seconds=integer("PUBLISHER_MEDIA_TTL_SECONDS",7200,7200,86400)
    ).validate()
