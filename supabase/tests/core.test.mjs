import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createHandlers, extractLinks, parseAction, TelegramError, renderMenu } from '../functions/_shared/forward.mjs';

const env = { FORWARD_BOT_ADMIN_ID: '42', FORWARD_BOT_TOKEN: 'test-token',
  FORWARD_WEBHOOK_SECRET: 'a'.repeat(64), FORWARD_CRON_SECRET: 'b'.repeat(64) };
const snapshot = () => ({ setting: { owner_id: '42', channel_id: '', interval_minutes: 60,
  paused: true, pending_action: '', next_due: '2026-12-09T10:00:00Z' },
  counts: { queued: 0, sent: 0, review: 0 }, posts: [], view: 'menu' });
const request = (update, secret = env.FORWARD_WEBHOOK_SECRET) => new Request('https://example.test', {
  method: 'POST', headers: { 'X-Telegram-Bot-Api-Secret-Token': secret }, body: JSON.stringify(update),
});
const message = (text = '/start', id = 42) => ({ update_id: 1,
  message: { from: { id }, chat: { id, type: 'private' }, text, message_id: 9 } });
const tick = secret => new Request('https://example.test', { method: 'POST', headers: { 'X-Forward-Cron-Secret': secret } });

test('extracts text, photo-caption and hidden links, preserving query strings', () => {
  assert.deepEqual(extractLinks({ caption: 'https://disk.example/a?x=1&y=2. https://disk.example/a?x=1&y=2',
    caption_entities: [{ type: 'text_link', url: 'https://example.com/b' }] }),
    ['https://disk.example/a?x=1&y=2', 'https://example.com/b']);
});

test('requires secret, private owner, valid update, and POST', async () => {
  let calls = 0;
  const handler = createHandlers(env, { rpc() { calls++; }, telegram() { calls++; } });
  assert.equal((await handler.webhook(request(message(), 'wrong'))).status, 403);
  assert.equal((await handler.webhook(request(message('/start', 99)))).status, 200);
  const forwardedGroup = message(); forwardedGroup.message.chat.type = 'group';
  await handler.webhook(request(forwardedGroup));
  assert.equal((await handler.webhook(request({ update_id: 'bad' }))).status, 400);
  assert.equal((await handler.webhook(new Request('https://example.test'))).status, 405);
  assert.equal((await handler.tick(tick('wrong'))).status, 403);
  assert.equal(calls, 0);
});

test('durable update replay does not reapply actions or send repeated acknowledgements', async () => {
  const calls = [];
  const handler = createHandlers(env, { rpc: async (name) => {
    calls.push(name); return { replay: snapshot() };
  }, telegram: async () => { throw new Error('Should not send'); } });
  assert.equal((await handler.webhook(request(message()))).status, 200);
  assert.deepEqual(calls, ['fb_context']);
});

test('bulk enqueue succeeds even when its progress acknowledgement is rate limited', async () => {
  const calls = [];
  const handler = createHandlers(env, { rpc: async (name, data) => {
    calls.push([name, data]); return name === 'fb_context' ? { snapshot: snapshot() } : snapshot();
  }, telegram: async () => { throw new TelegramError(429); } });
  assert.equal((await handler.webhook(request(message('https://disk.example/1')))).status, 200);
  assert.equal(calls[1][1].p_action, 'enqueue');
  assert.match(calls[1][1].p_data.fingerprint, /^[a-f0-9]{64}$/);
});

test('channel connection checks admin and Post Messages permission', async () => {
  let action;
  const handler = createHandlers(env, { rpc: async (name, data) => {
    if (name === 'fb_context') { const s = snapshot(); s.setting.pending_action = 'connect'; return { snapshot: s }; }
    action = data; return snapshot();
  }, telegram: async method => ({ getChat: { id: -100123, type: 'channel', title: 'Private' },
    getMe: { id: 7 }, getChatMember: { status: 'administrator', can_post_messages: false } })[method] });
  await handler.webhook(request(message('-100123')));
  assert.equal(action.p_action, 'notice');
  assert.match(action.p_data.text, /Post Messages/);
});

test('old Render menu callbacks cannot mutate the new Supabase queue', async () => {
  let controls = 0;
  const handler = createHandlers(env, { rpc: async name => {
    if (name === 'fb_control') controls++;
    return { snapshot: snapshot() };
  }, telegram: async () => ({}) });
  await handler.webhook(request({ update_id: 5, callback_query: { id: 'old', from: { id: 42 },
    data: 'f:clear_yes', message: { chat: { id: 42, type: 'private' } } } }));
  assert.equal(controls, 0);
});

