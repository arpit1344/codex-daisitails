# VideoForwarbot setup

For the selected Supabase hosting plan, follow [Supabase deployment](supabase-forward-bot.md). The Render-only instructions below are the previous alternative. Set `FORWARD_BOT_HOST=supabase` on Render before moving its webhook.

The separate @VideoForwarbot accepts owner-only private link messages and schedules copies to one connected channel. It does not download Diskwala files, scrape sites, or log in as your personal Telegram account.

## Deploy and connect

1. In the existing Render **video-tales → Environment**, add **FORWARD_BOT_TOKEN** with the new bot's BotFather token. Keep the existing TELEGRAM_BOT_TOKEN unchanged. Never paste either token into chat, git, screenshots or a public URL.
2. FORWARD_BOT_ADMIN_ID can be omitted to reuse the existing numeric TELEGRAM_ADMIN_ID. For a different owner, set this to their numeric Telegram user ID.
3. Set **FORWARD_BOT_SITE_ORIGIN=https://video-tales.onrender.com**. Optional FORWARD_BOT_USERNAME defaults to VideoForwarbot.
4. Save and deploy the latest main commit. Startup applies migrations, registers the separate webhook and owner command menu, and starts a dedicated forwarding worker. No new Cloudflare frontend deployment is required.
5. Open @VideoForwarbot privately and send **/start** once. Add it to the destination private channel as admin with **Post Messages** permission.
6. Tap **Connect channel**, then forward a channel post or send its -100... numeric ID. A t.me/+... invite link cannot identify the private destination. Bot permissions are checked before connecting.
7. Forward your link messages, select **Change interval**, then **Start / Resume**. Default interval is 60 minutes. First post is sent one full interval after Start. Pause, queue, remove, clear with confirmation, and disconnect are buttons.

## Behavior and limits

- One incoming link message = one queue item, including its photo and caption. Multiple URLs inside one message remain a single post. Album messages are separate posts; only messages containing a URL are queued. Telegram protected messages cannot be copied. Original messages must remain accessible to the bot until copied.
- Both plain HTTP/HTTPS URLs and hidden text hyperlinks in captions are accepted. Identical URL sets already queued/sent are skipped. Cancelled posts may be added again. There is no fixed 200-message application cap.
- Bulk receipt is quiet: progress acknowledgements for the first item and each ten pending posts. Check View queue for the full count. New arrivals while running join the existing FIFO queue.
- Queue and schedule persist in the database. Restart never resets the queue; missed intervals send one due post when the worker returns, followed by normal spacing. There is no catch-up burst.
- A Telegram timeout may mean the post was accepted. Such posts are marked **uncertain**, never automatically resent. Check your channel, then select **Failed / uncertain → post → retry** or discard. Rejected posts are marked failed. A crash during delivery becomes uncertain after five minutes. This avoids promising exactly-once delivery across a remote API.
- Pause/disconnect stops future claims; a send already in flight may finish. Changing the connected channel pauses scheduling and applies to remaining pending items. Times displayed in the bot are IST.

## Hosting requirement

Render's sleeping free web service cannot guarantee timed posts. The worker runs only while the service is awake. For reliable hourly posting, run the backend/worker on an always-on AWS/VPS instance or an always-on Render service. No paid resource is created by this code.

For a separate worker host, install the repo dependencies, use the same PostgreSQL database and FORWARD_BOT_TOKEN/admin settings, and run:

```sh
python manage.py forward_worker
```

Set **FORWARD_BOT_PROCESS_JOBS=0** on any other backend instance where you want scheduling disabled. The independent upload bot and Cloudflare public site continue using their own settings.

## Existing upload bot menu

Deploying this change also adds the persistent Videos / Links / Channel / Dashboard / Page settings / Reset password keyboard to @Videotalesbot. Send /start or /menu once to display it. Add link, title/URL/description editing, photos, show/hide, position, profile/ads, title changes and preview requests now have guided buttons. Existing typed commands still work. Input forms expire after 30 minutes; Menu/Cancel clears pending input.

Reference: https://core.telegram.org/bots/api#copymessage
