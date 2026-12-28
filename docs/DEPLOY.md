# Self-hosting Secret Site

This guide is for a small single-instance deployment on an existing VPS. It does **not** configure anything on a real server automatically. The new domain, VPS login, available port and actual TikTok app are owner decisions. Do not touch the private Content Studio or other services.

## 1. Prerequisites and assumptions

- Linux with a supported Docker Engine + Compose v2, SSH access and an existing reverse proxy (Nginx, Caddy or equivalent). No Docker socket is mounted into Secret Site and no privileged application container is required.
- A public domain controlled by the operator, working DNS and a trusted TLS certificate before a real TikTok integration. Use the actual chosen domain; `publisher.example.com` in examples is a placeholder, not a deployed service.
- Store application media only temporarily. Default limits: 100 MiB per video, 512 MiB per user, 4 GiB total, 5 submission attempts per user/day, 100 users and 30 draft records per user. TikTok can enforce lower limits. Check actual disk, CPU and memory before deployment. Allow space for uploads, Docker layers, SQLite and backups. The default compose caps one service at 2 CPUs and 1 GiB RAM; tune only after observation.
- No GPU, TTS, AI model or video rendering worker is required. FFmpeg/ffprobe is included for validation. This is intentionally a small synchronous API with one Uvicorn worker and SQLite WAL. Do not run multiple replicas against a shared SQLite DB.
- The app currently accepts email/password signup with email as a local identifier only: there is no email verification or password reset workflow in v0.1.0. Before opening registration publicly, assess bot/abuse prevention (signup controls, rate limits, email verification or invitations if needed), operator support, privacy notice, retention, legal/contact details, and review the service's security. Default server rollout keeps registration closed until explicitly opened.

## 2. Clone and run a private demo

Use a fresh directory, a distinct Compose project name and an unused host port. Use the repo's reviewed commit, not arbitrary scripts from third parties.

```bash
git clone https://github.com/develop-mdv/Publisher.git
cd Publisher
umask 077
cp .env.example .env
chmod 600 .env
# Edit PUBLISHER_PORT / PUBLISHER_PUBLIC_BASE_URL if 8000 is occupied.
docker compose -p publisher-local --env-file .env config --quiet
docker compose -p publisher-local --env-file .env up -d --build
curl --fail --silent --show-error http://127.0.0.1:8000/healthz
docker compose -p publisher-local ps
```

The example binds `127.0.0.1:8000` on the host. Prefer current Docker versions (older releases have documented loopback publication caveats) and verify from a separate network that this port is not externally reachable. Connect via an SSH loopback tunnel for remote private demo testing (replace host/user/port with authorized values):

```bash
ssh -N -L 127.0.0.1:8000:127.0.0.1:8000 user@your-vps
```

Open the matching loopback URL. Use synthetic identities and a test video you own. No actual TikTok request is sent in demo mode. Do not submit a demo simulation recording as evidence of a real TikTok integration.

## 3. Prepare the real deployment separately

Keep distinct instances/environments for demo, Sandbox and production. Example: separate checkout/directories and Compose project names `publisher-local`, `publisher-sandbox` and `publisher-prod`, each with its own `.env`, host port and named data volume. Never let two containers mount the same DB. Do not copy test accounts or media into production. To keep public URLs stable, use a unique Sandbox subdomain if available and a separate production domain, and register the exact corresponding callbacks/properties.

Ensure no other server uses the proposed port/domain. On the chosen instance, edit its private `.env`:

```dotenv
PUBLISHER_MODE=sandbox
PUBLISHER_PUBLIC_BASE_URL=https://publisher.example.com
PUBLISHER_PORT=8001
PUBLISHER_FERNET_KEY=<deployment-specific Fernet key>
PUBLISHER_TIKTOK_CLIENT_KEY=<actual sandbox client key>
PUBLISHER_TIKTOK_CLIENT_SECRET=<actual sandbox client secret>
PUBLISHER_REGISTRATION_OPEN=false
PUBLISHER_PRODUCTION_APPROVED=false
```

Generate a Fernet key using the built image's Python tooling (or from a trusted local `cryptography` install) and save directly in a protected server file. **Do not post the output in a chat, pastebin, issue, GitHub workflow logs or AI prompt.** The app must have a valid key in real modes. Keep the key stable across ordinary updates; replacing it without migrating encrypted data makes existing tokens unreadable.

If the host does not have Python with cryptography installed, after building the image in this checkout, this command creates a secure temporary key file without displaying it:

```bash
umask 077
KEYFILE="$(mktemp)"
docker compose -p publisher-sandbox build publisher
docker compose -p publisher-sandbox run --rm -T --no-deps --entrypoint python publisher \
  -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())' > "$KEYFILE"
# Use a private editor/secret management process to copy this key into .env.
# The path (not contents) is available as "$KEYFILE".
# Once securely recorded, remove only that temporary file:
rm -- "$KEYFILE"
```