for (const [label, error, expected] of [
  ['timeout', new Error('network/token-private'), 'uncertain'],
  ['rate limit', new TelegramError(429), 'failed'],
  ['server failure', new TelegramError(500), 'uncertain'],
  ['success', null, 'sent'],
]) test(`delivery ${label} is persisted without automatic duplicates`, async () => {
  let finished;
  const handler = createHandlers(env, { rpc: async (name, data) => {
    if (name === 'fb_claim_batch') return { claim_token: 'claim', posts: [{ id: '1', source_message_id: '10', destination_id: '-100123', owner_id: '42' }] };
    if (name === 'fb_finish') finished = data; return true;
  }, telegram: async (method, data) => {
    assert.equal(method, 'copyMessage'); assert.equal(data.from_chat_id, '42');
    if (error) throw error; return { message_id: 99 };
  } });
  assert.equal((await handler.tick(tick(env.FORWARD_CRON_SECRET))).status, 200);
  assert.equal(finished.p_status, expected);
  assert.equal(finished.p_message, expected === 'sent' ? 99 : null);
});

test('unknown delivery acknowledgement becomes uncertain, not sent', async () => {
  let finished;
  const handler = createHandlers(env, { rpc: async (name, data) => {
    if (name === 'fb_claim_batch') return { claim_token: 'claim', posts: [{ id: '1' }] };
    if (name === 'fb_finish') finished = data; return true;
  }, telegram: async () => ({}) });
  await handler.tick(tick(env.FORWARD_CRON_SECRET)); assert.equal(finished.p_status, 'uncertain');
});

test('menu includes scheduler health, IST times and scoped controls', () => {
  const menu = renderMenu(snapshot());
  assert.match(menu.text, /Scheduler last checked: No tick yet/); assert.match(menu.text, /IST/);
  assert.ok(menu.reply_markup.inline_keyboard.flat().every(b => b.callback_data.startsWith('sf:')));
  assert.throws(() => parseAction('minutes:0'));
  assert.throws(() => parseAction('remove:1:extra'));
  assert.throws(() => parseAction('arbitrary'));
  assert.deepEqual(parseAction('queue:2'), ['queue', { page: 2 }]);
});

test('private chat not started does not undo configured webhook; native menu waits for /start', async () => {
  const target = 'https://example.supabase.co/functions/v1/forward-webhook';
  const calls = [];
  const handler = createHandlers({ ...env, SUPABASE_URL: 'https://example.supabase.co' }, {
    telegram: async (method, data) => {
      calls.push([method, data]);
      if (method === 'getMe') return { username: 'VideoForwarbot' };
      if (method === 'getWebhookInfo') return { url: target };
      if (method === 'setMyCommands') throw new TelegramError(400);
      return true;
    },
  });
  assert.equal((await handler.configure(tick('wrong'))).status, 403);
  assert.equal(calls.length, 0);
  const result = await (await handler.configure(tick(env.FORWARD_CRON_SECRET))).json();
  assert.equal(result.ok, true); assert.equal(result.menu_pending, true);
  assert.ok(calls.some(([method]) => method === 'setWebhook'));
  assert.ok(!JSON.stringify(result).includes(env.FORWARD_BOT_TOKEN));
});

test('setup preserves another webhook and returns only safe error stage/code', async () => {
  const handler = createHandlers(env, { telegram: async method => {
    if (method === 'getMe') return { username: 'VideoForwarbot' };
    return { url: 'https://other.example/' };
  } });
  assert.equal((await handler.configure(tick(env.FORWARD_CRON_SECRET))).status, 409);
  const bad = createHandlers(env, { telegram: async () => { throw new TelegramError(401); } });
  const result = await (await bad.configure(tick(env.FORWARD_CRON_SECRET))).json();
  assert.equal(result.step, 'getMe'); assert.equal(result.telegram_code, 401);
});

test('setup rejects bot ID used in place of personal owner ID', async () => {
  const handler = createHandlers(env, { telegram: async () => ({ username: 'VideoForwarbot', id: 42 }) });
  const response = await handler.configure(tick(env.FORWARD_CRON_SECRET));
  assert.equal(response.status, 409);
  assert.equal((await response.json()).reason, 'owner_id_is_bot_id');
});

test('batch controls accept presets and custom size and show current size', () => {
  assert.deepEqual(parseAction('batchsize:10'), ['batchsize', { value: 10 }]);
  assert.throws(() => parseAction('batchsize:21')); assert.throws(() => parseAction('batchsize:0'));
  const state = snapshot(); state.setting.batch_size = 20;
  assert.match(renderMenu(state).text, /Up to 20 messages per batch/);
  state.view = 'batch';
  assert.ok(renderMenu(state).reply_markup.inline_keyboard.flat().some(b => b.callback_data === 'sf:batchsize:20'));
});

test('twenty-message batch is sequential, paced and released once', async () => {
  const sent = [], pauses = [], calls = [];
  const handler = createHandlers(env, { sleep: async ms => pauses.push(ms), rpc: async (name, data) => {
    calls.push(name);
    if (name === 'fb_claim_batch') return { claim_token: 'batch', posts: Array.from({ length: 20 }, (_, n) => ({
      id: String(n + 1), source_message_id: String(n + 100), owner_id: '42', destination_id: '-100123' })) };
    return true;
  }, telegram: async (method, data) => { sent.push(data.message_id); return { message_id: sent.length }; } });
  assert.equal((await handler.tick(tick(env.FORWARD_CRON_SECRET))).status, 200);
  assert.equal(sent.length, 20); assert.equal(pauses.length, 19); assert.ok(pauses.every(ms => ms >= 1000));
  assert.deepEqual(sent.slice(0, 3), ['100', '101', '102']);
  assert.equal(calls.filter(n => n === 'fb_finish').length, 20);
  assert.equal(calls.at(-1), 'fb_release_batch');
});

