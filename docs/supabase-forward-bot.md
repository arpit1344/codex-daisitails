# Supabase deployment — @VideoForwarbot

Target project: **kminbtmihrqwdnyievzp**. Project dashboard:
https://supabase.com/dashboard/project/kminbtmihrqwdnyievzp

This moves only the scheduled link forwarding bot off Render. The existing upload bot, video files, public Cloudflare website, links hub and analytics stay on their current backend. Supabase Edge Functions cannot host the local Telegram Bot API server needed for 500 MB forwards.

The queue lives in Supabase PostgreSQL. `forward-webhook` receives owner-only Telegram updates. Supabase Cron invokes `forward-tick` every minute, which atomically claims the next due post and calls Telegram `copyMessage`. No Render HTTP endpoint or background worker is involved.

## Reliability and cost

Free Supabase projects may pause for low activity. Do not promise uninterrupted production scheduling on Free. A paid project avoids the inactivity auto-pause; deployment, provider outages, revoked channel permissions and Telegram errors can still interrupt delivery. Upgrading is a user billing choice: these scripts never buy/upgrade a plan.

Posting accuracy is approximately one minute, plus execution/network delays. On recovery, one configured batch is sent, then normal spacing resumes; no burst of missed slots. The bot menu displays the scheduler's last check in IST. If that time stops advancing for several minutes, inspect Cron and Edge Function logs.

## 1. Log in and apply migrations

In PowerShell, from this checkout:

```powershell
Set-Location 'C:\Users\dell\Documents\Codex\2026-12-06\https-github-com-arpit1344-codex-daisitails\work\codex-daisitails'
npx.cmd --yes supabase login
npx.cmd --yes supabase link --project-ref kminbtmihrqwdnyievzp
npx.cmd --yes supabase db push --remote --dry-run
npx.cmd --yes supabase db push --remote --yes
```

Login is through Supabase's browser flow. If linking asks for the database password, enter it only in the terminal. The two migrations create `fb_settings`, `fb_posts`, `fb_updates`, restricted RPC functions and the minute Cron job. They do not change your Django/Neon tables. An existing project's unrelated migration history must be reconciled before pushing; do not reset the project or use `--include-all` blindly.

RLS is enabled. Browser anon/authenticated roles cannot read the queue or execute control/delivery RPCs. Server-side functions use the project's automatic `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY`. Telegram and Cron endpoints have JWT verification disabled because they use their own separate high-entropy secrets; unauthenticated requests are rejected inside each handler.

## 2. Disable the old scheduling bot on Render

If the new bot token was already added to Render, set **FORWARD_BOT_HOST=supabase** in the Render service environment and deploy latest main. This disables the old forwarding webhook setup and worker; the upload bot continues working. Pause/drain any existing Render queue first. Existing queued posts are **not automatically imported** into the separate Supabase database; re-forward only unsent posts after migration, or arrange a data migration before cutting over. Do not run both delivery engines against the same bot/channel.

## 3. Install functions, secrets, webhook and menu

Run:

```powershell
.venv\Scripts\python.exe scripts/setup_supabase_forward_bot.py --project-ref kminbtmihrqwdnyievzp
```

If the bot already uses the known Render webhook, explicitly move it with:

```powershell
.venv\Scripts\python.exe scripts/setup_supabase_forward_bot.py --project-ref kminbtmihrqwdnyievzp --move-from-render
```

The installer asks locally for:

- **@VideoForwarbot token**, entered without echo. The upload bot's token is not used.
- Your **numeric Telegram ID** (the existing TELEGRAM_ADMIN_ID value).

The authenticated Supabase CLI configures Vault directly. No service_role key or access token needs to be copied or shared.

Do not paste credentials into chat. The installer generates independent webhook/Cron secrets; saves the four bot secrets with Supabase CLI; deploys both functions; stores the Cron credential in Supabase Vault through a privileged CLI database query; checks the tick endpoint; and registers the new Telegram webhook/menu. Secret file contents and token-bearing HTTP error URLs are never printed. Temporary secret files are removed even on failure.

If both functions have already been deployed, add **--configure-only** to skip re-deployment and just finish secret/webhook setup. Native Windows PowerShell execution-policy errors with npx.ps1 can be avoided by using **npx.cmd**; changing execution policy is unnecessary.

If installation is interrupted, re-run it. This rotates function secrets and updates Vault. Do not run the installer during a time-critical active posting slot; secret rotation/deployment has a short transition period. A deployed function alone does not mean the bot is connected: setup must finish with webhook verification.

## 4. Activate in Telegram

