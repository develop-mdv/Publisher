# Secret Site MCP integration (local stdio)

The open-source Secret Site server exposes a REST API. The included **local stdio MCP server** is a standard Model Context Protocol adapter for that API, using the official Python SDK. It is not an unauthenticated hosted MCP URL. Each creator/agent uses a separate Secret Site API key. This avoids publishing your TikTok developer secret to clients, prevents agents from bypassing the human review screen, and allows explicit local file selection.

## Install

Install Python 3.12 and create an isolated environment, then install the pinned MCP adapter dependencies from this repository.

Linux/macOS:

```bash
python3 -m venv .mcp-venv
.mcp-venv/bin/python -m pip install -r mcp_client/requirements.txt
```

Windows PowerShell:

```powershell
py -3.12 -m venv .mcp-venv
.\.mcp-venv\Scripts\python.exe -m pip install -r mcp_client\requirements.txt
```

Configure `PUBLISHER_URL` with the origin of your deployed Secret Site service. Configure `PUBLISHER_API_TOKEN` with a dedicated token created in the Secret Site browser. Use HTTPS unless you are testing an installed instance on loopback. Keep tokens out of tracked files, shared screenshots and shell history. The MCP client does not need a TikTok password, Client Key or Client Secret.

From the repository root, an MCP host should run the environment's Python with `-m mcp_client` and **stdio** transport. Set the working directory to the absolute repository path, and pass the two variables using the host's supported secret/environment mechanism. Use the actual path, not an abbreviation. The module deliberately writes protocol messages to stdout and doesn't print status banners.

Example generic MCP host configuration (replace the paths and use the host's secret mechanism instead of committing literal keys):

```json
{
  "mcpServers": {
    "publisher": {
      "command": "/absolute/path/Publisher/.mcp-venv/bin/python",
      "args": ["-m", "mcp_client"],
      "cwd": "/absolute/path/Publisher",
      "env": {
        "PUBLISHER_URL": "https://your-publisher-domain.example",
        "PUBLISHER_API_TOKEN": "REPLACE_USING_PRIVATE_SECRET_CONFIGURATION"
      }
    }
  }
}
```

On Windows use `C:\\absolute\\path\\Publisher\\.mcp-venv\\Scripts\\python.exe`. Host-specific environment expansion and `cwd` options vary; if the host doesn't support an explicit working directory, use a small local wrapper that changes into the repository directory then runs the interpreter. Keep any local configuration containing real tokens private. Check the host's documentation for its exact syntax. Do not expose this stdio module over a network with one shared API token.

## Tools

| Tool | Purpose |
|---|---|
| `publisher_config` | Inspect configured service mode, integration flags and upload limit. |
| `publisher_list_accounts` | Retrieve your connected TikTok accounts. |
| `publisher_creator_info` | Load current creator choices/limits. |
| `publisher_list_posts` | List your drafts and publishing records. |
| `publisher_get_post` | Read a post, including an owner-specific browser review link. |
| `publisher_create_draft` | Transfer a selected existing local MP4 into Secret Site without publishing. |
| `publisher_edit_draft` | Update supplied, editable metadata fields. |
| `publisher_publish_approved_draft` | Execute an already browser-approved draft only, with `execute_approved=true` and explicit user request. |
| `publisher_publication_status` | Check the current existing job and provider status. |

No tool creates browser credentials, connects a TikTok account automatically, accepts cookies, accepts approval on behalf of the user or marks a draft as reviewed. `publisher_create_draft` accepts a file path relative to the MCP process working directory or an absolute path on that computer. It does not fetch files/links from the internet; it uploads only the MP4 explicitly selected by the user. On a remote machine, the host must already have the user's authorized media file. The video is transmitted to the user's configured Secret Site service; do not supply confidential files unless intended.

## Safe example flow

1. «Покажи доступные аккаунты, ничего не публикуй.»
2. «Создай черновик из моего файла `D:\\Videos\\original.mp4` для указанного аккаунта. Ролик создан с ИИ, отметь это. Пришли ссылку для проверки.»
3. Open the returned review link in the normal authenticated Secret Site browser. Inspect actual video, caption and account; select allowed audience settings, commercial disclosure, interactions and terms; manually approve. Do not share login credentials with the assistant.
4. «Я проверил и подтвердил этот черновик в Secret Site. Опубликуй утверждённый пост [ID].» — the agent may execute `publisher_publish_approved_draft(post_id=..., execute_approved=true)` only for the already-reviewed state and then check `publisher_publication_status`.
5. If the result is `processing`, report that it is still processing. If `unknown` or an HTTP/network error occurs after dispatch, inspect the existing record and native account before taking any new action. Do not rerun creation/publication blindly.

Demo does not call TikTok and returns `simulated` rather than `published`. Sandbox publishing is restricted to private visibility; Production requires the actual application's approvals. The MCP adapter does not bypass platform rules. A browser approval can expire or become invalid if settings or state change.

## Future private Content Studio handoff

Keep Content Studio itself unchanged/private. Add an optional Secret Site integration provider with two local settings: the service origin and a revocable per-user API key stored in the user's protected configuration. Do not include an administrator key, Secret Site server secret, TikTok developer secret or tokens in Content Studio's source or logs.

After the existing production/quality workflow has rendered and checked the selected MP4, interface can send `video.mp4`, caption, account selection and user's explicit metadata preferences to `/api/v1/posts` only after the user requests preparing a cross-service draft. Save the returned `post.id`/`review_url` in the corresponding existing run, display the link and status, and stop until the user reviews and approves in Secret Site. During the next authorized action, execute `POST /posts/{id}/publish` and poll that ID; never auto-submit in a background render, never create a second draft because the response is delayed. Keep separate state labels for draft, approval, processing, real publication, demo simulation, failure and unknown.

The full request/dropdown/metadata contract is explained in [REST API](API.md); human-readable docs are served by Secret Site at `/docs`, with the raw OpenAPI schema at `/api/openapi.json`.

## Verification

```bash
python -m unittest discover -s mcp_tests -v
```

The suite includes mocked HTTP responses, a real stdio MCP subprocess handshake, and an end-to-end REST + MCP run against the actual Secret Site Demo backend when backend dependencies and FFmpeg are installed. Tests use a temporary database and a synthetic silent MP4; no TikTok network request or real platform publication occurs.