Only after saving the key and actual Sandbox app credentials, start `publisher-sandbox` using its isolated `.env`. Check the running mode locally, with no publication attempt. Use the same Compose project name consistently for updates and backups. If needed, create the initial ordinary test account during a controlled private access window by temporarily enabling registration and restarting, then turn it off and restart again. It is not a privileged server administrator. Set `PUBLISHER_REGISTRATION_OPEN=true` only behind a deliberate readiness gate when a reviewer/test user or public registration is intended.

## 4. HTTPS and reverse proxy

Point the chosen domain's A/AAAA record at the existing VPS as appropriate. Do not alter another project's DNS, ports, redirect rules or certificates. Only the reverse proxy is public; do not bind the app port to 0.0.0.0 on the host.

- Nginx skeleton: [deploy/nginx.conf.example](../deploy/nginx.conf.example). Replace placeholder host/port, use the existing site's TLS process, and set request body limit slightly above the app's max file size (110 MiB for default 100 MiB). Validate configuration before reloading. Use `nginx -t`, check existing services, and provision a trusted certificate via the host's supported ACME/Certbot setup. Force HTTP → HTTPS.
- Caddy example for an **existing** Caddy installation:

```caddyfile
publisher.example.com {
    reverse_proxy 127.0.0.1:8001
}
```

Configure any additional body/rate limits in the host proxy, respecting the app upload limits. Use real client IPs from a trusted proxy only; overwrite rather than append untrusted forwarding headers. Keep application access logging disabled, and avoid logging OAuth callbacks or temporary media URL paths/query parameters in proxy, CDN or monitoring logs. Restrict remaining operational logs to authorized operators.

### Trusted proxy and client rate limits
Uvicorn accepts proxy headers only from its configured trusted peers. Docker NAT may present the bridge gateway as the remote peer instead of 127.0.0.1; leaving the default unchanged can make all users share one apparent client address and unintentionally hit the registration/login limiter together. In the actual deployment verify the proxy network and gateway, e.g.:

```bash
PROJECT=publisher-sandbox  # replace with deployed project
CID="$(docker compose -p "$PROJECT" ps -q publisher)"
docker inspect --format '{{range .NetworkSettings.Networks}}{{.Gateway}}{{"\n"}}{{end}}' "$CID"
```

Set `FORWARDED_ALLOW_IPS` in the protected .env to the **exact observed trusted peer address**, or a restricted isolated proxy network where every member is trusted, not `*`. Do not trust a whole shared Docker network. Nginx overwrites `X-Forwarded-For` with its observed client rather than passing untrusted input. If a separate authorized CDN is in front, configure its verified trusted IPs in the proxy, not arbitrary client headers. For Caddy, review its trusted-proxy settings. Restart this service only, confirm the normal rate limit behavior from separate controlled clients in a non-public test, and confirm a spoofed client-supplied forwarding header does not defeat it. Recheck the gateway after network recreation. Internal and public health checks must still work.

Set base URL to the exact HTTPS host without a path. Test browser cookies, OAuth redirect, API URLs and the public media endpoint on that host. Certificate renewal should be handled independently of app deployments.

For the deployed endpoint check, after replacing `DOMAIN` with the actual domain:

```bash
DOMAIN=publisher.example.com  # REPLACE; do not use this sample as a deployment domain.
curl --fail --silent --show-error "https://$DOMAIN/healthz"
for path in / /app /terms /privacy /docs /api/v1/config; do
  curl --fail --silent --show-error "https://$DOMAIN$path" >/dev/null
done
```

Check whether registration is closed or open as intended, privacy/terms links visible, and the correct application mode displayed. Test real controller authorization from the public host in Sandbox only. Do not disable HTTPS or authorization to get past a verification failure.

### TikTok public media fetch

After browser approval, Secret Site initializes a post for the already-hosted media with `PULL_FROM_URL`. Configure TikTok's URL properties to verify the **actual** domain or the prefix `https://<domain>/media/`. The URL must be HTTPS, publicly fetchable by TikTok for the duration of download, return media directly without a redirect, and be temporary, unguessable and limited to the exact approved file.

The normal auth preview route remains private. Do not change the protected media directory to a public file server, put direct file paths in public logs or permit listing. Time-limited approved media URLs must be allowed through the proxy even if other app routes require login. Check that fake/expired tokens fail and verify range support on the actual approved synthetic Sandbox file. TikTok downloads can take up to an hour. Secret Site's default media URL TTL is 2 hours. See [official transfer guide](https://developers.tiktok.com/docs/en/content-posting-api-media-transfer-guide).

Register this deployment's exact callback in Web Login Kit:

```
https://<your-domain>/oauth/tiktok/callback
```

No wildcard, query string or fragment. Do not reuse the previous desktop loopback callback. Use independent actual test accounts and follow [review checklist](TIKTOK-REVIEW.md). The default app mode is not evidence of approval.

