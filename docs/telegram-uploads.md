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
a title, video (MP4, WebM or OGV, up to 250 MiB) and thumbnail (up to 5 MiB).
The video uploads directly to private storage and is saved as a draft. Tap
**Publish and send link** to publish and receive its thumbnail and Render watch
link in the same chat. Retry publishing if Telegram message delivery fails.

The bot sends the main `video-tales.pages.dev` watch link. The Cloudflare Worker
serves new upload watch pages from Django with the existing main-domain ad
placements. The static catalog fetches published upload cards in the background
and refreshes every minute. Responses are cached for 30 seconds. The existing
static videos and assets are preserved. Newly uploaded pages and thumbnails
still depend on Render and object storage being available.
Directly sending video files to the bot chat is not supported by this flow.
