-- Batches are paced sequentially and may take over 25 seconds. Stay below the
-- Edge Function runtime limit and let the handler finish its delivery records.
create or replace function public.fb_schedule_request()
returns bigint language plpgsql security definer set search_path = public, pg_temp as $$
declare origin text; credential text; request_id bigint;
begin
  select decrypted_secret into origin from vault.decrypted_secrets where name='forward_bot_project_url' limit 1;
  select decrypted_secret into credential from vault.decrypted_secrets where name='forward_bot_cron_secret' limit 1;
  if origin is null or credential is null then return null; end if;
  if origin !~ '^https://[a-z0-9]+\.supabase\.co$' or length(credential)<32 then
    raise exception 'Invalid forwarding scheduler Vault configuration';
  end if;
  select net.http_post(url:=origin || '/functions/v1/forward-tick',
    headers:=jsonb_build_object('Content-Type','application/json','X-Forward-Cron-Secret',credential),
    body:='{}'::jsonb, timeout_milliseconds:=125000) into request_id;
  return request_id;
end $$;
