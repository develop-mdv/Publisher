# Security policy

## Reporting

We welcome responsible vulnerability reports. Use GitHub's private vulnerability reporting for [develop-mdv/Publisher](https://github.com/develop-mdv/Publisher/security/advisories) if enabled. If it is not available, request a private contact channel from the repository owner before sending details. Do **not** post secrets, private media, OAuth callbacks, temporary media links, credentials or exploitable personal data in a public issue. Include the affected version, a minimal reproduction using synthetic content only, expected and actual behavior, and whether real data may be exposed.

## Operator responsibilities

- Serve only through HTTPS, keep the application port on localhost and use a trusted reverse proxy. Do not trust client-supplied forwarding headers.
- Keep TikTok Client Secret, Fernet key, backups, user data and API tokens out of source control and logs. A lost encryption key cannot be recovered from the encrypted token database.
- Use different secrets/data for demo, Sandbox and production, close registration until ready (email verification/password reset are not implemented), and monitor disk usage, authentication attempts, provider quota and abuse.
- Avoid multi-worker or replica deployments against the same SQLite volume. Back up the entire data volume and encryption key in protected, separately controlled storage.
- Update dependencies, Docker base image and FFmpeg routinely. Verify backup/restore and rotate/revoke compromised credentials; do not automatically retry an ambiguous publish attempt.
- The application has not been independently penetration-tested or certified. Review actual legal/privacy requirements and public-service operations before opening general registration.

## Consent boundary

Creating a draft does not publish. API/MCP credentials may prepare content but cannot grant browser consent. Submission is permitted only for an explicitly reviewed, approved, unchanged draft, and provider processing is not equivalent to confirmed publication.
