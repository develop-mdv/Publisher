# Secret Site

Official web service: [secret-site.ru](https://secret-site.ru/). The source repository and integration identifiers remain `Publisher` / `publisher` for compatibility.

Self-hosted, open-source video publishing workspace for creators.

Secret Site is a narrow web application for preparing original MP4 videos for TikTok and sending them through the official Content Posting API **after explicit creator review**. It has its own user accounts, connected TikTok accounts, post history, a REST API and a local stdio MCP bridge. It is independent of Content Studio: a creator can use Secret Site directly in a browser, while Content Studio or another local client can prepare drafts through the API.

> **Current status:** source is prepared for self-hosting and testing. Real OAuth, public hosting and production Direct Post require the owner's TikTok developer application, approved permissions, domain ownership verification, and the applicable review/audit. This repository does not include credentials and does not imply TikTok approval. The default **demo** mode never posts to TikTok.

## What it does

- A public information site, account registration and login, authenticated user workspace, Terms of Service and Privacy Policy.
- Connect a TikTok account using official Web Login Kit. Credentials and refresh tokens stay on the server.
- Upload an original MP4, review the actual video and editable caption, select the connected creator and one of the returned privacy levels, choose allowed interaction and required disclosure options, and explicitly approve.
- Submit approved video to the provider and check its actual status. Demo results are marked simulated, not published.
- Create drafts and query status through API credentials scoped to a Secret Site user. The MCP bridge does not bypass browser review or automatically publish.
- Local disk media storage, SQLite, application limits and a Docker deployment example for one service instance.

Secret Site is not a video editor, generator, view booster, bulk reposting tool, or a scraper. It does not host Content Studio's private projects.

## Quick start (local demo)

Requirements: Linux/macOS/Windows with Docker Engine or Docker Desktop and Docker Compose v2. No GPU or TikTok account is required for the local demo.

```bash
git clone https://github.com/develop-mdv/Publisher.git
cd Publisher
cp .env.example .env
chmod 600 .env
docker compose up -d --build
curl --fail http://127.0.0.1:8000/healthz
```

Open **http://127.0.0.1:8000/**. Register a local test user, connect the clearly marked simulated creator, prepare a video you own, save a draft and follow the review steps. No real content is sent in demo mode.

```bash
docker compose ps
docker compose logs --tail=100 publisher
docker compose stop
```

Do not expose demo registration on the public internet as a substitute for an audited integration. Keep the port bound to localhost. Do not copy real credentials into `.env.example`.

### Run without Docker

Install Python 3.12 and FFmpeg/ffprobe on PATH. Work in a new virtual environment.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn publisher.main:app --host 127.0.0.1 --port 8000 --workers 1 --no-access-log
```

On Windows use `py -3.12 -m venv .venv` and `.venv\Scripts\Activate.ps1`. The app uses `./data` outside Docker unless `PUBLISHER_DATA_DIR` is set. Environment variables must already be set in the process when not using Docker; the Python launcher does not need to be pointed at the private Studio.

### API and MCP

Create a dedicated, revocable API credential in your Secret Site account. The secret is displayed once. It is not your TikTok secret.

- REST: [API guide](docs/API.md), hosted documentation at `/docs`, machine-readable OpenAPI at `/api/openapi.json`.
- MCP: [MCP guide](docs/MCP.md). Launch the **local stdio** bridge; it talks to Secret Site's HTTPS REST service. This does not expose a hosted MCP endpoint.
- Create a draft programmatically, open the Secret Site review URL in your browser and approve the exact video and settings. Only an approved draft may be submitted. Respect creator options and provider status.

```bash
python -m pip install -r mcp_client/requirements.txt
# Configure PUBLISHER_URL and PUBLISHER_API_TOKEN privately in your MCP client's environment.
python -m mcp_client
```

See the MCP guide for example client configuration and tools. Do not put secret tokens in source control, shell history, screenshots, public issues or an agent prompt. Use a separate credential per integration.

## Deployment and approval

| Mode | Real TikTok network requests | Privacy | When to use |
|---|---|---|---|
| `demo` | No | Simulated only | Local development / automated tests |
| `sandbox` | Yes, configured developer Sandbox | Only `SELF_ONLY` when returned by TikTok | Real test accounts and review recording |
| `production` | Yes | Only creator-returned options | After **both** app review and Direct Post audit; operator must explicitly attest approval |

See [Deployment](docs/DEPLOY.md), [TikTok review checklist](docs/TIKTOK-REVIEW.md) and [copy-ready server agent prompt](docs/AGENT-DEPLOY-PROMPT.md). Use separate data volumes, secrets and accounts for demo, sandbox and production. Keep production off until approval is actually confirmed in the developer portal.

The default service is one Uvicorn worker, one persistent SQLite database and local files. It is designed for a small instance, not a distributed cluster. For larger use, plan dedicated storage and a migrated multi-worker database/queue design; do not simply increase workers. No GPU is necessary: there is no video generation or transcoding service.

Public registration uses email and password as local account identifiers, with neither email verification nor email-based password reset implemented in this release. Keep sign-up closed unless deliberately opened on an operated public deployment after abuse safeguards, contact and policy review. The included limits are not a substitute for operational monitoring, backup and incident response. See [SECURITY.md](SECURITY.md).

## Development checks

```bash
python -m pip install -r requirements.txt -r mcp_client/requirements.txt
python -m pip check
python -m unittest discover -s tests -v
python -m unittest discover -s mcp_tests -v
python -m compileall -q publisher mcp_client
find web -type f -name '*.js' -print0 | xargs -0 -r -n1 node --check
```

GitHub Actions runs tests and a container smoke check in demo mode. Direct Python requirements are version-pinned; transitive dependencies and the base image are resolved by the build. Pin a reviewed image digest and full dependency lock for reproducible production rollouts. It intentionally does not deploy to an unknown server or submit posts.

## Русский — коротко

Secret Site — отдельная публичная веб-панель для подготовки и публикации собственных роликов в TikTok. Приватная Content Studio не входит в этот репозиторий. Чтобы проверить без TikTok, запусти Docker в режиме `demo`: скачивание, монтаж и генерация роликов не входят в сервис. API/MCP создают черновик, пользователь проверяет и подтверждает его в браузере.

Для реальной публикации нужны домен, HTTPS, приложение TikTok for Developers, его Client Key/Secret, проверка домена или URL prefix для медиа, реальный Sandbox-сценарий и прохождение необходимых проверок. См. инструкции выше. Домен и секреты в репозитории не зашиты.

## License and independence

Source license: [MIT](LICENSE). Third-party libraries and TikTok services retain their own licenses and terms. Secret Site is independent of TikTok; it is not affiliated with or endorsed by TikTok. Users must have the necessary content and music rights, follow platform rules and respect privacy and disclosure obligations.

For support, open an issue only for non-sensitive questions at [GitHub](https://github.com/develop-mdv/Publisher/issues). For security issues use the private process in [SECURITY.md](SECURITY.md).
