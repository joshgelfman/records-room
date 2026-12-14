-- Records Room: one database per firm (accepted design, 2026-12-13).
-- Phase 0 schema. This database holds exactly one firm; there is no firm column to filter on.
-- Roles (created by tools/new_roles.sql, never by the console, so none can bypass RLS):
--   rr_owner     owns objects; used only for migrations; credentials never on the publisher host.
--   rr_publisher writes drafts for this firm; cannot publish, cannot touch access_log.
--   rr_app       the portal: read published content, insert into access_log, nothing else.

create extension if not exists pgcrypto;

-- One row naming the firm this database belongs to. The app refuses to start on mismatch.
create table stack_identity (
  only_row   boolean primary key default true check (only_row),
  firm_slug  text not null,
  created_at timestamptz not null default now()
);

create table person (
  id                uuid primary key default gen_random_uuid(),
  email             text not null unique,
  role              text not null check (role in ('viewer','firm_admin')),
  totp_enrolled     boolean not null default false,
  invited_by        text not null,
  approved_by_josh_at timestamptz,
  revoked_at        timestamptz
);

create table matter (
  id           uuid primary key default gen_random_uuid(),
  name         text not null,
  address      text,
  parcel_ids   text[] not null default '{}',
  status       text not null default 'draft' check (status in ('draft','review','published','withdrawn')),
  published_by text,
  published_at timestamptz
);

-- Conflict deny-list check for a matter's exact contents (hash of its record set).
create table conflict_check (
  id            uuid primary key default gen_random_uuid(),
  matter_id     uuid not null references matter(id),
  contents_hash text not null,
  list_version  text not null,
  result        text not null check (result in ('clear','hit')),
  checked_at    timestamptz not null default now()
);

-- Josh's approval, written only by the portal after a second-factor check.
create table approval (
  id            uuid primary key default gen_random_uuid(),
  matter_id     uuid not null references matter(id),
  contents_hash text not null,
  approved_by   text not null,
  second_factor_at timestamptz not null,
  spot_check    jsonb not null,           -- {"sampled": n, "right": n, "wrong": n, "missing": n}
  approved_at   timestamptz not null default now()
);

create table record (
  id             uuid primary key default gen_random_uuid(),
  matter_id      uuid not null references matter(id),
  official_ref   text not null,
  title          text not null,
  kind           text,
  recorded_date  date,
  pages          int not null check (pages > 0),
  sha256         text not null check (sha256 ~ '^[0-9a-f]{64}$'),
  md5            text not null check (md5 ~ '^[0-9a-f]{32}$'),
  bytes          bigint not null check (bytes > 0),
  source_url     text,
  retrieved_at   timestamptz not null,
  method         text not null,
  bucket_object  text not null,
  generation     bigint not null,
  coverage       text not null check (coverage in ('carded','excused')),
  excuse         text,
  current_card_version uuid,
  check (coverage = 'carded' or excuse is not null)
);

create table card_version (
  id          uuid primary key default gen_random_uuid(),
  record_id   uuid not null references record(id),
  version     int not null,
  card        jsonb not null,
  checks      jsonb not null,
  drafted_by  text not null,
  approved_by text,
  approved_at timestamptz,
  unique (record_id, version)
);
alter table record add foreign key (current_card_version) references card_version(id);

create table citation (
  card_version_id uuid not null references card_version(id),
  page     int not null check (page > 0),
  quote    text not null,
  verified boolean not null
);

create table record_link (
  from_record uuid not null references record(id),
  to_record   uuid not null references record(id),
  relation    text not null check (relation in ('cites','amends','releases','other'))
);

create table page_view (
  record_id   uuid not null references record(id),
  page        int not null,
  bucket_object text not null,
  generation  bigint not null,
  sha256      text not null,
  derived_from text not null,   -- the original's sha256
  method      text not null,
  made_at     timestamptz not null default now(),
  primary key (record_id, page)
);

create table page_text (
  record_id uuid not null references record(id),
  page      int not null,
  body      text not null,
  tsv       tsvector generated always as (to_tsvector('english', body)) stored,
  primary key (record_id, page)
);
create index page_text_tsv on page_text using gin (tsv);

-- Append-only, hash-chained access log.
create table access_log (
  seq        bigserial primary key,
  at         timestamptz not null default now(),
  person_id  uuid,
  action     text not null check (action in ('sign_in','view_card','view_page','search','download','bag','refused')),
  target     text,
  search_words text,
  ip         inet,
  user_agent text,
  link_expires_at timestamptz,
  prev_hash  text,
  row_hash   text
);

create function access_log_chain() returns trigger language plpgsql as $$
declare prev text;
begin
  select row_hash into prev from access_log order by seq desc limit 1;
  new.prev_hash := coalesce(prev, '');
  new.row_hash := encode(digest(
    concat_ws('|', new.prev_hash, new.at, new.person_id, new.action, new.target, new.search_words, new.ip, new.link_expires_at),
    'sha256'), 'hex');
  return new;
end $$;
create trigger access_log_chain before insert on access_log for each row execute function access_log_chain();

create function access_log_immutable() returns trigger language plpgsql as $$
begin raise exception 'access_log is append-only'; end $$;
create trigger access_log_no_update before update or delete on access_log for each row execute function access_log_immutable();

create table custody_check (
  record_id uuid not null references record(id),
  at        timestamptz not null default now(),
  kind      text not null check (kind in ('download','monthly_sample')),
  sha256_ok boolean not null
);

-- Publish gate: a matter may move to 'published' only with a clear conflict check and an approval
-- for its current contents, and the approval's spot check must be all right on max(5, 10%) cards.
create function matter_contents_hash(m uuid) returns text language sql stable as $$
  select encode(digest(coalesce(string_agg(sha256 || ':' || coalesce(current_card_version::text,''), ',' order by sha256), ''), 'sha256'), 'hex')
  from record where matter_id = m
$$;

create function matter_publish_gate() returns trigger language plpgsql as $$
declare h text; ncards int; need int; a approval%rowtype;
begin
  if new.status = 'published' and old.status is distinct from 'published' then
    h := matter_contents_hash(new.id);
    if not exists (select 1 from conflict_check where matter_id = new.id and contents_hash = h and result = 'clear') then
      raise exception 'publish refused: no clear conflict check for current contents';
    end if;
    select * into a from approval where matter_id = new.id and contents_hash = h order by approved_at desc limit 1;
    if not found then raise exception 'publish refused: no approval for current contents'; end if;
    select count(*) into ncards from record where matter_id = new.id and coverage = 'carded';
    need := greatest(5, ceil(ncards * 0.10)::int);
    if (a.spot_check->>'sampled')::int < least(need, ncards)
       or (a.spot_check->>'wrong')::int <> 0 or (a.spot_check->>'missing')::int <> 0 then
      raise exception 'publish refused: spot check must sample % cards with none wrong or missing', least(need, ncards);
    end if;
    new.published_at := now();
  end if;
  return new;
end $$;
create trigger matter_publish_gate before update on matter for each row execute function matter_publish_gate();
