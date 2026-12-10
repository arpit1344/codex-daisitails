-- Start/Resume sends the available first batch now, then the normal interval applies.
alter function public.fb_control(text,bigint,text,jsonb) rename to fb_control_scheduled;
create function public.fb_control(p_owner text,p_update bigint,p_action text,p_data jsonb default '{}'::jsonb)
returns jsonb language plpgsql set search_path = public, pg_temp as $$
declare s public.fb_settings; previous jsonb; outcome jsonb;
begin
  insert into public.fb_settings(owner_id) values(p_owner) on conflict do nothing;
  select * into s from public.fb_settings where owner_id=p_owner for update;
  select u.result into previous from public.fb_updates u where u.owner_id=p_owner and u.update_id=p_update;
  if found then return previous; end if;
  outcome:=public.fb_control_scheduled(p_owner,p_update,p_action,p_data);
  if p_action='start' and s.paused and s.channel_id<>'' then
    update public.fb_settings set next_due=now() where owner_id=p_owner;
    outcome:=public.fb_snapshot(p_owner) || jsonb_build_object('notice',
      'Started. The first available batch sends now; remaining batches follow your interval.');
    update public.fb_updates set result=outcome where owner_id=p_owner and update_id=p_update;
    if exists(select 1 from public.fb_posts where owner_id=p_owner and status='queued') then
      perform public.fb_schedule_request(); -- Authenticated pg_net request after this transaction commits.
    end if;
  end if;
  return outcome;
end $$;
revoke all on function public.fb_control(text,bigint,text,jsonb) from public,anon,authenticated;
grant execute on function public.fb_control(text,bigint,text,jsonb) to service_role;
