# Free VPS + 500 MB Telegram forwarding

This is a manual setup guide. No VPS, cloud account, domain, or Telegram API
application has been created for you. Keep the working Render bot unchanged
until the new server's HTTPS health check passes. The prepared Compose stack
has not yet been run against a real VPS or a real 500 MB Telegram file.

## 1. Get an Always Free server

Open [Oracle Cloud Free Tier](https://www.oracle.com/cloud/free/) and create your
own account. Complete the identity/payment verification shown during signup
yourself; do not send card details, OTPs or passwords in chat.

In your tenancy's **home region**, open Compute → Instances → Create instance.
Choose Ubuntu 24.04 and an **Always Free eligible** A1 Flex configuration within
your allowance. Oracle's current documentation lists a total allowance equivalent
to **2 OCPUs / 12 GB RAM**, with a combined **200 GB** free boot/block-volume
allowance. A 50 GB boot disk is enough to start. Check the console's cost/eligibility
display before creating anything; do not select a paid replacement shape.

Save the generated SSH private key locally and assign a public IP. If Oracle
shows “out of host capacity”, another availability domain or a later retry may
be needed. Always Free idle instances can be reclaimed, so this is not a
guaranteed permanent server. Source: [Oracle's current resource limits](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm).

In the instance's network security rules allow TCP 80 and 443 from the Internet.
Restrict TCP 22 to your own public IP where possible. Do not open port 8081 or
8000: the Telegram API and Django app remain inside Docker's private network.

## 2. Create a free HTTPS hostname

Use your own domain, or sign in to [Duck DNS](https://www.duckdns.org/) and create
a free name such as `YOUR-UNIQUE-NAME.duckdns.org`. Set its IPv4 address to the
VPS public IP and click Update IP. Avoid adding an IPv6 record unless it reaches
the same VPS. Caddy will request a certificate automatically once DNS and ports
80/443 work. Keep this hostname stable; update its DNS if the VPS IP changes.

## 3. Create Telegram application credentials

Sign in to [my.telegram.org](https://my.telegram.org/) yourself. Open API development
tools and create an application. Keep its **api_id** and **api_hash** private.
They are separate from your existing BotFather bot token; you need both sets.

## 4. Connect to Ubuntu and install Docker

On your Windows PowerShell, use the downloaded key and actual public IP:

```powershell
ssh -i "C:\path\to\your-key.key" ubuntu@YOUR_VPS_IP
```

On the Ubuntu server:

```bash
sudo apt-get update
sudo apt-get install -y docker.io docker-compose-v2 git
sudo systemctl enable --now docker
git clone https://github.com/arpit1344/codex-daisitails.git
cd codex-daisitails/deploy/telegram-vps
cp environment.example .env
chmod 600 .env
nano .env
```

If the repository is private, authenticate through your own GitHub account;
do not embed a GitHub token in the clone URL or paste one in chat.

## 5. Fill the private environment file

Fill every blank in `.env` using your Render environment values for the existing
Neon database, object storage, Django secret, bot token and numeric admin ID.
Use the **same database and bucket**, so the existing main website sees videos
published by this bot. Set the new hostname in all three places:

```dotenv
CADDY_DOMAIN=YOUR-UNIQUE-NAME.duckdns.org
DJANGO_ALLOWED_HOSTS=YOUR-UNIQUE-NAME.duckdns.org,localhost,127.0.0.1
TELEGRAM_SITE_ORIGIN=https://YOUR-UNIQUE-NAME.duckdns.org
```

Add your Telegram `api_id` and `api_hash`. For `TELEGRAM_WEBHOOK_SECRET`, use the
same custom value as Render, or leave it empty only if the Django secret and bot
token match on both servers. Preserve actual special characters in secrets and
use appropriate dotenv quoting rather than changing their values.

The stack uses the community-maintained
[aiogram Telegram Bot API image](https://github.com/aiogram/telegram-bot-api),
with local mode and a persistent shared volume. The web app mounts that volume
read-only. FFmpeg is installed in the app image for both ARM and x86 servers.

## 6. Start and verify the new server before switching the bot

```bash
sudo docker compose build web
sudo docker compose up -d
sudo docker compose ps
curl --fail https://YOUR-UNIQUE-NAME.duckdns.org/health/
```

The last command must return `{"status":"ok"}`. Open the new host's `/admin/`
and `/telegram/upload/` pages yourself. The upload page intentionally requires
Telegram Mini App authorization before uploading. Starting this stack does
**not** switch the existing Telegram webhook; automatic bot configuration is
disabled in its Compose environment.

If startup fails, inspect only what is needed with
`sudo docker compose logs --tail=50 web`; do not share output containing tokens,
database URLs, signed media URLs or API credentials.

## 7. Switch the bot explicitly

First, in **Render → Environment**, set:

```dotenv
TELEGRAM_CONFIGURE_BOT=0
TELEGRAM_PROCESS_JOBS=0
```

Deploy those settings. This prevents Render from re-registering the cloud bot
webhook or claiming large-file jobs. Keep Render running for the existing public
catalog backend and dashboard. On the VPS, run:

```bash
sudo docker compose exec web python manage.py configure_telegram --migrate-from-cloud
```

This explicitly logs the bot out of Telegram's hosted Bot API and registers its
webhook on the VPS. It also attempts to add the new Mini App origin to storage
CORS while retaining existing rules. Confirm `Telegram upload webhook configured`
and `Telegram browser upload CORS configured` in the result. If CORS cannot be
set through the S3 API, allow PUT with Content-Type from the exact new HTTPS
origin in your storage provider's settings before testing webpage uploads.

Telegram requires logging out of the hosted API before switching. Its local
API removes the hosted download ceiling; our application still caps both
paths at **500,000,000 bytes**. Source:
[Telegram local Bot API documentation](https://core.telegram.org/bots/api#using-a-local-bot-api-server).

## 8. Test in this order

1. Send `/start` in the existing bot chat. It should now say **500 MB**.
2. Forward a small test video; check its preview, main-site link and playback.
3. Forward a file larger than 20 MB, then a file near 500 MB. Allow processing
   time: the local API downloads it to the VPS, then the app stores it in Neon.
4. Test the webpage option and its automatic thumbnail from the bot's new button.
5. Connect your private channel using `/connect`, forward a channel message, and
   confirm `/channel`. Upload a small video and check both delivery destinations.

Do not claim the 500 MB path is working until this real-file test completes.
The prepared automated tests exercise path restrictions and queue behavior with
small fixtures; they do not download a real 500 MB Telegram video.

## Operations and rollback

Keep both `.env` and SSH keys outside Git. Back up application configuration and
keep existing Neon backups; the Telegram cache volume is not your video archive.
Watch disk usage with `df -h` and `sudo docker system df`. Telegram maintains its
own download cache, which can grow as you forward videos. Do not delete the live
API volume while jobs are running. Stop accepting new forwards and plan cache
maintenance before the VPS disk fills up.

To update app code, run `git pull` from the repository, then in this deploy
directory run `sudo docker compose up -d --build`. The current compose file uses
upstream image tags; review upstream changes when updating the API image.

To move back to the hosted API, first log out of the local API deliberately,
disable the VPS Telegram worker, then restore Render's configuration and webhook.
Telegram documents a ten-minute restriction on returning to the hosted API after
`logOut`; allow for that delay. Do not run both bot-configuring hosts at once.
