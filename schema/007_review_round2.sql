-- 007: second re-probe of the independent review (2026-12-18).

-- R1/R2: an UPDATE can't move content off a published record: check the row before and after the change.
create or replace function content_frozen() returns trigger language plpgsql as $$
declare j jsonb; rid uuid; mid uuid; side int;
begin
  for side in 1..2 loop
    if side = 1 and tg_op = 'INSERT' then continue; end if;
    if side = 2 and tg_op = 'DELETE' then continue; end if;
    j := to_jsonb(case when side = 1 then old else new end);
    if tg_table_name = 'record' then
      mid := (j->>'matter_id')::uuid;
    else
      if tg_table_name = 'citation' then
        select record_id into rid from card_version where id = (j->>'card_version_id')::uuid;
      elsif tg_table_name = 'record_link' then
        rid := (j->>'from_record')::uuid;
      else
        rid := (j->>'record_id')::uuid;
      end if;
      select matter_id into mid from record where id = rid;
    end if;
    if exists (select 1 from matter where id = mid and status = 'published') then
      raise exception 'matter % is published and frozen', mid;
    end if;
  end loop;
  if tg_op = 'DELETE' then return old; end if;
  return new;
end $$;

-- R3: everything a reader sees or searches is in the approved hash: titles, dates, custody facts,
-- page text, derivation, card checks and citation verification.
create or replace function matter_contents_hash(m uuid) returns text language sql stable as $$
  select encode(digest(coalesce(string_agg(part, E'\n' order by part), ''), 'sha256'), 'hex') from (
    select jsonb_build_array('m', mm.id, mm.name, mm.address, mm.parcel_ids)::text as part
      from matter mm where mm.id = m
    union all
    select jsonb_build_array('r', r.id, r.official_ref, r.title, r.kind, r.recorded_date, r.pages, r.sha256, r.md5, r.bytes,
                             r.source_url, r.retrieved_at, r.method, r.bucket_object, r.generation, r.coverage, r.excuse,
                             r.current_card_version)::text
      from record r where r.matter_id = m
    union all
    select jsonb_build_array('c', cv.id, cv.card, cv.checks)::text
      from card_version cv join record r on r.current_card_version = cv.id where r.matter_id = m
    union all
    select jsonb_build_array('q', ci.card_version_id, ci.page, ci.quote, ci.verified)::text
      from citation ci join record r on r.current_card_version = ci.card_version_id where r.matter_id = m
    union all
    select jsonb_build_array('p', pv.record_id, pv.page, pv.bucket_object, pv.generation, pv.sha256, pv.derived_from, pv.method)::text
      from page_view pv join record r on r.id = pv.record_id where r.matter_id = m
    union all
    select jsonb_build_array('t', pt.record_id, pt.page, md5(pt.body))::text
      from page_text pt join record r on r.id = pt.record_id where r.matter_id = m
    union all
    select jsonb_build_array('l', rl.from_record, rl.to_record, rl.relation)::text
      from record_link rl join record r on r.id = rl.from_record where r.matter_id = m
  ) parts
$$;
