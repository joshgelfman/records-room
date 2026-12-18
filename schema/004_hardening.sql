-- 004: close the gaps the independent review found in the Phase 0 schema (2026-12-18).
-- Each block names the finding it closes; tests/test_hardening.py has one regression test per finding.

-- (1) A matter can't be born published, or have its publish stamp set by hand.
create function matter_insert_gate() returns trigger language plpgsql as $$
begin
  if new.status = 'published' or new.published_at is not null or new.published_by is not null then
    raise exception 'publish refused: a matter is created as a draft and published through the gate';
  end if;
  return new;
end $$;
create trigger matter_insert_gate before insert on matter for each row execute function matter_insert_gate();

-- (3) The contents hash covers everything a reader relies on: the file's identity and where it lives,
-- the coverage decision, the card text, its citations, and the page images.
create or replace function matter_contents_hash(m uuid) returns text language sql stable as $$
  select encode(digest(coalesce(string_agg(part, E'\n' order by part), ''), 'sha256'), 'hex') from (
    select jsonb_build_array('r', r.id, r.sha256, r.md5, r.bucket_object, r.generation, r.coverage, r.excuse,
                             r.pages, r.official_ref, r.current_card_version)::text as part
      from record r where r.matter_id = m
    union all
    select jsonb_build_array('c', cv.id, cv.card, cv.approved_at is not null)::text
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

-- (2) (7) The gate: no 'hit' for these contents, at least one 'clear', and a spot check with every
-- field present (a missing field used to compare as NULL and slip through).
-- (1)(3) A published matter is frozen: the only change allowed is taking it down.
create or replace function matter_publish_gate() returns trigger language plpgsql as $$
declare h text; ncards int; need int; a approval%rowtype; sampled int; wrong int; missing int;
begin
  if old.status = 'published' and new.status = 'published' then
    raise exception 'a published matter is frozen; withdraw it or move it back to review to change it';
  end if;
  if old.status = 'published' then
    new.published_at := null; new.published_by := null;     -- leaving published clears the stamp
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
    if jsonb_typeof(a.spot_check->'sampled') is distinct from 'number'
       or jsonb_typeof(a.spot_check->'wrong') is distinct from 'number'
       or jsonb_typeof(a.spot_check->'missing') is distinct from 'number' then
      raise exception 'publish refused: spot check must give sampled, wrong and missing as numbers';
    end if;
    sampled := (a.spot_check->>'sampled')::int; wrong := (a.spot_check->>'wrong')::int; missing := (a.spot_check->>'missing')::int;
    select count(*) into ncards from record where matter_id = new.id and coverage = 'carded';
    need := greatest(5, ceil(ncards * 0.10)::int);
    if sampled < least(need, ncards) or wrong <> 0 or missing <> 0 then
      raise exception 'publish refused: spot check must sample % cards with none wrong or missing', least(need, ncards);
    end if;
    if exists (select 1 from record r left join card_version cv on cv.id = r.current_card_version
               where r.matter_id = new.id and r.coverage = 'carded' and (cv.id is null or cv.approved_at is null)) then
      raise exception 'publish refused: every carded record needs an approved current card';
    end if;
    new.published_at := now();
  else
    new.published_at := null;
  end if;
  return new;
end $$;

-- (3) No writes under a published matter, by anyone, through any content table.
create function content_frozen() returns trigger language plpgsql as $$
declare j jsonb; rid uuid; mid uuid;
begin
  j := to_jsonb(case when tg_op = 'DELETE' then old else new end);
  if tg_table_name = 'record' then
    mid := (j->>'matter_id')::uuid;
    if tg_op = 'UPDATE' and exists (select 1 from matter where id = old.matter_id and status = 'published') then
      raise exception 'matter % is published and frozen', old.matter_id;
    end if;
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
  if tg_op = 'DELETE' then return old; end if;
  return new;
end $$;
create trigger content_frozen before insert or update or delete on record       for each row execute function content_frozen();
create trigger content_frozen before insert or update or delete on card_version for each row execute function content_frozen();
create trigger content_frozen before insert or update or delete on citation     for each row execute function content_frozen();
create trigger content_frozen before insert or update or delete on record_link  for each row execute function content_frozen();
create trigger content_frozen before insert or update or delete on page_view    for each row execute function content_frozen();
create trigger content_frozen before insert or update or delete on page_text    for each row execute function content_frozen();

-- (4) Citations and record links follow the same rule as cards: visible only under a published matter.
alter table citation enable row level security;    alter table citation force row level security;
alter table record_link enable row level security; alter table record_link force row level security;
create policy app_published on citation for select to rr_app
  using (exists (select 1 from card_version cv where cv.id = card_version_id));      -- card_version's own policy applies
create policy app_published on record_link for select to rr_app
  using (exists (select 1 from record r where r.id = from_record)
         and exists (select 1 from record r where r.id = to_record));
grant select, insert, update on citation, record_link to rr_publisher;
create policy pub_all on citation for all to rr_publisher using (true) with check (true);
create policy pub_all on record_link for all to rr_publisher using (true) with check (true);

-- (5) Revoking is one-way and stamped now; nobody un-revokes or backdates through the app.
create function person_revoke_one_way() returns trigger language plpgsql as $$
begin
  if old.revoked_at is not null and new.revoked_at is distinct from old.revoked_at then
    raise exception 'a revoked person stays revoked; invite them again instead';
  end if;
  if old.revoked_at is null and new.revoked_at is not null then
    new.revoked_at := now();
  end if;
  return new;
end $$;
create trigger person_revoke_one_way before update on person for each row execute function person_revoke_one_way();

-- (6) The access log: the app writes only the columns that describe the event; the database stamps the
-- time and order, serializes writers so the chain can't fork, and hashes a null-safe encoding.
-- Rows written before 004 carry hash_version 1 (the old concat_ws encoding); the verifier checks each by its version.
revoke insert on access_log from rr_app;
grant insert (person_id, action, target, search_words, ip, user_agent, link_expires_at) on access_log to rr_app;
alter table access_log add column hash_version smallint not null default 1;

create or replace function access_log_chain() returns trigger language plpgsql as $$
declare prev text;
begin
  perform pg_advisory_xact_lock(hashtext('rr.access_log'));
  new.seq := nextval('access_log_seq_seq');
  new.at := clock_timestamp();
  new.hash_version := 2;
  select row_hash into prev from access_log order by seq desc limit 1;
  new.prev_hash := coalesce(prev, '');
  new.row_hash := encode(digest(jsonb_build_array(2, new.seq, new.prev_hash, new.at, new.person_id, new.action, new.target,
                                                  new.search_words, new.ip, new.user_agent, new.link_expires_at)::text,
                                'sha256'), 'hex');
  return new;
end $$;
create trigger access_log_no_truncate before truncate on access_log for each statement execute function access_log_immutable();

-- (7) Conflict checks are append-only: a 'hit' can't be edited into a 'clear' or deleted.
revoke update, delete on conflict_check from rr_publisher;
create function append_only() returns trigger language plpgsql as $$
begin raise exception '% is append-only', tg_table_name; end $$;
create trigger conflict_check_append_only before update or delete on conflict_check for each row execute function append_only();
create trigger conflict_check_no_truncate before truncate on conflict_check for each statement execute function append_only();
create trigger approval_append_only before update or delete on approval for each row execute function append_only();
