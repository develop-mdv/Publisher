"""Secret Site stdio MCP tools. Mutating tools never grant browser consent."""

from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from .client import PublisherError, configured_client

mcp = FastMCP(
    "Publisher",
    instructions=(
        "Prepare local original MP4 drafts for the user's Secret Site account. "
        "Creating or editing a draft does not publish. Show the review_url to the user; "
        "the user must open Secret Site in a browser, review the exact video and current account/metadata, "
        "pick privacy, and approve with explicit consent. Only execute an already-approved publication "
        "when the user requests it. On ambiguous upload/publication results, inspect status; do not retry automatically. "
        "Do not choose privacy, interactions, or disclosures on behalf of a user unless they request the values. "
        "Respect platform rules, ownership, and applicable disclosure requirements."
    ),
    log_level="WARNING",
)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
def publisher_config() -> dict[str, Any]:
    """Check service mode (demo, sandbox, production), connection configuration and upload limit."""
    with configured_client() as client:
        return client.config()


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
def publisher_list_accounts() -> dict[str, Any]:
    """List TikTok accounts connected to this Secret Site API key. Never selects an account automatically."""
    with configured_client() as client:
        return client.list_accounts()


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
def publisher_creator_info(account_id: str) -> dict[str, Any]:
    """Get current creator's permitted privacy options, interaction settings and duration limit; use them to prepare draft choices."""
    with configured_client() as client:
        return client.creator(account_id)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
def publisher_list_posts() -> dict[str, Any]:
    """List this account's Secret Site drafts and publication records."""
    with configured_client() as client:
        return client.list_posts()


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
def publisher_get_post(post_id: str) -> dict[str, Any]:
    """Get one owned draft/post, including a same-origin browser review link."""
    with configured_client() as client:
        return client.get_post(post_id)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=True))
def publisher_create_draft(
    video_path: str,
    account_id: str,
    caption: str = "",
    privacy_level: str | None = None,
    is_aigc: bool | None = None,
    allow_comment: bool | None = None,
    allow_duet: bool | None = None,
    allow_stitch: bool | None = None,
    brand_organic: bool | None = None,
    brand_content: bool | None = None,
    video_cover_timestamp_ms: int | None = None,
) -> dict[str, Any]:
    """Upload a specific existing local MP4 as an unpublished draft. No TikTok delivery occurs. Use only a file explicitly selected/authorized for upload. Privacy and disclosures should remain unset if the creator has not decided. Return the review_url for the user. TikTok supports selecting an in-video cover time, not a separate cover file."""
    with configured_client() as client:
        return client.create_draft(video_path, account_id, caption=caption, privacy_level=privacy_level,
            is_aigc=is_aigc, allow_comment=allow_comment, allow_duet=allow_duet, allow_stitch=allow_stitch,
            brand_organic=brand_organic, brand_content=brand_content, video_cover_timestamp_ms=video_cover_timestamp_ms)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=True))
def publisher_edit_draft(
    post_id: str,
    caption: str | None = None,
    privacy_level: str | None = None,
    is_aigc: bool | None = None,
    allow_comment: bool | None = None,
    allow_duet: bool | None = None,
    allow_stitch: bool | None = None,
    brand_organic: bool | None = None,
    brand_content: bool | None = None,
    video_cover_timestamp_ms: int | None = None,
) -> dict[str, Any]:
    """Edit provided metadata fields of an unpublished draft (omit unchanged values); returns browser review link. Does not approve or publish."""
    with configured_client() as client:
        return client.edit_draft(post_id, caption=caption, privacy_level=privacy_level,
            is_aigc=is_aigc, allow_comment=allow_comment, allow_duet=allow_duet, allow_stitch=allow_stitch,
            brand_organic=brand_organic, brand_content=brand_content, video_cover_timestamp_ms=video_cover_timestamp_ms)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=True))
def publisher_publish_approved_draft(post_id: str, execute_approved: bool = False) -> dict[str, Any]:
    """Execute a real publication ONLY after the owner has reviewed and approved this exact draft in the Secret Site browser. Requires execute_approved=true, an explicit publication request, and the backend's valid approval. Approval cannot be granted by MCP. Never auto-retry uncertain results; use publication_status."""
    if execute_approved is not True:
        raise PublisherError("No publication requested. Set execute_approved=true only after the user requests delivery of this browser-approved draft.")
    with configured_client() as client:
        return client.publish_approved(post_id)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
def publisher_publication_status(post_id: str) -> dict[str, Any]:
    """Check existing post status; service may poll TikTok. Distinguishes demo simulation, processing, unknown, failure, and confirmed publish. Never starts a new upload."""
    with configured_client() as client:
        return client.status(post_id)


def main() -> None:
    mcp.run(transport="stdio")
