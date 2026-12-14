-- Grants. Roles are created with NOBYPASSRLS / NOSUPERUSER by tools/new_roles.sql.
revoke all on all tables in schema public from public;
grant usage on schema public to rr_app, rr_publisher;

-- Portal: read published content only (enforced by views below + RLS), insert into the log.
grant select on person, stack_identity to rr_app;
grant insert on access_log to rr_app;
grant select (seq, row_hash) on access_log to rr_app;   -- chain trigger reads the last hash only
grant usage on sequence access_log_seq_seq to rr_app;
grant update (revoked_at) on person to rr_app;           -- revoke button
grant insert on approval to rr_app;                        -- Josh approves in the portal

alter table matter enable row level security; alter table matter force row level security;
alter table record enable row level security; alter table record force row level security;
alter table card_version enable row level security; alter table card_version force row level security;
alter table page_text enable row level security; alter table page_text force row level security;
alter table page_view enable row level security; alter table page_view force row level security;
grant select on matter, record, card_version, citation, record_link, page_text, page_view to rr_app;
create policy app_published on matter for select to rr_app using (status = 'published');
create policy app_published on record for select to rr_app
  using (exists (select 1 from matter m where m.id = matter_id and m.status = 'published'));
create policy app_published on card_version for select to rr_app
  using (approved_at is not null and exists (select 1 from record r where r.id = record_id));
create policy app_published on page_text for select to rr_app
  using (exists (select 1 from record r where r.id = record_id));
create policy app_published on page_view for select to rr_app
  using (exists (select 1 from record r where r.id = record_id));

-- Publisher: drafts only. Cannot touch access_log or approval; cannot set status past 'review'.
grant select, insert, update on matter, record, card_version, citation, record_link, page_text, page_view, conflict_check to rr_publisher;
grant select on stack_identity, approval to rr_publisher;
create policy pub_all on matter for all to rr_publisher using (true) with check (true);  -- the publish trigger is the gate
create policy pub_all on record for all to rr_publisher using (true) with check (true);
create policy pub_all on card_version for all to rr_publisher using (true) with check (true);
create policy pub_all on page_text for all to rr_publisher using (true) with check (true);
create policy pub_all on page_view for all to rr_publisher using (true) with check (true);
