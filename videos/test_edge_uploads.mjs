import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import { DatabaseSync } from 'node:sqlite';

const source = (await readFile(new URL('./edge-playback.js', import.meta.url), 'utf8'))
  .replace('__BACKEND_ORIGIN__', '"https://backend.example"')
  .replace('__PUBLISHED_VIDEOS__', '{"old-video":7}');
const worker = (await import('data:text/javascript;base64,' + Buffer.from(source).toString('base64'))).default;
const slug = 'telegram-' + 'a'.repeat(32);

test('new watch pages keep main-domain URLs, cache safely, and reject mutations', async () => {
  const saved = new Map();
  globalThis.caches = { default: {
    match: async request => saved.get(request.url)?.clone(),
    put: async (request, response) => saved.set(request.url, response),
  }};
  let calls = 0;
  globalThis.fetch = async url => {
    calls++;
    assert.equal(String(url), 'https://backend.example/public/uploads/' + slug + '/');
    return new Response('<html><body>Video with ads<a id="edge-play" href="https://backend.example/videos/test/">Play video</a></body></html>');
  };
  const pending = [];
  const context = { waitUntil: promise => pending.push(promise) };
  const request = new Request('https://video-tales.pages.dev/videos/' + slug + '/');
  const first = await worker.fetch(request, {}, context);
  assert.equal(first.status, 200);
  assert.equal(first.headers.get('X-Robots-Tag'), null);
  const page = await first.text();
  assert.match(page, /Video with ads/);
  assert.match(page, /<button type="button" id="edge-play"/);
  assert.ok(!page.includes('<a id="edge-play"'));
  assert.equal(page.split('data-id="juicyads-native-ads"').length - 1, 1);
  assert.equal(page.split('data-juicy-float="1137814"').length - 1, 1);
  assert.equal(page.split('id="1137816"').length - 1, 1);
  assert.equal(page.split('id="1137817"').length - 1, 1);
  assert.equal(page.split('id="1137815"').length - 1, 1);
  assert.equal(page.split('https://poweredby.jads.co/js/jads.js').length - 1, 1);
  assert.equal(page.split('jp.php?c=4474z233t254u4r2p2f4y2c4a4').length - 1, 1);
  await Promise.all(pending);
  assert.equal((await worker.fetch(request, {}, context)).status, 200);
  assert.equal(calls, 1);
  assert.equal((await worker.fetch(new Request(request, { method: 'POST' }), {}, context)).status, 405);
});

test('unpublished uploads return 404 and cannot record engagement', async () => {
  globalThis.caches = { default: { match: async () => undefined, put: async () => assert.fail() }};
  globalThis.fetch = async () => new Response('Not found', { status: 404 });
  const context = { waitUntil() {} };
  const request = new Request('https://video-tales.pages.dev/videos/' + slug + '/');
  assert.equal((await worker.fetch(request, {}, context)).status, 404);
  const count = await worker.fetch(new Request('https://video-tales.pages.dev/api/engagement/' + slug + '/view', {
    method: 'POST', headers: { Origin: 'https://video-tales.pages.dev' },
  }), { ENGAGEMENT: {} }, context);
  assert.equal(count.status, 404);
});

test('existing static catalog remains served by the existing assets binding', async () => {
  const response = await worker.fetch(new Request('https://video-tales.pages.dev/videos/'), {
    ASSETS: { fetch: async () => new Response('Existing catalog') },
  }, {});
  assert.equal(await response.text(), 'Existing catalog');
});

test('link hub data is cached with a bounded stale fallback and never gets ad HTML', async () => {
  const saved = new Map();
  globalThis.caches = { default: {
    match: async request => saved.get(request.url)?.clone(),
    put: async (request, response) => saved.set(request.url, response),
  }};
  let calls = 0;
  globalThis.fetch = async url => {
    calls++;
    assert.equal(String(url), 'https://backend.example/public/links/');
    return Response.json({ title: 'My links', links: [{ id: 1, title: 'Channel', url: 'https://t.me/channel' }] });
  };
  const pending = [];
  const context = { waitUntil: promise => pending.push(promise) };
  const request = new Request('https://video-tales.pages.dev/api/links/');
  assert.equal((await (await worker.fetch(request, {}, context)).json()).title, 'My links');
  await Promise.all(pending);
  assert.equal((await worker.fetch(request, {}, context)).status, 200);
  assert.equal(calls, 1);
  saved.delete(request.url);
  globalThis.fetch = async () => new Response('Unavailable', { status: 503 });
  const backup = await worker.fetch(request, {}, context);
  assert.equal((await backup.json()).links.length, 1);
  assert.equal((await worker.fetch(new Request(request, { method: 'POST' }), {}, context)).status, 405);
});

test('analytics preserve baselines and deduplicate viewers across videos', async () => {
  const sqlite = new DatabaseSync(':memory:');
  sqlite.exec(await readFile(new URL('./edge-engagement.sql', import.meta.url), 'utf8'));
  sqlite.exec(`INSERT INTO video_visitors (slug,visitor,views) VALUES ('old-video','same-browser',2),('${slug}','same-browser',3);
    INSERT INTO video_activity(slug,visitor,opens,play_clicks) VALUES ('old-video','same-browser',4,2);`);
  const db = { prepare(sql) {
    const statement = sqlite.prepare(sql);
    let args = [];
    return { bind(...values) { args = values; return this; },
      async all() { return { results: statement.all(...args) }; },
      async first() { return statement.get(...args) || null; },
      async run() { return statement.run(...args); } };
  }};
  const result = await worker.fetch(new Request('https://video-tales.pages.dev/api/engagement/stats/'), { ENGAGEMENT: db }, {});
  const stats = await result.json();
  assert.equal(stats.videos['old-video'].views, 9);
  assert.equal(stats.videos['old-video'].play_clicks, 2);
  assert.equal(stats.videos[slug].unique_viewers, 1);
  assert.equal(stats.unique_viewers, 1);
  assert.ok(!JSON.stringify(stats).includes('same-browser'));
  const opened = await worker.fetch(new Request('https://video-tales.pages.dev/api/engagement/old-video/open/', {
    method: 'POST', headers: { Origin: 'https://video-tales.pages.dev', Cookie: 'vt_visitor=aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa' },
  }), { ENGAGEMENT: db }, {});
  assert.equal(opened.status, 200);
  assert.equal(sqlite.prepare('SELECT SUM(opens) AS count FROM video_activity').get().count, 5);
  sqlite.close();
});