test('pause and rate limit stop the batch while releasing unattempted reservations', async () => {
  for (const mode of ['pause', 'rate']) {
    let sends = 0, releases = 0, begins = 0;
    const handler = createHandlers(env, { sleep: async () => {}, rpc: async name => {
      if (name === 'fb_claim_batch') return { claim_token: 'batch', posts: [{ id: '1' }, { id: '2' }, { id: '3' }] };
      if (name === 'fb_begin_post') return mode === 'pause' ? ++begins <= 1 : true;
      if (name === 'fb_release_batch') releases++;
      return true;
    }, telegram: async () => { sends++; if (mode === 'rate') throw new TelegramError(429); return { message_id: 5 }; } });
    await handler.tick(tick(env.FORWARD_CRON_SECRET));
    assert.equal(sends, 1); assert.equal(releases, 1);
  }
});

test('batch input wizard saves a custom number', async () => {
  let control;
  const handler = createHandlers(env, { rpc: async (name, data) => {
    if (name === 'fb_context') { const s = snapshot(); s.setting.pending_action = 'batch'; return { snapshot: s }; }
    control = data; return snapshot();
  }, telegram: async () => ({}) });
  await handler.webhook(request(message('10')));
  assert.equal(control.p_action, 'batchsize'); assert.equal(control.p_data.value, 10);
});

test('forwarded links and photo captions still queue while a batch/interval form is open', async () => {
  for (const pending of ['batch', 'interval']) {
    for (const photo of [false, true]) {
      let control;
      const handler = createHandlers(env, { rpc: async (name, data) => {
        if (name === 'fb_context') { const s = snapshot(); s.setting.pending_action = pending; return { snapshot: s }; }
        control = data; return snapshot();
      }, telegram: async () => ({}) });
      const update = message('https://disk.example/new');
      if (photo) { update.message.caption = update.message.text; delete update.message.text; update.message.photo = [{ file_id: 'photo' }]; }
      await handler.webhook(request(update));
      assert.equal(control.p_action, 'enqueue');
    }
  }
});

test('bare domains, UTF-16 Telegram URL entities and link buttons are detected', () => {
  const text = '🔥 diskwala.com/share/abc';
  assert.deepEqual(extractLinks({ text, entities: [{ type: 'url', offset: 3, length: 23 }] }), ['https://diskwala.com/share/abc']);
  assert.deepEqual(extractLinks({ caption: 'Open www.example.com/watch?id=4' }), ['https://www.example.com/watch?id=4']);
  assert.deepEqual(extractLinks({ text: 'Watch video', reply_markup: { inline_keyboard: [[{ text: 'Open', url: 'https://example.com/clip' }]] } }), ['https://example.com/clip']);
});

test('forwarded media without a visible URL queues instead of disappearing into a settings form', async () => {
  let saved;
  const handler = createHandlers(env, { rpc: async (name, data) => {
    if (name === 'fb_context') { const s = snapshot(); s.setting.pending_action = 'batch'; return { snapshot: s }; }
    saved = data; return snapshot();
  }, telegram: async () => ({}) });
  const update = message('');
  update.message.forward_origin = { type: 'channel', chat: { id: -10011 }, message_id: 22 };
  update.message.photo = [{ file_unique_id: 'unique', file_id: 'photo' }];
  await handler.webhook(request(update));
  assert.equal(saved.p_action, 'enqueue'); assert.equal(saved.p_data.summary, 'Forwarded media message');
});

test('unrecognized pasted content gives feedback rather than silently showing a menu', async () => {
  let saved;
  const handler = createHandlers(env, { rpc: async (name, data) => {
    if (name === 'fb_context') return { snapshot: snapshot() }; saved = data; return snapshot();
  }, telegram: async () => ({}) });
  await handler.webhook(request(message('Where is my video?')));
  assert.equal(saved.p_action, 'notice'); assert.match(saved.p_data.text, /No link/);
});

test('different forwarded posts sharing the same link remain separate queue items', async () => {
  const fingerprints = [];
  const handler = createHandlers(env, { rpc: async (name, data) => {
    if (name === 'fb_context') return { snapshot: snapshot() };
    fingerprints.push(data.p_data.fingerprint); return snapshot();
  }, telegram: async () => ({}) });
  for (const id of [100, 101, 100]) {
    const update = message('https://t.me/shared-channel'); update.update_id = id;
    update.message.forward_origin = { type: 'channel', chat: { id: -100111 }, message_id: id };
    await handler.webhook(request(update));
  }
  assert.notEqual(fingerprints[0], fingerprints[1]); assert.equal(fingerprints[0], fingerprints[2]);
});
