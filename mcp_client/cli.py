"""Small REST CLI for local development and Content Studio integration examples."""

from __future__ import annotations

import argparse
import json
import sys

from .client import PublisherError, configured_client


def _choices(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--caption", default=None, help="Caption text; for private text prefer MCP or the Python client (shell history may retain values)")
    parser.add_argument("--privacy-level", default=None, help="Explicit creator-selected value; omit if undecided")
    for key in ("is-aigc", "allow-comment", "allow-duet", "allow-stitch", "brand-organic", "brand-content"):
        parser.add_argument("--" + key, action=argparse.BooleanOptionalAction, default=None)
    parser.add_argument("--video-cover-timestamp-ms", type=int, default=None)


def _metadata(args: argparse.Namespace) -> dict:
    names = ("caption", "privacy_level", "is_aigc", "allow_comment", "allow_duet", "allow_stitch", "brand_organic", "brand_content", "video_cover_timestamp_ms")
    return {key: getattr(args, key) for key in names if getattr(args, key, None) is not None}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Secret Site REST client. Configure PUBLISHER_URL and PUBLISHER_API_TOKEN in the environment. No credentials in arguments.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("config", help="Service configuration")
    sub.add_parser("accounts", help="List connected TikTok accounts")
    creator = sub.add_parser("creator", help="Current creator capabilities")
    creator.add_argument("account_id")
    sub.add_parser("posts", help="List drafts/publications")
    for name in ("post", "status"):
        p = sub.add_parser(name, help="Read a post or its provider status")
        p.add_argument("post_id")
    create = sub.add_parser("create", help="Upload a selected local MP4 as an unpublished draft")
    create.add_argument("video_path")
    create.add_argument("account_id")
    _choices(create)
    edit = sub.add_parser("edit", help="Edit an unpublished draft")
    edit.add_argument("post_id")
    _choices(edit)
    publish = sub.add_parser("publish", help="Execute only an already-approved publication")
    publish.add_argument("post_id")
    publish.add_argument("--confirm-approved", action="store_true", required=True, help="The exact draft was reviewed/approved by its owner in a browser and the owner wants it delivered")
    args = parser.parse_args(argv)
    try:
        with configured_client() as client:
            if args.command == "config": result = client.config()
            elif args.command == "accounts": result = client.list_accounts()
            elif args.command == "creator": result = client.creator(args.account_id)
            elif args.command == "posts": result = client.list_posts()
            elif args.command == "post": result = client.get_post(args.post_id)
            elif args.command == "status": result = client.status(args.post_id)
            elif args.command == "create": result = client.create_draft(args.video_path, args.account_id, **_metadata(args))
            elif args.command == "edit": result = client.edit_draft(args.post_id, **_metadata(args))
            else: result = client.publish_approved(args.post_id)
    except PublisherError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
