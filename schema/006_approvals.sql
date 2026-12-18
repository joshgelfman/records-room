-- 006: second round from the independent review's probes (2026-12-18).

-- P12: the matter's own description (name, address, parcels) is part of what was checked and approved.
create or replace function matter_contents_hash(m uuid) returns text language sql stable as $$
  select encode(digest(coalesce(string_agg(part, E'\n' order by part), ''), 'sha256'), 'hex') from (
    select jsonb_build_array('m', mm.id, mm.name, mm.address, mm.parcel_ids)::text as part
      from matter mm where mm.id = m
    union all
    select jsonb_build_array('r', r.id, r.sha256, r.md5, r.bucket_object, r.generation, r.coverage, r.excuse,
                             r.pages, r.official_ref, r.current_card_version)::text
      from record r where r.matter_id = m
    union all
    select jsonb_build_array('c', cv.id, cv.card)::text
      from card_version cv join record r on r.current_card_version = cv.id where r.matter_id = m
    union all
    select jsonb_build_array('q', ci.card_version_id, ci.page, ci.quote)::text
      from citation ci join record r on r.current_card_version = ci.card_version_id where r.matter_id = m
    union all
    select jsonb_build_array('p', pv.record_id, pv.page, pv.bucket_object, pv.generation, pv.sha256)::text
      from page_view pv join record r on r.id = pv.record_id where r.matter_id = m
    union all
    select jsonb_build_array('l', rl.from_record, rl.to_record, rl.relation)::text
      from record_link rl join record r on r.id = rl.from_record where r.matter_id = m
  ) parts
$$;

-- P5: nobody marks a card approved by hand. A card is approved when the matter's approval covers it,
-- and the publish gate stamps that (the only caller allowed: a nested trigger, never a direct statement).
create function card_approval_by_gate_only() returns trigger language plpgsql as $$
begin
  if (tg_op = 'INSERT' and (new.approved_by is not null or new.approved_at is not null))
     or (tg_op = 'UPDATE' and (new.approved_by is distinct from old.approved_by or new.approved_at is distinct from old.approved_at)
         and pg_trigger_depth() < 2) then
    raise exception 'cards are approved by the publish gate, not by hand';
  end if;
  return new;
end $$;
create trigger card_approval_by_gate_only before insert or update on card_version
  for each row execute function card_approval_by_gate_only();

-- P16: an approval row must look like one: a real spot check, a fresh second factor, a named approver.
create function approval_shape() returns trigger language plpgsql as $$
begin
  if coalesce(trim(new.approved_by), '') = '' then raise exception 'approval needs a named approver'; end if;
  if new.second_factor_at < now() - interval '10 minutes' or new.second_factor_at > now() + interval '1 minute' then
    raise exception 'approval second factor must be from the last 10 minutes';
  end if;
  if jsonb_typeof(new.spot_check->'sampled') is distinct from 'number' or jsonb_typeof(new.spot_check->'right') is distinct from 'number'
     or jsonb_typeof(new.spot_check->'wrong') is distinct from 'number' or jsonb_typeof(new.spot_check->'missing') is distinct from 'number' then
    raise exception 'spot check must give sampled, right, wrong and missing as numbers';
  end if;
  if (new.spot_check->>'right')::int + (new.spot_check->>'wrong')::int + (new.spot_check->>'missing')::int
     <> (new.spot_check->>'sampled')::int then
    raise exception 'spot check counts must add up to the number sampled';
  end if;
  new.approved_at := now();
  return new;
end $$;
create trigger approval_shape before insert on approval for each row execute function approval_shape();

-- P2b: the gate counts cards checked right, and stamps the cards it publishes.
create or replace function matter_publish_gate() returns trigger language plpgsql as $$
declare h text; ncards int; need int; a approval%rowtype;
begin
  if old.status = 'published' and new.status = 'published' then
    raise exception 'a published matter is frozen; withdraw it or move it back to review to change it';
  end if;
  if old.status = 'published' then
    new.published_at := null; new.published_by := null;
    return new;
  end if;
  if new.status = 'published' then
    h := matter_contents_hash(new.id);
    if exists (select 1 from conflict_check where matter_id = new.id and contents_hash = h and result = 'hit') then
      raise exception 'publish refused: conflict check hit for current contents';
    end if;
    if not exists (select 1 from conflict_check where matter_id = new.id and contents_hash = h and result = 'clear') then
      raise exception 'publish refused: no clear conflict check for current contents';
    end if;
    select * into a from approval where matter_id = new.id and contents_hash = h order by approved_at desc limit 1;
    if not found then raise exception 'publish refused: no approval for current contents'; end if;
    select count(*) into ncards from record where matter_id = new.id and coverage = 'carded';
    need := least(greatest(5, ceil(ncards * 0.10)::int), ncards);
    if jsonb_typeof(a.spot_check->'right') is distinct from 'number'
       or (a.spot_check->>'right')::int < need
       or coalesce((a.spot_check->>'wrong')::int, 1) <> 0 or coalesce((a.spot_check->>'missing')::int, 1) <> 0 then
      raise exception 'publish refused: spot check must find % cards right with none wrong or missing', need;
    end if;
    if exists (select 1 from record r where r.matter_id = new.id and r.coverage = 'carded' and r.current_card_version is null) then
      raise exception 'publish refused: every carded record needs a current card';
    end if;
    update card_version cv set approved_by = a.approved_by, approved_at = now()
      from record r where r.current_card_version = cv.id and r.matter_id = new.id and cv.approved_at is null;
    new.published_at := now();
    new.published_by := a.approved_by;
  else
    new.published_at := null;
  end if;
  return new;
end $$;