## 5. Production release gate

1. A real public site, accurate operator/contact/Terms/Privacy details and working accounts on your chosen domain.
2. Actual app review completed for the deployed Secret Site integration and requested scopes; Direct Post audit completed if public visibility is required. Keep Sandbox/private test behavior until then.
3. Validate DNS/TLS/media ownership and actual review flow. Use new, production-specific credentials and data. Avoid sharing API key between Sandbox and production.
4. Only then change `PUBLISHER_MODE=production` and `PUBLISHER_PRODUCTION_APPROVED=true` on the new production instance. This flag is a manual operator attestation, not a provider API approval check. The provider can still reject a request.
5. Intentionally decide sign-up state. No shared admin credentials, no automatic publication after draft creation, explicit creator review is mandatory.

## 6. Updates and rollback

CI in this repository is test/build-only; it is not a deployment pipeline. Before configuring CD, agree on the real server, deployment account, repository permissions and protected GitHub environment. Use a restricted deployment key/host key verification, not SSH passwords in CI. Prefer an immutable image/commit with tested checksum and a versioned backup. Configure branch protection and deployment approval.

For a manual update stop short of changing unrelated services:

- Record current commit, image ID, Compose project name and config (without exposing secret values).
- Take the consistent backup below, and test the backup archive.
- Pull only the approved commit/branch, rebuild, and run `docker compose -p <previous-project> up -d --build`.
- Check health, routes, mode, database and user ownership. Test with synthetic data; never submit a real post as a health check.
- On failure, return to the last known tested image/commit and compatible database snapshot. Do not wipe volumes or run `docker system prune`.

## 7. Backup and restore

The service persists `publisher.sqlite3`, SQLite WAL sidecars and `videos/` in `/data`. Take a consistent whole-volume backup rather than copying only the SQLite file while the app runs. Pause submissions first and wait for active transfers to finish, otherwise preserve status and reconcile the provider manually.

Use the actual project and its own checkout. This procedure briefly stops only Secret Site. Create backup location protected by filesystem permissions, encrypt archives for off-host storage, and separately protect the unique Fernet key and environment settings. Never commit backup files.

```bash
# Replace with the exact deployed Compose project name.
PROJECT=publisher-sandbox
umask 077
mkdir -p backups
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
docker compose -p "$PROJECT" stop publisher
# Same application image, non-root, same persistent data volume, no public port.
if docker compose -p "$PROJECT" run --rm -T --no-deps \
     --entrypoint tar publisher -czf - -C /data . > "backups/data-$STAMP.tar.gz" \
     && tar -tzf "backups/data-$STAMP.tar.gz" >/dev/null; then
  sha256sum "backups/data-$STAMP.tar.gz"
else
  printf '%s\n' "Backup failed. Preserve the running data; do not proceed with an update."
fi
docker compose -p "$PROJECT" up -d publisher
# Save .env/key in an encrypted, access-controlled backup separately.
```

Verify nonzero size and archive checksum, and keep a documented retention schedule. Do not export it into a public download. For restore start with a new isolated compose project and an empty volume, using the same workflow under the original data owner's control:

```bash
RESTORE_PROJECT=publisher-restore
# In an isolated checkout with correct version and separately restored .env/key,
# create an empty data volume, then restore only a trusted archive from this deployment.
docker compose -p "$RESTORE_PROJECT" build publisher
docker compose -p "$RESTORE_PROJECT" run --rm -T --no-deps --entrypoint sh publisher \
  -c 'test -z "$(ls -A /data)" && tar -xzf - -C /data' < backups/data-YYYYMMDDTHHMMSSZ.tar.gz
# Set distinct port and correct base URL before starting the restored copy.
# Keep external publication off while verifying data/reconciling provider status.
```

Do not use the example archive name literally. Confirm file permissions and verify database integrity, projects/accounts, preview protection and provider processing records. Restore drills must not cause duplicate publication. Existing TikTok tokens can be revoked remotely and may require reconnection.

## 8. Operational notes

- Monitor process health, disk space, upload count/size, user quota, HTTP failures, auth attempts and provider failure status without logging credentials or private media. Rotate operational logs and calibrate rate limits.
- With a direct single-host deploy, finite storage and bounded uploads are particularly important. Raising the app upload size also requires raising the proxy limit, temporary disk/memory budget and server storage; do not expose arbitrarily large requests.
- Reconcile `unknown` status after a timed-out/ambiguous provider submission instead of blind retry. Refresh tokens and disconnect/revoke accounts by supported application controls.
- Restore encryption keys securely instead of regenerating them during every deploy. Take care when moving an existing encrypted data volume to another machine.
- Updates should pass the repository QA workflow, verify backup and HTTP health, and preserve the data volume. No actual production authorization or external rollout is part of these defaults.
