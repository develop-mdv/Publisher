"""Publisher REST client: create drafts, review in browser, execute approved posts.

The client does not contact TikTok directly, does not authenticate browser sessions,
and has no endpoint or mechanism for granting publication consent.
"""

from __future__ import annotations

import os
import re
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import quote, urlsplit

import httpx


class PublisherError(RuntimeError):
    """Safe user-facing error; does not include credentials or raw response body."""


VALID_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}\Z")
METADATA_FIELDS = frozenset({
    "caption", "privacy_level", "is_aigc", "allow_comment", "allow_duet",
    "allow_stitch", "brand_organic", "brand_content", "video_cover_timestamp_ms",
})
BOOL_FIELDS = METADATA_FIELDS - {"caption", "privacy_level", "video_cover_timestamp_ms"}
LOOPBACK = {"localhost", "127.0.0.1", "::1"}


def _base_url(value: str) -> str:
    try:
        parsed = urlsplit(value.strip())
        hostname = (parsed.hostname or "").lower()
        _ = parsed.port
    except (ValueError, AttributeError) as exc:
        raise PublisherError("PUBLISHER_URL is invalid.") from exc
    if (not hostname or parsed.username is not None or parsed.password is not None
            or parsed.query or parsed.fragment or parsed.path not in {"", "/"}
            or parsed.scheme not in {"https", "http"}):
        raise PublisherError("PUBLISHER_URL must be an origin such as https://publisher.example.com, with no path or credentials.")
    if parsed.scheme != "https" and hostname not in LOOPBACK:
        raise PublisherError("Publisher API requires HTTPS except for localhost development.")
    if any(ord(c) < 33 for c in value.strip()):
        raise PublisherError("PUBLISHER_URL contains invalid whitespace.")
    return value.strip().rstrip("/")


def _id(value: str) -> str:
    if not isinstance(value, str) or not VALID_ID.fullmatch(value):
        raise PublisherError("Invalid object ID.")
    return quote(value, safe="")


def _metadata(fields: dict[str, Any]) -> dict[str, Any]:
    unknown = set(fields) - METADATA_FIELDS
    if unknown:
        raise PublisherError("Unsupported draft metadata field.")
    out: dict[str, Any] = {}
    for key, value in fields.items():
        if value is None:
            continue
        if key in BOOL_FIELDS and not isinstance(value, bool):
            raise PublisherError(f"{key} must be a boolean.")
        if key == "video_cover_timestamp_ms" and (not isinstance(value, int) or isinstance(value, bool) or value < 0):
            raise PublisherError("video_cover_timestamp_ms must be a nonnegative integer.")
        if key in {"caption", "privacy_level"} and not isinstance(value, str):
            raise PublisherError(f"{key} must be text.")
        out[key] = value
    return out


@dataclass(frozen=True, repr=False)
class Settings:
    url: str
    token: str

    @classmethod
    def from_env(cls) -> "Settings":
        return cls.validate(os.environ.get("PUBLISHER_URL", ""),
                            os.environ.get("PUBLISHER_API_TOKEN", ""))

    @classmethod
    def validate(cls, url: str, token: str) -> "Settings":
        base = _base_url(url)
        if (not token or len(token) > 1024 or any(ord(c) < 33 or ord(c) > 126 for c in token)):
            raise PublisherError("Set PUBLISHER_API_TOKEN to the API key generated in your Publisher account.")
        return cls(base, token)


