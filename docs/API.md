# Secret Site REST API

Secret Site is the copy of the publishing service that you deploy and configure. It is not a TikTok proxy that bypasses review. Use an account you control or have permission to publish to, with your own original/authorized video material. In Demo, no TikTok account or network is required and results are simulated. Sandbox supports private publication only after proper configuration; Production mode needs TikTok review/approval and Direct Post audit. API responses and browser UI distinguish these states.

## Authentication

1. Sign in to Secret Site in a normal browser using your own Secret Site account.
2. Connect your TikTok account there via the official TikTok authorization screen, if enabled. No TikTok password is needed in Secret Site.
3. Under API keys in the browser, create a dedicated named key for the script or agent. Copy it once and store it privately. Use one token per integration; tokens currently expire after 90 days. Revoke a key if unused or exposed.
4. Configure your client with the service origin (`PUBLISHER_URL`, e.g. `https://publisher.example.com`) and `PUBLISHER_API_TOKEN` via your process environment or private secret manager. **Do not put the key in Git, an example configuration, a query parameter, shell history, screenshots, or chat messages.**

API clients attach `Authorization: Bearer <key>` to the authenticated REST routes. HTTPS is required in deployment. Browser-only actions (login, OAuth connection, token creation/revocation, browser review and approval) are protected by the session cookie and CSRF controls. There is intentionally **no API-token endpoint for approving a draft**.

All endpoints below are relative to `/api/v1`. Server-generated IDs are opaque and belong to the authenticated user. The local human-readable docs are at `/docs` (`/api/docs` redirects there), and the machine-readable schema is at `/api/openapi.json`. Never infer that a job was published from an HTTP 200 response; examine the actual post state.

| Method | Route | Result |
|---|---|---|
| GET | `/config` | Public service mode, registration setting, TikTok configuration flag and maximum upload size. |
| GET | `/tiktok/accounts` | `{ "accounts": [...] }` — only your connected accounts. |
| GET | `/tiktok/accounts/{account_id}/creator` | `{ "creator": {...} }` — current permitted privacy, interaction and duration settings. |
| GET | `/posts` | `{ "posts": [...] }` — your most recent 100 drafts and publication records. |
| POST | `/posts` | Multipart video + metadata; creates **only a draft**, returns `{ "post": {...}, "review_url": "..." }`. |
| GET | `/posts/{post_id}` | `{ "post": {...} }` — owned draft/post. Browser review is `/app?post={post_id}` on your Secret Site origin. |
| PATCH | `/posts/{post_id}` | Update an editable draft's metadata; returns `{ "post": {...} }`. |
| GET | `/posts/{post_id}/status` | `{ "post": {...} }` — current status; may query the provider for ongoing jobs. |
| POST | `/posts/{post_id}/publish` | Execute a previously browser-approved draft **once**. Returns `{ "post": {...} }`. |
| DELETE | `/posts/{post_id}` | Delete an eligible unsubmitted or expired draft. Revoke an approval in the browser first if needed. |

## From video file to a posted video

