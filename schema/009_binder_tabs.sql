-- 009: the current binder template (house style, 2026-12-15): findings up front, records filed behind tabs.
-- Tab order: Upfront, Key Risks, Use Options, Still needed, Site Checks, Maps & Studies, History, Sources.

alter table record add column binder_ref text;            -- the id readers see on the card, e.g. R-0010
alter table record add column tab text
  check (tab in ('upfront','risks','uses','needed','checks','studies','history','sources'));
create unique index record_binder_ref on record (matter_id, binder_ref) where binder_ref is not null;

-- Written findings for a tab. body is plain text: blank line = new paragraph, lines starting "- " = bullets,
-- {R-0010} = a cite to a record in the same matter (checked at publish).
create table binder_section (
  id        uuid primary key default gen_random_uuid(),
  matter_id uuid not null references matter(id),
  tab       text not null check (tab in ('upfront','risks','uses','needed','checks','studies','history','sources')),
  position  int  not null check (position >= 0),
  heading   text not null check (length(heading) between 1 and 200),
  body      text not null check (length(body) between 1 and 20000),
  unique (matter_id, tab, position)
);

alter table binder_section enable row level security; alter table binder_section force row level security;
grant select on binder_section to rr_app;
create policy app_published on binder_section for select to rr_app
  using (exists (select 1 from matter m where m.id = matter_id));     -- matter's own policy applies (published only)
grant select, insert, update on binder_section to rr_publisher;
create policy pub_all on binder_section for all to rr_publisher using (true) with check (true);

-- Frozen with the rest of the matter once published.
create or replace function content_frozen() returns trigger language plpgsql as $$
declare j jsonb; rid uuid; mid uuid; side int;
begin
  for side in 1..2 loop
    if side = 1 and tg_op = 'INSERT' then continue; end if;
    if side = 2 and tg_op = 'DELETE' then continue; end if;
    j := to_jsonb(case when side = 1 then old else new end);
    if tg_table_name in ('record', 'binder_section') then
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
create trigger content_frozen before insert or update or delete on binder_section for each row execute function content_frozen();

-- A cite in a section must name a record of the same matter, so a finding can't point at nothing.
create or replace function binder_section_cites() returns trigger language plpgsql as $$
declare ref text;
begin
  for ref in select (regexp_matches(new.body, '\{([A-Z]-[0-9]{2,4})\}', 'g'))[1] loop
    if not exists (select 1 from record r where r.matter_id = new.matter_id and r.binder_ref = ref) then
      raise exception 'section "%" cites %, which is not a record in this binder', new.heading, ref;
    end if;
  end loop;
  return new;
end $$;
create trigger binder_section_cites before insert or update on binder_section for each row execute function binder_section_cites();

-- The approved hash covers the tabs and the written findings too.
create or replace function matter_contents_hash(m uuid) returns text language sql stable as $$
  select encode(digest(coalesce(string_agg(part, E'\n' order by part), ''), 'sha256'), 'hex') from (
    select jsonb_build_array('m', mm.id, mm.name, mm.address, mm.parcel_ids)::text as part
      from matter mm where mm.id = m
    union all
    select jsonb_build_array('r', r.id, r.official_ref, r.title, r.kind, r.recorded_date, r.pages, r.sha256, r.md5, r.bytes,
                             r.source_url, r.retrieved_at, r.method, r.bucket_object, r.generation, r.coverage, r.excuse,
                             r.current_card_version, r.binder_ref, r.tab)::text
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
    union all
    select jsonb_build_array('s', bs.id, bs.tab, bs.position, bs.heading, bs.body)::text
      from binder_section bs where bs.matter_id = m
  ) parts
$$;
