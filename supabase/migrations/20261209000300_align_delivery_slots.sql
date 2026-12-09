-- Cron wakes at minute boundaries with a small, varying execution delay. A next_due
-- based on the previous tick's milliseconds can incorrectly skip an entire minute.
create or replace function public.fb_claim(p_owner text)
returns jsonb language plpgsql set search_path = public, pg_temp as $$
declare s public.fb_settings; p public.fb_posts;
begin
  select * into s from public.fb_settings where owner_id=p_owner for update;
  if not found then return null; end if;
  update public.fb_settings set last_tick=now() where owner_id=p_owner;
  update public.fb_posts set status='uncertain' where owner_id=p_owner and status='sending'
    and claimed_at<now()-interval '5 minutes';
  delete from public.fb_updates where owner_id=p_owner and created_at<now()-interval '7 days';
  if s.paused or s.channel_id='' or s.next_due>now() then return null; end if;
  select * into p from public.fb_posts where owner_id=p_owner and status='queued' order by id limit 1 for update;
  if not found then return null; end if;
  update public.fb_posts set status='sending',claimed_at=now(),claim_token=gen_random_uuid(),destination_id=s.channel_id
    where id=p.id returning * into p;
  -- Anchor subsequent slots to the minute grid. Still claim one post, with no catch-up burst.
  -- The first slot set by Start/interval changes is left intact.
  update public.fb_settings set next_due=date_trunc('minute',now())+make_interval(mins=>s.interval_minutes)
    where owner_id=p_owner;
  return jsonb_build_object('id',p.id::text,'claim_token',p.claim_token,'source_message_id',p.source_message_id::text,
    'destination_id',p.destination_id,'owner_id',p.owner_id);
end $$;
revoke all on function public.fb_claim(text) from public, anon, authenticated;
grant execute on function public.fb_claim(text) to service_role;
