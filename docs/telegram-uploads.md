# Telegram phone uploads

Set `TELEGRAM_BOT_TOKEN`, `TELEGRAM_ADMIN_ID` (owner's numeric user ID), and
`TELEGRAM_SITE_ORIGIN=https://video-tales.onrender.com` in Render. Keep the token
in environment settings; never put it in source control or screenshots.

The start script registers `/telegram/webhook/` automatically. An optional
`TELEGRAM_WEBHOOK_SECRET` can contain 1–256 letters, digits, underscores or
hyphens; otherwise a stable secret is derived using Django's secret key.
An existing webhook pointing elsewhere is preserved and setup reports an error.
To retry manually, run `python manage.py configure_telegram` on the host.

The private S3-compatible bucket must allow browser PUT requests from the exact
`TELEGRAM_SITE_ORIGIN`, including the `Content-Type` header. Preserve other CORS
rules. A lifecycle rule for `video-tales/telegram-staging/` can expire abandoned
uploads where supported.

In the owner's private bot chat, send `/start` and tap **Upload Video**. Select
a title and video (MP4, WebM or OGV, up to 500 MB / 500,000,000 bytes). The browser extracts and
previews a thumbnail from the video automatically. A custom thumbnail (up to
5 MiB) is optional, and is also a fallback for unsupported browser codecs.
The video uploads directly to private storage and is saved as a draft. Tap
**Publish and send link** to publish. A background job generates a muted,
up-to-three-second H.264 MP4 preview and sends it with the main-site watch link
in its caption and a Watch full video button. The caption survives ordinary
Telegram forwarding to a group. The bot does not post to groups automatically.

The bot sends the main `video-tales.pages.dev` watch link. The Cloudflare Worker
serves new upload watch pages from Django with the existing main-domain ad
placements. The static catalog fetches published upload cards in the background
and refreshes every minute. Responses are cached for 30 seconds. The existing
static videos and assets are preserved. Newly uploaded pages and thumbnails
still depend on Render and object storage being available.
## Direct send or forward

Send or forward an MP4, WebM or OGV video to the bot's private chat from the
configured owner account. Add a caption to use its first line as the title.
The webhook queues the file in PostgreSQL and immediately returns. The existing
import worker downloads it from Telegram, extracts a video frame using bundled
FFmpeg, stores the video and thumbnail in object storage, publishes the video,
and sends the same shareable MP4 preview and main-site watch link back to the
owner. No Mini App is needed. Preview clips are retained in private object
storage, so message delivery retries do not need to render them again.
For an existing published video, send `/preview https://video-tales.pages.dev/videos/VIDEO-SLUG/`
in the owner's bot chat to request its preview again without uploading the video.

Telegram's hosted Bot API limits downloads to 20 MB; this flow conservatively
accepts up to 20,000,000 bytes. Larger files receive a clear message offering
the existing 500 MB direct-storage upload page. Upload URLs allow one hour to
start a request; finish/publish tickets and Telegram authorization expire after
two hours. Larger chat-forward downloads require
a separately hosted local Telegram Bot API server, which is not configured.

Webhook redeliveries reuse the existing job. Failed work retries up to three
times; message delivery retries reuse a saved video. A stopped processing job
is recovered after twenty minutes. Do not log Telegram file download URLs:
they contain the bot token. End-to-end delivery still requires a real owner
Telegram message after deploying the migration and worker changes.


## Private channel publishing

Add the bot as a channel administrator with Post Messages enabled. In the
owner's private bot chat send `/connect`, then forward one message from that
channel. Alternatively send `/connect -100CHANNEL_ID` (or a public @username).
The bot verifies that the target is a channel and it has posting permission.
Use `/channel` to inspect the connection and `/disconnect` to stop future posts.
A private invite URL alone cannot be resolved as a Bot API chat ID. Channels
that block forwarding require the numeric ID method.

New upload jobs record the connected destination. The worker sends the preview
and link to the owner and channel separately. Channel retries retain the owner
success flag to avoid resending the owner's copy. Disconnecting or changing the
channel prevents a queued job from posting to an old destination. Delivery is
not exactly-once if a process stops between Telegram accepting a message and
saving its delivery flag.

## Statistics dashboard

Open `/dashboard/` on the Django host and sign in with an admin/staff account.
The page combines upload totals with Cloudflare D1 aggregate metrics, refreshes
every 30 seconds, and exports CSV. Views retain existing baselines and count
playback once per browser per UTC day. Link opens track watch-page visits;
play clicks track the primary Play video button. Unique viewers are distinct
browser cookies with playback, not verified people. Cookie deletion, devices
and blocked requests affect these estimates. Existing clicks cannot be recovered.
Adsterra clicks/revenue are not supplied by this website tracker.

The aggregate `/api/engagement/stats/` endpoint returns counts only and is public;
individual visitor identifiers, IP addresses and Telegram identities are never
returned. The management dashboard and its Django data endpoint require staff
login. Apply `videos/edge-engagement.sql` to D1 before publishing the Worker.
For 500 MB chat forwarding, follow `docs/free-vps-telegram-guide.md`; preparing
those files does not provision a server or activate the new limit on Render.


## Admin password recovery

The public catalog no longer links to admin. Keep the admin/dashboard URLs in
personal bookmarks. The admin login page's Forgot login credentials link opens
instructions for the already authorized Telegram owner account.

Send `/resetpassword` to the bot, or open its `?start=reset_password` link and
press Start. The bot sends the owner a protected, non-previewed HTTPS reset link.
It is never sent to a connected channel. The link uses Django's password-reset
token generator, expires after 15 minutes, and is invalidated by changing the
password. Django's password validators and CSRF protection remain enabled.

Recovery targets only the configured active superuser named by
`DJANGO_SUPERUSER_USERNAME`. Links use `ADMIN_SITE_ORIGIN` if configured, otherwise
`TELEGRAM_SITE_ORIGIN`; no request Host header is used to construct them. Existing
email infrastructure is not required. Access to the configured Telegram owner
account is therefore an admin recovery credential; protect that account.

If an old `DJANGO_ADMIN_RECOVERY_UNTIL` environment override is still present,
remove it or set it to 0 so startup recovery cannot overwrite a newly chosen
password during its active window. If Telegram access is lost, recovery through
the Render environment remains available using the existing time-limited
bootstrap-admin mechanism; no public password-reset bypass is added.


## Bulk uploads and titles

On the upload page select multiple videos. Review the separate title field for
each file, then upload drafts. A checkbox can publish each successful file
automatically; otherwise Publish saved drafts publishes only completed drafts.
Each file keeps its own signed ticket and upload state. Retrying a failed batch
does not re-upload successful drafts. The page must remain open, and its Telegram
authorization still expires after two hours. Limits apply per file, not to the
combined selection. Unsupported browser codecs may require a custom thumbnail.

In Telegram, select and forward multiple videos: each update becomes its own
durable job, including files in one album. Captions supply titles. Numeric-only
filenames receive a generic readable title instead of just their numbers.
Reply to an individual acknowledgement with the title you want for that file.
You can also send `/title last Your chosen title` or
`/title https://video-tales.pages.dev/videos/VIDEO-SLUG/ Your chosen title`.
Only the configured owner can edit titles. Published website titles update with
the usual catalog/cache delay. The bot attempts to edit captions on its recorded
owner/channel preview messages; old messages without saved IDs require a new
`/preview VIDEO_LINK`. Copies forwarded elsewhere are not edited automatically.