1. Query connected accounts. Let the creator choose their account. Query its current `creator` capabilities rather than hard-coding privacy or duration.
2. Create a draft from an existing, intentionally selected local MP4. Secret Site validates the video format and limits. It stores a private copy for review and uses TikTok's `PULL_FROM_URL` flow when publishing server-hosted media. The delivery URL is signed and short-lived; the configured public media URL must be verified with TikTok before deployment. An authenticated preview remains scoped to the owner.
3. Give the user the returned `review_url`. The user opens the browser, signs in, reviews the actual preview, edits caption and metadata, selects a permitted visibility, sets AI/commercial disclosures and explicitly confirms the terms/consent. Approval binds the exact media, account and settings and expires. Approval is performed by the owner in the browser, not a script or agent. No upload to TikTok starts simply because a draft was created.
4. If they separately request delivery of that approved draft, call `POST /posts/{id}/publish` once (or use the browser's publish control). On timeout, transport failure or ambiguous response, **do not create a replacement draft or repeat the call**. Check status and the native TikTok account first.
5. Poll `/posts/{id}/status` at reasonable intervals, or use the browser. `draft` is not submitted, `approved` is permission to submit but not yet sent, `submitting`/`processing` are not completion, `published` is provider-confirmed, `failed` requires inspection, `unknown` is uncertain and requires reconciliation, `expired` is not approved anymore. `simulated` is Demo output only. Do not equate any other status with successful publication.

### Multipart fields for draft creation

| Field | Type | Description |
|---|---|---|
| `video` | file | Existing selected MP4 only. |
| `account_id` | string | ID from your connected account list. |
| `caption` | string | Creators may edit this in the browser. |
| `privacy_level` | string, optional | Creator-selected permitted value. Omit if undecided; do not choose on their behalf. In Sandbox only `SELF_ONLY` is eligible. |
| `is_aigc` | boolean, optional | AI-generated-content disclosure; mark accurately. |
| `allow_comment`, `allow_duet`, `allow_stitch` | boolean, optional | Creator-selected options; unavailable interactions remain disabled and default off. |
| `brand_organic`, `brand_content` | boolean, optional | Proposed own brand/paid partnership disclosures. The browser review opens with commercial disclosure off, displays saved positive proposals, and requires the creator to choose or explicitly reject them before saving/approving. |
| `video_cover_timestamp_ms` | integer, optional | Nonnegative timestamp of a frame actually present in the video. TikTok video Direct Post does not document separate artwork upload. Do not silently substitute an arbitrary frame for a commissioned cover. |

PATCH accepts the metadata fields, excluding video and account ID. It is not an approval endpoint. Boolean multipart values are literal `true`/`false`; JSON PATCH uses actual booleans. Leave unchanged fields out of PATCH.

## Easy command-line integration

The included Python REST CLI uses the environment and local MP4 paths, so the script never needs a shared TikTok app secret. Run from the repository root with `mcp_client/requirements.txt` installed:

```bash
# Read-only
python -m mcp_client.cli config
python -m mcp_client.cli accounts
python -m mcp_client.cli creator ACCOUNT_ID

# Creates ONLY a Secret Site draft. The local filepath must be an authorized MP4.
python -m mcp_client.cli create ./video.mp4 ACCOUNT_ID --is-aigc

# Open review_url in Secret Site in the browser, review and approve manually.
# Once the owner has approved and requested delivery:
python -m mcp_client.cli publish POST_ID --confirm-approved
python -m mcp_client.cli status POST_ID
```

In scripts, use the included `PublisherClient` and `Settings.from_env()`:

```python
from mcp_client.client import PublisherClient, Settings

with PublisherClient(Settings.from_env()) as client:
    draft = client.create_draft("./video.mp4", "ACCOUNT_ID", is_aigc=True)
    print(draft["review_url"])
    # Stop here. The browser review is a separate, human action.
    # Do NOT automatically publish from the create call or a render callback.
```

A later independent invocation may call `client.publish_approved(post_id)` only after explicit user consent in Secret Site and a request to execute that approved draft. The service verifies approval again immediately before dispatch.

## Errors and privacy

- 401: key invalid/revoked; generate a new key in the browser rather than exposing it.
- 403/404: action restricted, invalid access or object not owned; do not probe other IDs.
- 409: draft/approval/state conflict; inspect existing record and browser settings.
- 413: upload exceeds configured limit; choose another authorized video within limits.
- 422: validation failed; inspect supported values in `/api/docs` and creator info.
- 429: respect server/platform limits; do not loop or bypass quotas.
- 5xx/transport errors: check the service; publication outcomes may be uncertain. Never retry a publish blindly.

The local REST client refuses non-loopback HTTP, disallows URL credentials, and does not follow redirects or silently use environment proxies. It sends a generic filename instead of the local path. It does not print raw upstream errors or log the token. Its explicit command output can contain your own post metadata, so keep terminal transcripts and agent logs private. Avoid caption arguments on shared terminals, since shell history can record them.
