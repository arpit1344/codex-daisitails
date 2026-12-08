const backend = __BACKEND_ORIGIN__;
const published = __PUBLISHED_VIDEOS__;
const juicyPopUnder = `<!-- JuicyAds v3.2P Start -->
<script type="text/javascript">var juicy_tags = ['a', 'img'];</script>
<script type="text/javascript" src="https://js.juicyads.com/jp.php?c=4474z233t254u4r2p2f4y2c4a4&u=https%3A%2F%2Fwww.juicyads.rocks"></script>
<!-- JuicyAds v3.2P End -->`;
function injectJuicyBanners(html) {
  const zones = [[1137816, 308, 286], [1137817, 300, 100], [1137815, 300, 100]];
  const missing = zones.filter(([id]) => !html.includes('id="' + id + '"'));
  if (!missing.length) return html;
  const library = html.includes('https://poweredby.jads.co/js/jads.js') ? ''
    : '<script type="text/javascript" data-cfasync="false" async src="https://poweredby.jads.co/js/jads.js"></script>';
  const slots = missing.map(([id, width, height]) => `<ins id="${id}" data-width="${width}" data-height="${height}" style="flex:none"></ins>
<script type="text/javascript" data-cfasync="false" async>(adsbyjuicy = window.adsbyjuicy || []).push({'adzone':${id}});</script>`).join('\n');
  const banner = '<div class="juicy-banner" style="display:flex;flex-direction:column;align-items:center;gap:1rem;margin:1rem auto">' + library + slots + '</div>';
  return html.includes('</main>') ? html.replace('</main>', banner + '</main>') : html.replace('</body>', banner + '</body>');
}

async function engagement(request, db, path, published) {
  const headers = new Headers({ 'Cache-Control': 'no-store' });
  const reply = (body, status = 200) => Response.json(body, { status, headers });
  if (!db) return reply({ error: 'Counts are temporarily unavailable.' }, 503);

  if (path === '/api/engagement/stats/' && request.method === 'GET') {
    const { results: views } = await db.prepare(`SELECT slug, SUM(views) AS views,
      SUM(views > 0) AS unique_viewers, SUM(reaction = 1) AS likes,
      SUM(reaction = -1) AS dislikes FROM video_visitors GROUP BY slug`).all();
    const { results: activity } = await db.prepare('SELECT slug, SUM(opens) AS opens, SUM(play_clicks) AS play_clicks FROM video_activity GROUP BY slug').all();
    const unique = await db.prepare('SELECT COUNT(DISTINCT visitor) AS count FROM video_visitors WHERE views > 0').first();
    const videos = Object.fromEntries(Object.entries(published).map(([slug, baseline]) => [slug, {
      views: baseline, unique_viewers: 0, likes: 0, dislikes: 0, opens: 0, play_clicks: 0,
    }]));
    for (const row of views) videos[row.slug] = { ...(videos[row.slug] || {}), ...row,
      views: row.views + (published[row.slug] || 0) };
    for (const row of activity) videos[row.slug] = { ...(videos[row.slug] || {}), ...row };
    return reply({ videos, unique_viewers: unique.count, generated_at: new Date().toISOString() });
  }

  if (path === '/api/engagement/' && request.method === 'GET') {
    const { results } = await db.prepare('SELECT slug, SUM(views) AS views FROM video_visitors GROUP BY slug').all();
    return reply(Object.fromEntries(results.filter(row => Object.hasOwn(published, row.slug) || /^telegram-[a-f0-9]{32}$/.test(row.slug)).map(row => [row.slug, row.views])));
  }

  const match = /^\/api\/engagement\/([\w-]+)\/(view|like|dislike|clear|open|click)?\/?$/.exec(path);
  if (!match || !Object.hasOwn(published, match[1])) return reply({ error: 'Video not found.' }, 404);
  const [, slug, action] = match;
  if (request.method !== (action ? 'POST' : 'GET')) return reply({ error: 'Method not allowed.' }, 405);
  if (action && request.headers.get('Origin') !== new URL(request.url).origin) return reply({ error: 'Invalid origin.' }, 403);

  let visitor = /(?:^|;\s*)vt_visitor=([a-f\d-]{36})(?:;|$)/.exec(request.headers.get('Cookie') || '')?.[1];
  if (!visitor) {
    visitor = crypto.randomUUID();
    headers.set('Set-Cookie', 'vt_visitor=' + visitor + '; Path=/api/engagement/; Max-Age=31536000; HttpOnly; Secure; SameSite=Lax');
  }

  if (action === 'view') {
    const day = new Date().toISOString().slice(0, 10);
    await db.prepare(`INSERT INTO video_visitors (slug, visitor, views, last_view_day) VALUES (?, ?, 1, ?)
      ON CONFLICT(slug, visitor) DO UPDATE SET views = views + 1, last_view_day = excluded.last_view_day
      WHERE last_view_day IS NULL OR last_view_day < excluded.last_view_day`).bind(slug, visitor, day).run();
  } else if (action === 'open' || action === 'click') {
    const column = action === 'open' ? 'opens' : 'play_clicks';
    await db.prepare(`INSERT INTO video_activity (slug, visitor, ${column}) VALUES (?, ?, 1)
      ON CONFLICT(slug, visitor) DO UPDATE SET ${column} = ${column} + 1`).bind(slug, visitor).run();
  } else if (action) {
    const reaction = { like: 1, dislike: -1, clear: 0 }[action];
    await db.prepare(`INSERT INTO video_visitors (slug, visitor, reaction) VALUES (?, ?, ?)
      ON CONFLICT(slug, visitor) DO UPDATE SET reaction = excluded.reaction`).bind(slug, visitor, reaction).run();
  }

  const stats = await db.prepare(`SELECT COALESCE(SUM(views), 0) AS views,
      COALESCE(SUM(reaction = 1), 0) AS likes, COALESCE(SUM(reaction = -1), 0) AS dislikes,
      COALESCE(MAX(CASE WHEN visitor = ? THEN reaction END), 0) AS reaction
      FROM video_visitors WHERE slug = ?`).bind(visitor, slug).first();
  return reply({ ...stats, views: stats.views + published[slug] });
}

