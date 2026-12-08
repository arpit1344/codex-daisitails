import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';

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
    return new Response('<html>Video with ads</html>');
  };
  const pending = [];
  const context = { waitUntil: promise => pending.push(promise) };
  const request = new Request('https://video-tales.pages.dev/videos/' + slug + '/');
  const first = await worker.fetch(request, {}, context);
  assert.equal(first.status, 200);
  assert.equal(first.headers.get('X-Robots-Tag'), null);
  assert.match(await first.text(), /Video with ads/);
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
