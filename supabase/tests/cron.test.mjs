import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
const { PGlite } = await import(process.env.PGLITE_MODULE || '@electric-sql/pglite');
let db;
before(async () => {
  db = new PGlite();
  // Local stubs model the extension contracts; hosted Cron/HTTP/Vault execution is a deployment check.
  await db.exec(`
    create role anon; create role authenticated; create role service_role;
    create schema vault; create schema net; create schema cron;
    create table vault.secrets(id uuid primary key default gen_random_uuid(), name text unique, secret text);
    create view vault.decrypted_secrets as select id,name,secret as decrypted_secret from vault.secrets;
    create function vault.create_secret(value text, label text) returns uuid language sql as $$
      insert into vault.secrets(name,secret) values(label,value) returning id; $$;
    create function vault.update_secret(identifier uuid, value text) returns void language sql as $$
      update vault.secrets set secret=value where id=identifier; $$;
    create table net.requests(url text,headers jsonb,body jsonb,timeout integer);
    create function net.http_post(url text,headers jsonb,body jsonb,timeout_milliseconds integer)
      returns bigint language sql as $$ insert into net.requests values(url,headers,body,timeout_milliseconds) returning 1::bigint; $$;
    create table cron.jobs(name text, schedule text, command text);
    create function cron.schedule(name text, schedule text, command text) returns bigint language sql as $$
      insert into cron.jobs values(name,schedule,command) returning 1::bigint; $$;
  `);
  const migration = await readFile(new URL('../migrations/20261209000200_forward_cron.sql', import.meta.url), 'utf8');
  await db.exec(migration.replace(/^create extension.*;\s*$/gm, ''));
  await db.exec(await readFile(new URL('../migrations/20261209000500_batch_http_timeout.sql', import.meta.url), 'utf8'));
});
after(async () => { await db?.close(); });

test('one minute Cron is installed and missing secrets cause no unauthenticated call', async () => {
  const jobs = (await db.query('select * from cron.jobs')).rows;
  assert.equal(jobs.length, 1); assert.equal(jobs[0].schedule, '* * * * *');
  assert.equal((await db.query('select public.fb_schedule_request() as id')).rows[0].id, null);
  assert.equal((await db.query('select count(*) from net.requests')).rows[0].count, 0);
});

test('scheduler configuration validates origin, is privileged, updates existing Vault entries', async () => {
  await assert.rejects(db.query('select public.fb_install_scheduler($1,$2)', ['https://attacker.example', 'a'.repeat(64)]), /Invalid scheduler/);
  await db.exec('set role anon;');
  await assert.rejects(db.query('select public.fb_install_scheduler($1,$2)', ['https://kminbtmihrqwdnyievzp.supabase.co', 'a'.repeat(64)]), /permission denied/);
  await assert.rejects(db.query('select public.fb_schedule_request()'), /permission denied/);
  await db.exec('reset role;');
  await db.query('select public.fb_install_scheduler($1,$2)', ['https://kminbtmihrqwdnyievzp.supabase.co', 'a'.repeat(64)]);
  await db.query('select public.fb_install_scheduler($1,$2)', ['https://kminbtmihrqwdnyievzp.supabase.co', 'b'.repeat(64)]);
  assert.equal((await db.query('select count(*) from vault.secrets')).rows[0].count, 2);
  await db.query('select public.fb_schedule_request()');
  const request = (await db.query('select * from net.requests')).rows[0];
  assert.equal(request.url, 'https://kminbtmihrqwdnyievzp.supabase.co/functions/v1/forward-tick');
  assert.equal(request.headers['X-Forward-Cron-Secret'], 'b'.repeat(64));
  assert.equal(request.timeout, 125000);
});
