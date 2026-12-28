# TikTok review: Secret Site Web

Use this checklist for the actual **Secret Site** web product. Do not submit a mock landing page or call the old private Content Studio a public app. TikTok reviews the real integration and its intended use. The prior Desktop URL refusal is a distinct application; this project is a genuine web service for creators, not a cosmetic change to that private app.

Official sources: [App Review Guidelines](https://developers.tiktok.com/docs/en/app-review-guidelines), [Web Login Kit](https://developers.tiktok.com/docs/en/login-kit-web), [Content Sharing Guidelines](https://developers.tiktok.com/docs/en/content-sharing-guidelines), [Direct Post API](https://developers.tiktok.com/docs/en/content-posting-api-reference-direct-post), [Transfer Media Files](https://developers.tiktok.com/docs/en/content-posting-api-media-transfer-guide), [Query Creator Info](https://developers.tiktok.com/docs/en/content-posting-api-reference-query-creator-info).

## Prepare the live product first

- Set your actual permanent HTTPS domain and serve the full product: information website, genuinely usable sign-up/login and creator workspace; clearly visible working Terms and Privacy pages. Do not market Sandbox as live public posting.
- Finish operator identity, support and privacy contact details and actual hosting/retention responsibilities in policies before public launch. Confirm all data handling, security and rights requirements for the real deployment; template pages are not legal assurance.
- Prepare actual product icon/name consistently across site and developer portal. Avoid social-platform names/logos as your own identity. A name should identify the real app.
- A reviewer must be able to see the genuine user experience. Use safe test access without handing out your own account password. Keep original personal video projects and private Studio instances separate.

## Developer application setup

Owner logs into TikTok for Developers. Check whether the prior draft can legitimately be updated to reflect the new Secret Site app; if platform/app identity cannot be changed appropriately, register the actual Web Secret Site separately. Do not misrepresent the product or use credentials from an unrelated approved app.

- Application: **Web**, app name **Secret Site** for the official deployment at `secret-site.ru`. Use the same icon as `web/icon.svg` (export as a square 1024 px PNG for review). The repository and internal identifiers remain unchanged.
- Website URL: `https://secret-site.ru/`
- Terms of Service URL: `https://secret-site.ru/terms`
- Privacy Policy URL: `https://secret-site.ru/privacy`
- Login Kit: Web redirect URI `https://secret-site.ru/oauth/tiktok/callback` exactly.
- Content Posting API: request Direct Post for video publishing. The current authorized creator is queried and posting capability/interaction/privacy information is obtained using the required `video.publish` permission. Request only permissions actually implemented and demonstrated. Do not add analytics, music search, profile lists or other scopes merely for future use.
- Create/use the Sandbox configuration and configured test users for first review. Keep Sandbox credentials on that server; never in ZIP, public repository, browser code, chat or video.
- Verify media URL ownership (domain via required DNS evidence or URL prefix according to portal instructions). Secret Site serves signed temporary URLs under `https://secret-site.ru/media/`; the configured property must cover that exact served URL. The developer platform needs to be able to fetch the actual approved video over HTTPS (no redirect).

The application’s Web OAuth exchanges tokens server-side. The creator's Secret is not the user-facing Secret Site API token. The Secret Site server keeps the app client secret and user refresh tokens encrypted or protected server-side; the API/MCP clients do not use TikTok secrets. TikTok's official login interaction should be recorded with authentic, owner-authorized test data.

## Review evidence: real end-to-end video

Record the deployed Web **Sandbox** workflow (not the no-network demo). TikTok requests UI/interaction evidence, currently at least one demo video, maximum five and up to 50 MB each. Use a short original disposable MP4 you own. Show:

1. Actual public site/domain, navigation, Terms and Privacy, account sign-in or registration.
2. The real app's connection action, TikTok Login Kit, permission prompt, and the authorized creator's name displayed afterwards. Redact secrets and personal details without obscuring functionality.
3. Prepare or upload an original video; actual video preview and editable caption. No copied arbitrary platform content or automatically injected promotional watermark.
4. Retrieve latest creator data; select visibility explicitly with no default, obey available creator options, duration and capacity limits. Sandbox limits to private `SELF_ONLY` when allowed by TikTok. Show interaction toggles (comment/duet/stitch) initially off and disabled when creator does not permit them; also show accurate AI-generated disclosure option.
5. Show commercial disclosure toggles and appropriate linked consent declarations (Music Usage Confirmation; Branded Content Policy when relevant). Do not select incompatible branded-content + private visibility settings.
6. Confirm the exact original video, account, caption, privacy, flags and explicit consent. No automated publication simply because an API draft exists. If showing API/MCP, open its real draft in the browser so review and consent are visibly performed by the creator.
7. With separate owner authorization for a real private Sandbox test, submit and wait for actual provider status (processing, confirmed, or failure). Show the actual result in the authorized TikTok account, never fabricate a completed state.
8. Explain each requested scope and product, in the portal's submission description and video. Only demonstrate and request the actual functionality. Submit on the correct Web app and matching domain.

TikTok supports selecting an in-video cover timestamp; do not claim independent custom cover upload or arbitrary music integration if absent.

## Important limits

- Private Sandbox results are not permission to publish publicly. Direct Post app review and the visibility/audit gate are distinct. Until the owner sees actual applicable approvals, keep `PUBLISHER_MODE=sandbox` and `PUBLISHER_PRODUCTION_APPROVED=false`.
- TikTok's Direct Post rules exclude apps intended solely for a developer's/team's own accounts and arbitrary re-uploading. Secret Site must genuinely serve independent creators authorizing their own original media. Public source code or a public URL by itself does not establish approval.
- Approval is not guaranteed. Provide an accurate public service and genuine evidence; do not claim guaranteed moderation success, view increases or hidden posting access.
- If the service or requested integration changes materially, re-check official developer requirements and required review before expanding permissions or visibility.
