alter table public.fb_settings add column batch_size integer not null default 1 check (batch_size between 1 and 20);
alter table public.fb_settings add column active_batch uuid;
alter table public.fb_settings add column batch_expires timestamptz;
alter table public.fb_posts drop constraint fb_posts_status_check;
alter table public.fb_posts add constraint fb_posts_status_check
  check (status in ('queued','reserved','sending','sent','failed','uncertain','cancelled'));

create or replace function public.fb_snapshot(p_owner text, p_view text default 'menu', p_page integer default 0, p_post bigint default null)
returns jsonb language plpgsql set search_path = public, pg_temp as $$
declare result jsonb; items jsonb;
begin
  select coalesce(jsonb_agg(to_jsonb(q)), '[]'::jsonb) into items from (
    select id::text, summary, status from public.fb_posts where owner_id=p_owner and (
      (p_view='review' and status in ('failed','uncertain')) or
      (p_view='post' and id=p_post) or
      (p_view not in ('review','post') and status in ('queued','reserved')))
    order by id limit 11 offset greatest(0,p_page)*10
  ) q;
  select jsonb_build_object('setting',to_jsonb(s),'view',p_view,'page',p_page,'posts',items,
    'counts',(select jsonb_build_object(
      'queued',count(*) filter(where status in ('queued','reserved')),
      'sent',count(*) filter(where status='sent'), 'review',count(*) filter(where status in ('failed','uncertain')),
      'sending',count(*) filter(where status='sending')) from public.fb_posts where owner_id=p_owner))
    into result from public.fb_settings s where owner_id=p_owner;
  return result;
end $$;

alter function public.fb_control(text,bigint,text,jsonb) rename to fb_control_single;
create function public.fb_control(p_owner text, p_update bigint, p_action text, p_data jsonb default '{}'::jsonb)
returns jsonb language plpgsql set search_path = public, pg_temp as $$
declare s public.fb_settings; previous jsonb; result jsonb;
begin
  insert into public.fb_settings(owner_id) values(p_owner) on conflict do nothing;
  select * into s from public.fb_settings where owner_id=p_owner for update;
  select u.result into previous from public.fb_updates u where u.owner_id=p_owner and u.update_id=p_update;
  if found then return previous; end if;
  if p_action in ('batch','batchsize') then
    if p_action='batch' then
      update public.fb_settings set pending_action='batch' where owner_id=p_owner;
      result:=public.fb_snapshot(p_owner,'batch');
    else
      if coalesce((p_data->>'value')::integer,0) not between 1 and 20 then raise exception 'Choose 1–20 messages per batch'; end if;
      update public.fb_settings set batch_size=(p_data->>'value')::integer,pending_action='' where owner_id=p_owner;
      result:=public.fb_snapshot(p_owner) || jsonb_build_object('notice','Batch size saved. It applies to the next scheduled batch.');
    end if;
    insert into public.fb_updates(owner_id,update_id,result) values(p_owner,p_update,result);
    return result;
  end if;
  if p_action='clear_yes' and s.pending_action='clear' then
    update public.fb_posts set status='cancelled' where owner_id=p_owner and status='reserved';
  elsif p_action='remove' then
    update public.fb_posts set status='cancelled' where owner_id=p_owner and status='reserved' and id=(p_data->>'id')::bigint;
  end if;
  return public.fb_control_single(p_owner,p_update,p_action,p_data);
end $$;

create function public.fb_claim_batch(p_owner text)
returns jsonb language plpgsql set search_path = public, pg_temp as $$
declare s public.fb_settings; batch uuid; items jsonb;
begin
  select * into s from public.fb_settings where owner_id=p_owner for update;
  if not found then return null; end if;
  update public.fb_settings set last_tick=now() where owner_id=p_owner;
  update public.fb_posts set status='uncertain' where owner_id=p_owner and status='sending' and claimed_at<now()-interval '5 minutes';
  delete from public.fb_updates where owner_id=p_owner and created_at<now()-interval '7 days';
  if s.active_batch is not null and s.batch_expires>now() then return null; end if;
  -- Recover only unattempted reservations after a crashed invocation. Sending posts need review.
  update public.fb_posts set status='queued',claim_token=null where owner_id=p_owner and status='reserved';
  update public.fb_settings set active_batch=null,batch_expires=null where owner_id=p_owner;
  if s.paused or s.channel_id='' or s.next_due>now()
     or exists(select 1 from public.fb_posts where owner_id=p_owner and status='sending') then return null; end if;
  batch:=gen_random_uuid();
  with selected as (select id from public.fb_posts where owner_id=p_owner and status='queued' order by id limit s.batch_size for update),
  reserved as (
    update public.fb_posts p set status='reserved',claimed_at=now(),claim_token=batch,destination_id=s.channel_id
    from selected where p.id=selected.id returning p.id,p.source_message_id,p.destination_id
  ) select jsonb_agg(jsonb_build_object('id',id::text,'source_message_id',source_message_id::text,
       'destination_id',destination_id,'owner_id',p_owner) order by id) into items from reserved;
  if items is null then return null; end if;
  update public.fb_settings set active_batch=batch,batch_expires=now()+interval '2 minutes',
    next_due=date_trunc('minute',now())+make_interval(mins=>s.interval_minutes) where owner_id=p_owner;
  return jsonb_build_object('claim_token',batch,'posts',items);
end $$;

create function public.fb_begin_post(p_owner text,p_id bigint,p_claim uuid)
returns boolean language plpgsql set search_path = public, pg_temp as $$
declare s public.fb_settings;
begin
  select * into s from public.fb_settings where owner_id=p_owner for update;
  if not found or s.paused or s.active_batch is distinct from p_claim or s.batch_expires<=now()
     or exists(select 1 from public.fb_posts where owner_id=p_owner and status='sending') then return false; end if;
  update public.fb_posts set status='sending',claimed_at=now() where id=p_id and owner_id=p_owner
    and status='reserved' and claim_token=p_claim and destination_id=s.channel_id;
  return found;
end $$;

create function public.fb_release_batch(p_owner text,p_claim uuid)
returns void language plpgsql set search_path = public, pg_temp as $$
begin
  perform 1 from public.fb_settings where owner_id=p_owner for update;
  update public.fb_posts set status='queued',claim_token=null where owner_id=p_owner and status='reserved' and claim_token=p_claim;
  update public.fb_settings set active_batch=null,batch_expires=null where owner_id=p_owner and active_batch=p_claim;
end $$;

revoke all on function public.fb_control(text,bigint,text,jsonb), public.fb_claim_batch(text),
  public.fb_begin_post(text,bigint,uuid), public.fb_release_batch(text,uuid) from public,anon,authenticated;
grant execute on function public.fb_control(text,bigint,text,jsonb), public.fb_claim_batch(text),
  public.fb_begin_post(text,bigint,uuid), public.fb_release_batch(text,uuid) to service_role;