1. Open **https://t.me/VideoForwarbot** and send **/start**.
2. Add the bot as channel admin with Post Messages enabled.
3. Tap **Connect channel**, then forward a channel post or send the private channel's `-100...` ID. A private invite link is not a channel ID.
4. Forward original messages or paste links. One message is one scheduled post; photos and captions stay together. Bare domains, Telegram URL entities, hidden hyperlinks and available URL buttons are recognized. Forwarded media messages also queue when no visible URL is present; album members remain separate posts. Forwarded channel posts are deduplicated by their original channel/message identity, so distinct posts sharing a generic channel link are retained. Other forwards use content/media identity; pasted links use identical URL sets.
5. Set **Change interval**, then **Messages per batch**, then **Start / First batch now**. Example: batch size 10 + interval 30 minutes sends the first available ten immediately, then up to ten every 30 minutes. Forward the whole group before pressing Start. Choose 1, 5, 10, 20 or send a custom number from 1–20. Repeated Start while already running does not send extra batches or reset the interval. Pausing and resuming begins a new immediate first batch. Defaults for a new owner: one hour and one message per batch; menu settings persist.
6. Check **Scheduler last checked**, pending count and sent count. Pause/remove/review/clear/disconnect are menu buttons. Bulk input acknowledges item 1 and every 10 pending posts rather than sending 200 replies.

Original source messages must remain accessible to the bot until copied. Protected messages cannot be copied. A Telegram timeout or crashed delivery is marked **uncertain** to avoid automatic duplicate sends; check the destination, then retry/discard via **Failed / uncertain**. Explicit Telegram client rejections, including rate limits, become failed for review. Pause/disconnect stops new claims; a send already in flight may finish.

Batch messages are sequential, with at least 1.1 seconds of additional spacing between requests. They arrive as separate channel posts, not a combined message or album. A short queue sends the available posts without waiting for a full batch. Changing batch size affects the next batch and does not alter interval or resume a paused bot. Pause/disconnect and clear are rechecked between sends; unsent reservations return to the queue. A rate-limit/error stops the current batch, and unattempted messages remain queued for a later slot. A bounded execution budget may also stop a slow batch early without losing its unsent messages. Crashed reservations are recovered after the two-minute lease; attempted but unacknowledged posts still require review. The minute Cron HTTP timeout is 125 seconds to allow paced batches to finish.

## Checks and troubleshooting

- Supabase Dashboard → Integrations/Cron: `video-forward-bot-tick` should be active every minute. Inspect job history and `net._http_response` for the corresponding HTTP statuses.
- Edge Functions → `forward-tick` / `forward-webhook`: check errors without sharing secrets.
- HTTP 403 on tick: Vault Cron secret and `FORWARD_CRON_SECRET` differ; re-run installer.
- No Cron HTTP requests: verify Vault contains `forward_bot_project_url` and `forward_bot_cron_secret`; the job deliberately does nothing before configuration.
- Native menu absent: send `/start`. Old Render menu messages are deliberately ignored; new callbacks use a separate prefix to prevent an old Remove button targeting a different new queue item.
- New links not entering the queue: forwarded links/media take priority over unfinished batch/interval input forms. Unrecognized non-forwarded content now gets an explicit explanation instead of a silent menu reply. Check the pending count after forwarding; the first accepted item and every ten pending items get a progress acknowledgement.
- If Windows Application Control blocks the newer Supabase CLI executable, the installer uses the tested official `supabase@3.5.0` release. No Windows security policy needs to be disabled.
- Telegram HTTP 400 while registering a chat-scoped menu before the owner's first private message is nonfatal. Setup keeps the webhook; `/start` or `/menu` retries native command registration while displaying working inline controls. The owner ID must be your personal user ID, not the bot ID/token prefix.
- `forward-tick/setup` is a maintenance endpoint protected by the same private Cron credential. It rechecks bot identity, preserves unrelated webhooks, configures only the fixed project webhook, and reports a safe stage/code without credentials. This allows an administrator to finish a partial setup using the Vault credential without re-entering the bot token.
- Function returns 503: check the four secrets and database migrations. The bot is not considered live until a real owner message and timed channel post have been tested.

## Local validation

```powershell
node --test supabase/tests/core.test.mjs
```

The PostgreSQL SQL tests additionally need `@electric-sql/pglite` installed outside production dependencies. Set `PGLITE_MODULE` to its ESM entry URL, then run `node --test supabase/tests/*.test.mjs`. These tests run the real queue migration, including permissions, duplicate/replay controls, claims, failures and 200-link bulk input. PGlite is single-process, so hosted Postgres concurrency and actual Cron/HTTP execution still require deployment validation.

References:
- https://supabase.com/docs/guides/functions/schedule-functions
- https://supabase.com/docs/guides/functions/auth
- https://supabase.com/docs/guides/platform/free-project-pausing
- https://core.telegram.org/bots/api#copymessage
