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
**Publish and send link** to publish and receive its thumbnail and main-site watch
link in the same chat. Retry publishing if Telegram message delivery fails.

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
and sends the main-site watch link back to the owner. No Mini App is needed.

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
