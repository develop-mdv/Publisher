from urllib.parse import urlencode
import httpx
from .db import now

class TikTokError(Exception):
    def __init__(self,code="provider_error",ambiguous=False):
        self.code=code
        self.ambiguous=ambiguous
        super().__init__(code)

class TikTok:
    BASE="https://open.tiktokapis.com/v2/"
    SCOPES="video.publish"
    def __init__(self,settings): self.settings=settings
    def authorize_url(self,state):
        return "https://www.tiktok.com/v2/auth/authorize/?"+urlencode({"client_key":self.settings.tiktok_client_key,"scope":self.SCOPES,"response_type":"code","redirect_uri":self.settings.redirect_uri,"state":state})
    def _call(self,path,*,access=None,form=None,payload=None,write=False):
        headers={"Accept":"application/json"}
        if access:headers["Authorization"]="Bearer "+access
        if form is None:headers["Content-Type"]="application/json; charset=UTF-8"
        try:
            with httpx.Client(timeout=httpx.Timeout(30,connect=10),follow_redirects=False,trust_env=False) as client:
                # Official fixed hosts only, no user-controlled request URL.
                r=client.post(self.BASE+path,headers=headers,data=form,json=payload)
            data=r.json() if r.content else {}
        except (httpx.HTTPError,ValueError):
            raise TikTokError("network_or_invalid_response",ambiguous=write) from None
        if not isinstance(data,dict):raise TikTokError("invalid_response",ambiguous=write)
        error=data.get("error")
        code=error.get("code") if isinstance(error,dict) else error
        if code is not None and not isinstance(code,str):raise TikTokError("invalid_response",ambiguous=write)
        if r.status_code>=500:
            raise TikTokError("provider_unavailable",ambiguous=write)
        if not r.is_success or code and code!="ok":
            # Never log or reveal user/provider tokens or raw responses.
            known={"reached_active_user_cap","spam_risk_too_many_posts","spam_risk_user_banned_from_posting","access_token_invalid","scope_not_authorized","rate_limit_exceeded","unaudited_client_can_only_post_to_private_accounts","url_ownership_unverified","invalid_params","invalid_grant","auth_removed"}
            raise TikTokError(code if code in known else "provider_rejected")
        value=data.get("data",data)
        if not isinstance(value,dict):raise TikTokError("invalid_response",ambiguous=write)
        return value
    def exchange(self,code):
        return self._call("oauth/token/",form={"client_key":self.settings.tiktok_client_key,"client_secret":self.settings.tiktok_client_secret,"code":code,"grant_type":"authorization_code","redirect_uri":self.settings.redirect_uri})
    def refresh(self,refresh_token):
        return self._call("oauth/token/",form={"client_key":self.settings.tiktok_client_key,"client_secret":self.settings.tiktok_client_secret,"refresh_token":refresh_token,"grant_type":"refresh_token"})
    def revoke(self,access):
        return self._call("oauth/revoke/",form={"client_key":self.settings.tiktok_client_key,"client_secret":self.settings.tiktok_client_secret,"token":access})
    def creator(self,access):
        raw=self._call("post/publish/creator_info/query/",access=access)
        allowed={"SELF_ONLY","PUBLIC_TO_EVERYONE","MUTUAL_FOLLOW_FRIENDS","FOLLOWER_OF_CREATOR"}
        try:
            if not isinstance(raw["privacy_level_options"],list) or not all(isinstance(x,str) for x in raw["privacy_level_options"]):raise ValueError()
            options=list(dict.fromkeys(x for x in raw["privacy_level_options"] if x in allowed))
            if self.settings.mode=="sandbox": options=[x for x in options if x=="SELF_ONLY"]
            out={"username":str(raw["creator_username"])[:150],"nickname":str(raw["creator_nickname"])[:150],
                 "privacy_level_options":options,"max_video_post_duration_sec":int(raw["max_video_post_duration_sec"])}
            if not out["username"] or not 1<=out["max_video_post_duration_sec"]<=600: raise ValueError()
            for field in ("comment_disabled","duet_disabled","stitch_disabled"):
                if not isinstance(raw.get(field),bool):raise ValueError()
                out[field]=raw[field]
            return out
        except (TypeError,KeyError,ValueError):raise TikTokError("invalid_creator_info") from None
    def initialize(self,access,post,url):
        info={"title":post["caption"],"privacy_level":post["privacy_level"],
          "disable_comment":not bool(post["allow_comment"]),"disable_duet":not bool(post["allow_duet"]),"disable_stitch":not bool(post["allow_stitch"]),
          "brand_content_toggle":bool(post["brand_content"]),"brand_organic_toggle":bool(post["brand_organic"]),"is_aigc":bool(post["is_aigc"])}
        if post["video_cover_timestamp_ms"] is not None:info["video_cover_timestamp_ms"]=post["video_cover_timestamp_ms"]
        result=self._call("post/publish/video/init/",access=access,payload={"post_info":info,"source_info":{"source":"PULL_FROM_URL","video_url":url}},write=True)
        if not isinstance(result.get("publish_id"),str) or not result["publish_id"]:raise TikTokError("missing_publish_id",ambiguous=True)
        return result["publish_id"]
    def status(self,access,publish_id):
        return self._call("post/publish/status/fetch/",access=access,payload={"publish_id":publish_id})
