create extension if not exists pg_cron with schema pg_catalog;
create extension if not exists pg_net with schema extensions;

-- Vault values are configured in the project dashboard, never committed to git.
create function public.fb_schedule_request()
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
    body:='{}'::jsonb, timeout_milliseconds:=25000) into request_id;
  return request_id;
end $$;
revoke all on function public.fb_schedule_request() from public, anon, authenticated;
grant execute on function public.fb_schedule_request() to service_role;

-- Called once by the local installer with the service-role key; no public token/config endpoint.
create function public.fb_install_scheduler(p_origin text, p_secret text)
returns void language plpgsql security definer set search_path = public, pg_temp as $$
declare existing uuid;
begin
  if p_origin !~ '^https://[a-z0-9]+\.supabase\.co$' or p_secret !~ '^[a-f0-9]{64}$' then
    raise exception 'Invalid scheduler configuration';
  end if;
  select id into existing from vault.secrets where name='forward_bot_project_url' limit 1;
  if existing is null then perform vault.create_secret(p_origin,'forward_bot_project_url');
  else perform vault.update_secret(existing,p_origin); end if;
  select id into existing from vault.secrets where name='forward_bot_cron_secret' limit 1;
  if existing is null then perform vault.create_secret(p_secret,'forward_bot_cron_secret');
  else perform vault.update_secret(existing,p_secret); end if;
end $$;
revoke all on function public.fb_install_scheduler(text,text) from public, anon, authenticated;
grant execute on function public.fb_install_scheduler(text,text) to service_role;

select cron.schedule('video-forward-bot-tick', '* * * * *', 'select public.fb_schedule_request();');
