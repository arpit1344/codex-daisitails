# Cloudflare link-in-bio page

Public URL: `https://video-tales.pages.dev/links/`.
Use this URL in your Instagram profile or as a landing page. The page is served
from Cloudflare Pages; the existing Django/Neon backend stores its links, profile
and images. It does not create an Instagram campaign or guarantee ad approval.

## Manage it from the owner bot chat

Only the configured Telegram owner can make changes. Send `/links` to see the
page URL, commands, link IDs and whether each link is shown or hidden.

```text
/addlink My Telegram channel | https://t.me/YOUR_CHANNEL | Join our updates
/addlink My website | https://example.com | Visit my website
/editlink 2 New title | https://example.com/new | New description
/linkphoto 2
```

After `/linkphoto 2`, send the photo. Alternatively send a photo with the full
`/addlink Title | URL | Description` command as its caption. A photo caption
`/editlink ID ...` or `/linkphoto ID` also replaces that card's image directly.
Photos must be valid raster images up to 5 MiB; they are resized and re-encoded
as WebP without original image metadata. These photos and links are public.

```text
/movelink 2 1
/hidelink 2
/showlink 2
/removelink 2
/hubtitle My channels
/hubbio Find my channels and videos here.
/hubphoto
/hubads off
/hubads on
/cancel
```

`/movelink ID POSITION` reorders cards. Hide/remove are reversible: use
`/showlink ID` to restore the card. `/hubphoto` asks for a profile image.
`/cancel` stops a pending photo operation. Existing video-upload, channel-sharing,
password-recovery and title commands remain available.

## Deployment and availability

Deploy the latest Django code and migration `0010_link_hub` to Render, then use
the bot commands. The migration creates the profile and one editable default
link to the existing video website. Render startup already runs migrations.

Cloudflare hosts the standalone `/links/index.html`, CSS and JS. Its Worker
serves `/api/links/` by requesting the fixed backend `/public/links/` endpoint.
The JSON response is cached for 30 seconds with a five-minute stale backup for
temporary backend errors. The page refreshes once per minute, so changes may
take about a minute to appear. Photos use the existing private object's signed
read URLs; the page itself does not expose storage credentials or bot tokens.

The static page and existing website shortcut remain visible if the backend is
waking up. Newly managed cards and photos still require that backend connection;
the interface offers Refresh links if loading takes too long. This is not a
fully offline or Cloudflare-only database implementation.

## Ads

The link page uses the existing JuicyAds 300×100 banner zones `1137817` and
`1137815`, clearly separated from the cards, and loads their shared library once.
Popup, popunder, float and native-interstitial scripts from video pages are not
included on this page. `/hubads off` disables the link page's banner placements;
it does not change the existing video-site ads. Eligibility, fill, earnings and
Instagram promotion approval remain decisions of the respective platforms.