async function uploadPage(request, path, context) {
  const cache = caches.default;
  const key = new Request(new URL(path, request.url), { method: 'GET' });
  const stored = await cache.match(key);
  if (stored) return stored;
  try {
    const upstream = path === '/api/uploads/' ? '/public/uploads/'
      : '/public/uploads/' + path.split('/')[2] + '/';
    const source = await fetch(new URL(upstream, backend), { redirect: 'manual' });
    if (!source.ok) return new Response('Video unavailable. Please retry.', {
      status: source.status === 404 ? 404 : 503, headers: { 'Cache-Control': 'no-store' },
    });
    const headers = new Headers({ 'Content-Type': 'text/html; charset=utf-8',
      'Cache-Control': 'public, max-age=30' });
    let html = await source.text();
    if (path !== '/api/uploads/' && !html.includes('data-id="juicyads-native-ads"')) {
      html = html.replace('</body>', '<!-- JuicyAds Native Interstitials v1.0 -->\n<script type="text/javascript" data-id="juicyads-native-ads" data-ad-zone="1137813" data-targets="a" src="https://js.juicyads.com/juicyads.native-ads.min.js"></script>\n</body>');
    }
    if (path !== '/api/uploads/' && !html.includes('data-juicy-float="1137814"')) {
      html = html.replace('</body>', '<!-- Start JuicyAds Float Ad -->\n<script type="text/javascript" data-juicy-float="1137814">juicy_adzone = \'1137814\';</script>\n<script type="text/javascript" src="https://poweredby.jads.co/js/jfc.js" charset="utf-8"></script>\n<!-- End JuicyAds Float Ad -->\n</body>');
    }
    if (path !== '/api/uploads/') {
      html = html.replace(/<a\b([^>]*\bid="edge-play"[^>]*)>([\s\S]*?)<\/a>/g,
        (_, attrs, content) => '<button type="button"' + attrs.replace(/\s+href="[^"]*"/g, '') + '>' + content + '</button>');
      html = injectJuicyBanners(html);
    }
    if (path !== '/api/uploads/' && !html.includes('jp.php?c=4474z233t254u4r2p2f4y2c4a4')) {
      html = html.replace('</body>', juicyPopUnder + '\n</body>');
    }
    const response = new Response(html, { status: 200, headers });
    context.waitUntil(cache.put(key, response.clone()));
    return response;
  } catch {
    return new Response('Video unavailable. Please retry.', { status: 503 });
  }
}

function unavailable(status = 503) {
  return new Response('Video playback is temporarily unavailable.', {
    status,
    headers: { 'Cache-Control': 'no-store', 'Content-Type': 'text/plain; charset=utf-8' },
  });
}

async function linkHubData(request, context) {
  const cache = caches.default;
  const key = new Request(new URL('/api/links/', request.url));
  const backupKey = new Request(new URL('/_link-hub-backup/', request.url));
  const cached = await cache.match(key);
  if (cached) return cached;
  try {
    const upstream = await fetch(new URL('/public/links/', backend), { redirect: 'manual' });
    if (!upstream.ok) throw new Error('Link backend unavailable');
    const data = await upstream.json();
    if (!Array.isArray(data.links)) throw new Error('Invalid link data');
    const response = Response.json(data, { headers: { 'Cache-Control': 'public, max-age=30', 'X-Robots-Tag': 'noindex' } });
    const backup = Response.json(data, { headers: { 'Cache-Control': 'public, max-age=300', 'X-Robots-Tag': 'noindex' } });
    context.waitUntil(Promise.all([cache.put(key, response.clone()), cache.put(backupKey, backup)]));
    return response;
  } catch {
    return await cache.match(backupKey) || Response.json({ error: 'Links are temporarily unavailable.' }, {
      status: 503, headers: { 'Cache-Control': 'no-store' },
    });
  }
}

export default {
  async fetch(request, env, context) {
    const path = new URL(request.url).pathname;
    if (path === '/api/links/') {
      if (!['GET', 'HEAD'].includes(request.method)) return unavailable(405);
      const response = await linkHubData(request, context);
      return request.method === 'HEAD' ? new Response(null, response) : response;
    }
    const uploadMatch = /^\/videos\/(telegram-[a-f0-9]{32})\/$/.exec(path);
    if (path === '/api/uploads/' || uploadMatch) {
      if (!['GET', 'HEAD'].includes(request.method)) return unavailable(405);
      const page = await uploadPage(request, path, context);
      return request.method === 'HEAD' ? new Response(null, page) : page;
    }
    if (path.startsWith('/api/engagement/')) {
      try {
        const known = { ...published };
        const slug = /^\/api\/engagement\/(telegram-[a-f0-9]{32})\//.exec(path)?.[1];
        if (slug) {
          const page = await uploadPage(request, '/videos/' + slug + '/', context);
          if (page.ok) known[slug] = 0;
        }
        return await engagement(request, env.ENGAGEMENT, path, known);
      } catch {
        return Response.json({ error: 'Counts are temporarily unavailable.' }, { status: 503 });
      }
    }
    const match = /^\/videos\/([\w-]+)\/play\/$/.exec(path);
    if (!match) return env.ASSETS.fetch(request);
    if (!['GET', 'HEAD'].includes(request.method)) return unavailable(405);

    const watch = new URL('/videos/' + match[1] + '/', backend);
    try {
      const page = await fetch(watch, { redirect: 'manual' });
      if (!page.ok) return unavailable(page.status === 404 ? 404 : 503);

      let source;
      const rendered = new HTMLRewriter().on('video source[src]', {
        element(element) {
          source ??= element.getAttribute('src');
        },
      }).transform(page);
      await rendered.text();
      if (!source) return unavailable();

      const media = new URL(source.replaceAll('&amp;', '&'), watch);
      const neon = media.hostname.endsWith('.neon.tech') &&
        media.searchParams.has('X-Amz-Signature');
      const local = media.origin === watch.origin && media.pathname.startsWith('/media/');
      if (media.protocol !== 'https:' || media.username || media.password || !(neon || local)) {
        return unavailable();
      }
      return new Response(null, {
        status: 302,
        headers: { Location: media.href, 'Cache-Control': 'no-store' },
      });
    } catch {
      return unavailable();
    }
  },
};
