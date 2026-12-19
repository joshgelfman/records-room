-- 010: template 5 pieces. An Independent review tab before Upfront, and figures (story maps, aerials, the approved
-- site plan) placed inside the tab they support. A figure is a section that also carries an image: the heading is
-- its title, subhead says what you're looking at (shown above the image), source_line goes below it.

alter table record drop constraint record_tab_check;
alter table record add constraint record_tab_check
  check (tab in ('review','upfront','risks','uses','needed','checks','studies','history','sources'));
alter table binder_section drop constraint binder_section_tab_check;
alter table binder_section add constraint binder_section_tab_check
  check (tab in ('review','upfront','risks','uses','needed','checks','studies','history','sources'));

alter table binder_section add column fig_object     text;
alter table binder_section add column fig_generation bigint;
alter table binder_section add column fig_sha256     text check (fig_sha256 ~ '^[0-9a-f]{64}$');
alter table binder_section add column fig_subhead    text;
alter table binder_section add column fig_source     text;
alter table binder_section add constraint binder_figure_whole check (
  (fig_object is null and fig_generation is null and fig_sha256 is null and fig_subhead is null and fig_source is null)
  or (fig_object is not null and fig_generation is not null and fig_sha256 is not null
      and length(coalesce(fig_subhead, '')) > 0 and length(coalesce(fig_source, '')) > 0));   -- house map rule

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
    select jsonb_build_array('s', bs.id, bs.tab, bs.position, bs.heading, bs.body,
                             bs.fig_object, bs.fig_generation, bs.fig_sha256, bs.fig_subhead, bs.fig_source)::text
      from binder_section bs where bs.matter_id = m
  ) parts
$$;
