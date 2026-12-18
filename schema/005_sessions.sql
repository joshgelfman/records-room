-- 005: server-side sessions and one-time authenticator codes (independent review, 2026-12-18).

-- A session lives in the database, not just in a cookie: sign-out, revoke and the kill switch end it for real.
-- The cookie carries a random token; only its sha256 is stored.
create table portal_session (
  token_sha256 text primary key check (token_sha256 ~ '^[0-9a-f]{64}$'),
  person_id    uuid not null references person(id),
  created_at   timestamptz not null default now(),
  expires_at   timestamptz not null,
  ended_at     timestamptz,
  ended_why    text check (ended_why in ('sign_out','revoked','kill_switch','expired'))
);
grant select, insert on portal_session to rr_app;
grant update (ended_at, ended_why) on portal_session to rr_app;

create function session_end_one_way() returns trigger language plpgsql as $$
begin
  if old.ended_at is not null then raise exception 'an ended session stays ended'; end if;
  if new.token_sha256 <> old.token_sha256 or new.person_id <> old.person_id
     or new.created_at <> old.created_at or new.expires_at <> old.expires_at then
    raise exception 'only ended_at and ended_why may change';
  end if;
  if new.ended_at is not null then new.ended_at := now(); end if;
  return new;
end $$;
create trigger session_end_one_way before update on portal_session for each row execute function session_end_one_way();

create function session_insert_stamp() returns trigger language plpgsql as $$
begin
  new.created_at := now(); new.ended_at := null; new.ended_why := null;
  if new.expires_at > now() + interval '12 hours' then new.expires_at := now() + interval '12 hours'; end if;
  return new;
end $$;
create trigger session_insert_stamp before insert on portal_session for each row execute function session_insert_stamp();

-- A code is good once: remember the last time step each person used, and refuse that step or any earlier one.
alter table person_factor add column last_step bigint not null default 0;
grant update (last_step) on person_factor to rr_app;
create function factor_step_forward() returns trigger language plpgsql as $$
begin
  if new.last_step <= old.last_step then raise exception 'authenticator code already used'; end if;
  if new.totp_secret <> old.totp_secret or new.person_id <> old.person_id then
    raise exception 'only last_step may change';
  end if;
  return new;
end $$;
create trigger factor_step_forward before update on person_factor for each row execute function factor_step_forward();

-- Sign-in attempts, so the limiter survives restarts and runs across instances.
create table signin_attempt (
  at     timestamptz not null default now(),
  email  text not null,
  ip     inet,
  ok     boolean not null
);
create index signin_attempt_email_at on signin_attempt (email, at);
grant select, insert (email, ip, ok) on signin_attempt to rr_app;