class PublisherClient:
    def __init__(self, settings: Settings, *, transport: httpx.BaseTransport | None = None):
        # Never accept unvalidated Settings from callers or pass a bearer token
        # to a redirect/proxy configured silently by the local environment.
        self.settings = Settings.validate(settings.url, settings.token)
        self._http = httpx.Client(
            base_url=self.settings.url + "/api/v1/",
            headers={"Authorization": "Bearer " + self.settings.token, "Accept": "application/json"},
            timeout=httpx.Timeout(connect=10.0, read=90.0, write=180.0, pool=10.0),
            follow_redirects=False,
            trust_env=False,
            transport=transport,
        )

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> "PublisherClient":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def _request(self, method: str, route: str, *, action: str, **kwargs: Any) -> dict[str, Any]:
        try:
            rsp = self._http.request(method, route, **kwargs)
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            suffix = " Check the existing draft/status before attempting another publish; the outcome is uncertain." if action == "publish" else " Check the Publisher service and your connection."
            raise PublisherError(f"Publisher {action} could not be completed.{suffix}") from exc
        if not rsp.is_success:
            # Do not log response content; upstream errors could include private data.
            if rsp.status_code == 401:
                hint = " The API key may be invalid or revoked."
            elif rsp.status_code == 404:
                hint = " The requested object was not found or is not accessible."
            elif rsp.status_code == 409:
                hint = " Check the current post state or review in the browser; do not retry an uncertain publication."
            elif rsp.status_code == 413:
                hint = " The video exceeds the server's upload limit."
            else:
                hint = " Inspect the draft or account in the Publisher browser."
            if action == "publish" and rsp.status_code >= 500:
                hint += " Outcome is uncertain; check status before any action."
            raise PublisherError(f"Publisher {action} returned HTTP {rsp.status_code}.{hint}")
        try:
            data = rsp.json()
        except (ValueError, UnicodeError) as exc:
            suffix = " Check the existing draft/status; the outcome is uncertain." if action == "publish" else ""
            raise PublisherError(f"Publisher {action} returned an invalid response.{suffix}") from exc
        if not isinstance(data, dict):
            raise PublisherError(f"Publisher {action} returned an unexpected response type.")
        return data

    def config(self) -> dict[str, Any]:
        return self._request("GET", "config", action="configuration")

    def list_accounts(self) -> dict[str, Any]:
        return self._request("GET", "tiktok/accounts", action="account listing")

    def creator(self, account_id: str) -> dict[str, Any]:
        return self._request("GET", f"tiktok/accounts/{_id(account_id)}/creator", action="creator information")

    def list_posts(self) -> dict[str, Any]:
        return self._request("GET", "posts", action="post listing")

    def get_post(self, post_id: str) -> dict[str, Any]:
        data = self._request("GET", f"posts/{_id(post_id)}", action="post information")
        return self._with_review(data, post_id)

    def _with_review(self, data: dict[str, Any], post_id: str) -> dict[str, Any]:
        # Construct the exact selected post's same-origin URL ourselves; never
        # trust a link from an upstream response to navigate or disclose a token.
        default = self.settings.url + "/app?post=" + quote(post_id, safe="")
        return {**data, "review_url": default}

    def status(self, post_id: str) -> dict[str, Any]:
        return self._request("GET", f"posts/{_id(post_id)}/status", action="publication status")

    def create_draft(self, video_path: str | os.PathLike[str], account_id: str, **fields: Any) -> dict[str, Any]:
        account = _id(account_id)
        metadata = _metadata(fields)
        try:
            path = Path(video_path).expanduser().resolve(strict=True)
            if path.suffix.lower() != ".mp4" or not path.is_file():
                raise PublisherError("Select a regular local .mp4 file.")
            file_size = path.stat().st_size
        except (OSError, ValueError) as exc:
            raise PublisherError("The selected local MP4 is not readable.") from exc
        config = self.config()
        max_size = config.get("max_upload_bytes")
        if isinstance(max_size, int) and not isinstance(max_size, bool) and max_size > 0 and file_size > max_size:
            raise PublisherError("The selected video exceeds the Publisher upload limit.")
        if file_size < 12:
            raise PublisherError("The selected file is too small to be an MP4.")
        form = {"account_id": account, **{key: str(value).lower() if isinstance(value, bool) else str(value) for key, value in metadata.items()}}
        try:
            with path.open("rb") as video:
                header = video.read(12)
                # Conservative guard against accidentally sending a renamed secret/text file.
                if header[4:8] not in {b"ftyp", b"moov", b"mdat", b"free", b"wide", b"skip", b"uuid"}:
                    raise PublisherError("The selected file does not look like MP4 media. Export an MP4 first.")
                video.seek(0)
                # Use a generic transmitted filename; never reveal local paths.
                data = self._request("POST", "posts", action="draft creation", data=form, files={"video": ("video.mp4", video, "video/mp4")})
        except OSError as exc:
            raise PublisherError("The selected local MP4 could not be read.") from exc
        post = data.get("post")
        if not isinstance(post, dict) or not isinstance(post.get("id"), str):
            raise PublisherError("Publisher created an unexpected draft response. Check your drafts before uploading again.")
        return self._with_review(data, _id(post["id"]))

    def edit_draft(self, post_id: str, **fields: Any) -> dict[str, Any]:
        metadata = _metadata(fields)
        if not metadata:
            raise PublisherError("Supply at least one draft metadata field to edit.")
        data = self._request("PATCH", f"posts/{_id(post_id)}", action="draft edit", json=metadata)
        return self._with_review(data, post_id)

    def publish_approved(self, post_id: str) -> dict[str, Any]:
        # The authoritative backend rechecks approval expiry and the exact reviewed
        # bytes/metadata at POST time. This preflight is intentionally not approval.
        data = self.get_post(post_id)
        post = data.get("post")
        if not isinstance(post, dict) or post.get("status") != "approved":
            raise PublisherError("Open this draft in Publisher, review the final video/settings, and explicitly approve it before publishing. The API cannot approve drafts.")
        return self._request("POST", f"posts/{_id(post_id)}/publish", action="publish")


@contextmanager
def configured_client() -> Iterator[PublisherClient]:
    with PublisherClient(Settings.from_env()) as client:
        yield client
