import { test, before, after, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';

// Set PGLITE_MODULE to an installed @electric-sql/pglite ESM entry path/URL.
const { PGlite } = await import(process.env.PGLITE_MODULE || '@electric-sql/pglite');
let db;
before(async () => {
  db = new PGlite();
  await db.exec('create role anon; create role authenticated; create role service_role bypassrls;');
  await db.exec(await readFile(new URL('../migrations/20261209000100_forward_bot.sql', import.meta.url), 'utf8'));
  await db.exec(await readFile(new URL('../migrations/20261209000300_align_delivery_slots.sql', import.meta.url), 'utf8'));
});
after(async () => { await db?.close(); });
beforeEach(async () => { await db.exec('truncate public.fb_settings, public.fb_posts, public.fb_updates restart identity cascade;'); });
const rpc = async (name, args) => (await db.query(`select public.${name}(${args.map((_, i) => '$' + (i + 1)).join(',')}) as value`, args)).rows[0].value;
let update = 0;
const control = (action, data = {}, id = ++update, owner = '42') => rpc('fb_control', [owner, id, action, JSON.stringify(data)]);
const enqueue = (n, fingerprint = String(n)) => control('enqueue', { message_id: n, fingerprint, summary: 'https://example.com/' + n });

test('200 bulk links persist; duplicate URL sets and source update retries create no extras', async () => {
  for (let n = 1; n <= 200; n++) await enqueue(n);
  await enqueue(999, '1'); await enqueue(1, 'changed-caption');
  const state = await control('menu');
  assert.equal(state.counts.queued, 200); assert.equal(state.setting.paused, true);
  const original = await control('pause', {}, 9999);
  await control('interval');
  const replay = await control('start', {}, 9999);
  assert.deepEqual(replay, original);
});

test('permissions protect private queue and privileged RPCs from anon/authenticated', async () => {
  await control('menu');
  for (const role of ['anon', 'authenticated']) {
    await db.exec(`set role ${role};`);
    await assert.rejects(db.exec('select * from public.fb_posts;'), /permission denied/);
    await assert.rejects(db.exec("select public.fb_control('42',1,'start');"), /permission denied/);
    await db.exec('reset role;');
  }
});

test('channel connect requires an active form; starts paused; invalid intervals rejected', async () => {
  let state = await control('setchannel', { id: '-100123', title: 'Private' });
  assert.equal(state.setting.channel_id, '');
  await control('connect'); state = await control('setchannel', { id: '-100123', title: 'Private' });
  assert.equal(state.setting.channel_id, '-100123'); assert.equal(state.setting.paused, true);
  await assert.rejects(control('minutes', { value: 0 }), /Invalid interval/);
  state = await control('minutes', { value: 30 }); assert.equal(state.setting.interval_minutes, 30);
});

test('two overlapping ticks claim only one FIFO item; missed slots never burst', async () => {
  await enqueue(1); await enqueue(2);
  await control('connect'); await control('setchannel', { id: '-100123', title: 'Private' }); await control('start');
  await db.exec("update public.fb_settings set next_due=now()-interval '5 hours';");
  const claims = await Promise.all([rpc('fb_claim', ['42']), rpc('fb_claim', ['42'])]);
  assert.equal(claims.filter(Boolean).length, 1); assert.equal(claims[0].source_message_id, '1');
  const state = await control('menu'); assert.equal(state.counts.queued, 1); assert.equal(state.counts.sending, 1);
});

test('pause stops claims; scheduler heartbeat remains visible even while paused', async () => {
  await enqueue(1);
  assert.equal(await rpc('fb_claim', ['42']), null);
  const state = await control('menu'); assert.ok(state.setting.last_tick);
});

test('subsequent slots are minute-aligned despite tick milliseconds; first slot is preserved', async () => {
  await enqueue(1); await enqueue(2);
  await control('connect'); await control('setchannel', { id: '-100123', title: 'Private' }); await control('start');
  assert.equal(await rpc('fb_claim', ['42']), null); // Never send before the first full interval.
  await db.exec("update public.fb_settings set next_due=now()-interval '1 minute';");
  assert.ok(await rpc('fb_claim', ['42']));
  const due = (await db.query("select next_due=date_trunc('minute',next_due) as aligned, next_due>now() as future from public.fb_settings")).rows[0];
  assert.equal(due.aligned, true); assert.equal(due.future, true);
  assert.equal(await rpc('fb_claim', ['42']), null); // Never claim two in the same slot.
});

test('claim ownership and token guard delivery; crashed claim becomes uncertain', async () => {
  await enqueue(1); await control('connect'); await control('setchannel', { id: '-100123', title: 'Private' }); await control('start');
  await db.exec("update public.fb_settings set next_due=now()-interval '1 minute';");
  const claim = await rpc('fb_claim', ['42']);
  assert.equal(await rpc('fb_finish', ['43', claim.id, claim.claim_token, 'sent', 99]), false);
  await db.exec("update public.fb_posts set claimed_at=now()-interval '6 minutes';");
  await rpc('fb_claim', ['42']);
  let state = await control('review'); assert.equal(state.posts[0].status, 'uncertain');
  assert.equal(await rpc('fb_finish', ['42', claim.id, claim.claim_token, 'sent', 99]), false);
  await control('retry', { id: claim.id });
  await db.exec("update public.fb_settings set next_due=now()-interval '1 minute';");
  const newClaim = await rpc('fb_claim', ['42']); assert.notEqual(newClaim.claim_token, claim.claim_token);
  assert.equal(await rpc('fb_finish', ['42', claim.id, claim.claim_token, 'sent', 99]), false);
  assert.equal(await rpc('fb_finish', ['42', claim.id, newClaim.claim_token, 'sent', 100]), true);
  state = await control('menu'); assert.equal(state.counts.sent, 1);
});

test('clear confirmation expires; cancelled posts may be readded; owner isolation holds', async () => {
  await enqueue(1); await control('clear'); await control('menu'); await control('clear_yes');
  assert.equal((await control('queue')).counts.queued, 1);
  await control('remove', { id: '1' }, ++update, '43');
  assert.equal((await control('queue')).counts.queued, 1);
  await control('clear'); await control('clear_yes');
  assert.equal((await control('queue')).counts.queued, 0);
  await enqueue(2, '1'); assert.equal((await control('queue')).counts.queued, 1);
});
